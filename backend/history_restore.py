"""Merge a separately restored PostgreSQL backup. Dry-run unless --apply is explicit."""
import argparse
import json
from datetime import datetime,timezone
from urllib.parse import urlparse,parse_qsl,urlencode,urlunparse
from sqlalchemy import MetaData,Table,select,create_engine


def job_url(value):
    parsed=urlparse(value or '')
    if not parsed.hostname or parsed.path in ('','/'):return None
    query=[(k,v) for k,v in parse_qsl(parsed.query,keep_blank_values=True) if not k.lower().startswith('utm_')]
    return urlunparse(('https',parsed.hostname.removeprefix('www.'),parsed.path.rstrip('/'),'',urlencode(sorted(query)),''))


def merge_history(source_engine,target_engine,apply=False):
    if source_engine is target_engine:raise ValueError('Source and target must be different databases')
    report={'mode':'apply' if apply else 'dry-run','checked_at':datetime.now(timezone.utc).isoformat(),'tables':{}}
    with source_engine.connect() as origin, target_engine.begin() as target:
        if source_engine.dialect.name=='postgresql':origin.exec_driver_sql('SET TRANSACTION READ ONLY')
        if target_engine.dialect.name=='postgresql':
            if apply:target.exec_driver_sql('SELECT pg_advisory_xact_lock(62463702)')
            else:target.exec_driver_sql('SET TRANSACTION READ ONLY')
        for name in ('crawler_sources','job_postings','audit_logs','market_trends_history'):
            source=Table(name,MetaData(),autoload_with=origin)
            destination=Table(name,MetaData(),autoload_with=target)
            columns=set(destination.columns.keys())-{'id'}
            count={'inserted' if apply else 'would_insert':0,'already_present':0,'skipped_demo':0}
            if name=='job_postings':
                hashes={r[0] for r in target.execute(select(destination.c.content_hash))}
                urls={u for row in target.execute(select(destination.c.source_url,destination.c.apply_url)) for value in row if (u:=job_url(value))}
            elif name=='audit_logs':
                existing={tuple(row) for row in target.execute(select(destination.c.time,destination.c.source,destination.c.level,destination.c.msg))}
            elif name=='crawler_sources':existing={row[0] for row in target.execute(select(destination.c.url))}
            else:existing={tuple(row) for row in target.execute(select(destination.c.industry_id,destination.c.snapshot_date))}
            for row in origin.execute(select(source).execution_options(yield_per=500)).mappings():
                values={k:v for k,v in row.items() if k in columns}
                if name=='job_postings':
                    if values.get('is_demo'):count['skipped_demo']+=1;continue
                    row_urls={u for key in ('source_url','apply_url') if (u:=job_url(values.get(key)))}
                    duplicate=values['content_hash'] in hashes or bool(row_urls & urls)
                    hashes.add(values['content_hash']);urls.update(row_urls)
                else:
                    key=(values['time'],values['source'],values['level'],values['msg']) if name=='audit_logs' else values['url'] if name=='crawler_sources' else (values['industry_id'],values['snapshot_date'])
                    duplicate=key in existing;existing.add(key)
                if duplicate:count['already_present']+=1;continue
                if name=='crawler_sources':values['status']='paused'  # Do not silently enable old crawlers.
                if apply:
                    if name in ('job_postings','crawler_sources','market_trends_history'):
                        if target_engine.dialect.name=='postgresql':from sqlalchemy.dialects.postgresql import insert
                        else:from sqlalchemy.dialects.sqlite import insert
                        result=target.execute(insert(destination).values(**values).on_conflict_do_nothing())
                        if result.rowcount==0:count['already_present']+=1;continue
                    else:target.execute(destination.insert().values(**values))
                count['inserted' if apply else 'would_insert']+=1
            report['tables'][name]=count
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-database',required=True)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    from .db import engine
    if engine.dialect.name!='postgresql':raise SystemExit('Run inside the configured PostgreSQL Web/Crawler environment.')
    if not args.source_database.startswith('careerhub_recovery_') or args.source_database==engine.url.database:
        raise SystemExit('Source must be a separate careerhub_recovery_* database restored and checked first.')
    source=create_engine(engine.url.set(database=args.source_database))
    try:
        result=merge_history(source,engine,args.apply)
        result['source_database']=args.source_database;result['target_database']=engine.url.database
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except Exception as exc:
        raise SystemExit('History merge failed and target transaction rolled back: '+type(exc).__name__) from None
    finally:source.dispose()


if __name__=='__main__':main()
