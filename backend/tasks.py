import os
from celery import Celery
from .db import Session, init_db
from .crawlers import crawl_cycle

celery_app = Celery("careerhub", broker=os.getenv("REDIS_URL", "redis://localhost:6379/0"))
celery_app.conf.beat_schedule = {
    "crawl-periodic-loop": {"task": "backend.tasks.run_crawl", "schedule": 21600.0},
    "validate-links-daily": {"task": "backend.tasks.validate_links", "schedule": 86400.0},
    "expire-old-jobs-hourly": {"task": "backend.tasks.expire_old_jobs", "schedule": 3600.0},
    "employment-news-hourly": {"task": "backend.tasks.run_news_crawl", "schedule": 3600.0},
}
celery_app.conf.timezone = "UTC"


@celery_app.task(name='backend.tasks.run_news_crawl')
def run_news_crawl():
    from .news import crawl_news
    init_db()
    with Session() as db:
        return crawl_news(db)


@celery_app.task(name='backend.tasks.check_source')
def check_source(source_id):
    from .models import Source
    from .crawlers import crawl_source
    init_db()
    with Session.begin() as db:
        source = db.get(Source, source_id)
        if not source or source.status != 'active': return {'skipped': True}
        return {'synced': crawl_source(db, source, quota=10, force=True)}


@celery_app.task(name="backend.tasks.run_crawl")
def run_crawl():
    import redis
    from datetime import datetime, timezone
    from .monitoring import write_crawl_status
    monitor_cache = redis.Redis.from_url(os.getenv('REDIS_URL', 'redis://localhost:6379/0'), socket_connect_timeout=1, socket_timeout=1)
    started = datetime.now(timezone.utc).isoformat()
    def report(**values):
        write_crawl_status(monitor_cache, state='running', started_at=started,
                           updated_at=datetime.now(timezone.utc).isoformat(), **values)
    report(processed=0, source_count=0)
    try:
        init_db()
        with Session() as db:
            res = crawl_cycle(db, progress=report)
    except Exception as exc:
        write_crawl_status(monitor_cache, state='failed', started_at=started,
                           finished_at=datetime.now(timezone.utc).isoformat(), error=type(exc).__name__)
        raise
    write_crawl_status(monitor_cache, state='completed', started_at=started,
                       finished_at=datetime.now(timezone.utc).isoformat(), totals=res)
    try:
        import redis
        cache = redis.Redis.from_url(os.getenv('REDIS_URL', 'redis://localhost:6379/0'))
        for key in cache.scan_iter('jobs:*'):
            cache.delete(key)
    except Exception:
        pass
    return res


@celery_app.task(name='backend.tasks.validate_links')
def validate_links():
    from sqlalchemy import select
    from .models import Job
    from .verified_jobs import verify_url
    from .services import add_log
    from .source_http import SourceAccessRequired
    from datetime import datetime, timezone
    import requests
    import time
    hidden = 0
    with Session.begin() as db:
        from .job_freshness import deactivate_ineligible
        hidden += len(deactivate_ineligible(db))
        db.flush()
        for job in db.scalars(select(Job).where(Job.is_active.is_(True))).all():
            try:
                verify_url(job.apply_url, job.title)
                job.last_verified_at = datetime.now(timezone.utc)
                job.validation_status = 'verified'
            except (ValueError, requests.RequestException) as exc:
                if isinstance(exc, (SourceAccessRequired, requests.RequestException)) or any(f'HTTP {code}' in str(exc) for code in (429,500,502,503,504)):
                    job.validation_status='temporarily_unavailable'
                    add_log(db,'Link validator','WARN',f'Tạm chưa xác minh #{job.id}; giữ trạng thái cũ, không kết luận hết tuyển: {str(exc)[:250]}')
                    continue
                job.is_active=False
                job.validation_status='invalid_or_closed'
                hidden += 1
                add_log(db,'Link validator','WARN',f'Hidden #{job.id}: {exc}')
            time.sleep(1)
    import redis
    cache=redis.Redis.from_url(os.getenv('REDIS_URL','redis://localhost:6379/0'))
    for key in cache.scan_iter('jobs:*'):cache.delete(key)
    return {'hidden':hidden}


@celery_app.task(name='backend.tasks.expire_old_jobs')
def expire_old_jobs():
    from .job_freshness import deactivate_ineligible
    from .services import add_log, snapshot
    with Session.begin() as db:
        hidden = len(deactivate_ineligible(db))
        if hidden:
            db.flush()
            add_log(db,'Ngày đăng gốc','INFO',f'Ẩn {hidden} tin không còn đáp ứng giới hạn dưới 30 ngày.')
            snapshot(db)
    import redis
    cache = redis.Redis.from_url(os.environ['REDIS_URL'])
    for key in cache.scan_iter('jobs:*'): cache.delete(key)
    return {'hidden':hidden}
