"""Back up and repair stored text; re-extract API job sections from original HTML."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select
from .db import Session
from .models import Job
from .text_normalization import normalize_job, TEXT_FIELDS, html_text
from .verified_jobs import sections, checked_get
from .services import add_log


def main():
    original_html = {}
    for endpoint in ('https://remotive.com/api/remote-jobs', 'https://remoteok.com/api'):
        data = checked_get(endpoint).json()
        for item in (data if isinstance(data, list) else data.get('jobs', [])):
            if item.get('url') and item.get('description'):
                original_html[item['url'].split('?')[0].casefold()] = item['description']
    folder = Path('reports'); folder.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    with Session.begin() as db:
        jobs = db.scalars(select(Job)).all()
        backup = [{'id':j.id, **{key:getattr(j,key) for key in TEXT_FIELDS}} for j in jobs]
        (folder / f'encoding-before-{stamp}.json').write_text(json.dumps(backup, ensure_ascii=False), encoding='utf-8')
        changed = 0
        reparsed = 0
        for job, before in zip(jobs, backup):
            html = original_html.get(job.apply_url.split('?')[0].casefold())
            if html:
                job.description = html_text(html)
                for key, value in sections(html).items(): setattr(job, key, value)
                reparsed += 1
            normalize_job(job)
            if any(before[key] != getattr(job,key) for key in TEXT_FIELDS): changed += 1
        add_log(db, 'Text normalization', 'INFO', f'Repaired {changed} records; re-extracted {reparsed} original API JDs')
        (folder / f'encoding-repair-{stamp}.json').write_text(json.dumps({'changed':changed,'reparsed':reparsed,'total':len(jobs)}),encoding='utf-8')
    if os.getenv('REDIS_URL'):
        import redis
        cache = redis.Redis.from_url(os.environ['REDIS_URL'])
        for key in cache.scan_iter('jobs:*'): cache.delete(key)
    print(f'Changed={changed}; reparsed={reparsed}; total={len(jobs)}')


if __name__ == '__main__': main()
