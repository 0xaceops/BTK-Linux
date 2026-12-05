"""Public Vietnamese job boards verified against their published HTML/JobPosting data."""
import hashlib
import json
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone
from itertools import zip_longest
from urllib.parse import unquote, urljoin, urlparse, urlunparse

import requests
from bs4 import BeautifulSoup
from sqlalchemy import select

from .crawlers import _jsonld_nodes, extract_job, normalize_province
from .industries import classify
from .job_dates import LOCAL_TZ, parse_source_date
from .models import Job
from .services import add_log, resolve_logo
from .text_normalization import html_text, normalize_text
from .verified_jobs import checked_get, persist_verified, reject_access_wall, sections
from .source_http import SourceAccessRequired

CATALOG = {
    'jobsgo.vn': {'name':'JobsGO Việt Nam', 'url':'https://jobsgo.vn/job/',
        'job':r'^/viec-lam/[^/]+-\d+\.html$', 'region':r'^/viec-lam-tai-[^/]+\.html$'},
    'careerlink.vn': {'name':'CareerLink Việt Nam', 'url':'https://www.careerlink.vn/vieclam/tim-kiem-viec-lam',
        'job':r'^/tim-viec-lam/[^/]+/\d+/?$', 'region':r'^/tim-viec-lam-tai/[^/]+/[a-zA-Z0-9]+/?$'},
    'hoteljob.vn': {'name':'Hoteljob - Khách sạn và Du lịch', 'url':'https://www.hoteljob.vn/',
        'job':r'^/viec-lam/\d+-[^/]+/?$', 'region':r'^/tim-viec-tai-[^/]+-k\d+/?$'},
    'vieclamnhamay.vn': {'name':'Vieclamnhamay - Nhà máy và KCN', 'url':'https://vieclamnhamay.vn/',
        'job':r'^/viec-lam/\d+-[^/]+/?$', 'region':r'^/tim-viec-tai-[^/]+-k\d+/?$'},
    '123job.vn': {'name':'123job Việt Nam', 'url':'https://123job.vn/viec-lam',
        'job':r'^/viec-lam/[^/]+-[A-Za-z0-9]{10}/?$', 'region':r'^/việc-làm-tại-[^/]+/?$',
        'region_index':'https://123job.vn/browse/location'},
    'timviec365.vn': {'name':'Timviec365 Việt Nam', 'url':'https://timviec365.vn/viec-lam',
        'job':r'^/[^/]+-p\d+\.html$', 'region':r'^/viec-lam-tai-[^/]+-c0v\d+/?$'},
    'glints.com': {'name':'Glints Việt Nam', 'url':'https://glints.com/vn/opportunities/jobs/explore?country=VN',
        'job':r'^/vn/opportunities/jobs/[^/]+/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}/?$',
        'region':r'^/vn/job-location/vietnam/[^/]+/?$'},
}

# Labels actually used by providers, including historical province names.
# These identify source locations, not a claim about current administrative boundaries.
PROVINCE_LABELS = tuple('Hà Nội|Hồ Chí Minh|Hải Phòng|Đà Nẵng|Cần Thơ|An Giang|Bà Rịa - Vũng Tàu|Bắc Giang|Bắc Kạn|Bạc Liêu|Bắc Ninh|Bến Tre|Bình Định|Bình Dương|Bình Phước|Bình Thuận|Cà Mau|Cao Bằng|Đắk Lắk|Đắk Nông|Điện Biên|Đồng Nai|Đồng Tháp|Gia Lai|Hà Giang|Hà Nam|Hà Tĩnh|Hải Dương|Hậu Giang|Hòa Bình|Hưng Yên|Khánh Hòa|Kiên Giang|Kon Tum|Lai Châu|Lâm Đồng|Lạng Sơn|Lào Cai|Long An|Nam Định|Nghệ An|Ninh Bình|Ninh Thuận|Phú Thọ|Phú Yên|Quảng Bình|Quảng Nam|Quảng Ngãi|Quảng Ninh|Quảng Trị|Sóc Trăng|Sơn La|Tây Ninh|Thái Bình|Thái Nguyên|Thanh Hóa|Huế|Thừa Thiên Huế|Tiền Giang|Trà Vinh|Tuyên Quang|Vĩnh Long|Vĩnh Phúc|Yên Bái'.split('|'))


