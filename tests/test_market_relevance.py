from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import app
from backend.career_assistant import reply
from backend.industries import classify, INDUSTRIES
from backend.local_time import VN_TZ
from backend.models import Base, Job, Trend
from backend.services import query_jobs, trends, sample_signature


def make_db():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    return Session(engine)


def job(title, key, **kwargs):
    return Job(title=title, company='Example', source='Example', content_hash=key,
               source_url=f'https://example.com/{key}', apply_url=f'https://example.com/{key}',
               published_at=datetime.now(timezone.utc), market=kwargs.pop('market', 'vietnam'), **kwargs)


def test_security_filter_matches_market_counts_and_rejects_soc_substrings():
    with make_db() as db:
        db.add_all([job('Thực Tập Sinh Social Media','social',industry='marketing'),
                    job('Staff SoC Architect','soc',market='international',industry='other'),
                    job('Associate Director of Clinical Strategy','associate',industry='healthcare'),
                    job('Physical Security Guard','guard',industry='other'),
                    job('SOC Analyst','analyst',industry='it'),
                    job('Kỹ sư bảo mật','vn',industry='other'),
                    job('Application Security Engineer','intl',industry='other',market='international')])
        db.flush()
        results = query_jobs(db, {'tag':'security', 'market':'vietnam'})
        assert {row['title'] for row in results['jobs']} == {'SOC Analyst', 'Kỹ sư bảo mật'}
        assert results['total'] == trends(db)['stats']['security_count'] == 2
        assert query_jobs(db, {'industry':'cybersecurity','market':'international'})['total'] == 1
        assert classify('Staff SoC Architect') == 'engineering'


def test_chat_security_question_never_recommends_sales_and_reports_absence():
    with make_db() as db:
        db.add_all([job('Nhân viên kinh doanh thị trường','sales',industry='sales',
                        description='Security policy. Phù hợp người học và sinh viên.'),
                    job('Associate Account Manager','associate',industry='sales')])
        db.flush()
        question = 'tôi học security thì có việc gì phù hợp'
        assert not reply(db,question).get('jobs')
        db.add(job('SOC Analyst','security',industry='it'))
        db.flush()
        result = reply(db,question)
        assert [row['title'] for row in result['jobs']] == ['SOC Analyst']
        assert 'Chưa đủ thông tin' in result['answer']


def test_chat_respects_location_remote_and_uses_whole_word_skills():
    with make_db() as db:
        db.add_all([job('Python Developer','hn',province='Hà Nội',industry='it'),
                    job('Python Developer','hcm',province='TP. Hồ Chí Minh',industry='it'),
                    job('Sales Manager','usd',salary_display='$100K',industry='sales',province='Hà Nội'),
                    job('Remote Developer','remote',job_type='remote',industry='it')])
        db.flush()
        assert [r['title'] for r in reply(db,'Tìm việc Python Hà Nội')['jobs']] == ['Python Developer']
        assert reply(db,'Tìm việc Python Hà Nội')['jobs'][0]['province']=='Hà Nội'
        assert query_jobs(db,{'tag':'remote'})['total'] == 1


def test_short_comparison_requires_exact_date_and_current_method():
    with make_db() as db:
        a=job('Kế toán','one',industry='finance',skills=['Excel','excel','SQL'],province='Hà Nội')
        db.add(a); db.flush()
        today=datetime.now(VN_TZ).date()
        signature=sample_signature([a])
        baseline=Trend(industry_id='finance',snapshot_date=today-timedelta(days=1),
                       active_jobs_count=2,sample_signature=signature)
        db.add(baseline);db.flush()
        data=trends(db,days=1)
        assert data['stats']['comparison_ready']
        assert next(i for i in data['industries'] if i['id']=='finance')['growth']==-50
        assert data['comparison_days']==1
        assert not trends(db,days=7)['stats']['comparison_ready']
        assert not trends(db,days=30)['stats']['comparison_ready']
        assert data['analysis']['top_skills'][0]['jobs']==1
        assert data['analysis']['observations'][0]['jobs'] is None  # Never sum incomplete legacy snapshots.
        baseline.sample_signature='old-classifier';db.flush()
        assert not trends(db,days=1)['stats']['comparison_ready']


def test_zero_baseline_has_absolute_change_but_no_infinite_percent():
    with make_db() as db:
        a=job('Security Engineer','one',industry='cybersecurity');db.add(a);db.flush()
        db.add(Trend(industry_id='cybersecurity',snapshot_date=datetime.now(VN_TZ).date()-timedelta(days=1),
                     active_jobs_count=0,sample_signature=sample_signature([a])));db.flush()
        industry=next(i for i in trends(db,days=1)['industries'] if i['id']=='cybersecurity')
        assert industry['growth'] is None and industry['change_count']==1


def test_public_endpoint_validates_period_and_keeps_international_separate():
    with make_db() as db:
        db.add(job('SOC Analyst','one',industry='it',market='international'));db.flush()
        with patch('app.Session',return_value=db), patch('app.cache',None), app.test_client() as client:
            assert client.get('/api/market/trends?days=2').status_code==422
            assert client.get('/api/market/trends?days=bad').status_code==422
            response=client.get('/api/market/trends?days=1&market=international').json
            assert response['stats']['security_count']==1
            assert not response['stats']['comparison_ready']
            assert not response['coverage']['history_supported']
