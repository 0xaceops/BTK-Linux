from datetime import datetime,timezone
from sqlalchemy import create_engine,select,func
from sqlalchemy.orm import Session
from backend.models import Base,AuditLog,Job
from backend.data_audit import inventory,log_inventory
from backend.audit_logs import log_page


def test_inventory_distinguishes_stored_history_from_public_jobs_and_counts_real_vietnam_days():
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as db:
        for stamp in ('2026-12-08T16:59:00+00:00','2026-12-08T17:01:00+00:00','2026-12-09T17:01:00+00:00'):
            db.add(AuditLog(time=datetime.fromisoformat(stamp),source='Test',level='INFO',msg='Recorded event'))
        for i,published in enumerate(('2026-12-09T10:00:00+00:00','2026-10-01T10:00:00+00:00')):
            db.add(Job(title='Job',company='Test',source='Test',source_url='https://example.com/job',apply_url='https://example.com/job',content_hash=str(i),published_at=datetime.fromisoformat(published)))
        db.flush()
        now=datetime(2026,12,10,14,tzinfo=timezone.utc)
        result=inventory(db,now)
        assert result['jobs']['stored']==2 and result['jobs']['public_under_30_days']==1
        assert result['logs']['days']=={'2026-12-08':1,'2026-12-09':1,'2026-12-10':1}
        assert result['logs']['has_all_last_3_days'] and result['logs']['distinct_days']==3
        assert db.scalar(select(func.count(AuditLog.id)))==3
        filtered=log_page(db,{'date':'2026-12-10'})
        assert filtered['total']==1 and filtered['storage']['stored']==3


def test_empty_database_does_not_claim_three_days_of_logs():
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as db:
        result=log_inventory(db,datetime(2026,12,10,tzinfo=timezone.utc))
        assert result['stored']==result['distinct_days']==0
        assert not result['has_all_last_3_days'] and len(result['missing_recent_days'])==3
