"""Per-node credentials and Redis-backed telemetry for real Linux guests."""
import hashlib
import hmac
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path

NODE_ID = re.compile(r'^[a-z0-9][a-z0-9_-]{0,31}$')


def registry():
    path = Path(os.getenv('MONITOR_NODES_FILE', 'runtime/monitor-private/nodes.json'))
    try:
        nodes = json.loads(path.read_text(encoding='utf-8-sig')).get('nodes', {})
        return nodes if isinstance(nodes, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def authenticate_node(node_id, token):
    node = registry().get(node_id, {})
    expected = node.get('token_sha256', '')
    return bool(node.get('enabled') and len(token) >= 32 and expected and
                hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), expected))


def number(value, minimum=0, maximum=2**60):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError('Chỉ số tài nguyên không hợp lệ')
    return value


def validate_metrics(data):
    if not isinstance(data, dict) or data.get('platform') != 'Linux' or data.get('scope') != 'guest_os':
        raise ValueError('Agent phải đo trực tiếp trong hệ điều hành Linux của máy ảo')
    try:
        sampled = datetime.fromisoformat(data['sampled_at'])
        if sampled.tzinfo is None or abs((datetime.now(timezone.utc) - sampled).total_seconds()) > 120:
            raise ValueError('Đồng hồ agent lệch quá 120 giây; bật đồng bộ thời gian Ubuntu')
        ram = data['ram']
        total = number(ram['total'], 1)
        available = number(ram['available'], 0, total)
        disks = data['disks']
        if not isinstance(disks, list) or not 1 <= len(disks) <= 32:
            raise ValueError('Danh sách ổ đĩa không hợp lệ')
        clean_disks = []
        for disk in disks:
            capacity = number(disk['total'], 1)
            free = number(disk['free'], 0, capacity)
            drive = str(disk['drive'])
            if not drive.startswith('/') or len(drive) > 150:
                raise ValueError('Điểm gắn ổ đĩa không hợp lệ')
            clean_disks.append({'drive': drive, 'total': capacity, 'free': free,
                                'used_percent': round(100 * (1 - free / capacity), 1)})
        return {'sampled_at': sampled.isoformat(), 'platform': 'Linux', 'scope': 'guest_os',
                'os_name': str(data.get('os_name', 'Linux'))[:100],
                'virtualization': str(data.get('virtualization', 'unknown'))[:40],
                'cpu_percent': number(data['cpu_percent'], 0, 100),
                'logical_cpus': int(number(data['logical_cpus'], 1, 4096)),
                'uptime_seconds': int(number(data['uptime_seconds'])),
                'ram': {'total': total, 'available': available, 'used_percent': round(100 * (1 - available / total), 1)},
                'disks': clean_disks}
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError('Thiếu hoặc sai định dạng chỉ số máy ảo') from exc


def store_metrics(cache, node_id, data):
    clean = validate_metrics(data)
    clean['received_at'] = datetime.now(timezone.utc).isoformat()
    # Keep last sample even if a VM stays down for days; never call it "new" again.
    cache.set('monitor:node:' + node_id, json.dumps(clean, ensure_ascii=False))
    return clean


def list_nodes(cache):
    nodes = []
    for node_id, config in sorted(registry().items()):
        if not NODE_ID.fullmatch(node_id):
            continue
        node = {key: config.get(key, '') for key in ('name', 'owner', 'role')}
        node.update(id=node_id, enabled=bool(config.get('enabled')), metrics=None, status='awaiting', age_seconds=None)
        if not node['enabled']:
            node['status'] = 'disabled'
        elif cache is None:
            node['status'] = 'monitor_unavailable'
        else:
            try:
                raw = cache.get('monitor:node:' + node_id)
                if raw:
                    metrics = json.loads(raw)
                    age = max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(metrics['received_at'])).total_seconds())
                    node.update(metrics=metrics, age_seconds=round(age), status='offline' if age >= 180 else 'stale' if age >= 90 else 'online')
            except Exception:
                node['status'] = 'monitor_unavailable'
        nodes.append(node)
    return nodes


def vm_alert_conditions(nodes):
    conditions = {}
    if any(node['enabled'] and node['status'] == 'monitor_unavailable' for node in nodes):
        conditions['Kho số liệu VM'] = 'Không đọc được kho số liệu của các máy Ubuntu; kiểm tra Redis hoặc kết nối của gateway.'
    for node in nodes:
        if not node['enabled'] or node['status'] in ('awaiting', 'disabled', 'monitor_unavailable'):
            continue
        label = f"VM {node['id']} ({node['name'] or node['role']})"
        conditions[label + ' · mất tín hiệu'] = f"{label}: không nhận số liệu ít nhất 3 phút. Kiểm tra máy ảo, mạng và agent." if node['status'] == 'offline' else None
        # Old measurements cannot prove ongoing overload or recovery.
        if node['status'] != 'online':
            continue
        data = node['metrics']
        conditions[label + ' · CPU'] = f"{label}: CPU {data['cpu_percent']}% liên tục 5 phút." if data['cpu_percent'] >= 95 else None
        ram = data['ram']
        conditions[label + ' · RAM'] = f"{label}: RAM dùng {ram['used_percent']}%, còn {ram['available']/2**30:.2f} GiB liên tục 2 phút." if ram['used_percent'] >= 95 or ram['available'] < 500 * 2**20 else None
        for disk in data['disks']:
            conditions[label + ' · ổ ' + disk['drive']] = f"{label}: ổ {disk['drive']} còn {disk['free']/2**30:.2f} GiB, dùng {disk['used_percent']}% liên tục 1 phút." if disk['used_percent'] >= 98 or (disk['total'] >= 10 * 2**30 and disk['free'] < 2 * 2**30) else None
    return conditions
