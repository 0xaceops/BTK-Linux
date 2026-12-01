import hashlib
import json
import unicodedata
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.models import Base, Job, Source
from backend.job_dates import parse_source_date
from backend.source_http import SourceAccessRequired
from backend.verified_jobs import verify_url
from backend.vietnam_sources import CATALOG, assign_hash, date_rejection, detail_parts, listing_links, location_fields, parse_detail


def db_session():
    engine=create_engine('sqlite://')
    Base.metadata.create_all(engine)
    return Session(engine)


def node():
    return {'@type':'JobPosting','title':'Nhân viên kế toán','description':'<p>Ghi nhận sổ sách.</p>',
            'hiringOrganization':{'name':'Công ty mẫu'},'datePosted':'25-11-2026','validThrough':'31-12-2026',
            'jobLocation':[{'address':{'addressCountry':'VN','addressRegion':'Đồng Nai','addressLocality':'Thành phố Biên Hòa'}}],
            'baseSalary':{'currency':'VND','value':{'unitText':'MONTH','minValue':10000000,'maxValue':15000000}}}


def html(post):
    return BeautifulSoup('<h1>'+post['title']+'</h1><script type="application/ld+json">'+json.dumps(post)+'</script>', 'html.parser')


def test_provider_dates_keep_day_month_and_region_not_district():
    assert parse_source_date('08-01-2027').month==1
    assert parse_source_date('25-03-2025').day==25
    province,address,locations=location_fields(node())
    assert province=='Đồng Nai'
    assert 'Biên Hòa' in address
    assert locations==['Đồng Nai']
    post=node();post['jobLocation'][0]['address'].update(addressCountry='JP',addressRegion='Tokyo')
    with pytest.raises(ValueError):location_fields(post)


def test_discovery_accepts_only_detail_links_and_real_regional_urls():
    soup=BeautifulSoup('<a href="/viec-lam/cong-viec-12345.html#apply">Tin</a>'
                       '<a href="/tuyen-dung/cong-ty-123.html">Công ty</a>'
                       '<a href="/viec-lam-tai-quang-ninh.html">Quảng Ninh</a>'
                       '<a href="https://attacker.example/viec-lam/fake-1.html">Other</a>','html.parser')
    jobs,regions=listing_links(soup,'https://jobsgo.vn/job/',CATALOG['jobsgo.vn'])
    assert jobs==['https://jobsgo.vn/viec-lam/cong-viec-12345.html']
    assert regions==[('Quảng Ninh','https://jobsgo.vn/viec-lam-tai-quang-ninh.html')]


def test_country_only_does_not_invent_province_or_nationwide_coverage():
    post={'jobLocation':{'address':{'addressCountry':'VN','addressLocality':'Quận 1'}}}
    assert location_fields(post)[0]=='Chưa xác định'
    post['jobLocation']['address']['addressRegion']='Toàn quốc'
    assert location_fields(post)[0]=='Toàn quốc'
    post['jobLocation']['address']['addressCountry']=''
    with pytest.raises(ValueError): location_fields(post)


def test_parser_failure_reports_partial_progress_and_retry():
    from backend.source_health import update_health
    source=Source(name='Test',url='https://example.com',type='job_board')
    update_health(source,['Lỗi xử lý: UnboundLocalError'],5,datetime.now(timezone.utc))
    assert source.last_result=='partial_error' and source.last_synced==5
    assert source.last_success_at and source.next_retry_at and source.failure_count==1
    update_health(source,['Lỗi xử lý: AttributeError'],0,datetime.now(timezone.utc))
    assert source.last_result=='parser_error'
    from backend.source_health import source_outcome
    assert source_outcome(['Lỗi xử lý SourceAccessRequired: NEEDS_SOURCE_ACCESS'],0)[0]=='access_required'
    assert source_outcome(['Lỗi xử lý SSLError: TLS EOF'],0)[0]=='tls_error'


def test_listing_captcha_is_access_required_not_zero_demand():
    soup=BeautifulSoup('<h1>Xác nhận bạn không phải robot</h1><p>Xác nhận để tiếp tục.</p>','html.parser')
    with pytest.raises(SourceAccessRequired):
        listing_links(soup,CATALOG['careerlink.vn']['url'],CATALOG['careerlink.vn'])


