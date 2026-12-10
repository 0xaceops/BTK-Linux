import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select
from .db import Session, init_db
from .models import Job, Source


def seed():
    init_db()
    data = json.loads((Path(__file__).resolve().parent.parent / "seed_data.json").read_text(encoding="utf-8"))
    with Session.begin() as db:
        from .news import seed_news_sources
        seed_news_sources(db)
        from .international_sources import seed_international_sources
        seed_international_sources(db)
        from .company_sources import seed_company_sources
        seed_company_sources(db)
        for item in data["JOBS"]:
            if os.getenv('SEED_DEMO', '0') != '1':
                continue
            digest = hashlib.md5((item["title"].strip().casefold() + "|" + item["company"].strip().casefold()).encode()).hexdigest()
            if db.scalar(select(Job.id).where(Job.content_hash == digest)):
                continue
            fields = {k: v for k, v in item.items() if k in Job.__table__.columns.keys() and k not in {"id", "created_at"}}
            fields["content_hash"] = digest
            fields["is_demo"] = True
            try:
                fields["created_at"] = datetime.strptime(item["created_at"], "%d/%m/%Y").replace(tzinfo=timezone.utc)
            except (KeyError, ValueError):
                pass
            db.add(Job(**fields))
        from .vietnam_sources import CATALOG
        from .source_health import repair_known_urls, source_key
        repair_known_urls(db, db.scalars(select(Source).order_by(Source.id)).all())
        public_vn = [dict(name=p['name'], url=p['url'], type='job_board', status='active') for p in CATALOG.values()]
        public_vn.append(dict(name='CareerViet Việt Nam', url='https://careerviet.vn/', type='job_board', status='active'))
        for item in data["SOURCES"] + public_vn:
            known = {source_key(s.url) for s in db.scalars(select(Source)).all()}
            if source_key(item['url']) not in known:
                db.add(Source(name=item["name"], type=item["type"], url=source_key(item["url"]), status=item["status"], total_crawled=0))


if __name__ == "__main__":
    seed()
