from datetime import datetime,timedelta,timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from backend.models import Base,Job,Trend
from backend.local_time import VN_TZ
from backend.services import trends,sample_signature


def fill(db,days):
    jobs=[Job(title='Kế toán',company='Example',source='Test',source_url='https://careerviet.vn/job/'+str(i),
              apply_url='https://careerviet.vn/job/'+str(i),market='vietnam',industry='finance',
              content_hash=str(i),published_at=datetime.now(timezone.utc)) for i in range(2)]
    db.add_all(jobs);db.flush();signature=sample_signature(jobs)
    today=datetime.now(VN_TZ).date()
    for day in days:db.add(Trend(industry_id='finance',snapshot_date=today-timedelta(days=day),active_jobs_count=1,sample_signature=signature))
    db.flush()


def test_market_shows_current_sample_without_fabricating_growth_from_wrong_baseline():
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as db:
        fill(db,list(range(30))+[45])
        data=trends(db)
        assert not data['stats']['comparison_ready']
        assert data['stats']['current_leader']=='Tài chính & Kế toán (2 tin)'
        assert data['stats']['employers']==1 and data['stats']['security_count']==0
        assert all(i['growth'] is None for i in data['industries'])


def test_market_uses_actual_thirty_day_baseline_when_comparable_history_exists():
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as db:
        fill(db,range(31))
        data=trends(db)
        assert data['stats']['comparison_ready']
        assert next(i for i in data['industries'] if i['id']=='finance')['growth']==100
