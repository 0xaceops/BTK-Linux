from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import app
from backend.job_dates import LOCAL_TZ
from backend.job_freshness import publication_window, publication_issue, deactivate_ineligible
from backend.models import Base, Job, Trend
from backend.services import query_jobs, trends, snapshot
from backend.verified_jobs import persist_verified


def test_age_boundary_uses_vietnam_calendar_and_requires_real_source_date():
    now=datetime(2026,11,27,0,15,tzinfo=LOCAL_TZ)
    lower,upper=publication_window(now)
    assert lower.astimezone(LOCAL_TZ)==datetime(2026,10,29,tzinfo=LOCAL_TZ)
    assert publication_issue('2026-10-29',now) is None
    assert publication_issue('2026-10-28T23:59:59+07:00',now)=='source_date_too_old'
    assert publication_issue('2026-10-28T17:00:00Z',now) is None
    assert publication_issue(upper+timedelta(seconds=1),now)=='future_source_date'
    assert publication_issue(None,now)=='missing_source_date'
    assert publication_issue('invalid',now)=='missing_source_date'


@pytest.mark.parametrize('date',[None,'invalid',datetime.now(timezone.utc)-timedelta(days=31),datetime.now(timezone.utc)+timedelta(days=1)])
def test_ingestion_rejects_ineligible_date_before_http_or_upsert(date):
    with patch('backend.verified_jobs.verify_url') as fetch:
        with pytest.raises(ValueError):
            persist_verified(None,Job(published_at=date,created_at=datetime.now(timezone.utc)))
        fetch.assert_not_called()


def test_results_detail_statistics_and_aging_share_same_window():
    engine=create_engine('sqlite://')
    Base.metadata.create_all(engine)
    now=datetime(2026,11,27,1,tzinfo=LOCAL_TZ).astimezone(timezone.utc)
    lower,upper=publication_window(now)
    with Session(engine) as db:
        for index,date in enumerate((lower,lower-timedelta(seconds=1),None,upper+timedelta(days=1))):
            db.add(Job(title=f'Role {index}',company='Example',source='Source',source_url=f'https://example.com/{index}',
                apply_url=f'https://example.com/{index}',content_hash=str(index),published_at=date,
                created_at=now,province=f'Place {index}',industry='finance',market='vietnam',is_active=True))
        db.commit()
        with patch('backend.job_freshness.publication_window',return_value=(lower,upper)):
            assert query_jobs(db,{})['total']==1
            assert trends(db)['coverage']['sample_jobs']==1
            snapshot(db);db.commit()
            assert db.scalar(select(Trend).where(Trend.industry_id=='finance')).active_jobs_count==1
            ids={j.title:j.id for j in db.scalars(select(Job))}
            with patch('app.Session',return_value=db),patch('app.cache',None),app.test_client() as client:
                assert client.get('/api/jobs').json['total']==1
                provinces=client.get('/api/provinces').json['provinces']
                assert 'Place 0' in provinces and not any(f'Place {i}' in provinces for i in (1,2,3))
                assert client.get('/api/job/'+str(ids['Role 0'])).status_code==200
                assert client.get('/api/job/'+str(ids['Role 1'])).status_code==404
        changes=deactivate_ineligible(db,now);db.commit()
        assert len(changes)==3
        assert len(db.scalars(select(Job)).all())==4  # Retain records for audit.
        assert not deactivate_ineligible(db,now)
        assert len(deactivate_ineligible(db,now+timedelta(days=1)))==1


def test_old_record_cannot_be_reactivated_by_a_new_crawl_timestamp():
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as db:
        job=Job(title='Old role',company='Example',source='Source',source_url='https://example.com/old',
            apply_url='https://example.com/old',content_hash='same',published_at=datetime.now(timezone.utc)-timedelta(days=612))
        db.add(job);db.commit()
        deactivate_ineligible(db);db.commit()
        replacement=Job(title=job.title,company=job.company,content_hash='same',published_at=job.published_at,
            created_at=datetime.now(timezone.utc))
        with patch('backend.verified_jobs.verify_url') as fetch,pytest.raises(ValueError):
            persist_verified(db,replacement)
        fetch.assert_not_called()
        db.refresh(job)
        assert job.is_active is False
