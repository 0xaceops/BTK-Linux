from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

CANONICAL = {
    'fptsoftware.com': 'https://career.fpt-software.com/jobs-search/',
    'career.fpt-software.com': 'https://career.fpt-software.com/jobs-search/',
    'vinai.io': 'https://www.vinai.io/careers/', 'linkedin.com': 'https://www.linkedin.com/jobs',
    'careerviet.vn': 'https://careerviet.vn/', 'itviec.com': 'https://itviec.com/it-jobs',
    'remotive.com': 'https://remotive.com/api/remote-jobs', 'remoteok.com': 'https://remoteok.com/api',
    'arbeitnow.com': 'https://www.arbeitnow.com/api/job-board-api',
    'jobicy.com': 'https://jobicy.com/api/jobs?count=50',
    'weworkremotely.com': 'https://weworkremotely.com/remote-jobs.rss',
    'tuyendung.viettel.vn': 'https://tuyendung.viettel.vn/recruitment-information/search',
    'app.usebraintrust.com': 'https://app.usebraintrust.com/jobs',
    'careers.shopee.vn': 'https://careers.shopee.vn/jobs',
    'jobsgo.vn': 'https://jobsgo.vn/job/',
    'careerlink.vn': 'https://www.careerlink.vn/vieclam/tim-kiem-viec-lam',
    'hoteljob.vn': 'https://www.hoteljob.vn/',
    'vieclamnhamay.vn': 'https://vieclamnhamay.vn/',
    '123job.vn': 'https://123job.vn/viec-lam',
    'timviec365.vn': 'https://timviec365.vn/viec-lam',
    'glints.com': 'https://glints.com/vn/opportunities/jobs/explore?country=VN',
}


def source_key(url):
    parsed = urlparse(url)
    host = (parsed.hostname or '').removeprefix('www.')
    canonical = CANONICAL.get(host)
    if canonical: return canonical
    if host == 'facebook.com': return 'https://facebook.com' + parsed.path.rstrip('/').casefold()
    return url.rstrip('/')


def unique_sources(sources):
    groups = {}
    for source in sources: groups.setdefault(source_key(source.url), []).append(source)
    return [next((s for s in group if s.url == key), group[0]) if key in CANONICAL.values() else group[0] for key,group in groups.items()]


def repair_known_urls(db, sources):
    """Repair obsolete entry points and clear their old backoff, preserving pauses."""
    from .services import add_log
    changes = []
    for target in dict.fromkeys(CANONICAL.values()):
        group = [source for source in sources if source_key(source.url) == target]
        if not group:
            continue
        keeper = next((source for source in group if source.url == target), group[0])
        if keeper.url != target:
            changes.append({'id': keeper.id, 'old_url': keeper.url, 'url': target})
            keeper.url = target
            keeper.next_retry_at = None
            keeper.failure_count = 0
            keeper.last_result = 'unchecked'
            keeper.last_error = ''
            keeper.last_synced = 0
            add_log(db, keeper.name, 'INFO', f'Cập nhật URL nguồn: {target}; kiểm tra lại ở chu kỳ tiếp theo.')
        for duplicate in group:
            if duplicate is keeper or duplicate.status != 'active':
                continue
            duplicate.status = 'paused'
            changes.append({'id': duplicate.id, 'status': 'paused', 'reason': f'Trùng nguồn #{keeper.id}'})
            add_log(db, duplicate.name, 'INFO', f'Tạm dừng nguồn trùng; dùng nguồn #{keeper.id}')
    return changes


def source_outcome(messages, count):
    text = '\n'.join(messages)
    lower = text.casefold()
    parser_failed = any(x in lower for x in ('unboundlocalerror', 'attributeerror', 'keyerror', 'typeerror', 'nameerror', 'indexerror', 'importerror', 'jsondecodeerror', 'parseerror', 'dtdforbidden', 'entitiesforbidden', 'api đổi cấu trúc', 'không trả rss hợp lệ'))
    if parser_failed:
        return ('partial_error' if count else 'parser_error'), text[-1000:], 1800
    if count > 0: return 'synced', '', 0
    if any(x in lower for x in ('needs_source_access', 'sourceaccessrequired', 'http 401', 'http 403', 'đăng nhập', 'không chứa feed', 'chưa có nội dung đầy đủ', 'xác nhận bạn không phải robot')):
        return 'access_required', text[-1000:], 12 * 3600
    if '429' in lower: return 'rate_limited', text[-1000:], 3600
    if any(x in lower for x in ('ssl', 'tls', 'handshake')): return 'tls_error', text[-1000:], 1800
    if '404' in lower: return 'broken_url', text[-1000:], 6 * 3600
    if any(x in lower for x in ('timeout', 'thời gian chờ', 'connection', 'không kết nối', 'lỗi xử lý', 'http 500', 'http 502', 'http 503', 'http 504')):
        return 'network_error', text[-1000:], 1800
    if '[job_expired]' in lower:
        return 'no_open_jobs', text[-1000:], 6 * 3600
    if any(x in lower for x in ('30 ngày trở lên', 'thiếu ngày đăng gốc', 'ngày đăng gốc ở tương lai', '[job_too_old]', '[missing_source_date]', '[future_source_date]')):
        return 'no_recent_jobs', text[-1000:], 6 * 3600
    return 'no_public_jobs', text[-1000:] or 'Chưa tìm thấy JD công khai hợp lệ trong giới hạn trang đã đọc.', 6 * 3600


def update_health(source, messages, count, started):
    state, detail, delay = source_outcome(messages, count)
    source.last_attempt_at = started
    source.last_result = state
    source.last_error = detail
    source.last_synced = count
    source.failure_count = 0 if not delay else (source.failure_count or 0) + 1
    if count:
        source.last_success_at = datetime.now(timezone.utc)
        source.last_crawled_at = source.last_success_at
    if delay:
        source.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=min(86400, delay * 2 ** min(3, source.failure_count - 1)))
    else:
        source.next_retry_at = None
