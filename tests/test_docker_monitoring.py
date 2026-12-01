import hashlib
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from app import app
from backend.monitor_bot import MonitorBot
from backend.vm_monitoring import list_nodes, validate_docker
from deploy.docker_metrics import collect, size_bytes
from deploy.ubuntu_agent import read_docker_snapshot


def snapshot():
    return {'available': True, 'status': 'ok', 'sampled_at': datetime.now(timezone.utc).isoformat(),
            'total_containers': 1, 'truncated': False, 'containers': [
                {'id': 'a' * 12, 'name': 'careerhub-ai-1', 'state': 'running', 'health': 'healthy',
                 'cpu_percent': 153.2, 'memory_used': 64 * 2**20, 'memory_limit': 2 * 2**30}]}


def guest(docker):
    return {'platform': 'Linux', 'scope': 'guest_os', 'sampled_at': datetime.now(timezone.utc).isoformat(),
            'cpu_percent': 40, 'logical_cpus': 4, 'uptime_seconds': 500,
            'ram': {'total': 4 * 2**30, 'available': 2 * 2**30},
            'disks': [{'drive': '/', 'total': 40 * 2**30, 'free': 20 * 2**30}], 'docker': docker}


def test_collector_joins_stats_and_health_without_exposing_other_fields():
    calls = []

    def read(args):
        calls.append(args)
        if args[0] == 'ps':
            return '\n'.join(json.dumps(row) for row in [
                {'ID': 'a' * 64, 'Names': 'ai', 'State': 'running', 'Status': 'Up 2 hours (unhealthy)', 'Labels': 'secret=hidden'},
                {'ID': 'b' * 64, 'Names': 'old-task', 'State': 'exited', 'Status': 'Exited (0)'}])
        return json.dumps({'ID': 'a' * 64, 'CPUPerc': '153.2%', 'MemUsage': '64MiB / 2GiB', 'Env': ['secret=hidden']})

    result = collect(read)
    assert result['available'] and result['status'] == 'ok'
    ai, stopped = result['containers']
    assert ai['health'] == 'unhealthy' and ai['cpu_percent'] == 153.2
    assert ai['memory_used'] == 64 * 2**20 and ai['memory_limit'] == 2 * 2**30
    assert stopped['state'] == 'exited' and stopped['cpu_percent'] is None
    assert 'secret' not in json.dumps(result)
    assert [args[0] for args in calls] == ['ps', 'stats']
    assert calls[1][-1] == 'a' * 64
    assert '{{json .}}' not in calls[0]  # Never request all fields or inspect env/logs.


def test_docker_down_and_partial_stats_do_not_fabricate_zero_counters():
    def down(args):
        raise subprocess.TimeoutExpired('docker', 12)
    assert collect(down)['status'] == 'unavailable'

    def partial(args):
        if args[0] == 'ps':
            return json.dumps({'ID': 'a' * 64, 'Names': 'api', 'State': 'running', 'Status': 'Up 1 hour'})
        raise OSError('daemon unavailable')
    result = collect(partial)
    assert result['available'] and result['status'] == 'partial'
    assert result['containers'][0]['cpu_percent'] is None
    assert result['containers'][0]['memory_used'] is None


def test_collector_bounds_payload_and_does_not_pass_untrusted_ids_to_docker():
    calls = []
    def read(args):
        calls.append(args)
        return '\n'.join(json.dumps({'ID': format(i, '064x'), 'Names': 'job-' + str(i), 'State': 'exited'}) for i in range(40))
    result = collect(read)
    assert result['total_containers'] == 40 and result['truncated']
    assert len(result['containers']) == 32 and len(calls) == 1
    assert len(json.dumps(guest(result)).encode()) < 32768

    def malicious(args):
        assert args[0] == 'ps'
        return json.dumps({'ID': '--help', 'Names': 'bad', 'State': 'running'})
    assert collect(malicious)['status'] == 'unavailable'


@pytest.mark.parametrize('value,expected', [('1.5GiB', int(1.5 * 2**30)), ('12MB', 12000000), ('0B', 0), ('n/a', None)])
def test_docker_memory_units(value, expected):
    assert size_bytes(value) == expected


def test_agent_reports_missing_stale_or_unreadable_snapshot_separately(tmp_path):
    path = tmp_path / 'stats.json'
    assert read_docker_snapshot(path)['status'] == 'not_configured'
    path.write_text(json.dumps(snapshot()))
    assert read_docker_snapshot(path)['available']
    old = snapshot()
    old['sampled_at'] = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()
    path.write_text(json.dumps(old))
    assert read_docker_snapshot(path)['status'] == 'stale'
    assert not read_docker_snapshot(path)['containers']
    path.write_text('invalid json')
    assert read_docker_snapshot(path)['status'] == 'unavailable'


