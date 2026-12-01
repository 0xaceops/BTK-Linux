"""Read host telemetry without giving the web container host/Docker access."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

CRAWL_STATUS_KEY = 'monitor:crawl:last'


def read_host_snapshot():
    path = Path(os.getenv('HOST_METRICS_FILE', 'runtime/monitoring/host.json'))
    try:
        if path.stat().st_size > 2_000_000:
            raise ValueError('snapshot too large')
        data = json.loads(path.read_text(encoding='utf-8'))
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(data['sampled_at'])).total_seconds()
        data['age_seconds'] = max(0, round(age))
        data['stale'] = age > 90
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return {'stale': True, 'sampled_at': None, 'message': 'Chưa nhận được số liệu từ máy chạy web.'}


def read_crawl_status(cache):
    try:
        value = cache.get(CRAWL_STATUS_KEY) if cache is not None else None
        return json.loads(value) if value else {'state': 'unknown'}
    except Exception:
        return {'state': 'unknown'}


def write_crawl_status(cache, **values):
    """Monitoring outages must never interrupt the crawler."""
    try:
        cache.set(CRAWL_STATUS_KEY, json.dumps(values, ensure_ascii=False), ex=7 * 86400)
    except Exception:
        pass
