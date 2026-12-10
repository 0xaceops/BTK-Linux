from datetime import datetime, timezone
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, JSON, String, Text, Index
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "job_postings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    company: Mapped[str] = mapped_column(String(255))
    logo_url: Mapped[str] = mapped_column(String(255), default="/static/logos/default_company.svg")
    province: Mapped[str] = mapped_column(String(100), default="Toàn quốc / Remote")
    address: Mapped[str] = mapped_column(Text, default="")
    industry: Mapped[str] = mapped_column(String(50), default="other")
    sub_industry: Mapped[str] = mapped_column(String(50), default="")
    salary_min: Mapped[int | None] = mapped_column(Integer)
    salary_max: Mapped[int | None] = mapped_column(Integer)
    salary_display: Mapped[str] = mapped_column(String(100), default="Thỏa thuận")
    level: Mapped[str] = mapped_column(String(30), default="junior")
    job_type: Mapped[str] = mapped_column(String(30), default="fulltime")
    source: Mapped[str] = mapped_column(String(60))
    source_url: Mapped[str] = mapped_column(Text)
    apply_url: Mapped[str] = mapped_column(Text)
    skills: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str] = mapped_column(Text, default="")
    responsibilities: Mapped[list] = mapped_column(JSON, default=list)
    requirements: Mapped[list] = mapped_column(JSON, default=list)
    benefits: Mapped[list] = mapped_column(JSON, default=list)
    content_hash: Mapped[str] = mapped_column(String(32), unique=True)
    risk_score: Mapped[int] = mapped_column(Integer, default=0)
    is_flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    market: Mapped[str] = mapped_column(String(20), default='unknown')
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validation_status: Mapped[str] = mapped_column(String(30), default='unknown')
    __table_args__ = (
        CheckConstraint("risk_score BETWEEN 0 AND 100"),
        Index("ix_jobs_location_industry_date", "province", "industry", "created_at"),
    )


class Source(Base):
    __tablename__ = "crawler_sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    type: Mapped[str] = mapped_column(String(50))
    url: Mapped[str] = mapped_column(Text, unique=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    total_crawled: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_crawled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_result: Mapped[str] = mapped_column(String(40), default='unchecked')
    last_error: Mapped[str] = mapped_column(Text, default='')
    last_synced: Mapped[int] = mapped_column(Integer, default=0)
    failure_count: Mapped[int] = mapped_column(Integer, default=0)
    crawl_cursor: Mapped[int] = mapped_column(Integer, default=0)


class Trend(Base):
    __tablename__ = "market_trends_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    industry_id: Mapped[str] = mapped_column(String(50))
    snapshot_date: Mapped[datetime] = mapped_column(Date)
    active_jobs_count: Mapped[int] = mapped_column(Integer)
    growth_rate_pct: Mapped[float | None] = mapped_column(Float)
    avg_salary_vnd: Mapped[int | None] = mapped_column(Integer)
    sample_signature: Mapped[str | None] = mapped_column(String(64))
    __table_args__ = (Index("ix_trends_industry_date", "industry_id", "snapshot_date", unique=True),)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    time: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    source: Mapped[str] = mapped_column(String(100))
    level: Mapped[str] = mapped_column(String(10))
    msg: Mapped[str] = mapped_column(Text)


class NewsSource(Base):
    __tablename__ = 'market_news_sources'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True)
    publisher: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(160))
    feed_url: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default='active')
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str] = mapped_column(Text, default='')
    last_added: Mapped[int] = mapped_column(Integer, default=0)


class MachineLog(Base):
    __tablename__ = 'machine_logs'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    node_id: Mapped[str] = mapped_column(String(32))
    event_id: Mapped[str] = mapped_column(String(64))
    time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    source: Mapped[str] = mapped_column(String(100))
    level: Mapped[str] = mapped_column(String(10))
    message: Mapped[str] = mapped_column(Text)
    __table_args__ = (Index('ix_machine_logs_unique', 'node_id', 'event_id', unique=True),
                      Index('ix_machine_logs_node_time', 'node_id', 'time'))


class NewsArticle(Base):
    __tablename__ = 'market_news_articles'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey('market_news_sources.id'))
    publisher: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(320))
    excerpt: Mapped[str] = mapped_column(String(360), default='')
    url: Mapped[str] = mapped_column(Text)
    url_hash: Mapped[str] = mapped_column(String(64), unique=True)
    topic: Mapped[str] = mapped_column(String(30))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (Index('ix_market_news_date_topic', 'published_at', 'topic'),)
