from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine,select,func
from sqlalchemy.orm import Session
from backend.models import Base,Source,Job
from backend.international_sources import make_job,json_items,rss_items,collect_international,seed_international_sources,salary


@pytest.fixture
def db():
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as session: yield session


def item(index=1, **changes):
    return dict(title='Finance Analyst '+str(index),company='Example '+str(index),
                url=f'https://jobicy.com/jobs/{index}-finance-analyst',
                description='<h2>Responsibilities</h2><p>Prepare financial analysis and review business forecasts with the accounting team every month.</p><h2>Requirements</h2><p>Accounting experience and Excel skills.</p><h2>Benefits</h2><p>Flexible working hours.</p>',
                published=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat(),
                location='USA only',remote=True,**changes)


def source(db):
    s=Source(name='Jobicy',url='https://jobicy.com/api/jobs?count=50',type='job_board',status='active')
    db.add(s);db.flush();return s


def test_feed_job_preserves_date_restrictions_sections_and_currency(db):
    s=source(db); raw=item()
    job=make_job(s,raw)
    assert job.market=='international' and job.address=='USA only'
    assert job.published_at.isoformat()==raw['published']
    assert job.industry=='finance' and job.salary_min is None and job.salary_max is None
    assert all(getattr(job,key) for key in ('responsibilities','requirements','benefits'))
    assert salary({'salaryMin':50000,'salaryMax':70000,'salaryCurrency':'EUR','salaryPeriod':'year'},'salary')=='50000 - 70000 EUR / year'


@pytest.mark.parametrize('changes',[
    {'published':None}, {'published':(datetime.now(timezone.utc)-timedelta(days=40)).isoformat()},
    {'published':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()},
    {'expiry':(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()},
    {'expiry':'invalid-deadline'},
    {'url':'http://jobicy.com/jobs/1'}, {'url':'https://127.0.0.1/jobs/1'},
    {'url':'https://jobicy.com/'}, {'description':'Only a preview'},
])
def test_bad_dates_closed_jobs_and_untrusted_links_are_rejected(db,changes):
    raw=item();raw.update(changes)
    with pytest.raises(ValueError):make_job(source(db),raw)


def test_rss_preserves_provider_date_and_country_restrictions(db):
    raw=list(rss_items(b'<rss><channel><item><title>Acme: Analyst</title><link>https://weworkremotely.com/remote-jobs/acme-analyst</link><pubDate>Tue, 08 Dec 2026 12:00:00 +0000</pubDate><region>Canada only</region><description>Example</description></item></channel></rss>'))[0]
    assert raw['company']=='Acme' and raw['title']=='Analyst'
    assert raw['location']=='Canada only' and raw['published'].endswith('+0000')
    with pytest.raises(Exception):list(rss_items(b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><rss><channel>&e;</channel></rss>'))


def test_international_jobs_keep_the_existing_moderation_gate(db):
    raw=item();raw['description'] += '<p>Yêu cầu đặt cọc, liên hệ Telegram.</p>'
    job=make_job(source(db),raw)
    assert job.risk_score>=70 and job.is_flagged


def test_seeding_is_idempotent_and_preserves_existing_paused_source(db):
    db.add(Source(name='Existing Remotive',url='https://remotive.com/',type='job_board',status='paused'));db.flush()
    seed_international_sources(db);db.flush();seed_international_sources(db);db.flush()
    assert db.scalar(select(func.count(Source.id)))==5
    assert db.scalar(select(Source).where(Source.name=='Existing Remotive')).status=='paused'


def test_reimport_reuses_legacy_hash_and_does_not_reset_collection_date(db,monkeypatch):
    s=source(db);raw=item();old=make_job(s,raw)
    old.content_hash='legacy-title-company-hash';old.created_at=datetime.now(timezone.utc)-timedelta(days=4)
    db.add(old);db.flush(); original=old.created_at
    payload={'jobs':[{'jobTitle':raw['title'],'companyName':raw['company'],'url':raw['url'],
                      'jobDescription':raw['description'],'pubDate':raw['published'],'jobGeo':raw['location']}], 'nextCursor':None}
    with patch('backend.international_sources.checked_get',return_value=SimpleNamespace(json=lambda:payload)), \
         patch('backend.verified_jobs.verify_url',side_effect=lambda url,title:SimpleNamespace(url=url)), \
         patch('backend.international_sources.time.sleep'):
        assert collect_international(db,s,quota=3)==1
        assert collect_international(db,s,quota=3)==1
    assert db.scalar(select(func.count(Job.id)))==1
    assert db.scalar(select(Job)).created_at==original


def test_old_jobs_do_not_trigger_detail_requests_and_cursor_is_not_followed_as_url(db,monkeypatch):
    s=source(db);monkeypatch.setenv('CRAWL_LIST_PAGES','2')
    raw=item();old=dict(raw,published=(datetime.now(timezone.utc)-timedelta(days=45)).isoformat())
    def feed(row):return dict(jobTitle=row['title'],companyName=row['company'],url=row['url'],jobDescription=row['description'],pubDate=row['published'])
    responses=[SimpleNamespace(json=lambda:{'jobs':[feed(old)],'nextCursor':'https://127.0.0.1/private'}),
               SimpleNamespace(json=lambda:{'jobs':[feed(raw)],'nextCursor':None})]
    # Duplicate URL is intentional: it must not be fetched again within a pass.
    with patch('backend.international_sources.checked_get',side_effect=responses) as get, \
         patch('backend.verified_jobs.verify_url') as verify,patch('backend.international_sources.time.sleep'):
        assert collect_international(db,s,quota=10)==0
        verify.assert_not_called()
        assert get.call_count==2
        assert get.call_args.args[0].startswith('https://jobicy.com/api/jobs?count=50&cursor=')
        assert 'cursor=https%3A%2F%2F127.0.0.1%2Fprivate' in get.call_args.args[0]
