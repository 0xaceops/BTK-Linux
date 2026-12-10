"""Adapters for public company pages requested by the team."""
import json
import os
import re
import time
from datetime import timedelta
from email.utils import parsedate_to_datetime
from collections import Counter
from urllib.parse import urljoin,urlparse
from bs4 import BeautifulSoup
from sqlalchemy import select
from .models import Source
from .services import add_log
from .verified_jobs import checked_get,persist_verified
from .international_sources import make_job
from .local_time import VN_TZ

CATALOG={
    'tuyendung.viettel.vn':('Viettel Tuyển Dụng Chính Chủ','https://tuyendung.viettel.vn/recruitment-information/search','active'),
    'app.usebraintrust.com':('Braintrust - Quốc tế','https://app.usebraintrust.com/jobs','active'),
    'careers.shopee.vn':('Shopee Careers','https://careers.shopee.vn/jobs','paused'),
}


def seed_company_sources(db):
    hosts={(urlparse(s.url).hostname or '').removeprefix('www.') for s in db.scalars(select(Source))}
    for host,(name,url,status) in CATALOG.items():
        if host not in hosts:
            row=Source(name=name,url=url,type='career_site',status=status,total_crawled=0)
            if host=='careers.shopee.vn':
                row.last_result='no_recent_jobs'
                row.last_error='[MISSING_SOURCE_DATE] API công khai có JD nhưng chưa có ngày đăng gốc; tạm dừng nhập để giữ quy tắc dưới 30 ngày.'
            db.add(row)


def flight_objects(soup):
    """Decode Next's public JSON transport as data. Never evaluate JavaScript."""
    chunks=[]
    decoder=json.JSONDecoder()
    for tag in soup.select('script'):
        script=tag.get_text()
        for match in re.finditer(r'self\.__next_f\.push\(',script):
            try:
                values,_=decoder.raw_decode(script[match.end():])
                if isinstance(values,list) and len(values)>1 and isinstance(values[1],str):chunks.append(values[1])
            except (ValueError,TypeError):pass
    def walk(value):
        if isinstance(value,dict):
            yield value
            for child in value.values():yield from walk(child)
        elif isinstance(value,list):
            for child in value:yield from walk(child)
    for line in ''.join(chunks).splitlines():
        _,separator,value=line.partition(':')
        if separator:
            try:yield from walk(json.loads(value))
            except (ValueError,RecursionError):continue


def relative_posted_day(label,http_date):
    """Accept an hour/minute source label only when its whole range is one VN day."""
    match=re.fullmatch(r'Posted\s+(\d+)\s+(minute|hour)s?\s+ago',label.strip(),re.I)
    if not match or not http_date:return None
    try:reference=parsedate_to_datetime(http_date)
    except (ValueError,TypeError):return None
    if reference.tzinfo is None:return None
    unit=timedelta(hours=1) if match[2].lower()=='hour' else timedelta(minutes=1)
    upper=reference-int(match[1])*unit
    lower=upper-unit
    if lower.astimezone(VN_TZ).date()!=upper.astimezone(VN_TZ).date():return None
    # Only the original calendar day is known; do not invent an exact timestamp.
    return upper.astimezone(VN_TZ).replace(hour=0,minute=0,second=0,microsecond=0).isoformat()