def canonical_link(base, href):
    parsed = urlparse(urljoin(base, href))
    if parsed.scheme != 'https' or parsed.username or parsed.password:
        return None
    if (parsed.hostname or '').removeprefix('www.') != (urlparse(base).hostname or '').removeprefix('www.'):
        return None
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, '', '', ''))


def province_label(value):
    value = normalize_text(value).casefold()
    value = re.sub(r'^(?:tỉnh|thành phố|tp\.?)[ ]*', '', value)
    if value.strip(' ,') in ('hcm','hcmc','tphcm','tp.hcm','tp hcm'):
        return 'TP. Hồ Chí Minh'
    matches = [(match.start(), -len(name), name) for name in PROVINCE_LABELS
               if (match := re.search(r'(?<!\w)'+re.escape(name.casefold())+r'(?!\w)',value))]
    if not matches:
        return None
    name = min(matches)[2]
    return normalize_province(name)


def location_fields(node):
    locations = node.get('jobLocation') or []
    if isinstance(locations, dict): locations = [locations]
    provinces, addresses = [], []
    vietnam_country_seen = False
    for location in locations:
        if not isinstance(location, dict): continue
        address = location.get('address') or {}
        if not isinstance(address, dict): continue
        country = address.get('addressCountry') or ''
        if isinstance(country, dict): country = country.get('name') or country.get('identifier') or ''
        if str(country).strip().casefold() not in ('', 'vn','viet nam','vietnam','việt nam'):
            continue
        vietnam_country_seen = vietnam_country_seen or bool(str(country).strip())
        # These boards use region for province and locality for districts/cities.
        province = province_label(address.get('addressRegion')) or province_label(address.get('addressLocality')) or province_label(address.get('streetAddress'))
        if province and province not in provinces: provinces.append(province)
        parts = [normalize_text(address.get(k)) for k in ('streetAddress','addressLocality','addressRegion') if address.get(k)]
        if parts: addresses.append(', '.join(dict.fromkeys(parts)))
    if not provinces:
        if not vietnam_country_seen:
            raise ValueError('Chưa xác định được địa điểm Việt Nam từ nguồn gốc')
        provinces = ['Toàn quốc' if any('toàn quốc' in a.casefold() for a in addresses) else 'Chưa xác định']
    return provinces[0], '; '.join(dict.fromkeys(addresses)), provinces


LABELS = {
    'responsibilities': ('mô tả công việc','job description','nhiệm vụ chính'),
    'requirements': ('yêu cầu công việc','yêu cầu ứng viên','yêu cầu','kinh nghiệm / kỹ năng chi tiết','kinh nghiệm/kỹ năng chi tiết','requirements'),
    'benefits': ('quyền lợi được hưởng','quyền lợi','phúc lợi','benefits','job benefits'),
}


