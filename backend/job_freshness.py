"""A shared source-date policy for ingestion, public results and market samples."""
from datetime import datetime, timedelta, timezone
from sqlalchemy import and_, or_, select
from .job_dates import LOCAL_TZ, parse_source_date
from .models import Job


def publication_window(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    midnight = now.astimezone(LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return (midnight - timedelta(days=29)).astimezone(timezone.utc), now.astimezone(timezone.utc)


def publication_issue(value, now=None):
    if isinstance(value, datetime) and value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    published = parse_source_date(value)
    if published is None:
        return 'missing_source_date'
    lower, upper = publication_window(now)
    if published > upper:
        return 'future_source_date'
    if published < lower:
        return 'source_date_too_old'
    return None


def require_recent_publication(value, now=None):
    issue = publication_issue(value, now)
    messages = {
        'missing_source_date': 'Thiếu ngày đăng gốc hợp lệ; chưa xác nhận được tin dưới 30 ngày',
        'future_source_date': 'Ngày đăng gốc ở tương lai; không nhập tin',
        'source_date_too_old': 'Tin đã từ 30 ngày trở lên theo ngày đăng gốc; không nhập tin',
    }
    if issue:
        raise ValueError(messages[issue])


def recent_jobs_clause(now=None):
    lower, upper = publication_window(now)
    return and_(Job.published_at >= lower, Job.published_at <= upper)


def deactivate_ineligible(db, now=None):
    """Preserve old records for audit; they may no longer be public openings."""
    now = now or datetime.now(timezone.utc)
    rows = db.scalars(select(Job).where(Job.is_active.is_(True),
        or_(Job.published_at.is_(None), ~recent_jobs_clause(now)))).all()
    changes = []
    for job in rows:
        # SQLite returns naive datetimes in tests; persisted datetimes are UTC.
        published = job.published_at
        if published and published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        issue = publication_issue(published, now)
        changes.append({'id':job.id, 'title':job.title, 'source':job.source,
            'published_at':published.isoformat() if published else None,
            'source_url':job.source_url, 'previous_validation_status':job.validation_status,
            'reason':issue})
        job.is_active = False
        job.validation_status = issue
    return changes
