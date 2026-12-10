"""Public job collector. Does not request robots.txt; validates jobs before storing."""
import hashlib
import ipaddress
import json
import re
import socket
import time
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
from sqlalchemy import select
from .models import Job, Source, AuditLog
from .services import add_log, snapshot

USER_AGENT = "A6CareerHubBot/1.0 (educational aggregator; contact site administrator)"
ALLOWED_TYPES = {"job_board", "linkedin", "facebook_group", "career_site"}
SKILLS = ["Python", "Linux", "Docker", "AWS", "SQL", "Excel", "Marketing", "React", "Java", "AI Training", "RLHF", "NLP", "Kubernetes", "Burp Suite", "OWASP", "SIEM", "PLC", "SCADA"]


def safe_public_url(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
        return False
    try:
        addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
        return bool(addresses) and all(ipaddress.ip_address(x[4][0]).is_global for x in addresses)
    except (OSError, ValueError):
        return False


def clean(value):
    from .text_normalization import html_text
    return html_text(value)


def normalize_province(value):
    name = clean(value).strip()
    aliases = {"hanoi": "Hà Nội", "ha noi": "Hà Nội", "ho chi minh": "TP. Hồ Chí Minh",
               "hồ chí minh": "TP. Hồ Chí Minh", "hcmc": "TP. Hồ Chí Minh",
               "da nang": "Đà Nẵng", "đà nẵng": "Đà Nẵng", "can tho": "Cần Thơ",
               "hai phong": "Hải Phòng"}
    return aliases.get(name.casefold(), name)[:100] or "Toàn quốc / Remote"


def province_from_address(address):
    if not isinstance(address, dict):
        return 'Chưa xác định'
    # CareerViet uses addressRegion for districts and addressLocality for cities.
    for field in ('addressLocality', 'addressRegion'):
        value = clean(address.get(field)).strip()
        if value.casefold() in ('not available', 'n/a', 'none', 'null', 'vietnam', 'viet nam', 'việt nam'):
            continue
        if value and not re.match(r'^(quận|huyện|phường|xã|thị xã)\b', value, re.I):
            return normalize_province(value)
    return 'Chưa xác định'


def normalize_salary(salary):
    if not isinstance(salary, dict):
        return None, None, "Thỏa thuận"
    value = salary.get("value") or {}
    if not isinstance(value, dict):
        value = {"value": value}
    try:
        minimum = float(value.get("minValue") or value.get("value"))
        maximum = float(value.get("maxValue") or minimum)
    except (TypeError, ValueError):
        return None, None, "Thỏa thuận"
    currency = str(salary.get("currency") or "").upper()
    unit = str(value.get("unitText") or "").upper()
    if currency == "VND" and unit in ("MONTH", "MON", "THÁNG", ""):
        lo, hi = round(minimum / 1_000_000), round(maximum / 1_000_000)
        return lo, hi, f"{lo} - {hi} Triệu/tháng"
    if currency == "USD" and unit in ("HOUR", "HR", "GIỜ"):
        return round(minimum), round(maximum), f"${minimum:g} - ${maximum:g} / Giờ"
    return None, None, f"{minimum:g} - {maximum:g} {currency}/{unit}"[:100]


def risk_score(text):
    t = text.casefold()
    score = 0
    for pattern, points in (("nạp tiền", 55), ("đặt cọc", 55), ("tiền cọc", 55), ("phí tuyển dụng", 50), ("telegram", 25), ("zalo", 10), ("gõ captcha", 35), ("làm nhiệm vụ", 35), ("1 triệu/ngày", 30)):
        if pattern in t:
            score += points
    return min(100, score)


def _jsonld_nodes(data):
    if isinstance(data, list):
        for item in data:
            yield from _jsonld_nodes(item)
    elif isinstance(data, dict):
        types = data.get("@type") or []
        if "JobPosting" in ([types] if isinstance(types, str) else types):
            yield data
        for key in ("@graph", "mainEntity", "itemListElement", "item"):
            if key in data:
                yield from _jsonld_nodes(data[key])


def extract_job(node, page_url, source):
    title = clean(node.get("title"))[:255]
    org = node.get("hiringOrganization") or {}
    company = clean(org.get("name") if isinstance(org, dict) else org)[:255]
    if not title or not company:
        return None
    desc = clean(node.get("description"))
    location = node.get("jobLocation") or {}
    if isinstance(location, list):
        location = location[0] if location else {}
    address = location.get("address", {}) if isinstance(location, dict) else {}
    if isinstance(address, str):
        address = {"streetAddress": address}
    province = province_from_address(address)
    remote = "TELECOMMUTE" in str(node.get("jobLocationType", "")).upper()
    salary_min, salary_max, salary_display = normalize_salary(node.get("baseSalary"))
    text = title + " " + desc
    score = risk_score(text)
    apply_url = node.get("url") or page_url
    if not isinstance(apply_url, str) or not safe_public_url(apply_url):
        apply_url = page_url
    digest = hashlib.md5((title.casefold().strip() + "|" + company.casefold().strip()).encode()).hexdigest()
    from .verified_jobs import sections
    from .job_dates import parse_source_date
    parts = sections(node.get('description', ''))
    from .industries import classify, market_scope
    for key, field in [('responsibilities','responsibilities'),('requirements','qualifications'),('benefits','jobBenefits')]:
        if not parts[key] and node.get(field):
            parts[key] = [clean(node[field])]
    job = Job(title=title, company=company, province="Toàn quốc / Remote" if remote else province,
               address=clean(address.get("streetAddress")) if isinstance(address, dict) else "", industry=classify(title, clean(node.get('industry'))), sub_industry="",
               salary_min=salary_min, salary_max=salary_max, salary_display=salary_display, level="unspecified", job_type="remote" if remote else "fulltime",
               source=source.name, source_url=page_url, apply_url=apply_url,
               skills=[s for s in SKILLS if s.casefold() in text.casefold()], description=desc,
               **parts, published_at=parse_source_date(node.get('datePosted')), content_hash=digest, risk_score=score, is_flagged=score > 70)
    country = address.get('addressCountry', '') if isinstance(address, dict) else ''
    if isinstance(country, dict): country = country.get('name', '')
    job.market = market_scope(job, country)
    return job


def crawl_source(db, source, quota=60, force=False):
    from .local_time import as_utc
    from .source_health import update_health
    started = datetime.now(timezone.utc)
    if not force and source.next_retry_at and as_utc(source.next_retry_at) > started:
        return 0
    previous = source.last_crawled_at
    count = 0
    try:
        count = _crawl_source(db, source, quota)
    except Exception as exc:
        add_log(db, source.name, 'ERROR', f'Lỗi xử lý {type(exc).__name__}: {str(exc)[:300]}')
        from sqlalchemy import func
        count = db.scalar(select(func.count(Job.id)).where(Job.source == source.name, Job.last_verified_at >= started)) or 0
    db.flush()
    messages = db.scalars(select(AuditLog.msg).where(AuditLog.source == source.name, AuditLog.time >= started, AuditLog.level.in_(['WARN','ERROR']))).all()
    if not count: source.last_crawled_at = previous
    update_health(source, messages, count, started)
    return count


def _crawl_source(db, source, quota=60):
    hostname = (urlparse(source.url).hostname or "").removeprefix("www.")
    from .international_sources import CATALOG as INTERNATIONAL, collect_international
    if hostname in INTERNATIONAL:
        return collect_international(db, source, quota)
    if hostname=='app.usebraintrust.com':
        from .company_sources import collect_braintrust
        return collect_braintrust(db,source,quota)
    if hostname=='careers.shopee.vn':
        from .company_sources import check_shopee
        return check_shopee(db,source,quota)
    if hostname in ('fptsoftware.com', 'career.fpt-software.com'):
        from .fpt_source import collect_fpt
        return collect_fpt(db, source, quota)
    from .vietnam_sources import CATALOG, collect_vietnam_board
    if hostname in CATALOG:
        return collect_vietnam_board(db, source, quota)
    if hostname == 'dataannotation.tech':
        from .live_collectors import collect_from_dataannotation
        count = collect_from_dataannotation(db,source,quota)
        source.total_crawled += count
        source.last_crawled_at = datetime.now(timezone.utc)
        add_log(db,source.name,'INFO',f'Đã nhập {count} vai trò tuyển dụng từ trang nghề nghiệp công khai DataAnnotation')
        return count
    if hostname == 'arbeitnow.com':
        from .live_collectors import collect_from_arbeitnow
        count = collect_from_arbeitnow(db,source,quota)
        source.total_crawled += count
        source.last_crawled_at = datetime.now(timezone.utc)
        add_log(db,source.name,'INFO',f'Đã nhập {count} tin từ Arbeitnow API')
        return count
    if hostname == "remotive.com":
        from .live_collectors import collect_from_remotive
        count = collect_from_remotive(db, source, quota)
        source.total_crawled += count
        source.last_crawled_at = datetime.now(timezone.utc)
        add_log(db, source.name, "INFO", f"Đã cào {count} tin từ Remotive API")
        return count
    if hostname == "remoteok.com":
        from .live_collectors import collect_from_remoteok
        count = collect_from_remoteok(db, source, quota)
        source.total_crawled += count
        source.last_crawled_at = datetime.now(timezone.utc)
        add_log(db, source.name, "INFO", f"Đã cào {count} tin từ RemoteOK API")
        return count
    if hostname in ("careerviet.vn", "itviec.com"):
        from .live_collectors import collect_from_careerviet
        count = collect_from_careerviet(db, source, quota)
        source.total_crawled += count
        source.last_crawled_at = datetime.now(timezone.utc)
        add_log(db, source.name, "INFO", f"Đã đồng bộ {count} tin từ {hostname}")
        return count

    from .verified_jobs import checked_get, persist_verified, detail_sections, sections
    from .source_http import explain_error
    from .job_dates import parse_source_date
    from .services import resolve_logo
    session = requests.Session()
    count = 0
    checked = 0
    try:
        entry = 'https://tuyendung.viettel.vn/recruitment-information/search' if hostname == 'tuyendung.viettel.vn' else source.url
        response = checked_get(entry, session=session)
        if 'text/html' not in response.headers.get('Content-Type', '').lower():
            add_log(db, source.name, 'WARN', 'Nguồn không phải HTML; cần bộ đọc API phù hợp')
            return 0
        final_url = getattr(response, 'url', None) or source.url
        host = urlparse(final_url).hostname
        root = BeautifulSoup(response.text, 'html.parser')
        if source.type == 'facebook_group' and not root.select('a[href*="/posts/"],a[href*="/permalink/"]'):
            add_log(db, source.name, 'WARN', 'NEEDS_SOURCE_ACCESS: phản hồi công khai không chứa feed bài đăng; HTTP 200/đoạn xem trước không xác nhận quyền đọc JD đầy đủ. Cần dữ liệu xuất được phép sử dụng hoặc nguồn tuyển dụng công khai của doanh nghiệp.')
            return 0
        pending = [final_url]
        pages = {final_url: response}
        seen = set()
        while pending and checked < 16 and count < quota:
            page_url = pending.pop(0)
            if page_url in seen:
                continue
            seen.add(page_url)
            checked += 1
            try:
                page = pages.pop(page_url, None) or checked_get(page_url, session=session)
                soup = BeautifulSoup(page.text, 'html.parser')
                # Follow only links actually found on this public source.
                for anchor in soup.select('a[href]'):
                    link = urljoin(getattr(page, 'url', None) or page_url, anchor['href']).split('#')[0]
                    target = urlparse(link)
                    if host == 'tuyendung.viettel.vn' and not re.fullmatch(r'/recruitment-information/detail/\d+/?', target.path):
                        continue
                    if target.hostname == host and link not in seen and link not in pending and re.search(r'(job|viec-lam|tuyen|career|position|vacanc|recruitment|/posts/|/permalink/)', target.path, re.I):
                        pending.append(link)
                for script in soup.select('script[type="application/ld+json"]'):
                    try:
                        nodes = list(_jsonld_nodes(json.loads(script.string or script.get_text())))
                    except (ValueError, TypeError):
                        continue
                    for node in nodes:
                        deadline = parse_source_date(node.get('validThrough'))
                        if deadline and deadline < datetime.now(timezone.utc):
                            continue
                        job = extract_job(node, page_url, source)
                        if not job or not job.description.strip():
                            continue
                        parts = detail_sections(soup, node.get('description', ''), final_url)
                        if host == 'tuyendung.viettel.vn':
                            content = soup.select_one('.change-tab-component-top')
                            if content:
                                parts = sections(str(content))
                        for key, values in parts.items():
                            if values: setattr(job, key, values)
                        job.logo_url = resolve_logo(job.company, source.name)
                        persist_verified(db, job)
                        count += 1
                        if count >= quota: break
                    if count >= quota: break
            except (ValueError, requests.RequestException) as exc:
                add_log(db, source.name, 'WARN', f'{page_url}: {explain_error(exc)}')
            if pending and count < quota:
                time.sleep(0.5)
        add_log(db, source.name, 'INFO' if count else 'WARN', f'Đã kiểm tra {checked} trang; đồng bộ {count} tin JobPosting. ' + ('' if count else 'Không tìm thấy JD công khai hợp lệ; có thể là trang giới thiệu, cần JavaScript hoặc bài đã hết hạn.'))
        return count
    except (ValueError, requests.RequestException) as exc:
        add_log(db, source.name, 'ERROR', explain_error(exc))
        return 0
    finally:
        source.total_crawled += count
        source.last_crawled_at = datetime.now(timezone.utc)
        session.close()


def crawl_cycle(db, quota_per_type=None, progress=None, quota_per_source=None):
    import os
    from .job_freshness import deactivate_ineligible
    removed = deactivate_ineligible(db)
    if removed:
        add_log(db, 'Ngày đăng gốc', 'INFO', f'Ẩn {len(removed)} tin không đáp ứng giới hạn dưới 30 ngày.')
    db.commit()
    from .source_health import source_key, unique_sources
    quota = max(1, min(500, quota_per_source or quota_per_type or int(os.getenv('CRAWL_JOBS_PER_SOURCE', '60'))))
    sources = db.scalars(select(Source).where(Source.status == "active").order_by(Source.last_crawled_at.asc().nullsfirst(), Source.id)).all()
    sources = unique_sources(sources)
    totals = {}
    processed = 0
    seen = set()
    for source in sources:
        if source_key(source.url) in seen:
            continue
        seen.add(source_key(source.url))
        if progress:
            progress(source=source.name, processed=processed, source_count=len(sources), totals=totals)
        try:
            with db.begin_nested():
                added = crawl_source(db, source, quota)
            db.commit()
            totals[source.type] = totals.get(source.type, 0) + added
        except Exception as exc:
            add_log(db, source.name, 'ERROR', f'Nguồn gặp lỗi xử lý {type(exc).__name__}: {str(exc)[:250]}')
            db.commit()
        processed += 1
    snapshot(db)
    db.commit()
    return totals
