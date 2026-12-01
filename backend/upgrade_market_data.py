"""Back up and reclassify stored data; never change original publication timestamps."""
import json
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select
from .db import Session, init_db
from .models import Job, Source
from .industries import classify, market_scope
from .source_health import source_key, CANONICAL
from .services import snapshot


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--keep-source-status',action='store_true')
    args = parser.parse_args()
    init_db()
    directory = Path('reports'); directory.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    with Session.begin() as db:
        jobs = db.scalars(select(Job)).all()
        sources = db.scalars(select(Source).order_by(Source.id)).all()
        backup = {'jobs':[{'id':j.id,'industry':j.industry,'market':j.market} for j in jobs],
                  'sources':[{'id':s.id,'url':s.url,'status':s.status} for s in sources]}
        (directory / f'market-upgrade-before-{stamp}.json').write_text(json.dumps(backup,ensure_ascii=False),encoding='utf-8')
        for job in jobs:
            hint = job.industry if job.industry != 'it' else ''
            job.industry = classify(job.title, hint + ' ' + ' '.join(job.skills or []), job.industry)
            job.market = market_scope(job)
        groups = {}
        for source in sources: groups.setdefault(source_key(source.url),[]).append(source)
        changed = []
        for canonical, group in groups.items():
            if canonical not in CANONICAL.values() and len(group) < 2: continue
            keeper = next((s for s in group if s.url == canonical), group[0])
            keeper.crawl_cursor = max((s.crawl_cursor or 0) for s in group)
            if canonical in CANONICAL.values(): keeper.url = canonical
            for source in group:
                if not args.keep_source_status and source is not keeper and source.status == 'active':
                    source.status = 'paused'
                    changed.append({'id':source.id,'reason':'duplicate','keeper':keeper.id})
        snapshot(db)
    print(json.dumps({'classified_jobs':len(jobs),'paused_duplicates':changed,'backup':str(directory/f'market-upgrade-before-{stamp}.json')},ensure_ascii=True))


if __name__ == '__main__': main()
