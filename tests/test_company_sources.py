import json
from datetime import datetime,timezone
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from sqlalchemy import create_engine,select,func
from sqlalchemy.orm import Session
from backend.models import Base,Source,Job,AuditLog
from backend.company_sources import parse_braintrust,relative_posted_day,seed_company_sources
from backend.crawlers import crawl_source


def document(job_id='123',label='Posted 2 hours ago'):
    unrelated='8:'+json.dumps({'created':'2001-01-01T00:00:00Z','now':'$D2026-12-10T12:00:00Z'})+'\n'
    stream=json.dumps([1,unrelated])
    return f'''<div data-job-header><a data-company-link>Example Employer</a><span>{label}</span><h1>Remote Finance Analyst</h1><a href="/jobs/{job_id}/proposals/new">Apply</a></div>
    <div><h2>Job description</h2><p>Prepare financial analysis and review forecasts with the accounting team every month. Help the business understand its costs and revenue.</p></div>
    <div><h2>Requirements</h2><ul><li>Accounting and Excel experience.</li></ul></div>
    <div><h2>Rate</h2><p>$30 – 50/hr</p></div><div><h3>Locations</h3><p>USA only</p></div>
    <script>self.__next_f.push({stream})</script>'''


def test_braintrust_uses_the_main_source_day_and_not_an_unrelated_similar_job():
    reference=datetime.now(timezone.utc).replace(hour=12,minute=0,second=0,microsecond=0)
    http_date=reference.strftime('%a, %d %b %Y %H:%M:%S GMT')
    job=parse_braintrust(Source(name='Braintrust',url='https://app.usebraintrust.com/jobs'),
                        'https://app.usebraintrust.com/jobs/123',document(),http_date)
    assert job.published_at.year==reference.year
    assert job.address=='USA only' and job.company=='Example Employer'
    assert job.requirements==['Accounting and Excel experience.']
    assert job.responsibilities and job.salary_display=='$30 – 50/hr'
    assert job.market=='international'


def test_relative_source_day_requires_source_clock_and_rejects_midnight_ambiguity():
    assert relative_posted_day('Posted 2 hours ago',None) is None
    assert relative_posted_day('Posted 2 days ago','Thu, 10 Dec 2026 12:00:00 GMT') is None
    assert relative_posted_day('Posted 2 hours ago','Thu, 10 Dec 2026 19:30:00 GMT') is None
    assert relative_posted_day('Posted 2 hours ago','Thu, 10 Dec 2026 12:00:00 GMT').startswith('2026-12-10T00:00:00')


def test_braintrust_does_not_accept_wrong_job_or_crawl_time_as_publication():
    source=Source(name='Braintrust',url='https://app.usebraintrust.com/jobs')
    with pytest.raises(ValueError):parse_braintrust(source,'https://app.usebraintrust.com/jobs/999',document())
    with pytest.raises(ValueError,match='MISSING_SOURCE_DATE'):parse_braintrust(source,'https://app.usebraintrust.com/jobs/123',document())


def test_shopee_public_description_without_source_date_is_not_imported():
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as db:
        seed_company_sources(db);db.flush()
        shopee=db.scalar(select(Source).where(Source.name=='Shopee Careers'))
        assert shopee.status=='paused'
        shopee.status='active'
        payload={'data':{'job_list':[{'id':123,'job_id':'J123','job_name':'Analyst','job_description':'Description','requirements':'Excel'}]}}
        with patch('backend.company_sources.checked_get',return_value=SimpleNamespace(json=lambda:payload)):
            assert crawl_source(db,shopee,force=True)==0
        assert shopee.last_result=='no_recent_jobs'
        assert db.scalar(select(func.count(Job.id)))==0
        assert any('MISSING_SOURCE_DATE' in row.msg for row in db.scalars(select(AuditLog)))


def test_viettel_uses_requested_search_page_and_does_not_follow_event_links():
    from backend.crawlers import _crawl_source
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as db:
        source=Source(name='Viettel',url='https://tuyendung.viettel.vn/',type='career_site',status='active')
        db.add(source);db.flush()
        first=SimpleNamespace(text='<a href="/page/page-recruitmentEvent">Event</a><a href="/recruitment-information/detail/123">Job</a>',
                              url='https://tuyendung.viettel.vn/recruitment-information/search',headers={'Content-Type':'text/html'})
        detail=SimpleNamespace(text='<p>No structured job</p>',url='https://tuyendung.viettel.vn/recruitment-information/detail/123')
        with patch('backend.verified_jobs.checked_get',side_effect=[first,detail]) as get,patch('backend.crawlers.time.sleep'):
            assert _crawl_source(db,source,quota=1)==0
        assert get.call_count==2
        assert get.call_args_list[0].args[0].endswith('/recruitment-information/search')
        assert get.call_args_list[1].args[0].endswith('/detail/123')
