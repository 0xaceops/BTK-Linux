"""Employment news from official RSS feeds; separate from job/market statistics."""
import hashlib
import re
import time
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse, urlunparse

import requests
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from sqlalchemy import func, select

from .job_dates import LOCAL_TZ, parse_source_date
from .job_freshness import publication_issue, publication_window
from .local_time import as_utc
from .models import NewsArticle, NewsSource
from .services import add_log
from .text_normalization import html_text
from .verified_jobs import checked_get

FEEDS = {
    'dantri-employment': dict(publisher='Dân trí', name='Lao động - Việc làm',
        url='https://dantri.com.vn/rss/lao-dong-viec-lam.rss', host='dantri.com.vn'),
    'vietnamnet-business': dict(publisher='VietNamNet', name='Kinh doanh',
        url='https://vietnamnet.vn/rss/kinh-doanh.rss', host='vietnamnet.vn'),
    'vnexpress-current': dict(publisher='VnExpress', name='Thời sự',
        url='https://vnexpress.net/rss/thoi-su.rss', host='vnexpress.net'),
    'vnexpress-business': dict(publisher='VnExpress', name='Kinh doanh',
        url='https://vnexpress.net/rss/kinh-doanh.rss', host='vnexpress.net'),
}
TOPICS = {'market': 'Thị trường lao động', 'recruitment': 'Tuyển dụng',
          'skills': 'Kỹ năng & nghề nghiệp', 'policy': 'Chính sách lao động'}
RELEVANT = re.compile(r'\b(tuyen dung|viec lam|tim viec|mat viec|that nghiep|thi truong lao dong|'
    r'nhan luc|nhan su|sa thai|nghe nghiep|hoc nghe|chuyen nghe|'
    r'tien luong|muc luong|tra luong|tru luong|luong toi thieu|bhxh|bao hiem xa hoi|nghi huu)\b')
WORKER_CONTEXT = re.compile(r'\b(thu nhap|hop dong|thieu hut|nhu cau|tuyen|ky nang|dao tao|luong|'
    r'phu cap|bao hiem|nghi viec|tang ca|gio lam|lam viec|quyen loi|an toan|tai nan lao dong|'
    r'tu dong hoa|ai|co hoi phat trien|binh dang gioi)\b')


def fold(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.casefold().replace('đ', 'd')) if not unicodedata.combining(c))


def topic_for(title):
    text = fold(title)
    worker_story = re.search(r'\b(nhan vien|lao dong|cong nhan)\b', text) and WORKER_CONTEXT.search(text)
    if not RELEVANT.search(text) and not worker_story:
        return None
    if re.search(r'bhxh|bao hiem|nghi huu|luong toi thieu|tra luong|tru luong|luat lao dong', text):
        return 'policy'
    if re.search(r'ky nang|hoc nghe|chuyen nghe|nghe nghiep|dao tao', text):
        return 'skills'
    if re.search(r'tuyen dung|tuyen lao dong|tuyen nhan|tuyen cong nhan|tim viec', text):
        return 'recruitment'
    return 'market'


def canonical_article_url(value, host):
    value = value.strip()
    if len(value) > 2048 or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError('Link bản tin không hợp lệ')
    parsed = urlparse(value)
    if (parsed.scheme not in ('http', 'https') or parsed.username or parsed.password
            or parsed.port not in (None, 443) or (parsed.hostname or '').removeprefix('www.') != host
            or not re.search(r'\.html?$', parsed.path)):
        raise ValueError('Link bản tin không thuộc trang bài viết của nhà xuất bản')
    return urlunparse(('https', host, parsed.path, '', '', ''))


def source_date(value):
    try:
        stamp = parsedate_to_datetime(value)
        return stamp.replace(tzinfo=LOCAL_TZ) if stamp.tzinfo is None else stamp
    except (TypeError, ValueError, IndexError):
        return parse_source_date(value)


