from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.models import AuditLog, Base, Source, Job
from backend.source_health import CANONICAL, repair_known_urls, source_outcome
from backend.fpt_source import ORIGIN, collect_fpt, parse_job, read_detail
from backend.verified_jobs import verify_url
from backend.vietnam_sources import CATALOG, collect_vietnam_board, listing_links


def session():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    return Session(engine)


def fpt_job(**changes):
    data = dict(id=610, slug='plm-technical-lead', title='PLM Technical Lead', isActive=True,
                postedDate=(datetime.now(timezone.utc) - timedelta(days=2)).date().isoformat(),
                closingDate='2099-12-31', locationsId=[34], locationName='Ho Chi Minh, Viet Nam',
                employerName='FPT Software Ho Chi Minh', specialismName='Technical Leader',
                description='<p>Design and build maintainable applications with the team. Review source code and support project delivery.</p>'
                            '<p><strong>REQUIREMENTS</strong></p><p>Python and Linux.</p>'
                            '<p><strong>WHAT COMPANY OFFERS</strong></p><p>Training and insurance.</p>'
                            '<p><strong>CONTACT</strong></p><p>Contact the recruiting department.</p>')
    return dict(data, **changes)


def test_known_url_repair_preserves_pause_and_clears_obsolete_failure_backoff():
    with session() as db:
        old = Source(name='FPT', type='career_site', url='https://fptsoftware.com/careers', status='paused',
                     next_retry_at=datetime.now(timezone.utc) + timedelta(days=1), failure_count=4,
                     last_result='broken_url', last_error='HTTP 404')
        db.add(old); db.flush()
        assert len(repair_known_urls(db, [old])) == 1
        assert old.url == CANONICAL['fptsoftware.com'] and old.status == 'paused'
        assert old.next_retry_at is None and old.failure_count == 0 and old.last_error == ''
        assert repair_known_urls(db, [old]) == []


def test_repair_deduplicates_without_unique_constraint_error_or_enabling_paused_source():
    with session() as db:
        a = Source(name='Old', type='career_site', url='https://fptsoftware.com/careers', status='active')
        b = Source(name='Current', type='career_site', url=CANONICAL['fptsoftware.com'], status='paused')
        db.add_all([a, b]); db.flush()
        repair_known_urls(db, [a, b]); db.flush()
        assert a.status == b.status == 'paused'


def test_bootstrap_repairs_existing_fpt_and_registers_careerviet_only_once(monkeypatch):
    from sqlalchemy.orm import sessionmaker
    import backend.seed as bootstrap
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setenv('SEED_DEMO', '0')
    with factory.begin() as db:
        db.add(Source(name='FPT', type='career_site', url='https://fptsoftware.com/careers', status='paused'))
    with patch.object(bootstrap, 'Session', factory), patch.object(bootstrap, 'init_db'):
        bootstrap.seed(); bootstrap.seed()
    with factory() as db:
        assert db.scalar(select(Source).where(Source.url == CANONICAL['fptsoftware.com'])).status == 'paused'
        assert len(db.scalars(select(Source).where(Source.url == 'https://careerviet.vn/')).all()) == 1


def test_source_audit_targets_requested_domain_and_forces_small_crawl(tmp_path, monkeypatch):
    import backend.source_audit as audit
    from sqlalchemy.orm import sessionmaker
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory.begin() as db:
        db.add_all([Source(name='FPT', type='career_site', url=CANONICAL['fptsoftware.com'], status='active'),
                    Source(name='Hoteljob', type='job_board', url=CATALOG['hoteljob.vn']['url'], status='active')])
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('REDIS_URL', raising=False)
    monkeypatch.setattr('sys.argv', ['audit', '--crawl', '--source-domain', 'career.fpt-software.com'])
    response = SimpleNamespace(text='<title>FPT</title>', status_code=200, url=CANONICAL['fptsoftware.com'])
    with patch.object(audit, 'Session', factory), patch.object(audit, 'checked_get', return_value=response) as fetch, \
            patch.object(audit, 'crawl_source', return_value=0) as crawl, patch.object(audit, 'snapshot'):
        audit.main()
        fetch.assert_called_once_with(CANONICAL['fptsoftware.com'])
        assert crawl.call_count == 1
        assert crawl.call_args.args[1].name == 'FPT'
        assert crawl.call_args.kwargs == dict(quota=2, force=True)
    assert len(list((tmp_path / 'reports').glob('source-audit-*.json'))) == 1


def test_fpt_reads_original_posted_date_and_sections_from_exact_public_detail():
    data = fpt_job()
    with patch('backend.fpt_source.public_json', return_value=data):
        assert read_detail(data['slug'], data['title']) is data
    with session() as db:
        source = Source(name='FPT', type='career_site', url=ORIGIN)
        job = parse_job(db, source, data, [dict(id=34, name='Ho Chi Minh', country='Viet Nam')])
        assert job.province == 'TP. Hồ Chí Minh' and job.market == 'vietnam'
        assert job.published_at.date().isoformat() == data['postedDate']
        assert job.apply_url == ORIGIN + '/jobs/' + data['slug']
        assert job.requirements == ['Python and Linux.']
        assert job.benefits == ['Training and insurance.']
        assert 'Contact' not in ' '.join(job.benefits)
        with pytest.raises(ValueError, match='Việt Nam'):
            parse_job(db, source, data, [dict(id=34, name='Tokyo', country='Japan')])


