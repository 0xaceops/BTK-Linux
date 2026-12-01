"""Run: python -m backend.sync_live [--replace-unverified] [--verify-only]."""
import argparse
import json
import os
from pathlib import Path
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import select, update, delete
from .db import Session, init_db
from .models import Job, Source
from .services import add_log, snapshot, job_dict
from .verified_jobs import verify_url
from .live_collectors import collect_from_careerviet, collect_from_itviec, collect_from_remotive, collect_from_remoteok

SOURCES = [('Remotive','https://remotive.com/api/remote-jobs?search=AI',collect_from_remotive,8),
           ('Remote OK','https://remoteok.com/api',collect_from_remoteok,6),
           ('CareerViet','https://careerviet.vn/',collect_from_careerviet,12),
           ('ITviec','https://itviec.com/it-jobs',collect_from_itviec,1)]


def verify_row(row):
    try:
        verify_url(row['apply_url'],row['title'])
        return {'id':row['id'],'url':row['apply_url'],'status':200}
    except Exception as exc:
        return {'id':row['id'],'url':row['apply_url'],'status':'rejected','reason':str(exc)}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--replace-unverified',action='store_true')
    parser.add_argument('--verify-only',action='store_true')
    args=parser.parse_args()
    init_db()
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder=Path('reports'); folder.mkdir(exist_ok=True)
    counts={}
    with Session() as db:
        if not args.verify_only:
            backup=[job_dict(j) for j in db.scalars(select(Job)).all()]
            (folder/f'jobs-before-{stamp}.json').write_text(json.dumps(backup,ensure_ascii=False,indent=2),encoding='utf-8')
            if args.replace_unverified:
                db.execute(update(Job).values(is_active=False))
            for name,url,collector,quota in SOURCES:
                source=db.scalar(select(Source).where(Source.url==url))
                if not source:
                    source=Source(name=name,url=url,type='job_board',status='active'); db.add(source); db.flush()
                count=collector(db,source,quota)
                counts[name]=count
                source.total_crawled += count
                source.last_crawled_at=datetime.now(timezone.utc)
                add_log(db,name,'INFO',f'Live sync: {count} verified records (insert/update)')
                print(f'{name}: {count}',flush=True)
            if not sum(counts.values()):
                db.rollback()
                raise SystemExit('No verified jobs received; database left unchanged')
            if args.replace_unverified:
                # Original rows remain recoverable in the timestamped backup.
                db.execute(delete(Job).where(Job.is_active.is_(False)))
            snapshot(db)
            db.commit()
        rows=[job_dict(j) for j in db.scalars(select(Job)).all()]
        with ThreadPoolExecutor(max_workers=1) as pool:
            checks=list(pool.map(verify_row,rows))
        rejected=[r for r in checks if r['status']!=200]
        if rejected:
            rejected_ids={r['id'] for r in rejected}
            (folder/f'rejected-{stamp}.json').write_text(json.dumps([r for r in rows if r['id'] in rejected_ids],ensure_ascii=False,indent=2),encoding='utf-8')
        for row in rejected:
            if args.replace_unverified:
                db.delete(db.get(Job,row['id']))
            else:
                db.get(Job,row['id']).is_active=False
            add_log(db,'Link validator','WARN',f"Hidden #{row['id']}: {row['reason']}")
        db.commit()
        report={'checked_at':datetime.now(timezone.utc).isoformat(),'sources':counts,'total':len(checks),'passed':len(checks)-len(rejected),'rejected':len(rejected),'checks':checks}
        path=folder/f'links-{stamp}.json'
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'report':str(path),'total':report['total'],'passed':report['passed'],'rejected':report['rejected']}),flush=True)
    if os.getenv('REDIS_URL'):
        import redis
        cache=redis.Redis.from_url(os.environ['REDIS_URL'])
        for key in cache.scan_iter('jobs:*'):cache.delete(key)
    if rejected:raise SystemExit(1)


if __name__=='__main__':main()
