"""Persistent records for the News Intelligence module.

Records are populated only by explicit source management and verified collection;
no seed data is installed.
"""
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class NewsSource(Base):
    __tablename__ = "news_sources"
    __table_args__ = (
        sa.CheckConstraint("kind IN ('rss','hotlist','manual')", name="ck_news_sources_kind"),
        sa.CheckConstraint("verification_status IN ('unverified','verified')", name="ck_news_sources_verification"),
        sa.CheckConstraint("verification_status = 'unverified' OR (verified_at IS NOT NULL AND verification_type IS NOT NULL AND terms_reviewed_at IS NOT NULL AND terms_url IS NOT NULL)", name="ck_news_sources_verification_evidence"),
        sa.CheckConstraint("poll_interval_seconds BETWEEN 60 AND 86400", name="ck_news_sources_poll_interval"),
        sa.CheckConstraint("(enabled = FALSE) OR (verification_status = 'verified' AND terms_reviewed_at IS NOT NULL)", name="ck_news_sources_enabled_verified"),
        sa.CheckConstraint("(kind = 'rss' AND feed_url IS NOT NULL AND platform_key IS NULL) OR (kind = 'hotlist' AND feed_url IS NULL AND platform_key IS NOT NULL) OR (kind = 'manual' AND feed_url IS NULL AND platform_key IS NULL)", name="ck_news_sources_kind_config"),
        sa.CheckConstraint("hotlist_api_url IS NULL OR kind = 'hotlist'", name="ck_news_sources_http_kind"),
        sa.Index("idx_news_sources_schedule", "enabled", "verification_status", "next_crawl_at"),
        sa.Index("idx_news_sources_kind_platform", "kind", "platform_key"),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    source_key: Mapped[str] = mapped_column(sa.String(120), unique=True)
    name: Mapped[str] = mapped_column(sa.String(160))
    kind: Mapped[str] = mapped_column(sa.String(20))
    platform_key: Mapped[str | None] = mapped_column(sa.String(60))
    feed_url: Mapped[str | None] = mapped_column(sa.Text())
    adapter_key: Mapped[str | None] = mapped_column(sa.String(100))
    verification_status: Mapped[str] = mapped_column(sa.String(20), server_default=sa.text("'unverified'"))
    verification_type: Mapped[str | None] = mapped_column(sa.String(30))
    verified_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    verification_note: Mapped[str | None] = mapped_column(sa.String(500))
    enabled: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.false())
    terms_url: Mapped[str | None] = mapped_column(sa.Text())
    terms_reviewed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    poll_interval_seconds: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.text("1800"))
    category: Mapped[str] = mapped_column(sa.String(80), server_default=sa.text("'general'"))
    keywords: Mapped[list[Any]] = mapped_column(JSONB(), server_default=sa.text("'[]'::jsonb"))
    last_attempt_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    next_crawl_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    safe_error_code: Mapped[str | None] = mapped_column(sa.String(100))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    hotlist_api_url: Mapped[str | None] = mapped_column(sa.Text())


