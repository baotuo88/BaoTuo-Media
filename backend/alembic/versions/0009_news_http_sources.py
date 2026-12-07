"""Add optional, explicitly verified HTTP hot-list configuration.

No source is created, enabled, verified, or fetched by this migration.
"""
from alembic import op
import sqlalchemy as sa

revision = '0009_news_http_sources'
down_revision = '0008_news_foundation'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('news_sources', sa.Column('hotlist_api_url', sa.Text(), nullable=True))
    op.create_check_constraint('ck_news_sources_http_kind', 'news_sources',
                               "hotlist_api_url IS NULL OR kind = 'hotlist'")


def downgrade():
    op.drop_constraint('ck_news_sources_http_kind', 'news_sources', type_='check')
    op.drop_column('news_sources', 'hotlist_api_url')
