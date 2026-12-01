import os
from sqlalchemy import create_engine, text, inspect
from sqlalchemy.orm import sessionmaker
from .models import Base

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///careerhub.db")
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
Session = sessionmaker(bind=engine, expire_on_commit=False)


def init_db():
    Base.metadata.create_all(engine)
    stamp_type = 'TIMESTAMP WITH TIME ZONE' if engine.dialect.name == 'postgresql' else 'DATETIME'
    migrations = {
        'job_postings': {'market': "VARCHAR(20) NOT NULL DEFAULT 'unknown'", 'last_verified_at': stamp_type, 'validation_status': "VARCHAR(30) NOT NULL DEFAULT 'unknown'"},
        'crawler_sources': {'last_attempt_at': stamp_type, 'last_success_at': stamp_type, 'next_retry_at': stamp_type,
                            'last_result': "VARCHAR(40) NOT NULL DEFAULT 'unchecked'", 'last_error': "TEXT NOT NULL DEFAULT ''",
                            'last_synced': 'INTEGER NOT NULL DEFAULT 0', 'failure_count': 'INTEGER NOT NULL DEFAULT 0', 'crawl_cursor': 'INTEGER NOT NULL DEFAULT 0'},
        'market_trends_history': {'sample_signature': 'VARCHAR(64)'},
    }
    for table, additions in migrations.items():
        existing = {column['name'] for column in inspect(engine).get_columns(table)}
        for name, kind in additions.items():
            if name not in existing:
                with engine.begin() as conn:
                    conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {kind}'))
    if 'published_at' not in {column['name'] for column in inspect(engine).get_columns('job_postings')}:
        with engine.begin() as conn:
            conn.execute(text('ALTER TABLE job_postings ADD COLUMN published_at TIMESTAMP WITH TIME ZONE' if engine.dialect.name == 'postgresql' else 'ALTER TABLE job_postings ADD COLUMN published_at DATETIME'))
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_title_trgm ON job_postings USING gin (title gin_trgm_ops)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_company_trgm ON job_postings USING gin (company gin_trgm_ops)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_skills_trgm ON job_postings USING gin ((skills::text) gin_trgm_ops)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_vi_search ON job_postings USING gin (to_tsvector('simple', coalesce(title,'') || ' ' || coalesce(company,'') || ' ' || coalesce(description,'')))"))
