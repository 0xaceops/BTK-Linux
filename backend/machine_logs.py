"""Durable per-VM operating logs, separate from crawler audit events."""
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text
from .models import MachineLog

LEVELS = ('INFO', 'WARN', 'ERROR')
UNITS = ('docker.service', 'containerd.service', 'tailscaled.service', 'ssh.service',
         'careerhub-vm-agent.service', 'careerhub-monitor-hub.service', 'careerhub-backup.service')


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
            if not isinstance(source, str) or not (source in UNITS or re.fullmatch(r'docker/[a-zA-Z0-9][a-zA-Z0-9_.-]{0,89}', source)):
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
        # Keep ID order consistent with commit order across concurrent VM agents.
        # A Telegram cursor must not skip a lower ID committed after a higher one.
        db.execute(text('SELECT pg_advisory_xact_lock(719204361)'))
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
        limit = max(1, min(50, int(params.get('limit', 50))))
        cursor_mode = params.get('cursor') == '1'
        before_id = int(params.get('before_id', 0))
        if before_id < 0 or before_id > 2**63 - 1:
            raise ValueError
        days = params.get('days', '3')
        if days not in ('3', '7', '30', '90', 'all'):
            raise ValueError
        level = params.get('level', '')
        if level and level not in LEVELS:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError('Bộ lọc log không hợp lệ') from None
    filters = []
    if cursor_mode and before_id:
        filters.append(MachineLog.id < before_id)
    if days != 'all':
        filters.append(MachineLog.time >= datetime.now(timezone.utc) - timedelta(days=int(days)))
    for field in ('node_id', 'source', 'level'):
        value = params.get(field, '')
        if value:
            filters.append(getattr(MachineLog, field) == value)
    total = db.scalar(select(func.count()).select_from(MachineLog).where(*filters))
    order = (MachineLog.id.desc(),) if cursor_mode else (MachineLog.time.desc(), MachineLog.id.desc())
    logs = list(db.scalars(select(MachineLog).where(*filters).order_by(*order).offset(0 if cursor_mode else (page - 1) * limit).limit(limit)))
    return {'total': total, 'page': page, 'limit': limit,
            'next_before_id': logs[-1].id if cursor_mode and len(logs) == limit and total > limit else None,
            'sources': list(db.scalars(select(MachineLog.source).distinct().order_by(MachineLog.source))),
            'logs': [{'id': row.id, 'node_id': row.node_id, 'event_id': row.event_id,
                      'time': (row.time.replace(tzinfo=timezone.utc) if row.time.tzinfo is None else row.time).isoformat(),
                      'source': row.source, 'level': row.level, 'message': row.message} for row in logs]}


def event_feed(db, params):
    """Ingestion-order feed for the hub. A first request establishes a live boundary."""
    try:
        after = params.get('after_id')
        after = int(after) if after is not None else None
        limit = int(params.get('limit', 12))
        kind = params.get('kind', 'all')
        if (after is not None and not 0 <= after <= 2**63 - 1) or not 1 <= limit <= 20 or kind not in ('all', 'error', 'regular'):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError('Mốc đọc log không hợp lệ') from None
    head = db.scalar(select(func.max(MachineLog.id))) or 0
    if after is None or after > head:
        return {'logs': [], 'next_cursor': head, 'latest_id': head,
                'has_more': False, 'reset_required': after is not None}
    filters = [MachineLog.id > after, MachineLog.id <= head]
    node = params.get('node_id')
    if node:
        filters.append(MachineLog.node_id == node)
    if kind == 'error':
        filters.append(MachineLog.level == 'ERROR')
    elif kind == 'regular':
        filters.append(MachineLog.level.in_(('INFO', 'WARN')))
    rows = list(db.scalars(select(MachineLog).where(*filters).order_by(MachineLog.id).limit(limit + 1)))
    more = len(rows) > limit
    rows = rows[:limit]
    return {'logs': [{'id': row.id, 'node_id': row.node_id, 'source': row.source, 'level': row.level,
                     'time': (row.time.replace(tzinfo=timezone.utc) if row.time.tzinfo is None else row.time).isoformat(),
                     'message': row.message} for row in rows],
            'next_cursor': rows[-1].id if more else head, 'latest_id': head,
            'has_more': more, 'reset_required': False}
