from datetime import datetime, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))


def as_utc(value):
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


def local_log_window(date_text=None, preset=None, now=None):
    now = (now or datetime.now(timezone.utc)).astimezone(VN_TZ)
    if date_text:
        day = datetime.strptime(date_text, '%Y-%m-%d').date()
        days = 1
    elif preset in ('today', '3days', '7days'):
        days = {'today': 1, '3days': 3, '7days': 7}[preset]
        day = now.date() - timedelta(days=days - 1)
    else:
        return None, None
    start = datetime.combine(day, datetime.min.time(), VN_TZ)
    return start.astimezone(timezone.utc), (start + timedelta(days=days)).astimezone(timezone.utc)
