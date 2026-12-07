"""Add non-destructive News Intelligence persistence foundation.

No sources or sample news are seeded by this migration.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0008_news_foundation'
down_revision = '0007_operations'
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        'news_sources',
        sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('source_key', sa.String(120), nullable=False),
        sa.Column('name', sa.String(160), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('platform_key', sa.String(60)),
        sa.Column('feed_url', sa.Text()),
        sa.Column('adapter_key', sa.String(100)),
        sa.Column('verification_status', sa.String(20), server_default=sa.text("'unverified'"), nullable=False),
        sa.Column('verification_type', sa.String(30)),
        sa.Column('verified_at', sa.DateTime(timezone=True)),
        sa.Column('verification_note', sa.String(500)),
        sa.Column('enabled', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('terms_url', sa.Text()),
        sa.Column('terms_reviewed_at', sa.DateTime(timezone=True)),
        sa.Column('poll_interval_seconds', sa.Integer(), server_default=sa.text('1800'), nullable=False),
        sa.Column('category', sa.String(80), server_default=sa.text("'general'"), nullable=False),
        sa.Column('keywords', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('last_attempt_at', sa.DateTime(timezone=True)),
        sa.Column('last_success_at', sa.DateTime(timezone=True)),
        sa.Column('next_crawl_at', sa.DateTime(timezone=True)),
        sa.Column('safe_error_code', sa.String(100)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True)),
        sa.CheckConstraint("kind IN ('rss','hotlist','manual')", name='ck_news_sources_kind'),
        sa.CheckConstraint("verification_status IN ('unverified','verified')", name='ck_news_sources_verification'),
        sa.CheckConstraint("verification_status = 'unverified' OR (verified_at IS NOT NULL AND verification_type IS NOT NULL AND terms_reviewed_at IS NOT NULL AND terms_url IS NOT NULL)", name='ck_news_sources_verification_evidence'),
        sa.CheckConstraint('poll_interval_seconds BETWEEN 60 AND 86400', name='ck_news_sources_poll_interval'),
        sa.CheckConstraint("(enabled = FALSE) OR (verification_status = 'verified' AND terms_reviewed_at IS NOT NULL)", name='ck_news_sources_enabled_verified'),
        sa.CheckConstraint("(kind = 'rss' AND feed_url IS NOT NULL AND platform_key IS NULL) OR (kind = 'hotlist' AND feed_url IS NULL AND platform_key IS NOT NULL) OR (kind = 'manual' AND feed_url IS NULL AND platform_key IS NULL)", name='ck_news_sources_kind_config'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_key'),
    )
    op.create_index('idx_news_sources_schedule', 'news_sources', ['enabled', 'verification_status', 'next_crawl_at'])
    op.create_index('idx_news_sources_kind_platform', 'news_sources', ['kind', 'platform_key'])

    op.create_table(
        'news_crawl_tasks',
        sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('background_job_id', sa.Uuid()),
        sa.Column('trigger', sa.String(20), nullable=False),
        sa.Column('status', sa.String(20), server_default=sa.text("'queued'"), nullable=False),
        sa.Column('idempotency_key', sa.String(180)),
        sa.Column('attempt', sa.SmallInteger(), server_default=sa.text('0'), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True)),
        sa.Column('finished_at', sa.DateTime(timezone=True)),
        sa.Column('next_retry_at', sa.DateTime(timezone=True)),
        sa.Column('items_seen', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('items_created', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('safe_error_code', sa.String(100)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("trigger IN ('manual','scheduler','retry','system')", name='ck_news_crawl_tasks_trigger'),
        sa.CheckConstraint("status IN ('queued','running','succeeded','partial','failed','cancelled','unknown')", name='ck_news_crawl_tasks_status'),
        sa.CheckConstraint('attempt >= 0 AND items_seen >= 0 AND items_created >= 0', name='ck_news_crawl_tasks_counts'),
        sa.UniqueConstraint('id', 'source_id', name='uq_news_crawl_tasks_id_source'),
        sa.ForeignKeyConstraint(['background_job_id'], ['background_jobs.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['source_id'], ['news_sources.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('idempotency_key'),
    )
    op.create_index('idx_news_tasks_source_created', 'news_crawl_tasks', ['source_id', sa.text('created_at DESC')])
    op.create_index('idx_news_tasks_status_created', 'news_crawl_tasks', ['status', sa.text('created_at DESC')])

    op.create_table(
        'news_crawl_logs',
        sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('level', sa.String(10), server_default=sa.text("'info'"), nullable=False),
        sa.Column('phase', sa.String(40), nullable=False),
        sa.Column('safe_error_code', sa.String(100)),
        sa.Column('safe_message', sa.String(500)),
        sa.Column('redacted_host', sa.String(253)),
        sa.Column('http_status', sa.SmallInteger()),
        sa.Column('elapsed_ms', sa.Integer()),
        sa.Column('safe_metadata', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('occurred_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("level IN ('info','warning','error')", name='ck_news_crawl_logs_level'),
        sa.ForeignKeyConstraint(['task_id', 'source_id'], ['news_crawl_tasks.id', 'news_crawl_tasks.source_id'], name='fk_news_crawl_logs_task_source', ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['source_id'], ['news_sources.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['task_id'], ['news_crawl_tasks.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('idx_news_crawl_logs_task_time', 'news_crawl_logs', ['task_id', sa.text('occurred_at DESC')])
    op.create_index('idx_news_crawl_logs_source_time', 'news_crawl_logs', ['source_id', sa.text('occurred_at DESC')])

    op.create_table(
        'news_items',
        sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('source_native_id', sa.String(500)),
        sa.Column('canonical_url', sa.Text()),
        sa.Column('canonical_url_hash', sa.String(64)),
        sa.Column('title', sa.String(1000), nullable=False),
        sa.Column('published_at', sa.DateTime(timezone=True)),
        sa.Column('author', sa.String(300)),
        sa.Column('summary', sa.Text()),
        sa.Column('source_name_snapshot', sa.String(160), nullable=False),
        sa.Column('language', sa.String(35)),
        sa.Column('content_hash', sa.String(64)),
        sa.Column('category', sa.String(80), server_default=sa.text("'general'"), nullable=False),
        sa.Column('favorite', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('safe_metadata', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('first_seen_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('length(title) BETWEEN 1 AND 1000', name='ck_news_items_title'),
        sa.UniqueConstraint('id', 'source_id', name='uq_news_items_id_source'),
        sa.ForeignKeyConstraint(['source_id'], ['news_sources.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_id', 'source_native_id', name='uq_news_items_source_native'),
    )
    op.create_index('idx_news_items_first_seen', 'news_items', [sa.text('first_seen_at DESC')])
    op.create_index('idx_news_items_published', 'news_items', [sa.text('published_at DESC')])
    op.create_index('idx_news_items_source_seen', 'news_items', ['source_id', sa.text('first_seen_at DESC')])
    op.create_index('uq_news_items_source_url_hash', 'news_items', ['source_id', 'canonical_url_hash'], unique=True, postgresql_where=sa.text('canonical_url_hash IS NOT NULL'))

    op.create_table(
        'news_contents',
        sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('news_item_id', sa.Uuid(), nullable=False),
        sa.Column('body_text', sa.Text()),
        sa.Column('body_hash', sa.String(64)),
        sa.Column('byte_count', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('char_count', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('extraction_status', sa.String(20), server_default=sa.text("'not_requested'"), nullable=False),
        sa.Column('engine', sa.String(80)),
        sa.Column('engine_version', sa.String(80)),
        sa.Column('extracted_at', sa.DateTime(timezone=True)),
        sa.Column('safe_error_code', sa.String(100)),
        sa.Column('rights_status', sa.String(30), server_default=sa.text("'unknown'"), nullable=False),
        sa.Column('retention_expires_at', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("extraction_status IN ('not_requested','pending','available','failed')", name='ck_news_contents_status'),
        sa.CheckConstraint('byte_count >= 0 AND char_count >= 0', name='ck_news_contents_counts'),
        sa.ForeignKeyConstraint(['news_item_id'], ['news_items.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('news_item_id'),
    )
    op.create_index('idx_news_contents_status_time', 'news_contents', ['extraction_status', sa.text('extracted_at DESC')])

    op.create_table(
        'news_hot_snapshots',
        sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('crawl_task_id', sa.Uuid(), nullable=False),
        sa.Column('news_item_id', sa.Uuid()),
        sa.Column('list_key', sa.String(100), server_default=sa.text("'default'"), nullable=False),
        sa.Column('rank', sa.Integer(), nullable=False),
        sa.Column('title_snapshot', sa.String(1000), nullable=False),
        sa.Column('url_snapshot', sa.Text()),
        sa.Column('heat_value', sa.Numeric(24, 6)),
        sa.Column('heat_unit', sa.String(60)),
        sa.Column('captured_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('rank >= 1', name='ck_news_hot_snapshots_rank'),
        sa.CheckConstraint('heat_value IS NULL OR heat_value >= 0', name='ck_news_hot_snapshots_heat'),
        sa.ForeignKeyConstraint(['crawl_task_id', 'source_id'], ['news_crawl_tasks.id', 'news_crawl_tasks.source_id'], name='fk_news_hot_snapshots_task_source', ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['news_item_id', 'source_id'], ['news_items.id', 'news_items.source_id'], name='fk_news_hot_snapshots_item_source', ondelete='SET NULL (news_item_id)'),
        sa.ForeignKeyConstraint(['crawl_task_id'], ['news_crawl_tasks.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['news_item_id'], ['news_items.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['source_id'], ['news_sources.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('crawl_task_id', 'list_key', 'rank', name='uq_news_hot_snapshots_run_rank'),
    )
    op.create_index('idx_news_hot_source_list_time', 'news_hot_snapshots', ['source_id', 'list_key', sa.text('captured_at DESC')])
    op.create_index('idx_news_hot_item_time', 'news_hot_snapshots', ['news_item_id', sa.text('captured_at DESC')])


def downgrade():
    op.drop_table('news_hot_snapshots')
    op.drop_table('news_contents')
    op.drop_table('news_items')
    op.drop_table('news_crawl_logs')
    op.drop_table('news_crawl_tasks')
    op.drop_table('news_sources')
