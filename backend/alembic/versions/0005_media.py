"""Asset identity, provenance and immutable version placements."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = '0005_media'
down_revision = '0004_writing'
branch_labels = depends_on = None


def upgrade():
    for col in (sa.Column('sha256',sa.String(64)),sa.Column('thumbnail',sa.Text()),
                sa.Column('category',sa.String(80),nullable=False,server_default='general'),
                sa.Column('tags',JSONB(),nullable=False,server_default=sa.text("'[]'::jsonb")),
                sa.Column('provenance',JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")),
                sa.Column('job_id',sa.Uuid(),sa.ForeignKey('background_jobs.id',ondelete='RESTRICT')),
                sa.Column('adopted_at',sa.DateTime(timezone=True)),sa.Column('favorite',sa.Boolean(),nullable=False,server_default=sa.false())):
        op.add_column('media_assets',col)
    op.create_table('version_images',sa.Column('version_id',sa.Uuid(),sa.ForeignKey('document_versions.id',ondelete='CASCADE'),primary_key=True),
                    sa.Column('position',sa.Integer(),primary_key=True),sa.Column('asset_id',sa.Uuid(),sa.ForeignKey('media_assets.id',ondelete='RESTRICT'),nullable=False),
                    sa.Column('purpose',sa.String(24),nullable=False),sa.CheckConstraint('position >= 0'))
    op.create_index('idx_version_images_asset','version_images',['asset_id'])


def downgrade():
    op.drop_table('version_images')
    for name in ('favorite','adopted_at','job_id','provenance','tags','category','thumbnail','sha256'):
        op.drop_column('media_assets',name)
