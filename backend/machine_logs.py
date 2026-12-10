"""Durable per-VM operating logs, separate from crawler audit events."""
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from .models import MachineLog

LEVELS = ('INFO', 'WARN', 'ERROR')
UNITS = ('docker.service', 'containerd.service', 'tailscaled.service', 'ssh.service',
         'careerhub-vm-agent.service', 'careerhub-monitor-hub.service')


def scrub(value):
    if not isinstance(value, str) or len(value) > 1000:
        raise ValueError('Dòng log vượt giới hạn')
    if 'PRIVATE KEY' in value or re.search(r'(?i)(?:password|passwd|secret(?:[_-]?key)?|token|authorization|api[_-]?key|database_url|redis_url|cookie)[\s\"\x27]*[=:]', value):
        return '[REDACTED: dòng có thể chứa thông tin xác thực]'
    value = re.sub(r'(?<!\d)\d{6,12}:[A-Za-z0-9_-]{25,}\b', '[REDACTED]', value)
    value = re.sub(r'(?i)\bBearer\s+\S+', 'Bearer [REDACTED]', value)
    value = re.sub(r'(\w+://)[^\s/@]+:[^\s/@]+@', r'\1[REDACTED]@', value)
    return ''.join(c for c in value if c == '\t' or ord(c) >= 32)[:500]


def store_events(db, node_id, payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('events'), list) or len(payload['events']) > 64:
        raise ValueError('Tối đa 64 dòng log mỗi lần gửi')
    now, rows = datetime.now(timezone.utc), []
    for row in payload['events']:
        try:
            stamp = datetime.fromisoformat(row['time'].replace('Z', '+00:00'))
            if stamp.tzinfo is None or not now - timedelta(days=7) <= stamp <= now + timedelta(seconds=120):
                raise ValueError('Thời gian log không hợp lệ hoặc đồng hồ máy bị lệch')
            source, level, identity = row['source'], row['level'], row['event_id']
            if not isinstance(source, str) or not (source in UNITS or re.fullmatch(r'docker/btk-linux-[a-zA-Z0-9_.-]{1,80}', source)):
                raise ValueError('Nguồn log không được hỗ trợ')
            if level not in LEVELS or not isinstance(identity, str) or not re.fullmatch(r'[a-f0-9]{64}', identity):
                raise ValueError('Mức độ hoặc mã sự kiện không hợp lệ')
            rows.append({'node_id': node_id, 'event_id': identity, 'time': stamp.astimezone(timezone.utc),
                         'received_at': now, 'source': source, 'level': level, 'message': scrub(row['message'])})
        except (KeyError, TypeError, AttributeError):
            raise ValueError('Sai định dạng log máy') from None
    if not rows:
        return 0
    if db.bind.dialect.name == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    # psycopg may report rowcount=-1; RETURNING gives the actual inserted count.
    result = db.scalars(insert(MachineLog).values(rows).on_conflict_do_nothing(
        index_elements=['node_id', 'event_id']).returning(MachineLog.id)).all()
    db.commit()
    return len(result)


def query_events(db, params):
    try:
        page = max(1, min(100000, int(params.get('page', 1))))
        days = params.get('days', '3')
        if days not in ('3', '7', '30', '90', 'all'):
            raise ValueError
        level = params.get('level', '')
        if level and level not in LEVELS:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError('Bộ lọc log không hợp lệ') from None
    filters = []
    if days != 'all':
        filters.append(MachineLog.time >= datetime.now(timezone.utc) - timedelta(days=int(days)))
    for field in ('node_id', 'source', 'level'):
        value = params.get(field, '')
        if value:
            filters.append(getattr(MachineLog, field) == value)
    total = db.scalar(select(func.count()).select_from(MachineLog).where(*filters))
    logs = db.scalars(select(MachineLog).where(*filters).order_by(MachineLog.time.desc(), MachineLog.id.desc()).offset((page - 1) * 50).limit(50))
    return {'total': total, 'page': page, 'limit': 50,
            'sources': list(db.scalars(select(MachineLog.source).distinct().order_by(MachineLog.source))),
            'logs': [{'id': row.id, 'node_id': row.node_id, 'event_id': row.event_id,
                      'time': (row.time.replace(tzinfo=timezone.utc) if row.time.tzinfo is None else row.time).isoformat(),
                      'source': row.source, 'level': row.level, 'message': row.message} for row in logs]}
