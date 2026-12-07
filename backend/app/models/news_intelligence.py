"""Additive intelligence records; ingestion never depends on AI availability."""
from datetime import date, datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class NewsTag(Base):
    __tablename__ = 'news_tags'
    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text('gen_random_uuid()'))
    name: Mapped[str] = mapped_column(sa.String(80), unique=True)


class NewsItemTag(Base):
    __tablename__ = 'news_item_tags'
    news_item_id: Mapped[UUID] = mapped_column(sa.ForeignKey('news_items.id', ondelete='CASCADE'), primary_key=True)
    tag_id: Mapped[UUID] = mapped_column(sa.ForeignKey('news_tags.id', ondelete='RESTRICT'), primary_key=True)


class NewsEvent(Base):
    __tablename__ = 'news_events'
    __table_args__ = (
        sa.CheckConstraint("status IN ('active','archived','merged')", name='ck_news_events_status'),
        sa.CheckConstraint('version >= 1', name='ck_news_events_version'),
        sa.Index('idx_news_events_updated', sa.text('updated_at DESC')),
    )
    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text('gen_random_uuid()'))
    title: Mapped[str] = mapped_column(sa.String(300))
    summary: Mapped[str] = mapped_column(sa.Text(), server_default=sa.text("''"))
    status: Mapped[str] = mapped_column(sa.String(20), server_default=sa.text("'active'"))
    version: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.text('1'))
    merged_into_id: Mapped[UUID | None] = mapped_column(sa.ForeignKey('news_events.id', ondelete='RESTRICT'))
    first_seen_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class NewsEventItem(Base):
    __tablename__ = 'news_event_items'
    event_id: Mapped[UUID] = mapped_column(sa.ForeignKey('news_events.id', ondelete='RESTRICT'), primary_key=True)
    news_item_id: Mapped[UUID] = mapped_column(sa.ForeignKey('news_items.id', ondelete='RESTRICT'), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    __table_args__ = (sa.Index('idx_news_event_items_item', 'news_item_id'),)


class NewsEventChange(Base):
    __tablename__ = 'news_event_changes'
    __table_args__ = (sa.Index('idx_news_event_changes_time', 'event_id', sa.text('created_at DESC')),)
    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text('gen_random_uuid()'))
    event_id: Mapped[UUID] = mapped_column(sa.ForeignKey('news_events.id', ondelete='RESTRICT'))
    actor_id: Mapped[UUID | None] = mapped_column(sa.ForeignKey('app_users.id', ondelete='SET NULL'))
    action: Mapped[str] = mapped_column(sa.String(30))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class NewsAIAnalysis(Base):
    __tablename__ = 'news_ai_analyses'
    __table_args__ = (
        sa.CheckConstraint("kind IN ('analysis','daily','topics')", name='ck_news_ai_kind'),
        sa.CheckConstraint("status IN ('queued','running','success','failed','unknown','cancelled')", name='ck_news_ai_status'),
        sa.Index('idx_news_ai_created', sa.text('created_at DESC')),
    )
    id: Mapped[UUID] = mapped_column(sa.ForeignKey('background_jobs.id', ondelete='RESTRICT'), primary_key=True)
    kind: Mapped[str] = mapped_column(sa.String(20))
    status: Mapped[str] = mapped_column(sa.String(20), server_default=sa.text("'queued'"))
    provider_id: Mapped[UUID | None] = mapped_column(sa.ForeignKey('ai_providers.id', ondelete='SET NULL'))
    provider_name: Mapped[str] = mapped_column(sa.String(160))
    model: Mapped[str] = mapped_column(sa.String(160))
    prompt_version: Mapped[int] = mapped_column(sa.Integer())
    schema_hash: Mapped[str] = mapped_column(sa.String(64))
    input_hash: Mapped[str] = mapped_column(sa.String(64))
    references: Mapped[list[Any]] = mapped_column(JSONB())
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB())
    applied_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    generated_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class NewsDailyReport(Base):
    __tablename__ = 'news_daily_reports'
    __table_args__ = (sa.Index('idx_news_daily_date', 'report_date', sa.text('created_at DESC')),)
    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text('gen_random_uuid()'))
    analysis_id: Mapped[UUID] = mapped_column(sa.ForeignKey('news_ai_analyses.id', ondelete='RESTRICT'), unique=True)
    report_date: Mapped[date] = mapped_column(sa.Date())
    title: Mapped[str] = mapped_column(sa.String(300))
    summary: Mapped[str] = mapped_column(sa.Text())
    highlights: Mapped[list[Any]] = mapped_column(JSONB())
    caveats: Mapped[list[Any]] = mapped_column(JSONB())
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class NewsTopic(Base):
    __tablename__ = 'news_topics'
    __table_args__ = (
        sa.CheckConstraint("status IN ('inbox','selected','rejected','drafted')", name='ck_news_topics_status'),
        sa.CheckConstraint('version >= 1', name='ck_news_topics_version'),
        sa.UniqueConstraint('analysis_id', 'position', name='uq_news_topics_analysis_position'),
        sa.Index('idx_news_topics_updated', sa.text('updated_at DESC')),
    )
    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text('gen_random_uuid()'))
    analysis_id: Mapped[UUID | None] = mapped_column(sa.ForeignKey('news_ai_analyses.id', ondelete='RESTRICT'))
    position: Mapped[int | None] = mapped_column(sa.SmallInteger())
    title: Mapped[str] = mapped_column(sa.String(300))
    rationale: Mapped[str] = mapped_column(sa.Text())
    scores: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(sa.String(20), server_default=sa.text("'inbox'"))
    favorite: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.false())
    version: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.text('1'))
    idea_id: Mapped[UUID | None] = mapped_column(sa.ForeignKey('ideas.id', ondelete='RESTRICT'), unique=True)
    document_id: Mapped[UUID | None] = mapped_column(sa.ForeignKey('documents.id', ondelete='RESTRICT'), unique=True)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class NewsTopicReference(Base):
    __tablename__ = 'news_topic_references'
    topic_id: Mapped[UUID] = mapped_column(sa.ForeignKey('news_topics.id', ondelete='RESTRICT'), primary_key=True)
    news_item_id: Mapped[UUID] = mapped_column(sa.ForeignKey('news_items.id', ondelete='RESTRICT'), primary_key=True)
    title_snapshot: Mapped[str] = mapped_column(sa.String(1000))
    url_snapshot: Mapped[str | None] = mapped_column(sa.Text())
    source_name_snapshot: Mapped[str] = mapped_column(sa.String(160))
    __table_args__ = (sa.Index('idx_news_topic_references_item', 'news_item_id'),)