def detail_parts(soup, description, host=''):
    result = {'responsibilities': [], 'requirements': [], 'benefits': []}
    # Some source schemas omit headings or only contain the responsibilities.
    # Read exactly the visible block after a recognized JD heading, not nav/related jobs.
    for heading in soup.select('h2,h3,h4'):
        if host == 'careerlink.vn': break  # Structured description includes its requirements block.
        label = normalize_text(heading.get_text(' ',strip=True)).casefold().strip(' :–-')
        key = next((k for k, labels in LABELS.items() if label in labels), None)
        if not key: continue
        if host == 'glints.com' and key != 'benefits':
            continue  # "Mô tả công việc" labels its facts grid, not the full JD.
        block = heading.find_next_sibling()
        if host == 'timviec365.vn' and 'boxTitleSpecific' in heading.parent.get('class', []):
            candidate = heading.parent.find_next_sibling()
            block = candidate if candidate and 'boxMainInfoSpecific' in candidate.get('class', []) else None
        if not block or block.name in ('h1','h2','h3','h4','form'): continue
        if host == '123job.vn' and not block.has_attr('data-collapsible'):
            continue  # The separate candidate facts grid is not the JD requirements.
        clean_block = BeautifulSoup(str(block), 'html.parser')
        for control in clean_block.select('button,form,input,script,style,svg,[aria-hidden="true"]'):
            control.decompose()
        # 123job repeats requirements/benefits inside its description block.
        # Respect the embedded section labels before selecting this section.
        block_lines = sections(str(clean_block), initial=key)[key] if host == '123job.vn' else html_text(str(clean_block)).splitlines()
        lines = list(dict.fromkeys(re.sub(r'^[•–-]+\s*', '', line).strip()
            for line in block_lines
            if line.strip() and normalize_text(line).casefold().strip(' :–-') not in LABELS[key]))
        if lines: result[key] = lines
    # Label variants used inside CareerLink structured descriptions.
    parsed = BeautifulSoup(description or '', 'html.parser')
    for element in parsed.select('strong,b'):
        label = normalize_text(element.get_text(' ',strip=True)).casefold().strip(' :–-')
        key = next((k for k, labels in LABELS.items() if label in labels),None)
        if key:
            replacement = parsed.new_tag('h2')
            replacement.string = {'requirements':'Requirements','benefits':'Benefits','responsibilities':'Job description'}[key]
            element.replace_with(replacement)
    fallback = sections(str(parsed), initial='responsibilities')
    for key in result:
        if not result[key]: result[key] = fallback[key]
    return result


def assign_hash(db, job):
    base = f'{job.title.strip().casefold()}|{job.company.strip().casefold()}'
    legacy = hashlib.md5(base.encode()).hexdigest()
    regional = hashlib.md5((base+'|'+job.province.casefold()).encode()).hexdigest()
    old = db.scalar(select(Job).where(Job.content_hash == legacy))
    job.content_hash = legacy if old and normalize_province(old.province) == job.province else regional


def date_rejection(posted_value, deadline_value, now):
    """Explain date exclusions separately from missing or unreadable JD data."""
    from .job_freshness import publication_issue
    posted, deadline = parse_source_date(posted_value), parse_source_date(deadline_value)
    if deadline_value and not deadline:
        return '[INVALID_DEADLINE] Không đọc được hạn tuyển tại nguồn, cần kiểm tra định dạng'
    issue = publication_issue(posted,now)
    age = (now.astimezone(LOCAL_TZ).date()-posted.astimezone(LOCAL_TZ).date()).days if posted else None
    original = f'Ngày đăng {posted.astimezone(LOCAL_TZ):%d/%m/%Y} ({age} ngày trước).' if posted else ''
    if deadline and deadline < now:
        reason = f'[JOB_EXPIRED] Tin đã hết hạn tuyển; hạn nộp {deadline.astimezone(LOCAL_TZ):%d/%m/%Y}.'
        if original: reason += ' '+original
        if issue == 'source_date_too_old': reason += ' Tin đã từ 30 ngày trở lên.'
        return reason
    if issue == 'source_date_too_old':
        return '[JOB_TOO_OLD] '+original+' Tin đã từ 30 ngày trở lên; không nhập tin.'
    if issue == 'missing_source_date':
        return '[MISSING_SOURCE_DATE] Thiếu ngày đăng gốc hợp lệ; chưa xác nhận được tin dưới 30 ngày'
    if issue == 'future_source_date':
        return '[FUTURE_SOURCE_DATE] Ngày đăng gốc ở tương lai; không nhập tin'
    return None