def test_bootstrap_registers_sources_once_and_preserves_admin_pause(monkeypatch):
    import backend.seed as bootstrap
    from sqlalchemy.orm import sessionmaker
    engine=create_engine('sqlite://')
    Base.metadata.create_all(engine)
    factory=sessionmaker(bind=engine)
    monkeypatch.setenv('SEED_DEMO','0')
    with patch.object(bootstrap,'Session',factory),patch.object(bootstrap,'init_db'):
        bootstrap.seed()
        with factory.begin() as db:
            db.scalar(select(Source).where(Source.url==CATALOG['jobsgo.vn']['url'])).status='paused'
        bootstrap.seed()
    with factory() as db:
        for profile in CATALOG.values():
            assert len(db.scalars(select(Source).where(Source.url==profile['url'])).all())==1
        assert db.scalar(select(Source).where(Source.url==CATALOG['jobsgo.vn']['url'])).status=='paused'


def test_sections_use_actual_jd_blocks_without_related_jobs_or_apply_form():
    soup=BeautifulSoup('<div><h2>Mô tả công việc</h2><div>- Dòng một<br>- Dòng hai</div>'
                       '<h2>Quyền lợi được hưởng</h2><div>Bảo hiểm<br>Đào tạo</div>'
                       '<h2>Yêu cầu công việc</h2><div>Excel</div>'
                       '<h2>Yêu cầu hồ sơ</h2><div>Thông tin liên hệ riêng</div></div>'
                       '<h3>Nhân viên khác</h3><div>Nội dung bài khác</div>','html.parser')
    result=detail_parts(soup,'Duties')
    assert result['responsibilities']==['Dòng một','Dòng hai']
    assert result['requirements']==['Excel']
    assert result['benefits']==['Bảo hiểm','Đào tạo']
    assert not any('liên hệ' in line for values in result.values() for line in values)


def test_careerlink_structured_bold_requirements_are_not_mixed_into_duties():
    description='<p>Ghi nhận sổ sách.</p><p><strong>Kinh nghiệm / Kỹ năng chi tiết</strong></p><p>Biết Excel.</p>'
    result=detail_parts(BeautifulSoup('<h2>Mô tả công việc</h2><div>'+description+'</div>','html.parser'),description,'careerlink.vn')
    assert result['responsibilities']==['Ghi nhận sổ sách.']
    assert result['requirements']==['Biết Excel.']


def test_expired_or_unrelated_structured_job_is_not_imported():
    with db_session() as db:
        source=Source(name='JobsGO',url=CATALOG['jobsgo.vn']['url'],type='job_board')
        post=node();post['validThrough']='01-01-2000'
        with pytest.raises(ValueError):parse_detail(db,source,'https://jobsgo.vn/viec-lam/a-1.html',html(post))
        post=node();page=html(post);page.h1.string='Another role'
        with pytest.raises(ValueError):parse_detail(db,source,'https://jobsgo.vn/viec-lam/a-1.html',page)


def test_date_rejections_state_exact_reason_instead_of_invalid_jd():
    now=datetime(2026,11,27,6,tzinfo=timezone.utc)
    expired=date_rejection('2026-09-07T13:46:17+07:00','2026-10-07',now)
    assert '[JOB_EXPIRED]' in expired and '07/10/2026' in expired and '81 ngày' in expired
    assert 'JD' not in expired
    assert '[JOB_TOO_OLD]' in date_rejection('2026-09-07','2026-12-31',now)
    assert '[INVALID_DEADLINE]' in date_rejection('2026-11-26','invalid',now)
    assert date_rejection('2026-11-26','2026-12-31',now) is None


def test_jobsgo_visible_expiry_is_reported_even_without_jobposting_schema():
    source=Source(name='JobsGO',url=CATALOG['jobsgo.vn']['url'],type='job_board')
    page=BeautifulSoup('<article class="gw-detail-main"><header class="gw-detail-hero">'
        '<h1>Nhân Viên Bảo Vệ</h1><time datetime="2026-09-07T13:46:17+07:00">Đăng ngày 07/09/2026</time>'
        '<span>Toàn thời gian · Hạn nộp 07/10/2026</span></header>'
        '<section class="gw-detail-section"><h2>Mô tả công việc</h2><p>Trực bảo vệ công trình.</p></section></article>','html.parser')
    with pytest.raises(ValueError,match=r'\[JOB_EXPIRED\]'):
        parse_detail(None,source,'https://jobsgo.vn/viec-lam/a-1.html',page)


