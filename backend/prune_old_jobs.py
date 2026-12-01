"""Hide saved jobs outside the source-date window, retaining an audit report."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from .db import Session
from .job_freshness import deactivate_ineligible
from .services import add_log, snapshot, trends


def main():
    now = datetime.now(timezone.utc)
    folder = Path('reports'); folder.mkdir(exist_ok=True)
    path = folder / ('job-age-cleanup-' + now.strftime('%Y%m%dT%H%M%SZ') + '.json')
    with Session() as db:
        changes = deactivate_ineligible(db, now)
        report = {'checked_at':now.isoformat(), 'policy':'Ngày đăng gốc 0–29 ngày theo lịch UTC+7; không nhận ngày thiếu hoặc ở tương lai.', 'hidden':len(changes), 'records':changes}
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        add_log(db,'Ngày đăng gốc','INFO',f'Ẩn {len(changes)} tin ngoài giới hạn dưới 30 ngày; giữ bản ghi để đối chiếu.')
        snapshot(db)
        db.commit()
        report['coverage_after'] = trends(db)['coverage']
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if os.getenv('REDIS_URL'):
        import redis
        cache = redis.Redis.from_url(os.environ['REDIS_URL'])
        for key in cache.scan_iter('jobs:*'): cache.delete(key)
    print(json.dumps({'hidden':len(changes),'remaining_vietnam':report['coverage_after']['sample_jobs'],'report':str(path)},ensure_ascii=True))


if __name__ == '__main__': main()