@pytest.mark.parametrize('changes,reason', [
    (dict(postedDate='2000-01-01', updatedAt='2099-01-01'), 'JOB_TOO_OLD'),
    (dict(postedDate=None, createdAt='2099-01-01'), 'MISSING_SOURCE_DATE'),
    (dict(closingDate='2000-01-01'), 'JOB_EXPIRED'),
    (dict(isActive=False), 'JOB_EXPIRED'),
    (dict(slug='another-role'), 'TITLE_MISMATCH'),
    (dict(description='Preview only'), 'MISSING_JOB_CONTENT'),
])
def test_fpt_rejects_closed_old_incomplete_and_mismatched_api_records(changes, reason):
    with patch('backend.fpt_source.public_json', return_value=fpt_job(**changes)), pytest.raises(ValueError, match=reason):
        read_detail('plm-technical-lead', 'PLM Technical Lead')


def test_fpt_empty_spa_200_requires_exact_public_api_evidence():
    url = ORIGIN + '/jobs/plm-technical-lead'
    response = SimpleNamespace(text='<html><app-root></app-root></html>', url=url)
    with patch('backend.verified_jobs.checked_get', return_value=response), patch('backend.fpt_source.public_json', return_value=fpt_job()):
        assert verify_url(url, 'PLM Technical Lead') is response
        with pytest.raises(ValueError, match='TITLE_MISMATCH'):
            verify_url(url, 'Another role')
    with patch('backend.verified_jobs.checked_get', return_value=response), patch('backend.fpt_source.public_json', return_value={}):
        with pytest.raises(ValueError, match='TITLE_MISMATCH'):
            verify_url(url, 'PLM Technical Lead')


def test_fpt_collector_persists_only_recent_jobs_and_keeps_real_published_date():
    current = fpt_job()
    old = fpt_job(slug='old-job', postedDate='2000-01-01')
    response = SimpleNamespace(text='<app-root></app-root>', url=ORIGIN + '/jobs/' + current['slug'])
    def public_json(path):
        if path == '/locations': return [dict(id=34, name='Ho Chi Minh', country='Viet Nam')]
        if path.startswith('/job-postings?'): return dict(content=[old, current], last=True)
        assert path == '/job-postings/slug/' + current['slug']
        return current
    with session() as db, patch('backend.fpt_source.public_json', side_effect=public_json), \
            patch('backend.verified_jobs.checked_get', return_value=response), patch('backend.fpt_source.time.sleep'):
        source = Source(name='FPT', type='career_site', url=ORIGIN, total_crawled=0)
        assert collect_fpt(db, source, quota=2) == 1
        jobs = db.scalars(select(Job)).all()
        assert len(jobs) == 1 and jobs[0].validation_status == 'verified'
        assert jobs[0].published_at.date().isoformat() == current['postedDate']
        assert all(row.level == 'INFO' for row in db.scalars(select(AuditLog)).all())


def test_hotel_discovery_prioritizes_new_ids_without_using_them_as_dates():
    page = BeautifulSoup('<a href="/viec-lam/12-old-pinned">Old paid ad</a>'
                         '<a href="/viec-lam/350-new">New</a>'
                         '<a href="/viec-lam/349-other">Other</a>', 'html.parser')
    jobs, _ = listing_links(page, CATALOG['hoteljob.vn']['url'], CATALOG['hoteljob.vn'])
    assert [url.split('/')[-1] for url in jobs] == ['350-new', '349-other', '12-old-pinned']


def test_expected_age_filters_are_summarized_but_parser_and_access_errors_stay_warnings(monkeypatch):
    monkeypatch.setenv('CRAWL_LIST_PAGES', '1')
    root = CATALOG['hoteljob.vn']['url']
    page = ''.join(f'<a href="/viec-lam/{i}-job">Role</a>' for i in range(1, 5))
    def parse(*args):
        url = args[2]
        if '/2-' in url: raise ValueError('[TITLE_MISMATCH] Wrong structured title')
        if '/1-' in url: raise SourceAccessRequired('NEEDS_SOURCE_ACCESS: HTTP 403')
        raise ValueError('[JOB_TOO_OLD] Tin đã từ 30 ngày trở lên; không nhập tin')
    from backend.source_http import SourceAccessRequired
    with session() as db, patch('backend.vietnam_sources.checked_get', return_value=SimpleNamespace(text=page, url=root)), \
            patch('backend.vietnam_sources.parse_detail', side_effect=parse), patch('backend.vietnam_sources.time.sleep'):
        source = Source(name='Hoteljob', type='job_board', url=root, total_crawled=0)
        assert collect_vietnam_board(db, source) == 0
        warnings = db.scalars(select(AuditLog).where(AuditLog.level == 'WARN')).all()
        assert len(warnings) == 3
        assert any('loại 2 tin' in row.msg for row in warnings)
        assert any('[TITLE_MISMATCH]' in row.msg for row in warnings)
        assert any('HTTP 403' in row.msg for row in warnings)
        assert source_outcome([row.msg for row in warnings], 0)[0] == 'access_required'
