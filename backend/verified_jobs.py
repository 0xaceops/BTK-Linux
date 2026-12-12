"""One validation and persistence gate shared by every ingestion path."""
import re
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup
from sqlalchemy.dialects.postgresql import insert
from .models import Job
from .text_normalization import normalize_text, normalize_job

HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; A6CareerHub/2.0)'}


def checked_get(url, session=None):
    from urllib.parse import urlparse
    from .source_http import fetch_public
    # Viettel's public site sets a tenant cookie via its own /setdomain route.
    client = session
    if urlparse(url).hostname == 'tuyendung.viettel.vn':
        client = session or requests.Session()
    response = fetch_public(url, client)
    if urlparse(url).hostname == 'tuyendung.viettel.vn' and '/setdomain/' in response.text and not __import__('bs4').BeautifulSoup(response.text, 'html.parser').select('a[href]'):
        fetch_public('https://tuyendung.viettel.vn/setdomain/tuyendung.viettel.vn?path=/', client)
        response = fetch_public(url, client)
    return response


def reject_access_wall(soup):
    from .source_http import SourceAccessRequired
    text = normalize_text(soup.get_text(' ',strip=True)).casefold()
    if (soup.title and soup.title.get_text(strip=True).casefold() in ('just a moment...', 'attention required! | cloudflare')) or any(marker in text for marker in ('xác nhận bạn không phải robot', 'verify you are human')):
        raise SourceAccessRequired('NEEDS_SOURCE_ACCESS: Nguồn yêu cầu xác minh người dùng, chưa đọc được nội dung công khai')


def verify_url(url, title=''):
    response = checked_get(url)
    soup = BeautifulSoup(response.text, 'html.parser')
    reject_access_wall(soup)
    from urllib.parse import urlparse
    destination = urlparse(getattr(response, 'url', '') or url)
    # FPT renders the JD in JavaScript. Its anonymous detail API must prove the
    # exact slug, title, full description and original dates; shell HTTP 200 alone
    # is never sufficient. Return the browser URL, not an API URL, for applicants.
    if destination.hostname == 'career.fpt-software.com' and re.fullmatch(r'/jobs/[a-z0-9]+(?:-[a-z0-9]+)*/?', destination.path):
        from .fpt_source import read_detail
        read_detail(destination.path.strip('/').split('/')[-1], title)
        return response
    page_text = normalize_text(soup.get_text(' ', strip=True)).casefold()
    from .source_http import SourceAccessRequired
    from urllib.parse import urlparse
    if (urlparse(getattr(response,'url','') or url).hostname or '').removeprefix('www.') == 'facebook.com':
        if not soup.select('[data-ad-preview="message"],[data-ad-comet-preview="message"],[role="article"]'):
            raise SourceAccessRequired('Facebook chỉ trả trang/đoạn xem trước công khai, chưa có nội dung đầy đủ để xác minh JD')
    if soup.title and soup.title.get_text(strip=True).casefold() in ('just a moment...', 'attention required! | cloudflare'):
        raise SourceAccessRequired('URL đích là trang đăng nhập/xác minh truy cập, chưa xác minh được bài tuyển dụng')
    markers = ('job is no longer available', 'job has expired', 'this job is closed', 'job not found',
               'bạn hiện không xem được nội dung này', 'tin tuyển dụng đã hết hạn', 'trang này không tồn tại')
    if any(marker in page_text for marker in markers):
        raise ValueError('Closed job or soft error page')
    # Generic login/home/error pages may also return 200. Require title evidence.
    normalize = lambda value: re.sub(r'\W+', ' ', normalize_text(value).casefold()).strip()
    import json
    structured_titles = []
    public_job_nodes = []
    from .crawlers import _jsonld_nodes
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            nodes = list(_jsonld_nodes(json.loads(script.get_text())))
            structured_titles.extend(str(n.get('title', '')) for n in nodes)
            public_job_nodes.extend(nodes)
        except (ValueError, TypeError):
            pass
    if soup.select_one('form[action*="login"] input[type="password"]'):
        # Some public JD pages also embed a login form for submitting applications.
        # Require the complete structured description to be visible in the HTML,
        # including both its beginning and end; metadata/preview alone is insufficient.
        visible = BeautifulSoup(response.text, 'html.parser')
        for hidden in visible.select('script,style,[hidden],[aria-hidden="true"],[style*="display:none"],[style*="display: none"]'):
            hidden.decompose()
        body = normalize(visible.get_text(' ',strip=True))
        headings = {normalize(h.get_text(' ',strip=True)) for h in visible.select('h1')}
        from .text_normalization import html_text
        readable = False
        for node in public_job_nodes:
            description = normalize(html_text(node.get('description','')))
            if len(description) >= 200 and normalize(str(node.get('title',''))) in headings and description[:160] in body and description[-160:] in body:
                readable = True
                break
        if not readable:
            raise SourceAccessRequired('Trang có đăng nhập nhưng chưa xác minh được JD đầy đủ trong nội dung công khai')
    if title and normalize(title) not in normalize(page_text + ' ' + ' '.join(structured_titles)):
        raise ValueError('Job title absent from destination')
    return response