def test_related_job_dates_cannot_supply_this_jobs_expiry():
    source=Source(name='JobsGO',url=CATALOG['jobsgo.vn']['url'],type='job_board')
    page=BeautifulSoup('<h1>Current job</h1><aside>Đăng ngày 07/09/2026 · Hạn nộp 07/10/2026</aside>','html.parser')
    with pytest.raises(ValueError,match=r'\[MISSING_JOBPOSTING\]'):
        parse_detail(None,source,'https://jobsgo.vn/viec-lam/a-1.html',page)


def test_expired_duplicate_schema_does_not_hide_valid_matching_job():
    with db_session() as db:
        source=Source(name='JobsGO',url=CATALOG['jobsgo.vn']['url'],type='job_board')
        valid=node();valid['datePosted']=datetime.now(timezone.utc).isoformat();valid['validThrough']='2099-12-31'
        expired=dict(valid,validThrough='2000-01-01')
        page=BeautifulSoup('<h1>'+valid['title']+'</h1><script type="application/ld+json">'+json.dumps([expired,valid])+'</script>','html.parser')
        job=parse_detail(db,source,'https://jobsgo.vn/viec-lam/a-1.html',page)
        assert job.title==valid['title']


def test_valid_hospitality_job_uses_real_metadata_and_source_fallback():
    with db_session() as db:
        source=Source(name='Hoteljob',url=CATALOG['hoteljob.vn']['url'],type='job_board')
        post=node();post['title']='Lễ tân'
        post['jobLocation'][0]['address'].update(addressRegion='Kiên Giang, Hồ Chí Minh',addressLocality='Phú Quốc')
        job=parse_detail(db,source,'https://www.hoteljob.vn/viec-lam/12345-le-tan',html(post))
        assert job.industry=='hospitality' and job.province=='Kiên Giang'
        assert job.market=='vietnam'
        assert job.published_at.day==25
        assert job.salary_min==10


def test_geo_dedup_keeps_other_province_and_reuses_same_old_posting():
    with db_session() as db:
        digest=hashlib.md5('kế toán|công ty'.encode()).hexdigest()
        old=Job(title='Kế toán',company='Công ty',province='Hà Nội',content_hash=digest,source='Old',source_url='https://example.com',apply_url='https://example.com')
        db.add(old);db.commit()
        same=Job(title='Kế toán',company='Công ty',province='Hà Nội');assign_hash(db,same)
        other=Job(title='Kế toán',company='Công ty',province='Đồng Nai');assign_hash(db,other)
        assert same.content_hash==digest
        assert other.content_hash!=digest


class Response:
    def __init__(self,body):
        self.text=body;self.content=body.encode();self.status_code=200;self.headers={'Content-Type':'text/html'}


def test_public_full_jd_with_apply_login_is_readable_but_preview_wall_is_not():
    title='Kế toán Việt Nam'
    body=' '.join(['Nghiệp vụ ghi nhận giao dịch và đối chiếu sổ sách kế toán.']*8)
    description='<p>'+body+'</p>'
    payload=json.dumps({'@type':'JobPosting','title':title,'description':description})
    form='<form action="/login"><input type="password"></form>'
    page='<h1>'+unicodedata.normalize('NFD',title)+'</h1>'+description+'<script type="application/ld+json">'+payload+'</script>'+form
    with patch('backend.crawlers.safe_public_url',return_value=True),patch('requests.get',return_value=Response(page)):
        assert verify_url('https://jobsgo.vn/viec-lam/a-1.html',title).status_code==200
    wall='<h1>'+title+'</h1><p>Only a preview.</p><script type="application/ld+json">'+payload+'</script>'+form
    with patch('backend.crawlers.safe_public_url',return_value=True),patch('requests.get',return_value=Response(wall)),pytest.raises(SourceAccessRequired):
        verify_url('https://jobsgo.vn/viec-lam/a-1.html',title)
