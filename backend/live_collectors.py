import hashlib
import json
import re
import time
from datetime import datetime, timezone
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from sqlalchemy import select
from .models import Job
from .services import add_log, resolve_logo
from .verified_jobs import checked_get, persist_verified, sections, detail_sections
from .industries import classify


def text(html):
    from .text_normalization import html_text
    return html_text(html)


def make_hash(title, company):
    return hashlib.md5(f'{title.strip().casefold()}|{company.strip().casefold()}'.encode()).hexdigest()


def api_job(item, source, remoteok=False):
    from .job_dates import parse_source_date
    title = item.get('position' if remoteok else 'title') or ''
    company = item.get('company' if remoteok else 'company_name') or ''
    if not title or not company or not item.get('url') or not item.get('description'):
        return None
    html = item['description']
    salary = item.get('salary') or ''
    if remoteok and item.get('salary_min') and item.get('salary_max'):
        salary = f"${item['salary_min']:,} - ${item['salary_max']:,} / year"
    job = Job(title=title[:255], company=company[:255], logo_url=resolve_logo(company, source.name),
              province='Toàn quốc / Remote', address=str(item.get('location' if remoteok else 'candidate_required_location') or ''),
              industry=classify(title, str(item.get('category') or ' '.join(item.get('tags') or []))), sub_industry='', salary_display=salary[:100] or 'Thỏa thuận',
              level='unspecified', job_type='remote', source=source.name, source_url=item['url'], apply_url=item['url'],
              skills=[str(t) for t in item.get('tags', [])], description=text(html),
              **sections(html), published_at=parse_source_date(item.get('date' if remoteok else 'publication_date')),
              content_hash=make_hash(title, company), risk_score=0, is_flagged=False, is_active=True, is_demo=False)
    if re.search(r'ai train|rlhf|annotation|gán nhãn', title, re.I):
        job.sub_industry = 'ai_training'
    return job


def collect_api(db, source, quota, remoteok=False):
    endpoint = 'https://remoteok.com/api' if remoteok else 'https://remotive.com/api/remote-jobs'
    count = 0
    try:
        data = checked_get(endpoint).json()
        items = data if remoteok else data.get('jobs', [])
        seen = set()
        existing_hashes = set(db.scalars(select(Job.content_hash)).all())
        for item in items:
            url = item.get('url')
            if not url or url in seen:
                continue
            seen.add(url)
            title = str(item.get('position' if remoteok else 'title', ''))
            company = str(item.get('company' if remoteok else 'company_name', ''))
            if not title or not company:
                continue
            h = make_hash(title, company)
            job = api_job(item, source, remoteok)
            if not job:
                continue
            try:
                persist_verified(db, job)
                existing_hashes.add(h)
                count += 1
            except (ValueError, __import__('requests').RequestException) as exc:
                add_log(db, source.name, 'WARN', f'Skip {job.apply_url}: {exc}')
            if count >= quota:
                break
    except (ValueError, __import__('requests').RequestException) as exc:
        add_log(db, source.name, 'ERROR', str(exc))
    return count


def collect_from_remotive(db, source, quota=5):
    return collect_api(db, source, quota)


def collect_from_remoteok(db, source, quota=5):
    return collect_api(db, source, quota, True)


