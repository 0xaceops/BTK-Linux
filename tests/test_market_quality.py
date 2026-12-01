import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import app
from backend.models import Base, Job, Source, Trend, AuditLog
from backend.local_time import local_log_window, VN_TZ
from backend.industries import classify, market_scope
from backend.services import trends
from backend.source_health import source_outcome
from backend.crawlers import crawl_cycle, crawl_source
from backend.live_collectors import collect_api


def database():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    return engine


def test_logs_convert_utc_and_filter_by_vietnam_calendar_day():
    start, end = local_log_window('2026-11-26')
    assert start == datetime(2026,11,25,17,tzinfo=timezone.utc)
    assert end == datetime(2026,11,26,17,tzinfo=timezone.utc)
    engine = database()
    with Session(engine) as db:
        db.add_all([AuditLog(time=datetime(2026,11,26,13,19,22,tzinfo=timezone.utc),source='test',level='WARN',msg='local evening'),
                    AuditLog(time=datetime(2026,11,26,18,tzinfo=timezone.utc),source='test',level='INFO',msg='next local day')])
        db.commit()
        with patch('app.Session', return_value=db), patch('app.cache',None), app.test_client() as client:
            with client.session_transaction() as state: state['is_admin']=True
            result=client.get('/api/logs?date=2026-11-26').json
            assert result['total']==1
            assert result['logs'][0]['time'].startswith('2026-11-26T20:19:22')
            assert result['logs'][0]['time'].endswith('+07:00')


def test_unknown_industry_is_not_software_and_generic_engineer_uses_source_category():
    assert classify('Unrecognized role')=='other'
    assert classify('Account Manager')=='sales'
    assert classify('Giáo viên tiếng Anh')=='education'
    assert classify('Platform Engineer','Software Development')=='it'
    assert classify('Physical Security Guard')=='other'


def test_market_metrics_separate_international_and_do_not_reuse_legacy_growth():
    engine=database()
    with Session(engine) as db:
        db.add_all([Job(title='Kế toán',company='VN',source='CareerViet',source_url='https://careerviet.vn/job',apply_url='https://example.com/1',market='vietnam',industry='finance',content_hash='a',published_at=datetime.now(timezone.utc)),
                    Job(title='Remote Sales',company='US',source='RemoteOK',source_url='https://remoteok.com/jobs/1',apply_url='https://example.com/2',market='international',industry='sales',content_hash='b',published_at=datetime.now(timezone.utc)),
                    Trend(industry_id='finance',snapshot_date=datetime.now(VN_TZ).date(),active_jobs_count=1,growth_rate_pct=999)])
        db.commit()
        data=trends(db)
        assert data['stats']['total_openings']==1
        assert data['coverage']['international_jobs']==1
        assert data['coverage']['representative_of_whole_market'] is False
        assert all(i['growth'] is None for i in data['industries'])
        assert data['coverage']['dominant_source_percent']==100


def test_all_sources_get_independent_budget_and_aliases_do_not_repeat():
    engine=database()
    with Session(engine) as db:
        db.add_all([Source(name='A',url='https://example.com/',type='job_board'),Source(name='B',url='https://example.net/',type='job_board'),Source(name='A duplicate',url='https://example.com',type='job_board')]);db.commit()
        visited=[]
        def collect(db, source, quota): visited.append((source.name,quota));return quota
        with patch('backend.crawlers.crawl_source',side_effect=collect),patch('backend.crawlers.snapshot'):
            result=crawl_cycle(db,quota_per_source=25)
        assert visited==[('A',25),('B',25)]
        assert result['job_board']==50


def test_failed_attempt_does_not_replace_last_success_and_waits_before_retry():
    engine=database()
    with Session(engine) as db:
        old=datetime(2026,11,24,tzinfo=timezone.utc)
        source=Source(name='blocked',url='https://example.com/',type='job_board',last_crawled_at=old)
        db.add(source);db.commit()
        def blocked(db,source,quota):
            db.add(AuditLog(source=source.name,level='ERROR',msg='HTTP 403: access required'))
            source.last_crawled_at=datetime.now(timezone.utc)
            return 0
        with patch('backend.crawlers._crawl_source',side_effect=blocked) as collector:
            assert crawl_source(db,source)==0
            assert source.last_crawled_at.replace(tzinfo=timezone.utc)==old
            assert source.last_result=='access_required' and source.next_retry_at
            assert crawl_source(db,source)==0
            assert collector.call_count==1
        assert source_outcome(['HTTP 429'],0)[0]=='rate_limited'
        assert source_outcome(['SSLError TLS EOF'],0)[0]=='tls_error'


def test_remote_feed_no_longer_filters_non_tech_occupations():
    engine=database()
    item={'title':'Customer Support Associate','company_name':'Example','url':'https://example.com/support','description':'<p>Help customers.</p>','category':'Customer Service','publication_date':'2026-11-25'}
    class Response:
        def json(self):return {'jobs':[item]}
    with Session(engine) as db:
        source=Source(name='Remotive',url='https://remotive.com/',type='job_board')
        with patch('backend.live_collectors.checked_get',return_value=Response()) as get,patch('backend.live_collectors.persist_verified') as persist:
            assert collect_api(db,source,quota=10)==1
            assert persist.call_args.args[1].industry=='retail'
            assert get.call_args.args[0]=='https://remotive.com/api/remote-jobs'


def test_temporary_access_failure_does_not_create_false_job_withdrawal():
    import backend.tasks as tasks
    from backend.source_http import SourceAccessRequired
    from sqlalchemy.orm import sessionmaker
    engine=database()
    factory=sessionmaker(bind=engine)
    with factory.begin() as db:
        db.add(Job(title='Existing role',company='Example',source='Test',source_url='https://example.com/1',apply_url='https://example.com/1',content_hash='existing',is_active=True,published_at=datetime.now(timezone.utc)))
    class Cache:
        def scan_iter(self,*args):return []
    with patch.object(tasks,'Session',factory),patch('backend.verified_jobs.verify_url',side_effect=SourceAccessRequired('HTTP 403')),patch('redis.Redis.from_url',return_value=Cache()):
        assert tasks.validate_links.run()['hidden']==0
    with factory() as db:
        job=db.scalar(select(Job))
        assert job.is_active and job.validation_status=='temporarily_unavailable'
