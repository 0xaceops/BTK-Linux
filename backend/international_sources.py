"""Public international feeds; keep source dates, restrictions and verified links."""
import hashlib
import os
import time
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, urlparse

import requests
from defusedxml import ElementTree

from .industries import classify
from .job_freshness import publication_issue
from .models import Job, Source
from .services import add_log, resolve_logo
from .text_normalization import html_text
from .verified_jobs import checked_get, persist_verified, sections

CATALOG = {
    'remotive.com': ('Remotive - Quốc tế', 'https://remotive.com/api/remote-jobs'),
    'remoteok.com': ('Remote OK - Quốc tế', 'https://remoteok.com/api'),
    'arbeitnow.com': ('Arbeitnow - Châu Âu', 'https://www.arbeitnow.com/api/job-board-api'),
    'jobicy.com': ('Jobicy - Quốc tế', 'https://jobicy.com/api/jobs?count=50'),
    'weworkremotely.com': ('We Work Remotely - Quốc tế', 'https://weworkremotely.com/remote-jobs.rss'),
}


def seed_international_sources(db):
    from sqlalchemy import select
    existing = {(urlparse(s.url).hostname or '').removeprefix('www.') for s in db.scalars(select(Source))}
    for host, (name, url) in CATALOG.items():
        if host not in existing:
            db.add(Source(name=name, url=url, type='job_board', status='active', total_crawled=0))


def source_date(value):
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
            return datetime.fromtimestamp(float(value), timezone.utc)
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError, OverflowError, OSError):
        try:
            stamp = parsedate_to_datetime(str(value))
        except (TypeError, ValueError, OverflowError):
            return None
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp


def make_job(source, item):
    title, company = html_text(item.get('title')), html_text(item.get('company'))
    body, url = item.get('description') or '', item.get('url') or ''
    host = (urlparse(source.url).hostname or '').removeprefix('www.')
    parsed = urlparse(url)
    if (not title or not company or len(html_text(body)) < 100 or parsed.scheme != 'https'
            or parsed.username or parsed.password or parsed.port not in (None, 443)
            or (parsed.hostname or '').removeprefix('www.') != host or parsed.path in ('', '/')):
        raise ValueError('[INVALID_FEED_JOB] Thiếu tiêu đề, doanh nghiệp, JD hoặc link chi tiết hợp lệ')
    published = source_date(item.get('published'))
    issue = publication_issue(published)
    if issue:
        raise ValueError({'source_date_too_old':'[JOB_TOO_OLD] Tin đã từ 30 ngày trở lên',
                          'future_source_date':'[FUTURE_SOURCE_DATE] Ngày đăng gốc ở tương lai',
                          'missing_source_date':'[MISSING_SOURCE_DATE] Thiếu ngày đăng gốc'}[issue])
    expiry = source_date(item.get('expiry'))
    if item.get('expiry') and expiry is None:
        raise ValueError('[INVALID_DEADLINE] Không đọc được hạn tuyển từ nguồn')
    if expiry and expiry < datetime.now(timezone.utc):
        raise ValueError('[JOB_EXPIRED] Tin đã hết hạn tuyển')
    parts = sections(body, initial='responsibilities')
    # Distinguish different locations/roles, but coalesce the same provider URL.
    identity = f'{host}{parsed.path.rstrip("/")}'
    digest = hashlib.md5(identity.encode()).hexdigest()
    from .crawlers import risk_score
    risk = risk_score(title+' '+html_text(body))
    return Job(title=title[:255], company=company[:255], source=source.name,
               source_url=url, apply_url=url, description=html_text(body), **parts,
               published_at=published, market='international',
               province='Quốc tế / Remote' if item.get('remote') else 'Quốc tế',
               address=html_text(item.get('location'))[:2000],
               industry=classify(title, str(item.get('category') or '')), sub_industry='',
               job_type='remote' if item.get('remote') else 'unspecified', level='unspecified',
               salary_display=html_text(item.get('salary'))[:100] or 'Thỏa thuận',
               skills=[html_text(t) for t in item.get('tags', []) if isinstance(t, str)][:40],
               logo_url=resolve_logo(company, source.name), content_hash=digest,
               risk_score=risk, is_flagged=risk > 70, is_active=True, is_demo=False)


def salary(item, prefix='salary_'):
    field = lambda name: item.get(prefix + (name.title() if prefix == 'salary' else name))
    lo, hi = field('min'), field('max')
    if not lo and not hi:
        return ''
    currency = field('currency') or ('USD' if prefix == 'salary_' else '')
    period = field('period') or ''
    return f'{lo or hi} - {hi or lo} {currency}{" / " + period if period else ""}'.strip()


