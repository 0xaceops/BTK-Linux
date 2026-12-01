from datetime import datetime, timezone, timedelta

LOCAL_TZ = timezone(timedelta(hours=7))


def parse_source_date(value):
    if not value:
        return None
    try:
        result = datetime.fromisoformat(str(value).strip().replace('Z', '+00:00'))
    except ValueError:
        result = None
        for pattern in ('%d/%m/%Y', '%d-%m-%Y'):
            try:
                result = datetime.strptime(str(value).strip(), pattern)
                break
            except ValueError:
                pass
        if result is None:
            return None
    return result.replace(tzinfo=LOCAL_TZ) if result.tzinfo is None else result


def posted_ago(published_at, now=None):
    if not published_at:
        return 'Chưa rõ ngày đăng'
    published_at = parse_source_date(published_at)
    if not published_at:
        return 'Chưa rõ ngày đăng'
    now = now or datetime.now(LOCAL_TZ)
    days = (now.astimezone(LOCAL_TZ).date() - published_at.astimezone(LOCAL_TZ).date()).days
    if days > 0:
        return f'{days} ngày trước'
    return 'Hôm nay' if days == 0 else 'Chưa rõ ngày đăng'
