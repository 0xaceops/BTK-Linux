"""Re-extract sections for saved jobs without changing visibility or links."""
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from sqlalchemy import select
from bs4 import BeautifulSoup
from .db import Session
from .models import Job
from .verified_jobs import checked_get, detail_sections, sections
from .services import add_log


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--active-only', action='store_true')
    args = parser.parse_args()
    from .db import init_db
    from .job_dates import parse_source_date
    init_db()
    report = {'updated': [], 'skipped': []}
    with Session() as db:
        query = select(Job).order_by(Job.is_active.desc(), Job.id)
        if args.active_only: query = query.where(Job.is_active.is_(True))
        jobs = db.scalars(query).all()
        folder = Path('reports'); folder.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        backup = [{'id': j.id, 'description': j.description, 'responsibilities': j.responsibilities,
                   'requirements': j.requirements, 'benefits': j.benefits} for j in jobs]
        (folder / f'sections-before-{stamp}.json').write_text(json.dumps(backup, ensure_ascii=False), encoding='utf-8')
        api_items = {}
        for endpoint in ('https://remoteok.com/api', 'https://remotive.com/api/remote-jobs'):
            try:
                data = checked_get(endpoint).json()
                for item in (data if isinstance(data, list) else data.get('jobs', [])):
                    if item.get('url') and item.get('description'):
                        api_items[item['url'].split('?')[0].casefold()] = item
            except Exception as exc:
                report['skipped'].append({'url': endpoint, 'reason': str(exc)})
        for job in jobs:
            try:
                host = urlparse(job.apply_url).hostname or ''
                if host in ('careerviet.vn', 'itviec.com'):
                    response = checked_get(job.apply_url)
                    detail = BeautifulSoup(response.text, 'html.parser')
                    parts = detail_sections(detail, source_url=job.apply_url)
                    from .crawlers import _jsonld_nodes, province_from_address
                    for script in detail.select('script[type="application/ld+json"]'):
                        try:
                            nodes = list(_jsonld_nodes(json.loads(script.get_text())))
                        except (ValueError, TypeError):
                            continue
                        for node in nodes:
                            job.published_at = parse_source_date(node.get('datePosted'))
                            location = node.get('jobLocation') or {}
                            if isinstance(location, list): location = location[0] if location else {}
                            address = location.get('address', {}) if isinstance(location, dict) else {}
                            if job.job_type != 'remote':
                                job.province = province_from_address(address)
                    if not any(parts.values()):
                        raise ValueError('No recognized detail blocks; preserved original')
                    time.sleep(0.4)
                else:
                    item = api_items.get(job.apply_url.split('?')[0].casefold())
                    if not item:
                        raise ValueError('Original HTML absent from current feed; preserved original')
                    parts = sections(item['description'])
                    job.published_at = parse_source_date(item.get('date') or item.get('publication_date'))
                for key, value in parts.items():
                    setattr(job, key, value)
                report['updated'].append(job.id)
                db.commit()
                print(f'Updated #{job.id}', flush=True)
            except Exception as exc:
                report['skipped'].append({'id': job.id, 'reason': str(exc)})
        add_log(db, 'JD parser', 'INFO', f"Re-extracted sections: {len(report['updated'])} jobs")
        db.commit()
        (folder / f'sections-refresh-{stamp}.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    import os, redis
    if os.getenv('REDIS_URL'):
        cache = redis.Redis.from_url(os.environ['REDIS_URL'])
        for key in cache.scan_iter('jobs:*'): cache.delete(key)
    print(f"Updated={len(report['updated'])}; skipped={len(report['skipped'])}", flush=True)


if __name__ == '__main__':
    main()