def persist_verified(db, job):
    from .job_freshness import require_recent_publication
    require_recent_publication(job.published_at)
    normalize_job(job)
    from .job_risk import assess_job
    screening = assess_job(job)
    job.risk_score = screening['score']
    job.is_flagged = screening['needs_review']
    from .industries import classify, market_scope
    job.industry = classify(job.title, job.industry, job.industry)
    if not job.market or job.market == 'unknown':
        job.market = market_scope(job)
    response = verify_url(job.apply_url, job.title)
    from datetime import datetime, timezone
    job.last_verified_at = datetime.now(timezone.utc)
    job.validation_status = 'verified'
    final_url = getattr(response, 'url', None)
    if isinstance(final_url, str) and final_url:
        job.apply_url = final_url
    values = {c.name: getattr(job, c.name) for c in Job.__table__.columns if c.name != 'id' and getattr(job, c.name) is not None}
    values.update(is_active=True, is_demo=False)
    if db.bind.dialect.name == 'postgresql':
        stmt = insert(Job).values(**values)
        db.execute(stmt.on_conflict_do_update(index_elements=['content_hash'], set_={k: getattr(stmt.excluded, k) for k in values if k not in ('content_hash', 'created_at')}))
    else:
        from sqlalchemy import select
        existing = db.scalar(select(Job).where(Job.content_hash == job.content_hash))
        if existing:
            for key, value in values.items():
                if key != 'created_at':
                    setattr(existing, key, value)
        else:
            db.add(job)
    db.flush()


def sections(html, initial=None):
    """Walk blocks once in source order; nested headings switch the destination."""
    import unicodedata
    from bs4 import Tag, NavigableString
    soup = BeautifulSoup(normalize_text(html), 'html.parser')
    result = {'responsibilities': [], 'requirements': [], 'benefits': []}
    labels = {
        'responsibilities': ('responsibilities', 'key responsibilities', 'main responsibilities', 'about the role', 'the role', 'what you will be doing', "what you'll be doing", "what you'll actually do", "what you'll do", 'what you will do', 'your role', 'job description', 'mô tả công việc', 'mô tả', 'nhiệm vụ', 'trách nhiệm chính'),
        'requirements': ('requirements', 'requirements and qualifications', 'skills and qualifications', 'required skills', 'qualifications', 'you have', 'work hours & meetings', 'what we look for', 'what you bring', "what you'll bring", 'what you need', 'what you need to be successful', 'nice to have', 'as part of our tech stack, we use', 'yêu cầu công việc', 'yêu cầu ứng viên', 'yêu cầu', 'kỹ năng', 'about you', 'your experience', 'your skills and experience'),
        'benefits': ('benefits', 'what we offer', 'what company offers', "what you'll get", "why you'll love working here", 'phúc lợi', 'đãi ngộ', 'quyền lợi ứng viên', 'quyền lợi được hưởng', 'quyền lợi', 'perks', 'compensation'),
    }
    current = initial

    def normalized(value):
        return re.sub(r'\s+', ' ', normalize_text(value)).strip()

    def heading_key(value):
        value = normalized(value).casefold().replace('’', "'").strip(' :–-•')
        for key, words in labels.items():
            if value in words:
                return key
        return None

    def append(value):
        nonlocal current
        value = normalized(value)
        if not value:
            return
        if re.search(r'is an equal opportunity employer|please mention the word|all qualified applicants will receive consideration', value, re.I):
            current = None
            return
        key = heading_key(value)
        if key:
            current = key
        elif normalized(value).casefold().strip(' :') in ('contact', 'contact information', 'thông tin liên hệ'):
            current = None
        elif current and value not in result[current]:
            result[current].append(value)

    def walk(node):
        nonlocal current
        if not isinstance(node, Tag) or node.name in ('script', 'style'):
            return
        if node.name in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            current = heading_key(node.get_text(' ', strip=True))
            return
        if node.name in ('p', 'li'):
            # Inline bold text belongs to its paragraph, not a second item.
            # Child lists are visited separately to avoid repeating their text.
            buffer = []
            def flush():
                append(' '.join(buffer))
                buffer.clear()
            for child in node.children:
                if isinstance(child, Tag) and child.name in ('ul', 'ol', 'p', 'div'):
                    flush()
                    walk(child)
                elif isinstance(child, Tag) and child.name == 'br':
                    flush()
                else:
                    buffer.append(child.get_text(' ', strip=True) if isinstance(child, Tag) else str(child))
            flush()
            return
        # Plain div/strong headings are common in source job descriptions.
        if not node.find(['p', 'li', 'ul', 'ol', 'h1', 'h2', 'h3', 'h4', 'div']):
            append(node.get_text(' ', strip=True))
            return
        for child in node.children:
            if isinstance(child, Tag):
                walk(child)
            elif isinstance(child, NavigableString):
                # Some providers put section labels as bare text between <p>
                # blocks. Preserve those transitions instead of merging the JD.
                append(str(child))
    walk(soup)
    return result


def detail_sections(detail, fallback_html='', source_url=''):
    """Prefer visible detail blocks and merge nested benefits instead of overwriting."""
    rows = list(detail.select('.detail-row'))
    if 'itviec.com' in source_url:
        rows.extend(h.parent for h in detail.select('h2') if h.get_text(' ', strip=True).casefold() in
                    ('job description', 'your skills and experience', "why you'll love working here"))
    result = {'responsibilities': [], 'requirements': [], 'benefits': []}
    matched = False
    for row in rows:
        heading = row.find(['h2', 'h3'])
        if not heading:
            continue
        heading_text = heading.get_text(' ', strip=True).casefold()
        if not any(word in heading_text for word in ('mô tả', 'yêu cầu', 'phúc lợi', 'job description', 'your skills', "why you'll love")):
            continue
        matched = True
        parsed = sections(str(row))
        for key, values in parsed.items():
            for value in values:
                if value not in result[key]:
                    result[key].append(value)
    return result if matched else sections(fallback_html)
