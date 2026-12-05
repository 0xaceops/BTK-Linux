"""FPT's anonymous job API, used by its current public Angular careers site."""
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests
from .crawl_reporting import DateExclusions
from .crawlers import extract_job, normalize_province
from .services import add_log, resolve_logo
from .text_normalization import html_text, normalize_text
from .verified_jobs import checked_get, persist_verified, sections
from .vietnam_sources import assign_hash, date_rejection
from .source_http import SourceAccessRequired

ORIGIN = 'https://career.fpt-software.com'
API = ORIGIN + '/service/api/v1.0/public'
SLUG = r'[a-z0-9]+(?:-[a-z0-9]+)*'


def public_json(path):
    response = checked_get(API + path)
    if urlparse(response.url).hostname != 'career.fpt-software.com':
        raise ValueError('FPT public API chuyển sang tên miền khác; cần kiểm tra nguồn')
    if 'json' not in response.headers.get('Content-Type', '').casefold():
        raise ValueError('FPT public API không trả JSON; cần kiểm tra bộ đọc')
    return response.json()


def read_detail(slug, title=''):
    if not re.fullmatch(SLUG, slug):
        raise ValueError('FPT job slug không hợp lệ')
    data = public_json('/job-postings/slug/' + slug)
    if not isinstance(data, dict) or data.get('slug') != slug:
        raise ValueError('[TITLE_MISMATCH] FPT API không trả đúng bài tuyển dụng')
    normalized = lambda text: re.sub(r'\W+', ' ', normalize_text(text).casefold()).strip()
    if title and normalized(data.get('title', '')) != normalized(title):
        raise ValueError('[TITLE_MISMATCH] Tiêu đề FPT API không khớp bài tuyển dụng')
    if data.get('isActive') is not True:
        raise ValueError('[JOB_EXPIRED] FPT đã đóng tin tuyển dụng')
    reason = date_rejection(data.get('postedDate'), data.get('closingDate'), datetime.now(timezone.utc))
    if reason:
        raise ValueError(reason)
    employer = data.get('employerName')
    if not employer or not data.get('title') or len(html_text(data.get('description'))) < 100:
        raise ValueError('[MISSING_JOB_CONTENT] FPT API thiếu doanh nghiệp hoặc JD đầy đủ')
    return data


def parse_job(db, source, data, locations):
    ids = {str(value) for value in data.get('locationsId') or []}
    addresses = []
    for location in locations:
        if str(location.get('id')) not in ids:
            continue
        if normalize_text(location.get('country')).casefold() not in ('viet nam', 'vietnam', 'việt nam', 'vn'):
            continue
        name = normalize_text(location.get('name'))
        # Preserve city names from the source; use province labels for the filter.
        province = {'quy nhon': 'Bình Định', 'nha trang': 'Khánh Hòa', 'hue': 'Huế'}.get(name.casefold(), normalize_province(name))
        addresses.append({'address': {'addressCountry': 'VN', 'addressLocality': province, 'streetAddress': name}})
    if not addresses:
        raise ValueError('FPT: chưa xác định được địa điểm Việt Nam từ nguồn gốc')
    url = ORIGIN + '/jobs/' + data['slug']
    node = {'title': data['title'], 'description': data['description'], 'datePosted': data['postedDate'],
            'hiringOrganization': {'name': data['employerName']}, 'jobLocation': addresses, 'url': url,
            'industry': data.get('specialismName') or ''}
    job = extract_job(node, url, source)
    job.address = '; '.join(address['address']['streetAddress'] for address in addresses)
    job.market = 'vietnam'
    parts = sections(data['description'], initial='responsibilities')
    for key, values in parts.items():
        setattr(job, key, values)
    if data.get('offeredSalaryName'):
        job.salary_display = normalize_text(data['offeredSalaryName'])[:100]
    job.logo_url = resolve_logo(job.company, source.name)
    assign_hash(db, job)
    return job


def collect_fpt(db, source, quota=60):
    locations = public_json('/locations')
    if not isinstance(locations, list) or not all(isinstance(item, dict) for item in locations):
        raise ValueError('FPT public API đổi cấu trúc địa điểm; cần kiểm tra bộ đọc')
    pages = max(1, min(10, int(os.getenv('CRAWL_LIST_PAGES', '3'))))
    count, checked = 0, 0
    exclusions = DateExclusions()
    seen = set()
    employers = Counter()
    employer_limit = max(1, int(os.getenv('CRAWL_MAX_PER_EMPLOYER', '6')))
    for page in range(pages):
        payload = public_json(f'/job-postings?page={page}&size=20')
        if not isinstance(payload, dict) or not isinstance(payload.get('content'), list):
            raise ValueError('FPT public API đổi cấu trúc danh sách; cần kiểm tra bộ đọc')
        for item in payload['content']:
            slug = item.get('slug', '')
            if slug in seen:
                continue
            seen.add(slug)
            url = ORIGIN + '/jobs/' + slug
            checked += 1
            try:
                reason = date_rejection(item.get('postedDate'), item.get('closingDate'), datetime.now(timezone.utc))
                if reason:
                    raise ValueError(reason)
                time.sleep(.5)
                data = read_detail(slug, item.get('title', ''))
                job = parse_job(db, source, data, locations)
                employer = job.company.casefold().strip()
                if employers[employer] >= employer_limit:
                    continue
                persist_verified(db, job)
                employers[employer] += 1
                count += 1
            except SourceAccessRequired:
                raise
            except (ValueError, requests.RequestException) as exc:
                if not exclusions.record(exc, url):
                    add_log(db, source.name, 'WARN', f'Bỏ qua JD {url}: {str(exc)[:250]}')
            if count >= quota:
                break
        if count >= quota or payload.get('last') is True or not payload['content']:
            break
        time.sleep(.5)
    source.total_crawled += count
    exclusions.log(db, source, count)
    add_log(db, source.name, 'INFO', f'FPT public API: kiểm tra {checked} tin, đồng bộ {count} tin Việt Nam dưới 30 ngày.')
    return count
