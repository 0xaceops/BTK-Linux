"""Bounded live verification of broad public feeds, with real new-vs-updated counts."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from sqlalchemy import select
from .db import Session, init_db
from .models import Job, Source
from .crawlers import crawl_source
from .services import snapshot
from .source_health import unique_sources


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--quota', type=int, default=60)
    parser.add_argument('--hosts', default='careerviet.vn,remotive.com,arbeitnow.com,remoteok.com')
    args = parser.parse_args()
    quota = max(1,min(500,args.quota))
    hosts = set(args.hosts.split(','))
    init_db()
    report = {'started_at':datetime.now(timezone.utc).isoformat(),'sources':[]}
    with Session() as db:
        sources = db.scalars(select(Source).where(Source.status=='active').order_by(Source.id)).all()
        sources = [s for s in sources if (urlparse(s.url).hostname or '').removeprefix('www.') in hosts]
        sources = unique_sources(sources)
        for source in sources:
            before = set(db.scalars(select(Job.id)).all())
            synced = crawl_source(db, source, quota=quota, force=True)
            db.flush()
            new = len(set(db.scalars(select(Job.id)).all())-before)
            db.commit()
            item = {'name':source.name,'synced':synced,'new_records':new,'updated_records':synced-new,'result':source.last_result}
            report['sources'].append(item)
            print(json.dumps(item,ensure_ascii=True),flush=True)
        snapshot(db);db.commit()
    report['finished_at']=datetime.now(timezone.utc).isoformat()
    directory=Path('reports');directory.mkdir(exist_ok=True)
    path=directory/('multisector-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json')
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Report:',path,flush=True)


if __name__=='__main__':main()