def parse_detail(db, source, url, soup):
    reject_access_wall(soup)
    now = datetime.now(timezone.utc)
    host = (urlparse(url).hostname or '').removeprefix('www.')
    normalize_title = lambda value: re.sub(r'\W+', ' ', normalize_text(value).casefold()).strip()
    headings = {normalize_title(h.get_text(' ',strip=True)) for h in soup.select('h1')}
    node_count, matching_count = 0, 0
    rejections = []
    for script in soup.select('script[type="application/ld+json"]'):
        try: nodes = list(_jsonld_nodes(json.loads(script.get_text())))
        except (ValueError,TypeError): continue
        for node in nodes:
            node_count += 1
            if normalize_title(node.get('title','')) not in headings: continue
            matching_count += 1
            reason = date_rejection(node.get('datePosted'),node.get('validThrough'),now)
            if reason:
                rejections.append(reason)
                continue
            province, address, locations = location_fields(node)
            node = dict(node, url=url)
            job = extract_job(node,url,source)
            if not job or not normalize_text(job.description):
                rejections.append('[MISSING_JOB_CONTENT] Dữ liệu nguồn thiếu tên doanh nghiệp hoặc mô tả công việc')
                continue
            job.province,job.address,job.market = province,address,'vietnam'
            industry = node.get('industry') or node.get('occupationalCategory') or ''
            if isinstance(industry,list): industry = ' '.join(map(str,industry))
            job.industry = classify(job.title, normalize_text(industry))
            if job.industry == 'other' and host in ('hoteljob.vn','vieclamnhamay.vn'):
                job.industry = 'hospitality' if host == 'hoteljob.vn' else 'manufacturing'
            salary = node.get('baseSalary') or {}
            value = salary.get('value') if isinstance(salary,dict) else None
            raw = value.get('value') if isinstance(value,dict) else None
            if isinstance(raw,str) and raw.strip() and not job.salary_min:
                job.salary_display = normalize_text(raw)[:100]
            parts = detail_parts(soup, node.get('description',''), host)
            for key, values in parts.items():
                if values: setattr(job,key,values)
            job.logo_url = resolve_logo(job.company,source.name)
            assign_hash(db,job)
            return job
    if rejections:
        raise ValueError(rejections[0])
    # JobsGO's public "Việc Nhanh" layout may show a complete JD without JSON-LD.
    # Read dates only from this job's hero for diagnosis, never from related jobs.
    hero = soup.select_one('header.gw-detail-hero') if host == 'jobsgo.vn' else None
    if not node_count and hero and hero.select_one('h1') and soup.select_one('.gw-detail-main .gw-detail-section'):
        time_tag = hero.select_one('time[datetime]')
        expiry = re.search(r'Hạn nộp(?: hồ sơ)?\s*:?\s*(\d{1,2}/\d{1,2}/\d{4})',hero.get_text(' ',strip=True),re.I)
        reason = date_rejection(time_tag.get('datetime') if time_tag else None,expiry.group(1) if expiry else None,now)
        if reason: raise ValueError(reason)
        raise ValueError('[MISSING_JOBPOSTING] Trang có JD công khai nhưng thiếu dữ liệu cấu trúc JobPosting để bộ đọc xác minh')
    if node_count and not matching_count:
        raise ValueError('[TITLE_MISMATCH] Tiêu đề dữ liệu JobPosting không khớp tiêu đề trang; cần kiểm tra bộ đọc')
    raise ValueError('[MISSING_JOBPOSTING] Không tìm thấy dữ liệu cấu trúc JobPosting; chưa xác nhận được nội dung tuyển dụng từ bộ đọc')


def listing_links(soup, base, profile):
    reject_access_wall(soup)
    jobs, regions = [], []
    for anchor in soup.select('a[href]'):
        url = canonical_link(base,anchor['href'])
        if not url: continue
        path = unquote(urlparse(url).path)
        if re.fullmatch(profile['job'],path):
            if url not in jobs: jobs.append(url)
        elif re.fullmatch(profile['region'],path):
            label = normalize_text(anchor.get_text(' ',strip=True))
            if len(label) <= 70 and url not in {item[1] for item in regions}: regions.append((label,url))
    if (urlparse(base).hostname or '').removeprefix('www.') in ('hoteljob.vn', 'vieclamnhamay.vn'):
        # These boards put paid/reposted old ads before new openings. Numeric IDs
        # only prioritize discovery; parse_detail still requires original dates.
        jobs.sort(key=lambda url: int(re.search(r'/viec-lam/(\d+)-', url).group(1)), reverse=True)
    return jobs, regions