class NewsCrawlTask(Base):
    __tablename__ = "news_crawl_tasks"
    __table_args__ = (
        sa.CheckConstraint("trigger IN ('manual','scheduler','retry','system')", name="ck_news_crawl_tasks_trigger"),
        sa.CheckConstraint("status IN ('queued','running','succeeded','partial','failed','cancelled','unknown')", name="ck_news_crawl_tasks_status"),
        sa.CheckConstraint("attempt >= 0 AND items_seen >= 0 AND items_created >= 0", name="ck_news_crawl_tasks_counts"),
        sa.UniqueConstraint("id", "source_id", name="uq_news_crawl_tasks_id_source"),
        sa.ForeignKeyConstraint(["background_job_id"], ["background_jobs.id"], ondelete="SET NULL"),
        sa.Index("idx_news_tasks_source_created", "source_id", sa.text("created_at DESC")),
        sa.Index("idx_news_tasks_status_created", "status", sa.text("created_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    source_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("news_sources.id", ondelete="RESTRICT"))
    background_job_id: Mapped[UUID | None] = mapped_column(sa.Uuid())
    trigger: Mapped[str] = mapped_column(sa.String(20))
    status: Mapped[str] = mapped_column(sa.String(20), server_default=sa.text("'queued'"))
    idempotency_key: Mapped[str | None] = mapped_column(sa.String(180), unique=True)
    attempt: Mapped[int] = mapped_column(sa.SmallInteger(), server_default=sa.text("0"))
    started_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    next_retry_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    items_seen: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.text("0"))
    items_created: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.text("0"))
    safe_error_code: Mapped[str | None] = mapped_column(sa.String(100))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class NewsCrawlLog(Base):
    __tablename__ = "news_crawl_logs"
    __table_args__ = (
        sa.CheckConstraint("level IN ('info','warning','error')", name="ck_news_crawl_logs_level"),
        sa.ForeignKeyConstraint(
            ["task_id", "source_id"], ["news_crawl_tasks.id", "news_crawl_tasks.source_id"],
            name="fk_news_crawl_logs_task_source", ondelete="RESTRICT",
        ),
        sa.Index("idx_news_crawl_logs_task_time", "task_id", sa.text("occurred_at DESC")),
        sa.Index("idx_news_crawl_logs_source_time", "source_id", sa.text("occurred_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    task_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("news_crawl_tasks.id", ondelete="RESTRICT"))
    source_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("news_sources.id", ondelete="RESTRICT"))
    level: Mapped[str] = mapped_column(sa.String(10), server_default=sa.text("'info'"))
    phase: Mapped[str] = mapped_column(sa.String(40))
    safe_error_code: Mapped[str | None] = mapped_column(sa.String(100))
    safe_message: Mapped[str | None] = mapped_column(sa.String(500))
    redacted_host: Mapped[str | None] = mapped_column(sa.String(253))
    http_status: Mapped[int | None] = mapped_column(sa.SmallInteger())
    elapsed_ms: Mapped[int | None] = mapped_column(sa.Integer())
    safe_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    occurred_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class NewsItem(Base):
    __tablename__ = "news_items"
    __table_args__ = (
        sa.UniqueConstraint("source_id", "source_native_id", name="uq_news_items_source_native"),
        sa.UniqueConstraint("id", "source_id", name="uq_news_items_id_source"),
        sa.CheckConstraint("length(title) BETWEEN 1 AND 1000", name="ck_news_items_title"),
        sa.Index("idx_news_items_first_seen", sa.text("first_seen_at DESC")),
        sa.Index("idx_news_items_published", sa.text("published_at DESC")),
        sa.Index("idx_news_items_source_seen", "source_id", sa.text("first_seen_at DESC")),
        sa.Index("uq_news_items_source_url_hash", "source_id", "canonical_url_hash", unique=True, postgresql_where=sa.text("canonical_url_hash IS NOT NULL")),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    source_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("news_sources.id", ondelete="RESTRICT"))
    source_native_id: Mapped[str | None] = mapped_column(sa.String(500))
    canonical_url: Mapped[str | None] = mapped_column(sa.Text())
    canonical_url_hash: Mapped[str | None] = mapped_column(sa.String(64))
    title: Mapped[str] = mapped_column(sa.String(1000))
    published_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    author: Mapped[str | None] = mapped_column(sa.String(300))
    summary: Mapped[str | None] = mapped_column(sa.Text())
    source_name_snapshot: Mapped[str] = mapped_column(sa.String(160))
    language: Mapped[str | None] = mapped_column(sa.String(35))
    content_hash: Mapped[str | None] = mapped_column(sa.String(64))
    category: Mapped[str] = mapped_column(sa.String(80), server_default=sa.text("'general'"))
    favorite: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.false())
    safe_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    first_seen_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    last_seen_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class NewsContent(Base):
    __tablename__ = "news_contents"
    __table_args__ = (
        sa.CheckConstraint("extraction_status IN ('not_requested','pending','available','failed')", name="ck_news_contents_status"),
        sa.CheckConstraint("byte_count >= 0 AND char_count >= 0", name="ck_news_contents_counts"),
        sa.Index("idx_news_contents_status_time", "extraction_status", sa.text("extracted_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    news_item_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("news_items.id", ondelete="RESTRICT"), unique=True)
    body_text: Mapped[str | None] = mapped_column(sa.Text())
    body_hash: Mapped[str | None] = mapped_column(sa.String(64))
    byte_count: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.text("0"))
    char_count: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.text("0"))
    extraction_status: Mapped[str] = mapped_column(sa.String(20), server_default=sa.text("'not_requested'"))
    engine: Mapped[str | None] = mapped_column(sa.String(80))
    engine_version: Mapped[str | None] = mapped_column(sa.String(80))
    extracted_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    safe_error_code: Mapped[str | None] = mapped_column(sa.String(100))
    rights_status: Mapped[str] = mapped_column(sa.String(30), server_default=sa.text("'unknown'"))
    retention_expires_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class NewsHotSnapshot(Base):
    __tablename__ = "news_hot_snapshots"
    __table_args__ = (
        sa.CheckConstraint("rank >= 1", name="ck_news_hot_snapshots_rank"),
        sa.CheckConstraint("heat_value IS NULL OR heat_value >= 0", name="ck_news_hot_snapshots_heat"),
        sa.UniqueConstraint("crawl_task_id", "list_key", "rank", name="uq_news_hot_snapshots_run_rank"),
        sa.ForeignKeyConstraint(
            ["crawl_task_id", "source_id"], ["news_crawl_tasks.id", "news_crawl_tasks.source_id"],
            name="fk_news_hot_snapshots_task_source", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["news_item_id", "source_id"], ["news_items.id", "news_items.source_id"],
            name="fk_news_hot_snapshots_item_source", ondelete="SET NULL (news_item_id)",
        ),
        sa.Index("idx_news_hot_source_list_time", "source_id", "list_key", sa.text("captured_at DESC")),
        sa.Index("idx_news_hot_item_time", "news_item_id", sa.text("captured_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    source_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("news_sources.id", ondelete="RESTRICT"))
    crawl_task_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("news_crawl_tasks.id", ondelete="RESTRICT"))
    news_item_id: Mapped[UUID | None] = mapped_column(sa.Uuid(), sa.ForeignKey("news_items.id", ondelete="SET NULL"))
    list_key: Mapped[str] = mapped_column(sa.String(100), server_default=sa.text("'default'"))
    rank: Mapped[int] = mapped_column(sa.Integer())
    title_snapshot: Mapped[str] = mapped_column(sa.String(1000))
    url_snapshot: Mapped[str | None] = mapped_column(sa.Text())
    heat_value: Mapped[Decimal | None] = mapped_column(sa.Numeric(24, 6))
    heat_unit: Mapped[str | None] = mapped_column(sa.String(60))
    captured_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