def parse_braintrust(source,url,document,http_date=None):
    soup=BeautifulSoup(document,'html.parser')
    match=re.fullmatch(r'/jobs/(\d+)/?',urlparse(url).path)
    header=soup.select_one('[data-job-header]')
    heading=header.select_one('h1') if header else None
    employer=header.select_one('[data-company-link]') if header else None
    if not match or not heading or not employer or not header.select_one(f'a[href="/jobs/{match[1]}/proposals/new"]'):
        raise ValueError('[INVALID_FEED_JOB] Braintrust không trả đúng JD công khai đang mở')
    # This exact component renders the main job's Posted timestamp. Relative
    # labels can be cached; the crawler's clock must never replace created.
    def header_dates(value):
        if isinstance(value,dict):
            if set(value)=={'created','now'} and isinstance(value.get('created'),str):yield value['created']
            for child in value.values():yield from header_dates(child)
        elif isinstance(value,list):
            for child in value:yield from header_dates(child)
    dates={date for obj in flight_objects(soup) if 'data-job-header' in obj for date in header_dates(obj)}
    if not dates:
        label=next((s.strip() for s in header.stripped_strings if s.strip().startswith('Posted ')), '')
        day=relative_posted_day(label,http_date)
        if day:dates.add(day)
    if len(dates)!=1:raise ValueError('[MISSING_SOURCE_DATE] Braintrust thiếu ngày đăng gốc xác định')
    bodies=[]; location=''; pay=''; tags=[]
    labels={'job description':'Responsibilities','requirements':'Requirements',
            'what you’ll be working on':'Responsibilities',"what you'll be working on":'Responsibilities','benefits':'Benefits'}
    for h in soup.select('h2'):
        label=h.get_text(' ',strip=True).casefold()
        if label in labels:
            block=BeautifulSoup(str(h.parent),'html.parser')
            block.find('h2').string=labels[label]
            bodies.append(str(block))
        elif label=='rate':pay=h.parent.get_text(' ',strip=True).removeprefix('Rate').strip()
        elif label=='skills':tags=[n.get('title') for n in h.parent.select('[title]') if n.get('title')]
    loc=next((h for h in soup.select('h3') if h.get_text(' ',strip=True)=='Locations'),None)
    if loc:location=loc.parent.get_text(' ',strip=True).removeprefix('Locations').strip()
    return make_job(source,dict(title=heading.get_text(' ',strip=True),company=employer.get_text(' ',strip=True),
                    url=url,description=''.join(bodies),published=next(iter(dates)),location=location,
                    salary=pay,tags=tags,remote='remote' in heading.get_text().casefold()))


def collect_braintrust(db,source,quota=60):
    root=checked_get('https://app.usebraintrust.com/jobs')
    soup=BeautifulSoup(root.text,'html.parser')
    links=list(dict.fromkeys(urljoin(root.url,a['href']).split('?')[0] for a in soup.select('a[href]')
                             if re.fullmatch(r'/jobs/\d+/?',a['href'])))
    if not links:raise ValueError('Braintrust chưa có danh sách JD công khai hợp lệ')
    limit=max(1,int(os.getenv('CRAWL_MAX_PER_EMPLOYER','6')))
    employers=Counter(); excluded=Counter(); count=0
    from .models import Job
    saved={j.source_url.split('?')[0]:j.content_hash for j in db.scalars(select(Job))}
    for url in links[:min(100,max(20,quota*3))]:
        try:
            page=checked_get(url);job=parse_braintrust(source,url,page.text,page.headers.get('Date'))
            if employers[job.company]>=limit:continue
            job.content_hash=saved.get(url,job.content_hash)
            persist_verified(db,job);count+=1;employers[job.company]+=1
        except Exception as exc:
            from .source_http import SourceAccessRequired
            if isinstance(exc,SourceAccessRequired):raise
            if isinstance(exc,(ValueError,__import__('requests').RequestException)):
                code=next((c for c in ('JOB_TOO_OLD','MISSING_SOURCE_DATE','FUTURE_SOURCE_DATE') if f'[{c}]' in str(exc)),None)
                if code:excluded[code]+=1
                else:add_log(db,source.name,'WARN',f'Bỏ qua JD {url}: {str(exc)[:250]}')
            else:raise
        if count>=quota:break
        time.sleep(.4)
    for code,amount in excluded.items():add_log(db,source.name,'INFO' if count else 'WARN',f'[{code}] Loại {amount} tin do ngày đăng gốc; giữ giới hạn dưới 30 ngày.')
    source.total_crawled+=count
    add_log(db,source.name,'INFO',f'Braintrust: đồng bộ {count} JD công khai từ {len(employers)} doanh nghiệp. Nhãn giờ/phút đăng được quy về ngày bằng HTTP Date của nguồn; bỏ qua khi không xác định được một ngày duy nhất, không dùng ngày crawl.')
    return count


def check_shopee(db,source,quota=60):
    # Endpoint observed in the anonymous official site's own browser requests.
    response=checked_get('https://ats.workatsea.com/ats/api/v1/user/job/list/?limit=50&offset=0')
    data=response.json()
    rows=data.get('data',{}).get('job_list') if isinstance(data,dict) else None
    if not isinstance(rows,list):raise ValueError('Shopee API đổi cấu trúc danh sách; cần kiểm tra bộ đọc')
    add_log(db,source.name,'WARN',f'[MISSING_SOURCE_DATE] Đọc được {len(rows)} JD trong API Shopee công khai, nhưng schema hiện tại không cung cấp ngày đăng gốc. Không nhập tin chưa xác nhận dưới 30 ngày; không lấy ngày crawl thay thế.')
    return 0
