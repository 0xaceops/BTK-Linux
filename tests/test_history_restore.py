from datetime import datetime,timezone,timedelta
from sqlalchemy import create_engine,select,func
from sqlalchemy.orm import Session
from backend.models import Base,Job,AuditLog,Source,Trend
from backend.history_restore import merge_history


def test_restore_is_dry_by_default_and_idempotent_without_overwriting_newer_records():
    source=create_engine('sqlite://');target=create_engine('sqlite://')
    for engine in (source,target):Base.metadata.create_all(engine)
    stamp=datetime.now(timezone.utc)-timedelta(days=8)
    def job(title,key,url):return Job(title=title,company='Example',source='Source',source_url=url,apply_url=url,content_hash=key,published_at=stamp,created_at=stamp)
    with Session(source) as db:
        db.add_all([Source(name='Legacy',url='https://example.com/jobs',type='job_board',status='active'),
                    job('Legacy title','old','https://example.com/job/1?utm_source=old'),
                    job('Second role','second','https://example.com/job/2'),
                    AuditLog(time=stamp,source='Source',level='WARN',msg='Original event'),
                    Trend(industry_id='finance',snapshot_date=stamp.date(),active_jobs_count=7)])
        fake=job('Demo','fake','https://example.com/job/fake');fake.is_demo=True;db.add(fake);db.commit()
    with Session(target) as db:
        db.add(job('Newer title','new-hash','https://example.com/job/1?utm_source=current'));db.commit()
    preview=merge_history(source,target)
    assert preview['tables']['job_postings']['would_insert']==1
    with Session(target) as db:assert db.scalar(select(func.count(AuditLog.id)))==0
    applied=merge_history(source,target,True)
    assert applied['tables']['job_postings']['inserted']==1
    assert applied['tables']['job_postings']['skipped_demo']==1
    with Session(target) as db:
        assert db.scalar(select(func.count(Job.id)))==2
        assert db.scalar(select(Job).where(Job.content_hash=='new-hash')).title=='Newer title'
        assert db.scalar(select(AuditLog)).time.replace(tzinfo=timezone.utc)==stamp
        assert db.scalar(select(Source)).status=='paused'
    again=merge_history(source,target,True)
    assert all(v['inserted']==0 for v in again['tables'].values())
