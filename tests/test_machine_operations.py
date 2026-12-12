import hashlib
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import app
from backend.models import Base, MachineLog, AuditLog
from backend.machine_logs import store_events, query_events
from backend.vm_monitoring import validate_temperature
from deploy.ubuntu_agent import collect_temperature, read_machine_logs
from deploy.machine_logs import collect, sanitize


def payload():
    return {'events': [{'event_id': 'a' * 64, 'time': datetime.now(timezone.utc).isoformat(),
                        'source': 'docker/btk-linux-worker-1', 'level': 'INFO', 'message': 'Task completed'}]}


def test_temperatures_do_not_substitute_disk_sensor_or_invent_vm_reading():
    sensors = {'nvme': [SimpleNamespace(label='Composite', current=43)],
               'coretemp': [SimpleNamespace(label='Package id 0', current=65.5), SimpleNamespace(label='Core 0', current=float('nan'))]}
    with patch('deploy.ubuntu_agent.psutil.sensors_temperatures', return_value=sensors, create=True):
        value = collect_temperature()
    assert value == {'status': 'ok', 'sensors': [{'sensor': 'coretemp/Package id 0', 'celsius': 65.5}]}
    assert validate_temperature(value) == value
    with patch('deploy.ubuntu_agent.psutil.sensors_temperatures', return_value={}, create=True):
        assert collect_temperature() == {'status': 'unsupported', 'sensors': []}
    assert validate_temperature(None)['status'] == 'not_configured'
    for value in ({'status': 'ok', 'sensors': []}, {'status': 'unsupported', 'sensors': sensors},
                  {'status': 'ok', 'sensors': [{'sensor': 'CPU', 'celsius': float('nan')}]},
                  {'status': 'ok', 'sensors': [{'sensor': 'CPU', 'celsius': 999}]}):
        with pytest.raises(ValueError): validate_temperature(value)


def test_root_reader_uses_fixed_services_project_and_redacts_credentials():
    calls = []
    stamp = datetime.now(timezone.utc)
    def read(args):
        calls.append(args)
        if args[0].endswith('journalctl'):
            return json.dumps({'UNIT': 'docker.service', '__REALTIME_TIMESTAMP': int(stamp.timestamp() * 1e6),
                               '__CURSOR': 'cursor1', 'PRIORITY': '4', 'MESSAGE': 'Docker started'})
        if args[3] == 'ps':
            return '\n'.join(json.dumps(row) for row in [
                {'ID':'aaaaaaaaaaaa','Names':'btk-linux-chatbot-1',
                 'Labels':'com.docker.compose.project=btk-linux,com.docker.compose.service=chatbot'},
                {'ID':'bbbbbbbbbbbb','Names':'unrelated-chatbot-1',
                 'Labels':'com.docker.compose.project=other,com.docker.compose.service=chatbot'},
            ])
        return stamp.isoformat() + ' ERROR password=private-value'
    data = collect(read)
    assert data['status'] == 'ok' and len(data['events']) == 2
    assert 'private-value' not in json.dumps(data) and 'REDACTED' in json.dumps(data)
    assert data['events'][0]['level'] == 'WARN'
    assert 'label=com.docker.compose.service' in calls[1]
    assert data['events'][1]['source']=='docker/btk-linux-chatbot-1'
    assert not any('bbbbbbbbbbbb' in call for call in calls)
    assert all('exec' not in call and 'inspect' not in call for call in calls)
    assert sanitize('{"token": "private"}').startswith('[REDACTED')
    assert 'private' not in sanitize('postgresql://name:private@host/db')
    assert 'fakekey' not in sanitize('https://api.telegram.org/bot123456789:fakekey' + 'x' * 30 + '/getUpdates')
    assert sanitize('SECRET_KEY=private').startswith('[REDACTED')


def test_machine_logs_are_durable_deduplicated_isolated_and_separate_from_crawl(tmp_path, monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine); factory = sessionmaker(bind=engine)
    registry = tmp_path / 'nodes.json'; token = 'private-node-key-' + 'x' * 40
    registry.write_text(json.dumps({'nodes': {'vm1': {'name': 'Web', 'enabled': True, 'token_sha256': hashlib.sha256(token.encode()).hexdigest()},
                                            'vm2': {'name': 'Data', 'enabled': True, 'token_sha256': hashlib.sha256(b'other').hexdigest()}}}))
    monkeypatch.setenv('MONITOR_NODES_FILE', str(registry))
    with patch('app.Session', factory), app.test_client() as client:
        assert client.get('/api/system/machine-logs').status_code == 401
        assert client.get('/admin/machine-logs').status_code == 302
        headers = {'X-Monitor-Key': token}
        assert client.post('/api/system/nodes/vm2/events', json=payload(), headers=headers).status_code == 401
        assert client.post('/api/system/nodes/vm1/events', json=payload()).status_code == 401
        assert client.post('/api/system/nodes/vm1/events', json=payload(), headers=headers).json['inserted'] == 1
        assert client.post('/api/system/nodes/vm1/events', json=payload(), headers=headers).json['inserted'] == 0
        with client.session_transaction() as session: session['is_admin'] = True
        response = client.get('/api/system/machine-logs')
        assert response.json['total'] == 1 and 'no-store' in response.headers['Cache-Control']
        assert client.get('/api/system/machine-logs?node_id=vm2').json['total'] == 0
        assert client.get('/api/system/machine-logs?level=ERROR').json['total'] == 0
        assert client.get('/api/system/machine-logs?days=bogus').status_code == 422
    with factory() as db:
        assert db.scalar(select(func.count(AuditLog.id))) == 0
        row = db.scalar(select(MachineLog)); row.time = datetime.now(timezone.utc) - timedelta(days=8); db.commit()
        assert query_events(db, {'days': 'all'})['total'] == 1
        assert query_events(db, {'days': '3'})['total'] == 0
        bad = payload(); bad['events'][0]['source'] = '../../etc/shadow'
        with pytest.raises(ValueError): store_events(db, 'vm1', bad)
        bad = payload(); bad['events'][0]['time'] = '2000-01-01T00:00:00+00:00'
        with pytest.raises(ValueError): store_events(db, 'vm1', bad)


def test_agent_refuses_stale_log_snapshot(tmp_path):
    path = tmp_path / 'logs.json'
    assert read_machine_logs(path)['status'] == 'not_configured'
    data = {**payload(), 'status': 'ok', 'sampled_at': (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()}
    path.write_text(json.dumps(data))
    assert read_machine_logs(path)['status'] == 'stale' and not read_machine_logs(path)['events']