def parse_feed(content, profile, now=None):
    if len(content) > 4_000_000:
        raise ValueError('RSS vượt giới hạn 4 MB')
    root = ElementTree.fromstring(content, forbid_dtd=True)
    if root.tag != 'rss' or root.find('channel') is None:
        raise ValueError('Nguồn không trả RSS hợp lệ')
    items = root.findall('./channel/item')
    if len(items) > 2000:
        raise ValueError('RSS vượt giới hạn số mục')
    rows, rejected = [], Counter()
    for item in items:
        title = ' '.join(html_text(item.findtext('title', '')).split())
        topic = topic_for(title)
        if not topic or not title:
            rejected['unrelated'] += 1
            continue
        published = source_date(item.findtext('pubDate', ''))
        issue = publication_issue(published, now)
        if issue:
            rejected[issue] += 1
            continue
        try:
            url = canonical_article_url(item.findtext('link', ''), profile['host'])
        except ValueError:
            rejected['invalid_link'] += 1
            continue
        excerpt = ' '.join(html_text(item.findtext('description', '')).split())
        if len(excerpt) > 260:
            excerpt = excerpt[:257].rsplit(' ', 1)[0] + '…'
        rows.append(dict(title=title[:320], excerpt=excerpt, topic=topic, url=url,
                         url_hash=hashlib.sha256(url.encode()).hexdigest(), published_at=published))
    return rows, dict(rejected)


def seed_news_sources(db):
    known = {source.key for source in db.scalars(select(NewsSource)).all()}
    for key, profile in FEEDS.items():
        if key not in known:
            db.add(NewsSource(key=key, publisher=profile['publisher'], name=profile['name'], feed_url=profile['url']))
    db.flush()


def persist_article(db, source, row):
    row = dict(row, published_at=as_utc(row['published_at']).astimezone(timezone.utc))
    values = dict(row, source_id=source.id, publisher=source.publisher)
    if db.bind.dialect.name == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    # A refreshed article must not create a new unread notification. A duplicate
    # in another feed also keeps the original ID and first collection timestamp.
    statement = insert(NewsArticle).values(**values)
    created = db.scalar(statement.on_conflict_do_nothing(index_elements=['url_hash']).returning(NewsArticle.id))
    if created is None:
        from sqlalchemy import update
        db.execute(update(NewsArticle).where(NewsArticle.url_hash == row['url_hash'])
                   .values(**{key: row[key] for key in ('title', 'excerpt', 'topic', 'published_at')}))
    return created is not None


def crawl_news(db):
    # Serialize manual and scheduled ingestion across crawler machines. Keep a
    # dedicated connection because session transactions commit after each feed.
    if db.bind.dialect.name == 'postgresql':
        from sqlalchemy import text
        with db.bind.connect() as lock:
            if not lock.scalar(text('SELECT pg_try_advisory_lock(62463701)')):
                return {'added': 0, 'sources': [], 'skipped': 'already_running'}
            try:
                return _crawl_news(db)
            finally:
                lock.execute(text('SELECT pg_advisory_unlock(62463701)'))
    return _crawl_news(db)


def _crawl_news(db):
    seed_news_sources(db)
    db.commit()
    result = {'added': 0, 'sources': []}
    for source in db.scalars(select(NewsSource).where(NewsSource.status == 'active').order_by(NewsSource.id)).all():
        status = dict(key=source.key, added=0)
        source.last_checked_at = datetime.now(timezone.utc)
        try:
            profile = FEEDS.get(source.key)
            if not profile or source.feed_url != profile['url']:
                raise ValueError('Nguồn RSS chưa nằm trong danh sách được hỗ trợ')
            response = checked_get(profile['url'])
            if (urlparse(response.url).hostname or '').removeprefix('www.') != profile['host']:
                raise ValueError('RSS chuyển sang nhà xuất bản khác')
            rows, skipped = parse_feed(response.content, profile)
            with db.begin_nested():
                for row in rows:
                    status['added'] += int(persist_article(db, source, row))
            source.last_success_at = datetime.now(timezone.utc)
            source.last_error = ''
            source.last_added = status['added']
            status.update(matched=len(rows), skipped=skipped)
            result['added'] += status['added']
            add_log(db, 'Tin tức · ' + source.publisher, 'INFO', f'{source.name}: thêm {status["added"]} bản tin mới; {len(rows)} tin đúng chủ đề và ngày đăng.')
        except (ValueError, requests.RequestException, ElementTree.ParseError, DefusedXmlException) as exc:
            status.update(added=0, error=str(exc)[:300])
            source.last_error = status['error']
            source.last_added = 0
            add_log(db, 'Tin tức · ' + source.publisher, 'WARN', f'{source.name}: {status["error"]}')
        db.commit()
        result['sources'].append(status)
        time.sleep(.5)
    return result


