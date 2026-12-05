from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from backend.models import Base, Source
from backend.verified_jobs import sections
from backend.vietnam_sources import CATALOG, collect_vietnam_board, detail_parts, listing_links, parse_detail
from backend.source_health import CANONICAL, source_key


@pytest.mark.parametrize('host,path,regional', [
    ('123job.vn', '/viec-lam/ke-toan-JDaj53do9G', '/vi%E1%BB%87c-l%C3%A0m-t%E1%BA%A1i-An-Giang'),
    ('timviec365.vn', '/nhan-vien-ky-thuat-p2071807.html', '/viec-lam-tai-dong-nai-c0v55'),
    ('glints.com', '/vn/opportunities/jobs/accountant/bace7552-94d0-464a-9ef3-897807e1fbeb', '/vn/job-location/vietnam/da-nang'),
])
def test_new_provider_discovery_distinguishes_jobs_regions_and_external_links(host, path, regional):
    page = BeautifulSoup(f'<a href="{path}?utm_source=test#apply">Job</a><a href="{regional}">Tỉnh</a>'
                         f'<a href="https://attacker.example{path}">External</a>'
                         '<a href="/auth/login">Login</a>', 'html.parser')
    jobs, regions = listing_links(page, CATALOG[host]['url'], CATALOG[host])
    assert jobs == ['https://' + host + path]
    assert regions == [('Tỉnh', 'https://' + host + regional)]
    assert source_key('https://www.' + host + '/') == CANONICAL[host] == CATALOG[host]['url']


def test_bare_section_labels_do_not_merge_requirements_or_benefits_into_description():
    content = '<p>Mô tả công việc</p><p>Đối chiếu sổ sách.</p>Yêu cầu ứng viên<p>Biết Excel.</p>Quyền lợi được hưởng<p>Bảo hiểm.</p>'
    expected = dict(responsibilities=['Đối chiếu sổ sách.'], requirements=['Biết Excel.'], benefits=['Bảo hiểm.'])
    assert sections(content, initial='responsibilities') == expected
    page = BeautifulSoup('<h2>Yêu cầu ứng viên</h2><div>Thông tin thống kê ứng viên.</div>'
                         '<h2>Mô tả công việc</h2><div data-collapsible>' + content + '<button>Xem thêm</button></div>'
                         '<h2>Yêu cầu công việc</h2><div data-collapsible><p>Biết Excel.</p></div>'
                         '<h2>Quyền lợi</h2><div data-collapsible><p>Bảo hiểm.</p></div>'
                         '<h2>Việc làm tương tự</h2><div>Bài tuyển dụng khác.</div>', 'html.parser')
    assert detail_parts(page, content, '123job.vn') == expected


def test_timviec365_wrapped_headings_keep_each_section_and_do_not_borrow_next_block():
    page = BeautifulSoup('<div class="boxTitleSpecific"><h2>Mô tả công việc</h2></div>'
                         '<div class="boxMainInfoSpecific">Hạch toán.<br>Đối chiếu.</div>'
                         '<div class="boxTitleSpecific"><h2>Yêu cầu</h2></div>'
                         '<div class="boxMainInfoSpecific">Excel.</div>'
                         '<div class="boxTitleSpecific"><h2>Quyền lợi</h2></div>'
                         '<div class="boxTitleSpecific"><h2>Hồ sơ bao gồm</h2></div>'
                         '<div class="boxMainInfoSpecific">Giấy tờ riêng.</div>', 'html.parser')
    parts = detail_parts(page, '<p>Hạch toán.</p>', 'timviec365.vn')
    assert parts == dict(responsibilities=['Hạch toán.', 'Đối chiếu.'], requirements=['Excel.'], benefits=[])