def collect_html(db, source, quota=5):
    from .crawlers import _jsonld_nodes, extract_job
    count = 0
    try:
        response = checked_get('https://careerviet.vn/viec-lam/tat-ca-viec-lam-vi.html' if 'careerviet.vn' in source.url else source.url)
        soup = BeautifulSoup(response.text, 'html.parser')
        pattern = r'/vi/tim-viec-lam/.+\.[A-Za-z0-9]+\.html' if 'careerviet.vn' in source.url else r'/it-jobs/.+-\d+'
        links = list(dict.fromkeys(urljoin(source.url, a['href']) for a in soup.select('a[href]') if re.search(pattern, a['href'])))
        batches = [links]
        existing_urls = set(db.scalars(select(Job.apply_url)).all())
        existing_hashes = set(db.scalars(select(Job.content_hash)).all())
        # Read all-occupation listing and only follow pagination actually linked by the source.
        import os
        from urllib.parse import urlparse
        page_limit = max(1, min(20, int(os.getenv('CRAWL_LIST_PAGES', '3'))))
        visited = {response.url}
        pending = []
        def discover_pages(document, base):
            for anchor in document.select('a[rel="next"],.pagination a[href],.pagination-page a[href],.main-pagination a[href]'):
                target = urljoin(base, anchor.get('href', ''))
                if urlparse(target).hostname == urlparse(base).hostname and target not in visited and target not in pending and target != base:
                    pending.append(target)
        discover_pages(soup, response.url)
        if not pending and 'careerviet.vn' in source.url:
            categories = list(dict.fromkeys(urljoin(response.url, a['href']) for a in soup.select('a[href]') if re.search(r'-c\d+-vi\.html', a['href'])))
            if categories:
                cursor = (source.crawl_cursor or 0) % len(categories)
                selected = [categories[(cursor+i) % len(categories)] for i in range(min(page_limit-1,len(categories)))]
                pending.extend(selected)
                source.crawl_cursor = (cursor + len(selected)) % len(categories)
                add_log(db, source.name, 'INFO', f'Phân trang dùng JavaScript; đọc luân phiên danh mục được nguồn liên kết ({len(categories)} danh mục phát hiện), chưa khẳng định đã đọc hết trang.')
        for _ in range(page_limit - 1):
            if not pending: break
            page_url = pending.pop(0); visited.add(page_url)
            listing = checked_get(page_url)
            document = BeautifulSoup(listing.text, 'html.parser')
            batches.append(list(dict.fromkeys(urljoin(page_url, a['href']) for a in document.select('a[href]') if re.search(pattern, a['href']))))
            discover_pages(document, page_url)
            time.sleep(.5)
        from itertools import zip_longest
        links = list(dict.fromkeys(link for group in zip_longest(*batches) for link in group if link))
        add_log(db, source.name, 'INFO', f'Đã đọc {len(visited)} trang danh sách đa ngành, tìm thấy {len(links)} liên kết; giới hạn đồng bộ {quota} tin/nguồn.')
        for link in links[:max(60, quota * 3)]:
            time.sleep(1)
            try:
                page = checked_get(link)
                detail = BeautifulSoup(page.text, 'html.parser')
                nodes = []
                for script in detail.select('script[type="application/ld+json"]'):
                    try:
                        nodes.extend(_jsonld_nodes(json.loads(script.string or script.get_text())))
                    except (ValueError, TypeError):
                        continue
                for node in nodes:
                    deadline = node.get('validThrough')
                    if deadline:
                        try:
                            from .job_dates import parse_source_date
                            if parse_source_date(deadline) and parse_source_date(deadline) < datetime.now(timezone.utc):
                                continue
                        except ValueError:
                            continue
                    node['url'] = link
                    job = extract_job(node, link, source)
                    if not job:
                        continue
                    parts = detail_sections(detail, node.get('description', ''), source.url)
                    if not parts['benefits'] and node.get('jobBenefits'):
                        parts['benefits'] = [text(node['jobBenefits'])]
                    for key,value in parts.items(): setattr(job,key,value)
                    job.description = text(node.get('description'))
                    original_industry=text(node.get('industry')).casefold()
                    from .industries import classify
                    job.industry = classify(job.title, original_industry)
                    raw_skills=node.get('skills')
                    if isinstance(raw_skills,list):job.skills=[text(s) for s in raw_skills]
                    job.logo_url = resolve_logo(job.company, source.name)
                    persist_verified(db, job)
                    existing_hashes.add(job.content_hash)
                    existing_urls.add(link)
                    count += 1
                    break
            except (ValueError, __import__('requests').RequestException) as exc:
                add_log(db, source.name, 'WARN', f'Skip {link}: {exc}')
            if count >= quota: break
    except (ValueError, __import__('requests').RequestException) as exc:
        add_log(db, source.name, 'ERROR', str(exc))
    return count


collect_from_careerviet = collect_html
collect_from_itviec = collect_html


