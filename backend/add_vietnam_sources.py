"""Register verified public VN board adapters and optionally ingest a bounded sample."""
import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import select

from .db import Session, init_db
from .models import Job, Source
from .services import snapshot, trends
from .source_health import source_key
from .vietnam_sources import CATALOG
from .crawlers import crawl_source


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--crawl',action='store_true')
    parser.add_argument('--quota',type=int,default=60)
    parser.add_argument('--hosts',default=','.join(CATALOG))
    args = parser.parse_args()
    hosts = args.hosts.split(',')
    if any(host not in CATALOG for host in hosts): raise SystemExit('Unsupported provider')
    init_db()
    directory = Path('reports');directory.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    report = {'started_at':datetime.now(timezone.utc).isoformat(),'sources':[]}
    with Session() as db:
        report['before'] = trends(db)['coverage']
        all_sources = db.scalars(select(Source)).all()
        for host in hosts:
            profile = CATALOG[host]
            source = next((s for s in all_sources if source_key(s.url) == profile['url']),None)
            if source is None:
                source = Source(name=profile['name'],url=profile['url'],type='job_board',status='active')
                db.add(source);db.commit()
            elif source.status != 'active':
                print(json.dumps({'source':source.name,'skipped':'Existing source paused by administrator'}),flush=True)
                continue
            result = {'id':source.id,'name':source.name,'url':source.url}
            if args.crawl:
                before = set(db.scalars(select(Job.id)).all())
                synced = crawl_source(db,source,quota=max(1,min(500,args.quota)),force=True)
                db.flush()
                new_ids = set(db.scalars(select(Job.id)).all())-before
                imported = db.scalars(select(Job).where(Job.id.in_(new_ids))).all() if new_ids else []
                imported = [job for job in imported if (urlparse(job.source_url).hostname or '').removeprefix('www.') == host]
                db.commit()
                result.update(synced=synced,new_records=len(imported),result=source.last_result,
                    provinces=dict(Counter(j.province for j in imported)),industries=dict(Counter(j.industry for j in imported)))
            report['sources'].append(result)
            print(json.dumps(result,ensure_ascii=True),flush=True)
            (directory/f'vietnam-sources-{stamp}.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        snapshot(db);db.commit()
        report['after'] = trends(db)['coverage']
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
    path=directory/f'vietnam-sources-{stamp}.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    (directory/'vietnam-sources-latest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Report:',path,flush=True)


if __name__=='__main__':main()