def collect_vietnam_board(db,source,quota=60):
    host = (urlparse(source.url).hostname or '').removeprefix('www.')
    profile = CATALOG[host]
    first = checked_get(profile['url'])
    jobs, regions = listing_links(BeautifulSoup(first.text,'html.parser'),first.url,profile)
    page_limit = max(1,min(10,int(os.getenv('CRAWL_LIST_PAGES','3'))))
    pages_read = 1
    # 123job publishes province links in a directory. Count this discovery page
    # in the same request budget, reserving room for at least one regional list.
    if profile.get('region_index') and page_limit >= 3 and len(regions) < page_limit - 1:
        pages_read += 1
        try:
            time.sleep(.5)
            index = checked_get(profile['region_index'])
            _, additional = listing_links(BeautifulSoup(index.text,'html.parser'),index.url,profile)
            regions = list(dict.fromkeys(regions + additional))
        except (ValueError, requests.RequestException) as exc:
            add_log(db,source.name,'WARN',f'Không đọc được danh mục địa phương {profile["region_index"]}: {str(exc)[:250]}')
    # Prioritize public province links outside the two dominant cities, then rotate.
    regions = [item for item in regions if not any(x in item[0].casefold() for x in ('hồ chí minh','hà nội','tp hcm'))]
    regions.sort(key=lambda item: item[1])
    cursor = (source.crawl_cursor or 0) % max(1,len(regions))
    selected = [regions[(cursor+i)%len(regions)] for i in range(min(page_limit-pages_read,len(regions)))] if regions else []
    batches = [jobs]
    for label,url in selected:
        pages_read += 1
        try:
            time.sleep(.5)
            response = checked_get(url)
            batch,_ = listing_links(BeautifulSoup(response.text,'html.parser'),response.url,profile)
            batches.append(batch)
        except (ValueError,requests.RequestException) as exc:
            add_log(db,source.name,'WARN',f'Không đọc được danh sách {url}: {str(exc)[:250]}')
    source.crawl_cursor = (cursor+len(selected)) % max(1,len(regions))
    candidates = list(dict.fromkeys(link for row in zip_longest(*batches) for link in row if link))
    add_log(db,source.name,'INFO',f'Nguồn Việt Nam: kiểm tra {pages_read} trang danh sách/danh mục, {len(candidates)} link JD; địa phương bổ sung: '+', '.join(label for label,_ in selected))
    count = 0
    employers = Counter()
    from .crawl_reporting import DateExclusions
    exclusions = DateExclusions()
    seen = set()
    employer_limit = max(1,int(os.getenv('CRAWL_MAX_PER_EMPLOYER','6')))
    for url in candidates[:max(60,quota*4)]:
        try:
            time.sleep(.5)
            response = checked_get(url)
            job = parse_detail(db,source,url,BeautifulSoup(response.text,'html.parser'))
            employer = job.company.casefold().strip()
            if employers[employer] >= employer_limit or job.content_hash in seen: continue
            persist_verified(db,job)
            employers[employer] += 1
            seen.add(job.content_hash)
            count += 1
        except SourceAccessRequired as exc:
            add_log(db,source.name,'WARN',f'Dừng đọc nguồn cần quyền/xác minh: {str(exc)[:250]}')
            break
        except (ValueError,requests.RequestException) as exc:
            if not exclusions.record(exc, url):
                add_log(db,source.name,'WARN',f'Bỏ qua JD {url}: {str(exc)[:250]}')
        if count >= quota: break
    source.total_crawled += count
    exclusions.log(db, source, count)
    add_log(db,source.name,'INFO',f'Đồng bộ {count} tin Việt Nam từ {len(employers)} doanh nghiệp; hạn mức cùng doanh nghiệp {employer_limit}/chu kỳ.')
    return count
