from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from xml.sax.saxutils import escape

import pytest
from defusedxml.common import DefusedXmlException
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app import app
from backend.models import Base, Job, NewsArticle, NewsSource, Source
from backend.news import (FEEDS, canonical_article_url, crawl_news, list_news,
                          notifications, parse_feed, persist_article, seed_news_sources, topic_for)
from backend.tasks import celery_app


@pytest.fixture
def factory():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def feed(items):
    return ('<rss><channel>' + ''.join('<item>' + ''.join(f'<{key}>{escape(value)}</{key}>' for key, value in item.items()) + '</item>' for item in items) + '</channel></rss>').encode()


def item(**values):
    return dict(title='Doanh nghiệp tuyển dụng thêm nhân lực', description='<b>Nhu cầu tuyển dụng</b> tăng trong tháng.',
                link='https://dantri.com.vn/lao-dong-viec-lam/tuyen-dung-20261207.htm?utm_source=feed',
                pubDate=format_datetime(datetime.now(timezone.utc) - timedelta(hours=1)), **values)


def seed(db):
    seed_news_sources(db)
    for source in db.scalars(select(NewsSource)).all():
        if source.key != 'dantri-employment': source.status = 'paused'
    db.commit()
    return db.scalar(select(NewsSource).where(NewsSource.key == 'dantri-employment'))


def test_news_uses_source_publication_filters_topics_and_does_not_use_crawl_date():
    now = datetime(2026, 12, 7, 10, tzinfo=timezone.utc)
    valid = item(); valid['pubDate'] = 'Mon, 07 Dec 2026 15:30:00 +0700'
    old = dict(valid, pubDate='Mon, 01 Jan 2024 15:30:00 +0700', link='https://dantri.com.vn/old.htm')
    missing = dict(valid); missing.pop('pubDate'); missing['updated'] = now.isoformat()
    future = dict(valid, pubDate=format_datetime(now + timedelta(days=1)))
    unrelated = dict(valid, title='Giá vàng tăng sau báo cáo lao động Mỹ', description='Dữ liệu lao động.', link='https://dantri.com.vn/gold.htm')
    # General economic stories mentioning jobs in the description should not
    # enter the employment feed merely on that basis.
    unrelated['title'] = 'Giá vàng tiếp tục tăng'
    rows, rejected = parse_feed(feed([valid, old, missing, future, unrelated]), FEEDS['dantri-employment'], now)
    assert len(rows) == 1 and rows[0]['published_at'].hour == 15
    assert rows[0]['published_at'].utcoffset() == timedelta(hours=7)
    assert rows[0]['url'].endswith('.htm') and '<b>' not in rows[0]['excerpt']
    assert rejected == dict(source_date_too_old=1, missing_source_date=1, future_source_date=1, unrelated=1)


@pytest.mark.parametrize('title,expected', [
    ('Thị trường lao động phục hồi', 'market'), ('Doanh nghiệp tuyển dụng kỹ sư', 'recruitment'),
    ('Học nghề để chuyển nghề nghiệp', 'skills'), ('Mức lương tối thiểu và BHXH', 'policy'),
    ('Xe khách tông đàn voi', None), ('Giá năng lượng tăng', None),
    ('13 cặp đôi công nhân tổ chức đám cưới tập thể', None),
    ('Công nhân tăng ca để cải thiện thu nhập', 'market'),
])
def test_topic_filter(title, expected):
    assert topic_for(title) == expected


@pytest.mark.parametrize('url', ['javascript:alert(1)', 'https://127.0.0.1/a.htm',
    'https://dantri.com.vn.attacker.test/a.htm', 'https://user:secret@dantri.com.vn/a.htm',
    'https://dantri.com.vn:8888/a.htm', 'https://dantri.com.vn/login', 'https://dantri.com.vn/a\nb.htm'])
def test_feed_links_cannot_point_outside_publisher(url):
    with pytest.raises(ValueError): canonical_article_url(url, 'dantri.com.vn')


def test_feed_has_bounded_safe_xml_and_no_article_body_storage():
    with pytest.raises(DefusedXmlException):
        parse_feed(b'<!DOCTYPE rss [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss><channel>&x;</channel></rss>', FEEDS['dantri-employment'])
    with pytest.raises(ValueError): parse_feed(b'<html><h1>Login</h1></html>', FEEDS['dantri-employment'])
    with pytest.raises(ValueError): parse_feed(b'x' * 4_000_001, FEEDS['dantri-employment'])
    entry = item(); entry['description'] = 'Trích đoạn ' * 200
    rows, _ = parse_feed(feed([entry]), FEEDS['dantri-employment'])
    assert len(rows[0]['excerpt']) <= 260


def test_rss_upserts_preserve_id_read_watermark_and_utc_time_without_job_records(factory):
    entry = item(); entry['pubDate'] = format_datetime(datetime.now(timezone(timedelta(hours=7))) - timedelta(hours=1))
    response = SimpleNamespace(url=FEEDS['dantri-employment']['url'], content=feed([entry]))
    with factory() as db:
        source = seed(db)
        with patch('backend.news.checked_get', return_value=response), patch('backend.news.time.sleep'):
            assert crawl_news(db)['added'] == 1
            first = db.scalar(select(NewsArticle))
            first_id, collected = first.id, first.collected_at
            assert notifications(db)['unread'] == 0
            assert notifications(db, '0')['unread'] == 1
            assert crawl_news(db)['added'] == 0
            assert notifications(db, str(first_id))['unread'] == 0
            assert db.scalar(select(NewsArticle)).collected_at == collected
            row, _ = parse_feed(feed([entry]), FEEDS['dantri-employment'])
            other = db.scalar(select(NewsSource).where(NewsSource.id != source.id))
            assert persist_article(db, other, row[0]) is False
            db.commit(); db.expire_all()
            stored = db.scalar(select(NewsArticle))
            expected = row[0]['published_at'].astimezone(timezone.utc).replace(tzinfo=None)
            assert stored.published_at == expected
            assert db.scalar(select(func.count(Job.id))) == db.scalar(select(func.count(Source.id))) == 0


