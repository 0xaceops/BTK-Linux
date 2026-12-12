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
            extension_exists = conn.scalar(text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm')"))
            if not extension_exists:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            existing_indexes = set(conn.scalars(text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema() AND tablename = 'job_postings'"
            )))
            indexes = {
                'ix_jobs_title_trgm': 'title gin_trgm_ops',
                'ix_jobs_company_trgm': 'company gin_trgm_ops',
                'ix_jobs_skills_trgm': '(skills::text) gin_trgm_ops',
                'ix_jobs_vi_search': "to_tsvector('simple', coalesce(title,'') || ' ' || coalesce(company,'') || ' ' || coalesce(description,''))",
            }
            # Even CREATE INDEX IF NOT EXISTS takes a table lock before checking
            # the name. Skip existing indexes so a crawler transaction cannot
            # block every Web startup on an already initialized database.
            for name, expression in indexes.items():
                if name not in existing_indexes:
                    conn.execute(text(f'CREATE INDEX IF NOT EXISTS {name} ON job_postings USING gin ({expression})'))
