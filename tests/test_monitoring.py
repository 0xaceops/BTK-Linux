import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import app
from backend.models import Base
from backend.monitoring import read_host_snapshot
from backend.monitor_alerts import AlertTracker
from deploy.host_monitor import alert_conditions, docker_snapshot


def test_alert_sustained_cooldown_recovery_and_retry():
    tracker = AlertTracker(consecutive=3, cooldown=1800)
    condition = {'CPU': 'CPU is high'}
    assert tracker.evaluate(condition, 0) == []
    assert tracker.evaluate(condition, 15) == []
    events = tracker.evaluate(condition, 30)
    assert events[0]['recovery'] is False
    # Failed delivery is not acknowledged and will retry.
    assert tracker.evaluate(condition, 45)
    tracker.acknowledge(events, 45)
    assert tracker.evaluate(condition, 60) == []
    assert tracker.evaluate(condition, 1845)
    recovered = tracker.evaluate({'CPU': None}, 1850)
    assert recovered[0]['recovery'] is True
    tracker.acknowledge(recovered, 1850)
    assert tracker.evaluate({'CPU': None}, 1860) == []


def test_missing_docker_or_api_does_not_claim_service_recovery():
    snapshot = {'cpu_percent': 0, 'ram': {'used_percent': 1, 'available': 10**10},
                'disks': [], 'docker': {'available': False, 'containers': []}}
    conditions = alert_conditions(snapshot, None, ['Dịch vụ db', 'Crawl', 'Lỗi nguồn'])
    assert conditions['Docker'] and conditions['API']
    assert 'Dịch vụ db' not in conditions and 'Crawl' not in conditions and 'Lỗi nguồn' not in conditions


def test_exited_compose_oneoff_is_not_reported_as_live_api():
    rows = [
        {'Service': 'api', 'ID': 'old', 'State': 'exited', 'Labels': 'com.docker.compose.oneoff=True'},
        {'Service': 'api', 'ID': 'live', 'State': 'running', 'Labels': 'com.docker.compose.oneoff=False'},
    ]
    with patch('deploy.host_monitor.command', side_effect=['\n'.join(json.dumps(row) for row in rows), json.dumps({'ID': 'live', 'CPUPerc': '2%'})]):
        result = docker_snapshot()
    api = next(row for row in result['containers'] if row['service'] == 'api')
    assert api['state'] == 'running' and api['cpu'] == '2%'


def test_snapshot_freshness_and_authenticated_status(tmp_path, monkeypatch):
    snapshot_file = tmp_path / 'host.json'
    monkeypatch.setenv('HOST_METRICS_FILE', str(snapshot_file))
    assert read_host_snapshot()['stale'] is True
    snapshot_file.write_text(json.dumps({'sampled_at': (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()}))
    assert read_host_snapshot()['stale'] is True
    snapshot_file.write_text(json.dumps({'sampled_at': datetime.now(timezone.utc).isoformat(), 'cpu_percent': 12}))
    assert read_host_snapshot()['stale'] is False
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with patch('app.Session', sessionmaker(bind=engine)), patch('app.cache', None), app.test_client() as client:
        assert client.get('/api/system/status').status_code == 401
        with client.session_transaction() as session:
            session['is_admin'] = True
        result = client.get('/api/system/status')
        assert result.status_code == 200
        assert result.json['host']['cpu_percent'] == 12
        assert result.json['crawl']['active_jobs'] == 0
        assert result.headers['Cache-Control'] == 'no-store'