def eligible_news(now=None):
    lower, upper = publication_window(now)
    return (NewsArticle.published_at >= lower, NewsArticle.published_at <= upper)


def article_dict(row):
    from .job_dates import posted_ago
    return dict(id=row.id, title=row.title, excerpt=row.excerpt, url=row.url,
                publisher=row.publisher, topic=row.topic, topic_label=TOPICS[row.topic],
                published_at=as_utc(row.published_at).astimezone(LOCAL_TZ).isoformat(),
                collected_at=as_utc(row.collected_at).isoformat(), posted_ago=posted_ago(as_utc(row.published_at)))


def positive_int(value, default, maximum):
    try:
        number = int(value if value is not None else default)
    except (ValueError, TypeError):
        raise ValueError('Tham số phân trang không hợp lệ') from None
    if not 1 <= number <= maximum:
        raise ValueError('Tham số phân trang ngoài giới hạn')
    return number


def list_news(db, args):
    page, limit = positive_int(args.get('page'), 1, 10000), positive_int(args.get('limit'), 12, 50)
    query = select(NewsArticle).where(*eligible_news())
    topic = args.get('topic', 'all')
    if topic != 'all':
        if topic not in TOPICS:
            raise ValueError('Chủ đề bản tin không hợp lệ')
        query = query.where(NewsArticle.topic == topic)
    publisher = args.get('publisher', 'all')
    if publisher != 'all':
        if publisher not in {profile['publisher'] for profile in FEEDS.values()}:
            raise ValueError('Nguồn bản tin không hợp lệ')
        query = query.where(NewsArticle.publisher == publisher)
    keyword = args.get('q', '').strip()[:150]
    if keyword:
        query = query.where(NewsArticle.title.icontains(keyword, autoescape=True))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(NewsArticle.published_at.desc(), NewsArticle.id.desc())
                      .offset((page - 1) * limit).limit(limit)).all()
    return dict(success=True, articles=[article_dict(row) for row in rows], total=total, page=page,
                pages=(total + limit - 1) // limit, topics=TOPICS,
                publishers=sorted({p['publisher'] for p in FEEDS.values()}))


def notifications(db, after_id=None):
    latest = db.scalar(select(func.max(NewsArticle.id))) or 0
    if after_id is None:
        after = latest  # First visit establishes a baseline, without a backlog alert.
    else:
        try:
            after = int(after_id)
        except (ValueError, TypeError):
            raise ValueError('Mốc thông báo không hợp lệ') from None
        if not 0 <= after <= 2**63 - 1:
            raise ValueError('Mốc thông báo không hợp lệ')
    query = select(NewsArticle).where(*eligible_news(), NewsArticle.id > after)
    count = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(NewsArticle.id.desc()).limit(5)).all()
    return dict(success=True, latest_id=latest, unread=count, articles=[article_dict(row) for row in rows])


def news_sources(db):
    return [dict(id=s.id, key=s.key, publisher=s.publisher, name=s.name, feed_url=s.feed_url, status=s.status,
                 last_checked_at=as_utc(s.last_checked_at).isoformat() if s.last_checked_at else None,
                 last_success_at=as_utc(s.last_success_at).isoformat() if s.last_success_at else None,
                 last_error=s.last_error, last_added=s.last_added)
            for s in db.scalars(select(NewsSource).order_by(NewsSource.id)).all()]


if __name__ == '__main__':
    import argparse
    import json
    from .db import Session, init_db
    parser = argparse.ArgumentParser()
    parser.add_argument('--crawl', action='store_true')
    args = parser.parse_args()
    init_db()
    with Session() as db:
        seed_news_sources(db)
        db.commit()
        print(json.dumps(crawl_news(db) if args.crawl else {'sources': news_sources(db)}, ensure_ascii=True))
