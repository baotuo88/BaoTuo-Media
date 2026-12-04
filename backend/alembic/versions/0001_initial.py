"""Frozen initial DDL from database/schema.sql; do not import live ORM metadata here."""
from alembic import op

revision = '0001_initial'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE EXTENSION IF NOT EXISTS pgcrypto""")
    op.execute("""CREATE TABLE app_users (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  username VARCHAR(80) NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE app_settings (
  key VARCHAR(120) PRIMARY KEY,
  value_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  is_secret BOOLEAN NOT NULL DEFAULT FALSE,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE ai_providers (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name VARCHAR(120) NOT NULL,
  provider_type VARCHAR(30) NOT NULL CHECK (provider_type IN ('llm','image')),
  protocol VARCHAR(50) NOT NULL,
  base_url TEXT,
  api_key_ciphertext TEXT,
  default_model VARCHAR(160),
  config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
  is_default BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE personas (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name VARCHAR(120) NOT NULL,
  audience TEXT,
  tone TEXT,
  expertise TEXT,
  style_rules JSONB NOT NULL DEFAULT '{}'::jsonb,
  banned_terms JSONB NOT NULL DEFAULT '[]'::jsonb,
  preferred_terms JSONB NOT NULL DEFAULT '[]'::jsonb,
  is_default BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE platform_definitions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  platform_key VARCHAR(60) NOT NULL UNIQUE,
  display_name VARCHAR(100) NOT NULL,
  region VARCHAR(20) NOT NULL CHECK (region IN ('cn','global')),
  capabilities JSONB NOT NULL DEFAULT '{}'::jsonb,
  constraints_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  publish_url TEXT,
  checklist JSONB NOT NULL DEFAULT '[]'::jsonb,
  source_url TEXT,
  verified_at DATE,
  is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE social_accounts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  platform_id UUID NOT NULL REFERENCES platform_definitions(id),
  account_name VARCHAR(160) NOT NULL,
  profile_url TEXT,
  persona_id UUID REFERENCES personas(id) ON DELETE SET NULL,
  notes TEXT,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE ideas (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  title VARCHAR(300) NOT NULL,
  summary TEXT,
  audience TEXT,
  content_pillar VARCHAR(120),
  keywords JSONB NOT NULL DEFAULT '[]'::jsonb,
  source_url TEXT,
  source_notes TEXT,
  priority SMALLINT NOT NULL DEFAULT 3 CHECK (priority BETWEEN 1 AND 5),
  status VARCHAR(30) NOT NULL DEFAULT 'inbox',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE documents (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  idea_id UUID REFERENCES ideas(id) ON DELETE SET NULL,
  persona_id UUID REFERENCES personas(id) ON DELETE SET NULL,
  title VARCHAR(300) NOT NULL,
  subtitle VARCHAR(500),
  body_markdown TEXT NOT NULL DEFAULT '',
  summary TEXT,
  status VARCHAR(30) NOT NULL DEFAULT 'draft',
  current_version INTEGER NOT NULL DEFAULT 1,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE document_versions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  version_no INTEGER NOT NULL,
  title VARCHAR(300) NOT NULL,
  body_markdown TEXT NOT NULL,
  change_note TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(document_id, version_no)
)""")
    op.execute("""CREATE TABLE media_assets (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  original_name TEXT NOT NULL,
  storage_path TEXT NOT NULL,
  mime_type VARCHAR(120) NOT NULL,
  size_bytes BIGINT NOT NULL,
  width INTEGER,
  height INTEGER,
  alt_text TEXT,
  source_type VARCHAR(30) NOT NULL DEFAULT 'upload',
  source_note TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE platform_drafts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  platform_id UUID NOT NULL REFERENCES platform_definitions(id),
  social_account_id UUID REFERENCES social_accounts(id) ON DELETE SET NULL,
  title VARCHAR(500),
  body TEXT NOT NULL DEFAULT '',
  body_format VARCHAR(30) NOT NULL DEFAULT 'markdown',
  summary TEXT,
  tags JSONB NOT NULL DEFAULT '[]'::jsonb,
  media_asset_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
  platform_options JSONB NOT NULL DEFAULT '{}'::jsonb,
  status VARCHAR(30) NOT NULL DEFAULT 'draft',
  adaptation_version INTEGER NOT NULL DEFAULT 1,
  last_exported_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE publishing_records (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  platform_draft_id UUID NOT NULL REFERENCES platform_drafts(id) ON DELETE CASCADE,
  social_account_id UUID REFERENCES social_accounts(id) ON DELETE SET NULL,
  status VARCHAR(30) NOT NULL DEFAULT 'ready',
  published_url TEXT,
  published_at TIMESTAMPTZ,
  metrics_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  notes TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE prompt_templates (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  template_key VARCHAR(100) NOT NULL,
  version INTEGER NOT NULL,
  name VARCHAR(160) NOT NULL,
  system_prompt TEXT NOT NULL,
  user_template TEXT NOT NULL,
  variables JSONB NOT NULL DEFAULT '[]'::jsonb,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(template_key, version)
)""")
    op.execute("""CREATE TABLE ai_runs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  provider_id UUID REFERENCES ai_providers(id) ON DELETE SET NULL,
  document_id UUID REFERENCES documents(id) ON DELETE SET NULL,
  platform_draft_id UUID REFERENCES platform_drafts(id) ON DELETE SET NULL,
  task_type VARCHAR(60) NOT NULL,
  model VARCHAR(160),
  prompt_template_key VARCHAR(100),
  prompt_version INTEGER,
  status VARCHAR(30) NOT NULL,
  input_tokens INTEGER,
  output_tokens INTEGER,
  estimated_cost NUMERIC(14,6),
  latency_ms INTEGER,
  error_code VARCHAR(100),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE background_jobs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  job_type VARCHAR(80) NOT NULL,
  payload JSONB NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'queued',
  attempts SMALLINT NOT NULL DEFAULT 0,
  max_attempts SMALLINT NOT NULL DEFAULT 3,
  run_after TIMESTAMPTZ NOT NULL DEFAULT now(),
  locked_at TIMESTAMPTZ,
  error_message TEXT,
  idempotency_key VARCHAR(180) UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE INDEX idx_ideas_status_updated ON ideas(status, updated_at DESC)""")
    op.execute("""CREATE INDEX idx_documents_status_updated ON documents(status, updated_at DESC)""")
    op.execute("""CREATE INDEX idx_platform_drafts_status ON platform_drafts(status, updated_at DESC)""")
    op.execute("""CREATE INDEX idx_publishing_records_published_at ON publishing_records(published_at DESC)""")
    op.execute("""CREATE INDEX idx_ai_runs_created_at ON ai_runs(created_at DESC)""")
    op.execute("""CREATE INDEX idx_jobs_queue ON background_jobs(status, run_after)""")
    op.execute("""CREATE INDEX idx_media_created_at ON media_assets(created_at DESC)""")


def downgrade() -> None:
    # pgcrypto may predate this migration and may have other consumers.
    op.drop_table("background_jobs")
    op.drop_table("ai_runs")
    op.drop_table("prompt_templates")
    op.drop_table("publishing_records")
    op.drop_table("platform_drafts")
    op.drop_table("media_assets")
    op.drop_table("document_versions")
    op.drop_table("documents")
    op.drop_table("ideas")
    op.drop_table("social_accounts")
    op.drop_table("platform_definitions")
    op.drop_table("personas")
    op.drop_table("ai_providers")
    op.drop_table("app_settings")
    op.drop_table("app_users")