def collect_from_arbeitnow(db, source, quota=5):
    """Use the provider's public job-board feed, not a homepage HTML scraper."""
    import html
    from .job_dates import parse_source_date
    count = 0
    existing = set(db.scalars(select(Job.content_hash)).all())
    try:
        data = checked_get('https://www.arbeitnow.com/api/job-board-api').json()
        for item in data.get('data', []):
            if not all(item.get(k) for k in ('title','company_name','description','url')):
                continue
            digest = make_hash(item['title'], item['company_name'])
            body = html.unescape(item['description'])
            parts = sections(body)
            published = None
            try: published = datetime.fromtimestamp(int(item['created_at']), timezone.utc)
            except (ValueError, TypeError, KeyError, OverflowError): pass
            job = Job(title=item['title'][:255],company=item['company_name'][:255],
                      logo_url=resolve_logo(item['company_name'],source.name),
                      province='Toàn quốc / Remote' if item.get('remote') else 'Quốc tế',
                      address=item.get('location') or '',industry='it' if re.search(r'engineer|developer|software|data|devops',item['title'],re.I) else 'other',sub_industry='',
                      salary_display='Thỏa thuận',level='unspecified',
                      job_type='remote' if item.get('remote') else 'unspecified',
                      source=source.name,source_url=item['url'],apply_url=item['url'],
                      skills=item.get('tags') or [],description=text(body),**parts,
                      published_at=published,content_hash=digest,risk_score=0,is_flagged=False,is_demo=False)
            try:
                persist_verified(db,job)
                existing.add(digest);count += 1
            except (ValueError,__import__('requests').RequestException) as exc:
                add_log(db,source.name,'WARN',f"Bỏ qua {item['url']}: {exc}")
            if count >= quota: break
    except (ValueError,__import__('requests').RequestException) as exc:
        add_log(db,source.name,'WARN',str(exc))
    return count


def collect_from_dataannotation(db, source, quota=5):
    """Read role pages linked by the public company site; no signup is performed."""
    from .crawlers import SKILLS
    count = 0
    try:
        root = checked_get(source.url)
        soup = BeautifulSoup(root.text,'html.parser')
        links = list(dict.fromkeys(urljoin(root.url,a['href']) for a in soup.select('a[href^="/job-board/"]')))
        existing = set(db.scalars(select(Job.content_hash)).all())
        for link in links[:20]:
            page = checked_get(link)
            detail = BeautifulSoup(page.text,'html.parser')
            heading = detail.select_one('.rd-title h1')
            blocks = detail.select('section.rd-section')
            if not heading or not blocks: continue
            title = text(str(heading))
            digest = make_hash(title,'DataAnnotation')
            body = ''.join(str(block) for block in blocks)
            parts = sections(body)
            # These labels are specific to the company's published role template.
            for block in blocks:
                h = block.find('h2')
                if not h: continue
                label = text(str(h)).casefold().replace('’',"'")
                if label in ("what you'll actually do",'what we look for'):
                    key = 'responsibilities' if label.startswith('what you') else 'requirements'
                    parts[key] = list(dict.fromkeys(text(str(item)) for item in block.select('li')))
            description = text(body)
            salary_match = re.search(r'Up to\s+\$[\d,]+\+?\s*/\s*(?:hr|hour)',description,re.I)
            job = Job(title=title[:255],company='DataAnnotation',
                      logo_url=resolve_logo('DataAnnotation',source.name),province='Toàn quốc / Remote',address='',
                      industry='it',sub_industry='ai_training',salary_display=salary_match.group(0) if salary_match else 'Thỏa thuận',
                      level='unspecified',job_type='remote',source=source.name,source_url=link,apply_url=link,
                      skills=[s for s in SKILLS if s.casefold() in description.casefold()],description=description,
                      **parts,content_hash=digest,risk_score=0,is_flagged=False,is_demo=False)
            persist_verified(db,job)
            existing.add(digest);count += 1
            if count>=quota: break
            time.sleep(1)
    except (ValueError,__import__('requests').RequestException) as exc:
        add_log(db,source.name,'WARN',str(exc))
    return count