def json_items(host, payload):
    if host == 'remoteok.com':
        if not isinstance(payload, list): raise ValueError('Remote OK API không trả danh sách')
        rows = payload
    else:
        key = 'data' if host == 'arbeitnow.com' else 'jobs'
        if not isinstance(payload, dict) or not isinstance(payload.get(key), list):
            raise ValueError('API đổi cấu trúc danh sách tuyển dụng')
        rows = payload[key]
    for row in rows:
        if not isinstance(row, dict): continue
        if host == 'remoteok.com':
            if not row.get('position'): continue  # API attribution header, not a job.
            yield dict(title=row.get('position'), company=row.get('company'), url=row.get('url'),
                       description=row.get('description'), published=row.get('date'), remote=True,
                       location=row.get('location'), tags=row.get('tags') or [], salary=salary(row))
        elif host == 'remotive.com':
            yield dict(title=row.get('title'), company=row.get('company_name'), url=row.get('url'),
                       description=row.get('description'), published=row.get('publication_date'), remote=True,
                       location=row.get('candidate_required_location'), category=row.get('category'),
                       tags=row.get('tags') or [], salary=row.get('salary'))
        elif host == 'arbeitnow.com':
            yield dict(title=row.get('title'), company=row.get('company_name'), url=row.get('url'),
                       description=row.get('description'), published=row.get('created_at'), remote=row.get('remote') is True,
                       location=row.get('location'), tags=row.get('tags') or [], category=' '.join(row.get('tags') or []))
        else:
            yield dict(title=row.get('jobTitle'), company=row.get('companyName'), url=row.get('url'),
                       description=row.get('jobDescription'), published=row.get('pubDate'), expiry=row.get('expiryDate'),
                       remote=True, location=row.get('jobGeo'), category=' '.join(row.get('jobIndustry') or []),
                       salary=salary(row, 'salary'))


def rss_items(content):
    root = ElementTree.fromstring(content, forbid_dtd=True)
    if root.tag != 'rss' or root.find('channel') is None:
        raise ValueError('We Work Remotely không trả RSS hợp lệ')
    for row in root.findall('./channel/item')[:500]:
        label = row.findtext('title', '')
        company, separator, title = label.partition(': ')
        if not separator: continue
        yield dict(title=title, company=company, description=row.findtext('description'),
                   url=row.findtext('link') or row.findtext('guid'), published=row.findtext('pubDate'),
                   expiry=row.findtext('expires_at'), category=row.findtext('category'), remote=True,
                   location=row.findtext('region') or row.findtext('country') or '')


def collect_international(db, source, quota=60):
    host = (urlparse(source.url).hostname or '').removeprefix('www.')
    if host not in CATALOG: raise ValueError('Nguồn quốc tế chưa được hỗ trợ')
    if quota <= 0: return 0
    endpoint = CATALOG[host][1]
    pages = max(1, min(5, int(os.getenv('CRAWL_LIST_PAGES', '3')))) if host == 'jobicy.com' else 1
    employers, exclusions, seen = Counter(), Counter(), set()
    employer_limit = max(1, int(os.getenv('CRAWL_MAX_PER_EMPLOYER', '6')))
    count, checked = 0, 0
    from sqlalchemy import select
    identity = lambda url: ((urlparse(url).hostname or '').removeprefix('www.'), urlparse(url).path.rstrip('/'))
    saved = {identity(j.apply_url):j.content_hash for j in db.scalars(select(Job))}
    for page in range(pages):
        response = checked_get(endpoint)
        if host == 'weworkremotely.com':
            rows, payload = rss_items(response.content), {}
        else:
            payload = response.json()
            rows = json_items(host, payload)
        for item in rows:
            url = item.get('url')
            if not url or url in seen: continue
            seen.add(url)
            checked += 1
            try:
                job = make_job(source, item)
                employer = job.company.casefold().strip()
                if employers[employer] >= employer_limit: continue
                # Reuse the old title/company hash for an already-saved URL.
                # Otherwise enabling this reader would duplicate legacy imports.
                job.content_hash = saved.get(identity(job.apply_url), job.content_hash)
                persist_verified(db, job)
                saved[identity(job.apply_url)] = job.content_hash
                employers[employer] += 1
                count += 1
            except (ValueError, requests.RequestException) as exc:
                label = str(exc)
                code = next((c for c in ('JOB_TOO_OLD','JOB_EXPIRED','MISSING_SOURCE_DATE','FUTURE_SOURCE_DATE') if f'[{c}]' in label), None)
                if code: exclusions[code] += 1
                else: add_log(db, source.name, 'WARN', f'Bỏ qua JD {url}: {label[:250]}')
            if count >= quota: break
            time.sleep(.3)
        cursor = payload.get('nextCursor') if isinstance(payload, dict) else None
        if count >= quota or not cursor: break
        # Cursor is opaque data, never a URL supplied by the feed.
        endpoint = CATALOG[host][1] + '&' + urlencode({'cursor':str(cursor)[:4096]})
        time.sleep(1)
    for code, amount in exclusions.items():
        add_log(db, source.name, 'INFO' if count else 'WARN',
                f'[{code}] Bộ lọc ngày loại {amount} tin; giữ giới hạn ngày đăng gốc dưới 30 ngày.')
    source.total_crawled += count
    add_log(db, source.name, 'INFO', f'Đồng bộ {count} tin quốc tế từ {len(employers)} doanh nghiệp; kiểm tra {checked} tin trong API/RSS công khai.')
    return count
