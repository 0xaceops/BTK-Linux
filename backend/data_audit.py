"""Read-only inventory of the connected database, including genuine log days."""
import json
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, func
from .local_time import VN_TZ, as_utc
from .job_freshness import recent_jobs_clause
from .models import AuditLog, Job


def log_inventory(db, now=None):
    now = now or datetime.now(timezone.utc)
    total, first, last = db.execute(select(func.count(AuditLog.id),func.min(AuditLog.time),func.max(AuditLog.time))).one()
    bucket = func.date(func.timezone('Asia/Ho_Chi_Minh',AuditLog.time)) if db.bind.dialect.name == 'postgresql' else func.date(AuditLog.time,'+7 hours')
    days = {str(day):count for day,count in db.execute(select(bucket,func.count(AuditLog.id)).group_by(bucket).order_by(bucket))}
    recent = [(now.astimezone(VN_TZ).date()-timedelta(days=i)).isoformat() for i in range(3)]
    iso = lambda value: as_utc(value).astimezone(VN_TZ).isoformat() if value else None
    return {'stored':total,'first':iso(first),'last':iso(last),'days':days,
            'distinct_days':len(days),'has_all_last_3_days':all(day in days for day in recent),
            'missing_recent_days':[day for day in recent if day not in days]}


def inventory(db, now=None):
    now = now or datetime.now(timezone.utc)
    counts = db.execute(select(func.count(Job.id), func.min(Job.created_at), func.max(Job.created_at))).one()
    public = db.scalar(select(func.count(Job.id)).where(Job.is_active.is_(True), Job.is_flagged.is_(False), recent_jobs_clause(now)))
    iso = lambda value: as_utc(value).astimezone(VN_TZ).isoformat() if value else None
    return {'checked_at':iso(now), 'timezone':'UTC+07:00',
            'jobs':{'stored':counts[0], 'public_under_30_days':public,
                    'first_collected':iso(counts[1]),'last_collected':iso(counts[2])},
            'logs':log_inventory(db,now)}


def main():
    from .db import Session, engine
    try:
        with Session() as db:
            result = inventory(db)
        result['database']={'driver':engine.url.drivername,'host':engine.url.host,
                            'port':engine.url.port,'name':engine.url.database}
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except Exception as exc:
        # Connection exceptions may contain a DSN. Do not print credentials.
        raise SystemExit('Data audit failed: '+type(exc).__name__+'; verify the selected database and schema.') from None


if __name__ == '__main__': main()
