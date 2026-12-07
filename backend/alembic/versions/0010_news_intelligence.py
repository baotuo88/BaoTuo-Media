"""Add news intelligence tables without changing existing records or enabling services."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0010_news_intelligence'
down_revision = '0009_news_http_sources'
branch_labels = None
depends_on = None


def upgrade():
    # New tables only; existing business rows are untouched.
    op.create_table('news_events',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('summary', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('status', sa.String(length=20), server_default=sa.text("'active'"), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    sa.Column('merged_into_id', sa.Uuid(), nullable=True),
    sa.Column('first_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('active','archived','merged')", name='ck_news_events_status'),
    sa.CheckConstraint('version >= 1', name='ck_news_events_version'),
    sa.ForeignKeyConstraint(['merged_into_id'], ['news_events.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_news_events_updated', 'news_events', [sa.literal_column('updated_at DESC')], unique=False)
    op.create_table('news_tags',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_table('news_ai_analyses',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=20), server_default=sa.text("'queued'"), nullable=False),
    sa.Column('provider_id', sa.Uuid(), nullable=True),
    sa.Column('provider_name', sa.String(length=160), nullable=False),
    sa.Column('model', sa.String(length=160), nullable=False),
    sa.Column('prompt_version', sa.Integer(), nullable=False),
    sa.Column('schema_hash', sa.String(length=64), nullable=False),
    sa.Column('input_hash', sa.String(length=64), nullable=False),
    sa.Column('references', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('applied_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('generated_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('analysis','daily','topics')", name='ck_news_ai_kind'),
    sa.CheckConstraint("status IN ('queued','running','success','failed','unknown','cancelled')", name='ck_news_ai_status'),
    sa.ForeignKeyConstraint(['id'], ['background_jobs.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['provider_id'], ['ai_providers.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_news_ai_created', 'news_ai_analyses', [sa.literal_column('created_at DESC')], unique=False)
    op.create_table('news_event_changes',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('event_id', sa.Uuid(), nullable=False),
    sa.Column('actor_id', sa.Uuid(), nullable=True),
    sa.Column('action', sa.String(length=30), nullable=False),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['actor_id'], ['app_users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['event_id'], ['news_events.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_news_event_changes_time', 'news_event_changes', ['event_id', sa.literal_column('created_at DESC')], unique=False)
    op.create_table('news_daily_reports',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('analysis_id', sa.Uuid(), nullable=False),
    sa.Column('report_date', sa.Date(), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('summary', sa.Text(), nullable=False),
    sa.Column('highlights', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('caveats', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['analysis_id'], ['news_ai_analyses.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('analysis_id')
    )
    op.create_index('idx_news_daily_date', 'news_daily_reports', ['report_date', sa.literal_column('created_at DESC')], unique=False)
    op.create_table('news_event_items',
    sa.Column('event_id', sa.Uuid(), nullable=False),
    sa.Column('news_item_id', sa.Uuid(), nullable=False),
    sa.Column('added_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['event_id'], ['news_events.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['news_item_id'], ['news_items.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('event_id', 'news_item_id')
    )
    op.create_index('idx_news_event_items_item', 'news_event_items', ['news_item_id'], unique=False)
    op.create_table('news_item_tags',
    sa.Column('news_item_id', sa.Uuid(), nullable=False),
    sa.Column('tag_id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['news_item_id'], ['news_items.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tag_id'], ['news_tags.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('news_item_id', 'tag_id')
    )
    op.create_table('news_topics',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('analysis_id', sa.Uuid(), nullable=True),
    sa.Column('position', sa.SmallInteger(), nullable=True),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('rationale', sa.Text(), nullable=False),
    sa.Column('scores', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('status', sa.String(length=20), server_default=sa.text("'inbox'"), nullable=False),
    sa.Column('favorite', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    sa.Column('idea_id', sa.Uuid(), nullable=True),
    sa.Column('document_id', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('inbox','selected','rejected','drafted')", name='ck_news_topics_status'),
    sa.CheckConstraint('version >= 1', name='ck_news_topics_version'),
    sa.ForeignKeyConstraint(['analysis_id'], ['news_ai_analyses.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['idea_id'], ['ideas.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('analysis_id', 'position', name='uq_news_topics_analysis_position'),
    sa.UniqueConstraint('document_id'),
    sa.UniqueConstraint('idea_id')
    )
    op.create_index('idx_news_topics_updated', 'news_topics', [sa.literal_column('updated_at DESC')], unique=False)
    op.create_table('news_topic_references',
    sa.Column('topic_id', sa.Uuid(), nullable=False),
    sa.Column('news_item_id', sa.Uuid(), nullable=False),
    sa.Column('title_snapshot', sa.String(length=1000), nullable=False),
    sa.Column('url_snapshot', sa.Text(), nullable=True),
    sa.Column('source_name_snapshot', sa.String(length=160), nullable=False),
    sa.ForeignKeyConstraint(['news_item_id'], ['news_items.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['topic_id'], ['news_topics.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('topic_id', 'news_item_id')
    )
    op.create_index('idx_news_topic_references_item', 'news_topic_references', ['news_item_id'], unique=False)



def downgrade():
    op.drop_table('news_topic_references')
    op.drop_table('news_topics')
    op.drop_table('news_item_tags')
    op.drop_table('news_event_items')
    op.drop_table('news_daily_reports')
    op.drop_table('news_event_changes')
    op.drop_table('news_ai_analyses')
    op.drop_table('news_tags')
    op.drop_table('news_events')