def test_paused_news_source_survives_seeding_and_failures_are_isolated(factory):
    with factory() as db:
        seed_news_sources(db); db.commit()
        sources = db.scalars(select(NewsSource).order_by(NewsSource.id)).all()
        sources[0].status = 'paused'; db.commit()
        seed_news_sources(db); db.commit()
        assert db.get(NewsSource, sources[0].id).status == 'paused'
        def fetch(url):
            if 'vietnamnet' in url: raise ValueError('HTTP 403')
            return SimpleNamespace(url=url, content=b'<rss><channel></channel></rss>')
        with patch('backend.news.checked_get', side_effect=fetch) as fetcher, patch('backend.news.time.sleep'):
            result = crawl_news(db)
        assert len(result['sources']) == 3 and fetcher.call_count == 3
        assert db.get(NewsSource, sources[1].id).last_error == 'HTTP 403'
        assert db.get(NewsSource, sources[2].id).last_success_at


def test_news_public_endpoints_filter_and_admin_mutations_require_authentication(factory):
    with factory() as db:
        source = seed(db)
        rows, _ = parse_feed(feed([item()]), FEEDS['dantri-employment'])
        persist_article(db, source, rows[0]); db.commit()
    with patch('app.Session', factory), patch('app.cache', None), app.test_client() as client:
        assert client.get('/news').status_code == 200
        assert b'/static/news.js' in client.get('/').data
        data = client.get('/api/news').json
        assert data['total'] == 1 and data['articles'][0]['publisher'] == 'Dân trí'
        assert client.get('/api/news?topic=policy').json['total'] == 0
        for query in ('limit=0', 'limit=51', 'page=oops', 'topic=oops', 'publisher=other'):
            assert client.get('/api/news?' + query).status_code == 400
        assert client.get('/api/news/notifications?after_id=0').json['unread'] == 1
        assert client.get('/api/news/notifications').json['unread'] == 0
        assert client.get('/api/news/notifications').headers['Cache-Control'] == 'no-store'
        for value in ('-1', 'invalid', str(2**64)):
            assert client.get('/api/news/notifications?after_id=' + value).status_code == 400
        assert client.get('/api/admin/news/sources').status_code == 401
        assert client.post('/api/admin/news/crawl').status_code == 401
        assert client.post(f'/api/admin/news/sources/{source.id}/toggle').status_code == 401
        with client.session_transaction() as state: state['is_admin'] = True
        assert len(client.get('/api/admin/news/sources').json['sources']) == 4
        assert client.post(f'/api/admin/news/sources/{source.id}/toggle').json['status'] == 'paused'
        with patch('backend.tasks.run_news_crawl.delay', return_value=SimpleNamespace(id='news-task')) as delayed:
            assert client.post('/api/admin/news/crawl').status_code == 202
            delayed.assert_called_once()
        with patch('backend.tasks.run_news_crawl.delay', side_effect=RuntimeError('broker offline')):
            assert client.post('/api/admin/news/crawl').status_code == 503
        assert client.get('/api/admin/news/sources').headers['Cache-Control'] == 'private, no-store'


def test_news_is_scheduled_hourly_without_changing_job_crawl_frequency():
    schedule = celery_app.conf.beat_schedule
    assert schedule['employment-news-hourly']['schedule'] == 3600
    assert schedule['crawl-periodic-loop']['schedule'] == 21600


def test_unconfigured_feed_url_is_never_requested(factory):
    with factory() as db:
        source = seed(db)
        source.feed_url = 'https://attacker.example/rss'; db.commit()
        with patch('backend.news.checked_get') as fetch, patch('backend.news.time.sleep'):
            assert crawl_news(db)['added'] == 0
        fetch.assert_not_called()
        assert source.last_error and not source.last_success_at


def test_postgres_collection_is_serialized_and_unlocks_even_after_failure():
    db = MagicMock()
    db.bind.dialect.name = 'postgresql'
    lock = db.bind.connect.return_value.__enter__.return_value
    lock.scalar.return_value = False
    with patch('backend.news._crawl_news') as collect:
        assert crawl_news(db)['skipped'] == 'already_running'
        collect.assert_not_called()
        lock.execute.assert_not_called()
    lock.scalar.return_value = True
    with patch('backend.news._crawl_news', side_effect=RuntimeError('collection interrupted')), pytest.raises(RuntimeError):
        crawl_news(db)
    assert 'pg_advisory_unlock' in str(lock.execute.call_args.args[0])


def test_old_and_future_articles_do_not_appear_in_news_or_unread_counts(factory):
    with factory() as db:
        source = seed(db)
        rows, _ = parse_feed(feed([item()]), FEEDS['dantri-employment'])
        row = rows[0]
        persist_article(db, source, row)
        for index, stamp in enumerate((datetime.now(timezone.utc) - timedelta(days=40), datetime.now(timezone.utc) + timedelta(days=1))):
            persist_article(db, source, dict(row, published_at=stamp, url_hash=str(index), url=f'https://dantri.com.vn/other-{index}.htm'))
        db.commit()
        assert list_news(db, {})['total'] == notifications(db, '0')['unread'] == 1
        assert list_news(db, {'q': 'doanh'})['total'] == 1
        assert list_news(db, {'q': '%'})['total'] == 0
        assert list_news(db, {'publisher': 'VnExpress'})['total'] == 0
