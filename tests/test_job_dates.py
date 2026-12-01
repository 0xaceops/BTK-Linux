from datetime import datetime
from backend.job_dates import parse_source_date, posted_ago, LOCAL_TZ


def test_source_date_uses_local_calendar_day_instead_of_crawl_time():
    now = datetime(2026, 11, 26, 1, tzinfo=LOCAL_TZ)
    assert posted_ago(parse_source_date('2026-11-25T23:30:00+07:00'), now) == '1 ngày trước'
    assert posted_ago(parse_source_date('2026-11-26'), now) == 'Hôm nay'
    assert posted_ago(None, now) == 'Chưa rõ ngày đăng'
    assert posted_ago(parse_source_date('2026-11-27'), now) == 'Chưa rõ ngày đăng'


def test_source_dates_parse_iso_and_vietnamese_dates():
    assert parse_source_date('25/11/2026').day == 25
    assert parse_source_date('2026-11-25T19:00:00Z').astimezone(LOCAL_TZ).day == 26
    assert parse_source_date('not a date') is None
