from unittest.mock import patch
from datetime import datetime, timezone
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from backend.models import Base, Job, Source
from backend.manual_import import import_supplied_post
from backend.verified_jobs import verify_url
from backend.source_http import SourceAccessRequired
from tests.test_pipeline import FakeResponse


def payload():
    return {'title':'Security Engineer','company':'Example','source_url':'https://www.facebook.com/share/p/real-reference/',
            'published_at':datetime.now(timezone.utc).isoformat(),
            'apply_url':'https://example.com/careers/security','text':'Mô tả công việc:\nMaintain security services and investigate alerts.\nYêu cầu:\nPython and Linux experience.\nQuyền lợi:\nTraining budget.'}


def test_import_requires_verified_employer_jd_and_keeps_original_reference():
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as db:
        source=Source(name='CISSP',type='facebook_group',url='https://www.facebook.com/groups/CISSP.ATTT');db.add(source);db.flush()
        with patch('backend.manual_import.safe_public_url',return_value=True),patch('backend.crawlers.safe_public_url',return_value=True),patch('requests.get',return_value=FakeResponse('<h1>Security Engineer</h1>')):
            import_supplied_post(db,source,payload())
        job=db.scalar(select(Job))
        assert job.source_url.startswith('https://www.facebook.com/share/')
        assert job.requirements==['Python and Linux experience.']
        assert job.published_at is not None
        assert job.salary_min is None


def test_social_preview_cannot_be_used_as_verified_employer_job():
    data=payload();data['apply_url']=data['source_url']
    with patch('backend.manual_import.safe_public_url',return_value=True),pytest.raises(ValueError,match='link JD công khai'):
        import_supplied_post(None,None,data)
    preview=FakeResponse('<title>Security Engineer</title><meta property="og:description" content="Preview...">')
    with patch('backend.crawlers.safe_public_url',return_value=True),patch('requests.get',return_value=preview),pytest.raises(SourceAccessRequired):
        verify_url(data['source_url'],'Security Engineer')
