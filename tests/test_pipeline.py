import json
from datetime import datetime, timezone
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.crawlers import crawl_source
from backend.models import Base, Job, Source
from backend.services import query_jobs


class FakeResponse:
    def __init__(self, text):
        self.text = text
        self.content = text.encode()
        self.status_code = 200
        self.headers = {"Content-Type": "text/html"}


def test_public_job_ingestion_and_moderation():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    job = {"@context": "https://schema.org", "@type": "JobPosting", "title": "Python Engineer",
           "description": "Python Linux. Yêu cầu đặt cọc và liên hệ Telegram.",
           "hiringOrganization": {"name": "Example Ltd"}, "jobLocationType": "TELECOMMUTE",
           "datePosted": datetime.now(timezone.utc).isoformat(),
           "url": "https://example.com/jobs/1"}
    html = '<h1>Python Engineer</h1><script type="application/ld+json">' + json.dumps(job) + '</script>'
    with Session(engine) as db:
        source = Source(name="Example", type="career_site", url="https://example.com/jobs")
        db.add(source)
        db.flush()
        with patch("backend.crawlers.safe_public_url", return_value=True), patch("requests.Session.get", return_value=FakeResponse(html)) as source_get, patch("requests.get", return_value=FakeResponse(html)):
            assert crawl_source(db, source) == 1
            assert not any('robots.txt' in call.args[0] for call in source_get.call_args_list)
        db.commit()
        imported = db.scalar(select(Job))
        assert imported.is_flagged and imported.risk_score > 70
        assert imported.skills == ["Python", "Linux"]
        assert query_jobs(db, {"tag": "all"})["total"] == 0
        assert query_jobs(db, {"tag": "all"}, admin=True)["total"] == 1


def test_non_200_and_soft_errors_rejected():
    import pytest
    from backend.verified_jobs import verify_url
    response=FakeResponse('Python Engineer')
    for code in (301,403,404,500):
        response.status_code=code
        with patch('backend.crawlers.safe_public_url',return_value=True), patch('requests.get',return_value=response), pytest.raises(ValueError):
            verify_url('https://example.com/jobs/1','Python Engineer')
    response.status_code=200
    response.text='This job is closed. Python Engineer'
    with patch('backend.crawlers.safe_public_url',return_value=True), patch('requests.get',return_value=response), pytest.raises(ValueError):
        verify_url('https://example.com/jobs/1','Python Engineer')


def test_missing_salary_and_sections_are_not_invented():
    from backend.live_collectors import api_job
    source=Source(name='Remotive')
    job=api_job({'title':'Real role','company_name':'Real company','url':'https://example.com/1','description':'<h2>Requirements</h2><ul><li>Python experience</li></ul>'},source)
    assert job.salary_display=='Thỏa thuận'
    assert job.salary_min is None
    assert job.requirements==['Python experience']
    assert job.benefits==[]
