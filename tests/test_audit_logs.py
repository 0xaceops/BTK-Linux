import csv
import io
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app import app
from backend.models import Base, AuditLog


@pytest.fixture
def logs_client():
    engine=create_engine('sqlite://')
    Base.metadata.create_all(engine)
    factory=sessionmaker(bind=engine)
    with factory.begin() as db:
        for source,level,msg,time in (
            ('Alpha','WARN','HTTP 404: link missing',datetime(2026,11,26,13,tzinfo=timezone.utc)),
            ('Alpha copy','WARN','HTTP 404: another source',datetime(2026,11,26,13,tzinfo=timezone.utc)),
            ('Alpha','ERROR','SSLError: TLS handshake',datetime(2026,11,26,13,tzinfo=timezone.utc)),
            ('Alpha','WARN','NEEDS_SOURCE_ACCESS: CAPTCHA',datetime(2026,11,26,18,tzinfo=timezone.utc)),
            ('Beta','WARN','Tin đã từ 30 ngày trở lên',datetime(2026,11,26,13,tzinfo=timezone.utc)),
            ('Beta','INFO','=HYPERLINK("https://example.com")',datetime(2026,11,26,13,tzinfo=timezone.utc)),
        ): db.add(AuditLog(source=source,level=level,msg=msg,time=time))
    with patch('app.Session',factory),patch('app.cache',None),app.test_client() as client:
        yield client


@pytest.mark.parametrize('path',['/api/logs','/api/export-logs','/api/admin/logs','/api/admin/logs/export'])
def test_logs_require_admin_before_reading_database(path):
    with patch('app.Session',side_effect=AssertionError('Must authenticate first')),patch('app.cache',None),app.test_client() as client:
        assert client.get(path).status_code==401
        with client.session_transaction() as state: state['is_admin']=False;state['role']='user'
        response=client.get(path)
        assert response.status_code==401
        assert 'no-store' in response.headers['Cache-Control']
        assert b'Alpha' not in response.data


def test_page_only_renders_after_admin_login(logs_client):
    assert logs_client.get('/admin/logs').status_code==302
    with logs_client.session_transaction() as state: state['is_admin']=True
    response=logs_client.get('/admin/logs')
    assert response.status_code==200 and b'/static/admin-logs.js' in response.data
    assert 'no-store' in response.headers['Cache-Control']
    assert b'/admin/logs' in logs_client.get('/admin').data


def test_combined_filters_and_csv_use_same_vietnam_day(logs_client):
    with logs_client.session_transaction() as state: state['is_admin']=True
    query='level=WARN&category=broken_link&source=Alpha&date=2026-11-26&q=missing'
    response=logs_client.get('/api/admin/logs?'+query)
    assert response.status_code==200
    data=response.json
    assert data['total']==1 and len(data['logs'])==1
    assert data['logs'][0]['category']=='broken_link'
    assert data['logs'][0]['time']=='2026-11-26T20:00:00+07:00'
    exported=logs_client.get('/api/admin/logs/export?'+query)
    rows=list(csv.reader(io.StringIO(exported.data.decode('utf-8-sig'))))
    assert len(rows)==2 and rows[1][-1]==data['logs'][0]['msg']
    assert 'no-store' in exported.headers['Cache-Control']
    # The CAPTCHA occurs after midnight in Vietnam and belongs to November 27.
    assert logs_client.get('/api/admin/logs?category=access_required&date=2026-11-26').json['total']==0
    assert logs_client.get('/api/admin/logs?category=access_required&date=2026-11-27').json['total']==1


def test_pagination_does_not_repeat_tied_timestamps(logs_client):
    with logs_client.session_transaction() as state: state['is_admin']=True
    pages=[logs_client.get(f'/api/admin/logs?limit=2&page={page}').json for page in (1,2,3)]
    assert all(data['total']==6 and data['pages']==3 for data in pages)
    ids=[row['id'] for data in pages for row in data['logs']]
    assert len(set(ids))==6
    assert logs_client.get('/api/admin/logs?category=tls&level=ERROR').json['total']==1
    assert logs_client.get('/api/admin/logs?category=job_age').json['total']==1


@pytest.mark.parametrize('query',['level=BAD','category=BAD','page=0','limit=501','page=abc','date=2026-99-99','preset=BAD'])
def test_invalid_log_filters_are_rejected(logs_client,query):
    with logs_client.session_transaction() as state: state['is_admin']=True
    assert logs_client.get('/api/admin/logs?'+query).status_code==400


def test_export_neutralizes_spreadsheet_formulas(logs_client):
    with logs_client.session_transaction() as state: state['is_admin']=True
    response=logs_client.get('/api/admin/logs/export?source=Beta&level=INFO')
    rows=list(csv.reader(io.StringIO(response.data.decode('utf-8-sig'))))
    assert rows[1][-1].startswith("'=HYPERLINK")


def test_server_api_key_has_admin_rights_but_invalid_key_does_not(logs_client,monkeypatch):
    monkeypatch.setenv('ADMIN_API_KEY','test-specific-admin-key')
    assert logs_client.get('/api/admin/logs',headers={'X-Admin-Key':'wrong'}).status_code==401
    assert logs_client.get('/api/admin/logs',headers={'X-Admin-Key':'test-specific-admin-key'}).status_code==200


def test_expired_jobs_and_missing_metadata_have_separate_categories():
    from backend.audit_logs import log_page
    from backend.source_health import source_outcome
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    factory=sessionmaker(bind=engine)
    with factory.begin() as db:
        db.add_all([AuditLog(source='JobsGO',level='WARN',msg='[JOB_EXPIRED] Tin đã hết hạn tuyển; tin đã từ 30 ngày trở lên.'),
                    AuditLog(source='JobsGO',level='WARN',msg='[MISSING_JOBPOSTING] Trang có JD nhưng thiếu dữ liệu cấu trúc.')])
    with factory() as db:
        assert log_page(db,{'category':'expired_job'})['total']==1
        assert log_page(db,{'category':'metadata'})['total']==1
        assert log_page(db,{'category':'content'})['total']==0
    assert source_outcome(['[JOB_EXPIRED] Tin đã hết hạn tuyển'],0)[0]=='no_open_jobs'
