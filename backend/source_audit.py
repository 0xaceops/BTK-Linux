"""Audit configured sources, fix known obsolete URLs, and optionally crawl each."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
import requests
from bs4 import BeautifulSoup
from sqlalchemy import select
from .db import Session
from .models import Source, Job
from .services import add_log, snapshot
from .verified_jobs import checked_get, reject_access_wall
from .source_http import explain_error
from .crawlers import crawl_source


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--crawl', action='store_true')
    parser.add_argument('--repair-known-urls', action='store_true')
    parser.add_argument('--source-domain', action='append', default=[], metavar='DOMAIN',
                        help='Only audit/crawl this source hostname; repeat to select multiple domains')
    args = parser.parse_args()
    folder = Path('reports'); folder.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    report = {'checked_at': stamp, 'robots_check': False, 'tls_verification': True, 'changes': [], 'sources': []}
    with Session() as db:
        sources = db.scalars(select(Source).order_by(Source.id)).all()
        (folder / f'sources-before-{stamp}.json').write_text(json.dumps([{'id':s.id,'name':s.name,'url':s.url,'status':s.status} for s in sources],ensure_ascii=False,indent=2), encoding='utf-8')
        if args.repair_known_urls:
            from .source_health import repair_known_urls
            report['changes'].extend(repair_known_urls(db, sources))
            db.commit()
        for source in sources:
            if args.source_domain and (urlparse(source.url).hostname or '').removeprefix('www.') not in args.source_domain:
                continue
            result = {'id':source.id,'name':source.name,'url':source.url,'status':source.status}
            if source.status != 'active':
                report['sources'].append(result)
                continue
            try:
                response = checked_get(source.url)
                soup = BeautifulSoup(response.text, 'html.parser')
                reject_access_wall(soup)
                result.update(http_status=response.status_code, final_url=response.url,
                              title=soup.title.get_text(' ',strip=True) if soup.title else '')
                if source.type == 'facebook_group' and not soup.select('a[href*="/posts/"],a[href*="/permalink/"]'):
                    result['availability'] = 'Trang nhóm/đăng nhập; không có bài đăng công khai trong HTML'
                else:
                    result['availability'] = 'Đọc được nguồn'
            except (ValueError, requests.RequestException) as exc:
                result['error'] = explain_error(exc)
                add_log(db, source.name, 'WARN', f'Kiểm tra nguồn: {result["error"]}')
            if args.crawl:
                before = set(db.scalars(select(Job.id)).all())
                try:
                    with db.begin_nested(): result['synced'] = crawl_source(db, source, quota=2, force=True)
                    db.flush()
                    result['new_records'] = len(set(db.scalars(select(Job.id)).all()) - before)
                except Exception as exc:
                    result['crawl_error'] = explain_error(exc)
                    add_log(db, source.name, 'ERROR', f'Lỗi xử lý nguồn: {result["crawl_error"]}')
            else:
                from .source_health import update_health
                if result.get('error') or 'không có bài đăng công khai' in result.get('availability', ''):
                    detail = result.get('error') or 'NEEDS_SOURCE_ACCESS: ' + result['availability']
                    update_health(source, [detail], 0, datetime.now(timezone.utc))
                else:
                    source.last_attempt_at = datetime.now(timezone.utc)
                    source.last_result = 'readable_unverified'
                    source.last_error = 'Đọc được trang nguồn; chưa xác minh có JD nhập thành công trong lần kiểm tra này.'
            db.commit()
            report['sources'].append(result)
            print(json.dumps(result, ensure_ascii=True), flush=True)
        snapshot(db)
        db.commit()
    path = folder / f'source-audit-{stamp}.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    import os
    if os.getenv('REDIS_URL'):
        import redis
        cache = redis.Redis.from_url(os.environ['REDIS_URL'])
        for key in cache.scan_iter('jobs:*'): cache.delete(key)
    print(f'Report: {path}', flush=True)


if __name__ == '__main__': main()