@pytest.mark.parametrize('change', [
    {'cpu_percent': float('nan')}, {'memory_used': -1}, {'memory_used': 9 * 2**30},
    {'health': '<script>'}, {'state': 'invented'}, {'id': '--help'},
])
def test_api_rejects_invalid_container_counters(change):
    data = snapshot()
    data['containers'][0].update(change)
    with pytest.raises(ValueError):
        validate_docker(data)


def test_backend_filters_secrets_and_ages_docker_independently_of_vm():
    data = snapshot()
    data['Env'] = ['TOKEN=hidden']
    data['containers'][0]['Labels'] = 'PASSWORD=hidden'
    assert 'hidden' not in json.dumps(validate_docker(data))
    old = (datetime.now(timezone.utc) - timedelta(seconds=100)).isoformat()
    assert validate_docker({**data, 'sampled_at': old})['status'] == 'stale'
    assert validate_docker(None)['status'] == 'not_configured'
    for change in ({'containers': data['containers'] * 33}, {'total_containers': -1}, {'available': 'yes'}):
        with pytest.raises(ValueError):
            validate_docker({**data, **change})


class MemoryCache:
    def __init__(self): self.values = {}
    def get(self, key): return self.values.get(key)
    def set(self, key, value, **kwargs): self.values[key] = value
    def incr(self, key): return 1
    def expire(self, key, value): return True


def test_container_metrics_are_isolated_by_vm_and_only_readable_by_admin(tmp_path, monkeypatch):
    registry = tmp_path / 'nodes.json'
    token = 'independent-vm-secret-' + 'x' * 32
    registry.write_text(json.dumps({'nodes': {
        'vm1': {'enabled': True, 'name': 'Web', 'token_sha256': hashlib.sha256(token.encode()).hexdigest()},
        'vm2': {'enabled': True, 'name': 'Crawler', 'token_sha256': hashlib.sha256(b'other').hexdigest()}}}))
    monkeypatch.setenv('MONITOR_NODES_FILE', str(registry))
    cache = MemoryCache()
    with patch('app.cache', cache), app.test_client() as client:
        data = guest(snapshot())
        assert client.post('/api/system/nodes/vm2/metrics', json=data, headers={'X-Monitor-Key': token}).status_code == 401
        assert client.post('/api/system/nodes/vm1/metrics', json=data, headers={'X-Monitor-Key': token}).status_code == 202
        assert client.get('/api/system/nodes').status_code == 401
        assert client.get('/api/system/status').status_code == 401
        with client.session_transaction() as session: session['is_admin'] = True
        response = client.get('/api/system/nodes')
        assert 'no-store' in response.headers['Cache-Control']
        nodes = response.json['nodes']
        assert nodes[0]['metrics']['docker']['containers'][0]['name'] == 'careerhub-ai-1'
        assert nodes[1]['metrics'] is None
        data = json.loads(cache.get('monitor:node:vm1'))
        data['docker']['sampled_at'] = (datetime.now(timezone.utc) - timedelta(seconds=100)).isoformat()
        cache.set('monitor:node:vm1', json.dumps(data))
        current = list_nodes(cache)[0]
        assert current['status'] == 'online' and current['metrics']['docker']['status'] == 'stale'


def test_telegram_vm_panel_shows_only_selected_vm_containers(tmp_path):
    metrics = guest(snapshot())
    metrics.update(os_name='Ubuntu', virtualization='kvm', ram={'total': 4 * 2**30, 'available': 2 * 2**30, 'used_percent': 50})
    node = {'id': 'vm1', 'name': 'Web', 'owner': 'Member 1', 'role': 'web', 'status': 'online', 'age_seconds': 2, 'metrics': metrics}
    path = tmp_path / 'host.json'
    path.write_text(json.dumps({'nodes': [node]}))
    bot = MonitorBot(tmp_path / 'settings', tmp_path / 'state', tmp_path / 'channel', path, lambda: {}, lambda: '')
    text, _ = bot.vm_panel('vm1')
    assert 'careerhub-ai-1' in text and '153.2%' in text and 'healthy' in text
    other, _ = bot.vm_panel('vm2')
    assert 'careerhub-ai-1' not in other


def test_installer_keeps_agent_unprivileged_and_root_reader_code_root_owned():
    root = Path(__file__).resolve().parents[1]
    installer = (root / 'deploy/install-ubuntu-agent.sh').read_text()
    agent = (root / 'deploy/ubuntu_agent.py').read_text()
    assert 'usermod' not in installer and 'SupplementaryGroups=docker' not in (root / 'deploy/careerhub-vm-agent.service').read_text()
    assert '-o root -g root "$script_dir/docker_metrics.py"' in installer
    assert '/var/run/docker.sock' not in agent
