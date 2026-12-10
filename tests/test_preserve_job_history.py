from datetime import datetime,timezone
from types import SimpleNamespace
from sqlalchemy import create_engine,select,func
from sqlalchemy.orm import sessionmaker
import pytest
from backend.models import Base,Job
import backend.sync_live as sync


def test_legacy_replace_sync_hides_but_does_not_delete_existing_history(tmp_path,monkeypatch):
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    factory=sessionmaker(bind=engine)
    def job(title,key):
        return Job(title=title,company='Test',source='Test',source_url='https://example.com/'+key,
                   apply_url='https://example.com/'+key,content_hash=key,published_at=datetime.now(timezone.utc))
    with factory.begin() as db:db.add(job('Old','old'))
    def collect(db,source,quota):db.add(job('New','new'));db.flush();return 1
    monkeypatch.chdir(tmp_path);monkeypatch.delenv('REDIS_URL',raising=False)
    monkeypatch.setattr(sync,'Session',factory);monkeypatch.setattr(sync,'init_db',lambda:None)
    monkeypatch.setattr(sync,'snapshot',lambda db:None)
    monkeypatch.setattr(sync,'SOURCES',[('Test','https://example.com/',collect,1)])
    monkeypatch.setattr(sync,'verify_row',lambda row:dict(id=row['id'],status=200 if row['title']=='New' else 'rejected',reason='Closed'))
    monkeypatch.setattr('sys.argv',['sync_live','--replace-unverified'])
    with pytest.raises(SystemExit):sync.main()
    with factory() as db:
        assert db.scalar(select(func.count(Job.id)))==2
        assert not db.scalar(select(Job).where(Job.title=='Old')).is_active
        assert db.scalar(select(Job).where(Job.title=='New')).is_active
