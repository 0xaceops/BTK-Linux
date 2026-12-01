import hashlib
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app import app
from backend.vm_monitoring import list_nodes, store_metrics, validate_metrics, vm_alert_conditions
from deploy.host_monitor import alert_conditions
from deploy.ubuntu_agent import validate_hub


class MemoryCache:
    def __init__(self): self.values = {}
    def get(self, key): return self.values.get(key)
    def set(self, key, value, **kwargs): self.values[key] = value
    def incr(self, key): return 1
    def expire(self, key, value): return True


def metrics():
    return {'platform': 'Linux', 'scope': 'guest_os', 'sampled_at': datetime.now(timezone.utc).isoformat(),
            'os_name': 'Ubuntu 24.04 LTS', 'virtualization': 'kvm', 'cpu_percent': 37,
            'logical_cpus': 2, 'uptime_seconds': 300,
            'ram': {'total': 4 * 2**30, 'available': 2 * 2**30},
            'disks': [{'drive': '/', 'total': 40 * 2**30, 'free': 10 * 2**30}]}


@pytest.fixture
def registered(tmp_path, monkeypatch):
    path = tmp_path / 'nodes.json'
    secret = 'node-a-private-token-' + 'x' * 30
    path.write_text(json.dumps({'nodes': {'vm-a': {'name': 'VM of A', 'owner': 'A', 'role': 'crawler', 'enabled': True, 'token_sha256': hashlib.sha256(secret.encode()).hexdigest()},
                                         'vm-b': {'name': 'VM of B', 'owner': 'B', 'role': 'database', 'enabled': True, 'token_sha256': hashlib.sha256(b'another-node-key').hexdigest()}}}))
    monkeypatch.setenv('MONITOR_NODES_FILE', str(path))
    return MemoryCache(), secret


def test_node_credential_isolated_and_metrics_private(registered):
    cache, secret = registered
    with patch('app.cache', cache), app.test_client() as client:
        assert client.post('/api/system/nodes/vm-a/metrics', json=metrics()).status_code == 401
        assert client.post('/api/system/nodes/vm-b/metrics', headers={'X-Monitor-Key': secret}, json=metrics()).status_code == 401
        assert client.post('/api/system/nodes/vm-a/metrics', headers={'X-Monitor-Key': secret}, json=metrics()).status_code == 202
        assert client.get('/api/system/nodes').status_code == 401
        with client.session_transaction() as session: session['is_admin'] = True
        result = client.get('/api/system/nodes')
        assert result.status_code == 200
        assert result.json['nodes'][0]['metrics']['ram']['used_percent'] == 50
        assert result.json['nodes'][1]['status'] == 'awaiting'
        assert result.json['nodes'][1]['metrics'] is None
        assert secret not in result.text and 'token_sha256' not in result.text


def test_offline_is_not_presented_as_live_or_overloaded(registered):
    cache, _ = registered
    store_metrics(cache, 'vm-a', metrics())
    assert list_nodes(cache)[0]['status'] == 'online'
    data = json.loads(cache.get('monitor:node:vm-a'))
    data['cpu_percent'] = 100
    data['received_at'] = (datetime.now(timezone.utc) - timedelta(seconds=200)).isoformat()
    cache.set('monitor:node:vm-a', json.dumps(data))
    nodes = list_nodes(cache)
    assert nodes[0]['status'] == 'offline'
    conditions = vm_alert_conditions(nodes)
    assert any('mất tín hiệu' in key and value for key, value in conditions.items())
    assert not any(key.endswith('CPU') for key in conditions)
    assert not any('vm-b' in key for key in conditions)


def test_untrusted_payload_cannot_invent_negative_resources_or_stale_sample():
    for change in ({'cpu_percent': float('nan')}, {'platform': 'Windows'}, {'ram': {'total': 1, 'available': 2}}, {'sampled_at': '2000-01-01T00:00:00+00:00'}):
        with pytest.raises(ValueError): validate_metrics({**metrics(), **change})


def test_windows_test_resources_do_not_alert_ubuntu_channel():
    snapshot = {'environment': 'windows-test', 'cpu_percent': 100, 'ram': {'used_percent': 99, 'available': 1},
                'disks': [{'drive': 'C:', 'free': 1, 'used_percent': 100}], 'docker': {'available': True, 'containers': []}}
    conditions = alert_conditions(snapshot, {})
    assert 'CPU' not in conditions and 'RAM' not in conditions
    assert not any(key.startswith('Ổ ') for key in conditions)


def test_agent_requires_https_or_private_vpn_and_never_accepts_credentials_in_url():
    validate_hub('https://example.com')
    validate_hub('http://100.92.9.91:8888')
    for url in ('http://example.com', 'https://user:password@example.com', 'http://8.8.8.8'):
        with pytest.raises(ValueError): validate_hub(url)


def test_small_healthy_boot_partition_is_not_an_absolute_space_emergency(registered):
    cache, _ = registered
    data = metrics()
    data['disks'].append({'drive': '/boot', 'total': 2**30, 'free': 2**29})
    store_metrics(cache, 'vm-a', data)
    assert not any(vm_alert_conditions(list_nodes(cache)).values())
