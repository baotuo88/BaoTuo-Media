from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AppUser(Base):
    __tablename__ = "app_users"
    __table_args__ = (sa.Index('uq_app_users_single_admin', sa.text('(true)'), unique=True),)

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    username: Mapped[str] = mapped_column(sa.String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(sa.Text())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(sa.String(120), primary_key=True)
    value_json: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    is_secret: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("FALSE"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


class AIProvider(Base):
    __tablename__ = "ai_providers"
    __table_args__ = (
        sa.CheckConstraint("provider_type IN ('llm','image')"),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column(sa.String(120))
    provider_type: Mapped[str] = mapped_column(sa.String(30))
    protocol: Mapped[str] = mapped_column(sa.String(50))
    base_url: Mapped[str | None] = mapped_column(sa.Text())
    api_key_ciphertext: Mapped[str | None] = mapped_column(sa.Text())
    default_model: Mapped[str | None] = mapped_column(sa.String(160))
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    is_enabled: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("TRUE"))
    is_default: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("FALSE"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


class Persona(Base):
    __tablename__ = "personas"

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column(sa.String(120))
    audience: Mapped[str | None] = mapped_column(sa.Text())
    tone: Mapped[str | None] = mapped_column(sa.Text())
    expertise: Mapped[str | None] = mapped_column(sa.Text())
    style_rules: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    banned_terms: Mapped[list[Any]] = mapped_column(JSONB(), server_default=sa.text("'[]'::jsonb"))
    preferred_terms: Mapped[list[Any]] = mapped_column(JSONB(), server_default=sa.text("'[]'::jsonb"))
    is_default: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("FALSE"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


class PlatformDefinition(Base):
    __tablename__ = "platform_definitions"
    __table_args__ = (
        sa.CheckConstraint("region IN ('cn','global')"),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    platform_key: Mapped[str] = mapped_column(sa.String(60), unique=True)
    display_name: Mapped[str] = mapped_column(sa.String(100))
    region: Mapped[str] = mapped_column(sa.String(20))
    capabilities: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    constraints_json: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    publish_url: Mapped[str | None] = mapped_column(sa.Text())
    checklist: Mapped[list[Any]] = mapped_column(JSONB(), server_default=sa.text("'[]'::jsonb"))
    source_url: Mapped[str | None] = mapped_column(sa.Text())
    verified_at: Mapped[date | None] = mapped_column(sa.Date())
    is_enabled: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


class SocialAccount(Base):
    __tablename__ = "social_accounts"

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    platform_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("platform_definitions.id"))
    account_name: Mapped[str] = mapped_column(sa.String(160))
    profile_url: Mapped[str | None] = mapped_column(sa.Text())
    persona_id: Mapped[UUID | None] = mapped_column(sa.Uuid(), sa.ForeignKey("personas.id", ondelete="SET NULL"))
    notes: Mapped[str | None] = mapped_column(sa.Text())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


class Idea(Base):
    __tablename__ = "ideas"
    __table_args__ = (
        sa.CheckConstraint("priority BETWEEN 1 AND 5"),
        sa.Index("idx_ideas_status_updated", 'status', sa.text("updated_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    title: Mapped[str] = mapped_column(sa.String(300))
    summary: Mapped[str | None] = mapped_column(sa.Text())
    audience: Mapped[str | None] = mapped_column(sa.Text())
    content_pillar: Mapped[str | None] = mapped_column(sa.String(120))
    keywords: Mapped[list[Any]] = mapped_column(JSONB(), server_default=sa.text("'[]'::jsonb"))
    source_url: Mapped[str | None] = mapped_column(sa.Text())
    source_notes: Mapped[str | None] = mapped_column(sa.Text())
    priority: Mapped[int] = mapped_column(sa.SmallInteger(), server_default=sa.text("3"))
    status: Mapped[str] = mapped_column(sa.String(30), server_default=sa.text("'inbox'"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


    kind: Mapped[str] = mapped_column(sa.String(10), server_default=sa.text("'idea'"))
    favorite: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.false())


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        sa.Index("idx_documents_status_updated", 'status', sa.text("updated_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    idea_id: Mapped[UUID | None] = mapped_column(sa.Uuid(), sa.ForeignKey("ideas.id", ondelete="SET NULL"))
    persona_id: Mapped[UUID | None] = mapped_column(sa.Uuid(), sa.ForeignKey("personas.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(sa.String(300))
    subtitle: Mapped[str | None] = mapped_column(sa.String(500))
    body_markdown: Mapped[str] = mapped_column(sa.Text(), server_default=sa.text("''"))
    summary: Mapped[str | None] = mapped_column(sa.Text())
    status: Mapped[str] = mapped_column(sa.String(30), server_default=sa.text("'draft'"))
    current_version: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.text("1"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


    tags: Mapped[list] = mapped_column(JSONB, server_default=sa.text("'[]'::jsonb"))


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        sa.UniqueConstraint('document_id', 'version_no'),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    document_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("documents.id", ondelete="CASCADE"))
    version_no: Mapped[int] = mapped_column(sa.Integer())
    title: Mapped[str] = mapped_column(sa.String(300))
    body_markdown: Mapped[str] = mapped_column(sa.Text())
    change_note: Mapped[str | None] = mapped_column(sa.Text())
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


    details: Mapped[dict] = mapped_column(JSONB, server_default=sa.text("'{}'::jsonb"))


class MediaAsset(Base):
    __tablename__ = "media_assets"
    __table_args__ = (
        sa.Index("idx_media_created_at", sa.text("created_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    original_name: Mapped[str] = mapped_column(sa.Text())
    storage_path: Mapped[str] = mapped_column(sa.Text())
    mime_type: Mapped[str] = mapped_column(sa.String(120))
    size_bytes: Mapped[int] = mapped_column(sa.BigInteger())
    width: Mapped[int | None] = mapped_column(sa.Integer())
    height: Mapped[int | None] = mapped_column(sa.Integer())
    alt_text: Mapped[str | None] = mapped_column(sa.Text())
    source_type: Mapped[str] = mapped_column(sa.String(30), server_default=sa.text("'upload'"))
    source_note: Mapped[str | None] = mapped_column(sa.Text())
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


    sha256: Mapped[str | None] = mapped_column(sa.String(64))
    thumbnail: Mapped[str | None] = mapped_column(sa.Text())
    category: Mapped[str] = mapped_column(sa.String(80),server_default=sa.text("'general'"))
    tags: Mapped[list] = mapped_column(JSONB,server_default=sa.text("'[]'::jsonb"))
    provenance: Mapped[dict] = mapped_column(JSONB,server_default=sa.text("'{}'::jsonb"))
    job_id: Mapped[UUID | None] = mapped_column(sa.ForeignKey('background_jobs.id',ondelete='RESTRICT'))
    adopted_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    favorite: Mapped[bool] = mapped_column(server_default=sa.false())


class PlatformDraft(Base):
    __tablename__ = "platform_drafts"
    __table_args__ = (
        sa.Index("idx_platform_drafts_status", 'status', sa.text("updated_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    document_id: Mapped[UUID | None] = mapped_column(sa.Uuid(), sa.ForeignKey("documents.id", ondelete="SET NULL"))
    platform_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("platform_definitions.id"))
    social_account_id: Mapped[UUID | None] = mapped_column(sa.Uuid(), sa.ForeignKey("social_accounts.id", ondelete="SET NULL"))
    title: Mapped[str | None] = mapped_column(sa.String(500))
    body: Mapped[str] = mapped_column(sa.Text(), server_default=sa.text("''"))
    body_format: Mapped[str] = mapped_column(sa.String(30), server_default=sa.text("'markdown'"))
    summary: Mapped[str | None] = mapped_column(sa.Text())
    tags: Mapped[list[Any]] = mapped_column(JSONB(), server_default=sa.text("'[]'::jsonb"))
    media_asset_ids: Mapped[list[Any]] = mapped_column(JSONB(), server_default=sa.text("'[]'::jsonb"))
    platform_options: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(sa.String(30), server_default=sa.text("'draft'"))
    adaptation_version: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.text("1"))
    last_exported_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


    source_version_id: Mapped[UUID | None] = mapped_column(sa.ForeignKey('document_versions.id', ondelete='SET NULL'))
    source_snapshot: Mapped[dict] = mapped_column(JSONB, server_default=sa.text("'{}'::jsonb"))


class PublishingRecord(Base):
    __tablename__ = "publishing_records"
    __table_args__ = (
        sa.Index("idx_publishing_records_published_at", sa.text("published_at DESC")),
        sa.ForeignKeyConstraint(['platform_draft_id','revision_number'], ['platform_revisions.draft_id','platform_revisions.number'], name='fk_publishing_revision', ondelete='RESTRICT'),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    platform_draft_id: Mapped[UUID] = mapped_column(sa.Uuid(), sa.ForeignKey("platform_drafts.id", ondelete="RESTRICT"))
    social_account_id: Mapped[UUID | None] = mapped_column(sa.Uuid(), sa.ForeignKey("social_accounts.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(sa.String(30), server_default=sa.text("'ready'"))
    published_url: Mapped[str | None] = mapped_column(sa.Text())
    published_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSONB(), server_default=sa.text("'{}'::jsonb"))
    notes: Mapped[str | None] = mapped_column(sa.Text())
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


    revision_number: Mapped[int | None]
    exported_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    request_id: Mapped[UUID | None] = mapped_column(unique=True)


class PromptTemplate(Base):
    __tablename__ = "prompt_templates"
    __table_args__ = (
        sa.UniqueConstraint('template_key', 'version'),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    template_key: Mapped[str] = mapped_column(sa.String(100))
    version: Mapped[int] = mapped_column(sa.Integer())
    name: Mapped[str] = mapped_column(sa.String(160))
    system_prompt: Mapped[str] = mapped_column(sa.Text())
    user_template: Mapped[str] = mapped_column(sa.Text())
    variables: Mapped[list[Any]] = mapped_column(JSONB(), server_default=sa.text("'[]'::jsonb"))
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


    category: Mapped[str] = mapped_column(sa.String(40), server_default=sa.text("'custom'"))


class AIRun(Base):
    __tablename__ = "ai_runs"
    __table_args__ = (
        sa.Index("idx_ai_runs_created_at", sa.text("created_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    provider_id: Mapped[UUID | None] = mapped_column(sa.Uuid(), sa.ForeignKey("ai_providers.id", ondelete="SET NULL"))
    document_id: Mapped[UUID | None] = mapped_column(sa.Uuid(), sa.ForeignKey("documents.id", ondelete="SET NULL"))
    platform_draft_id: Mapped[UUID | None] = mapped_column(sa.Uuid(), sa.ForeignKey("platform_drafts.id", ondelete="SET NULL"))
    task_type: Mapped[str] = mapped_column(sa.String(60))
    model: Mapped[str | None] = mapped_column(sa.String(160))
    prompt_template_key: Mapped[str | None] = mapped_column(sa.String(100))
    prompt_version: Mapped[int | None] = mapped_column(sa.Integer())
    status: Mapped[str] = mapped_column(sa.String(30))
    input_tokens: Mapped[int | None] = mapped_column(sa.Integer())
    output_tokens: Mapped[int | None] = mapped_column(sa.Integer())
    estimated_cost: Mapped[Decimal | None] = mapped_column(sa.Numeric(14, 6))
    latency_ms: Mapped[int | None] = mapped_column(sa.Integer())
    error_code: Mapped[str | None] = mapped_column(sa.String(100))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))


class BackgroundJob(Base):
    __tablename__ = "background_jobs"
    __table_args__ = (
        sa.Index("idx_jobs_queue", 'status', 'run_after'),
    )

    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))
    job_type: Mapped[str] = mapped_column(sa.String(80))
    payload: Mapped[Any] = mapped_column(JSONB(), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(20), server_default=sa.text("'queued'"))
    attempts: Mapped[int] = mapped_column(sa.SmallInteger(), server_default=sa.text("0"))
    max_attempts: Mapped[int] = mapped_column(sa.SmallInteger(), server_default=sa.text("3"))
    run_after: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    locked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(sa.Text())
    idempotency_key: Mapped[str | None] = mapped_column(sa.String(180), unique=True)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.text("now()"))