def test_glints_uses_full_jd_instead_of_the_facts_grid_labeled_job_description():
    page = BeautifulSoup('<h2>Mô tả công việc</h2><div>Làm tại công ty.<br>Không phải nội dung nhiệm vụ.</div>'
                         '<h2>Job Benefits</h2><div><p>Laptop Provided</p></div>'
                         '<h3>Việc làm tương tự</h3><div>Yêu cầu của tin khác.</div>', 'html.parser')
    content = '<p><strong>RESPONSIBILITIES</strong></p><p>Review applications.</p>'
    content += '<p><strong>REQUIREMENTS</strong></p><p>English.</p>'
    assert detail_parts(page, content, 'glints.com') == dict(responsibilities=['Review applications.'], requirements=['English.'], benefits=['Laptop Provided'])


@pytest.mark.parametrize('limit,expected_requests', [(1, 1), (2, 1), (3, 3)])
def test_region_directory_stays_inside_configured_listing_request_budget(monkeypatch, limit, expected_requests):
    monkeypatch.setenv('CRAWL_LIST_PAGES', str(limit))
    profile = CATALOG['123job.vn']
    region = 'https://123job.vn/vi%E1%BB%87c-l%C3%A0m-t%E1%BA%A1i-An-Giang'
    responses = {
        profile['url']: SimpleNamespace(url=profile['url'], text='<h1>Việc làm</h1>'),
        profile['region_index']: SimpleNamespace(url=profile['region_index'], text=f'<a href="{region}">An Giang</a>'),
        region: SimpleNamespace(url=region, text='<h1>An Giang</h1>'),
    }
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine) as db, patch('backend.vietnam_sources.checked_get', side_effect=responses.__getitem__) as fetch, patch('backend.vietnam_sources.time.sleep'):
        source = Source(name=profile['name'], type='job_board', url=profile['url'], total_crawled=0)
        assert collect_vietnam_board(db, source, quota=2) == 0
        assert fetch.call_count == expected_requests <= limit


@pytest.mark.parametrize('host', ['123job.vn', 'timviec365.vn', 'glints.com'])
def test_new_boards_still_require_original_recent_date_and_matching_title(host):
    import json
    profile = CATALOG[host]
    node = dict(title='Kế toán', description='<p>Hạch toán sổ sách.</p>', datePosted='2000-01-01',
                validThrough='2099-12-31', hiringOrganization={'name': 'Công ty mẫu'},
                jobLocation={'address': {'addressCountry': 'VN', 'addressRegion': 'Hà Nội'}},
                **{'@type': 'JobPosting'})
    page = BeautifulSoup('<h1>Kế toán</h1><script type="application/ld+json">' + json.dumps(node) + '</script>', 'html.parser')
    source = Source(name=profile['name'], type='job_board', url=profile['url'])
    with pytest.raises(ValueError, match='JOB_TOO_OLD'):
        parse_detail(None, source, profile['url'], page)
    node['datePosted'] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    page = BeautifulSoup('<h1>Different role</h1><script type="application/ld+json">' + json.dumps(node) + '</script>', 'html.parser')
    with pytest.raises(ValueError, match='TITLE_MISMATCH'):
        parse_detail(None, source, profile['url'], page)


def test_source_audit_does_not_mark_http_200_captcha_as_readable(tmp_path, monkeypatch):
    import backend.source_audit as audit
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    success = datetime.now(timezone.utc) - timedelta(days=1)
    with factory.begin() as db:
        db.add(Source(name='Captcha source', url='https://example.com/', type='job_board', status='active', last_success_at=success))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('REDIS_URL', raising=False)
    monkeypatch.setattr('sys.argv', ['audit'])
    response = SimpleNamespace(text='<title>Just a moment...</title><p>Verify you are human</p>', url='https://example.com/', status_code=200)
    with patch.object(audit, 'Session', factory), patch.object(audit, 'checked_get', return_value=response), patch.object(audit, 'snapshot'):
        audit.main()
    with factory() as db:
        source = db.scalar(select(Source))
        assert source.last_result == 'access_required' and source.next_retry_at
        assert source.last_success_at == success.replace(tzinfo=None)
