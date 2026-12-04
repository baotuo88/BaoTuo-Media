"""Bind manual decisions and publications to immutable editorial revisions."""
from alembic import op
import sqlalchemy as sa

revision='0007_operations'
down_revision='0006_platform'
branch_labels=depends_on=None


def upgrade():
    op.create_table('review_events',sa.Column('id',sa.Uuid(),primary_key=True,server_default=sa.text('gen_random_uuid()')),
        sa.Column('draft_id',sa.Uuid(),nullable=False),sa.Column('version',sa.Integer(),nullable=False),sa.Column('action',sa.String(20),nullable=False),
        sa.Column('before',sa.String(30),nullable=False),sa.Column('after',sa.String(30),nullable=False),
        sa.Column('actor_id',sa.Uuid(),sa.ForeignKey('app_users.id',ondelete='RESTRICT'),nullable=False),sa.Column('actor_name',sa.String(80),nullable=False),
        sa.Column('note',sa.Text(),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.ForeignKeyConstraint(['draft_id','version'],['platform_revisions.draft_id','platform_revisions.number'],ondelete='RESTRICT'))
    op.create_index('idx_review_events_draft','review_events',['draft_id','created_at'])
    op.create_table('manual_metrics',sa.Column('id',sa.Uuid(),primary_key=True,server_default=sa.text('gen_random_uuid()')),
        sa.Column('record_id',sa.Uuid(),sa.ForeignKey('publishing_records.id',ondelete='RESTRICT'),nullable=False),sa.Column('kind',sa.String(64),nullable=False),
        sa.Column('value',sa.BigInteger(),nullable=False),sa.Column('observed_at',sa.DateTime(timezone=True),nullable=False),sa.Column('notes',sa.Text(),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),sa.UniqueConstraint('record_id','kind','observed_at'),
        sa.CheckConstraint('value BETWEEN 0 AND 1000000000000'))
    t='publishing_records'
    op.add_column(t,sa.Column('revision_number',sa.Integer())); op.add_column(t,sa.Column('exported_at',sa.DateTime(timezone=True))); op.add_column(t,sa.Column('request_id',sa.Uuid(),unique=True))
    op.execute("UPDATE publishing_records r SET revision_number=v.number FROM platform_revisions v WHERE r.platform_draft_id=v.draft_id AND r.metrics_json->>'version'=v.number::text")
    op.create_foreign_key('fk_publishing_revision',t,'platform_revisions',['platform_draft_id','revision_number'],['draft_id','number'],ondelete='RESTRICT')
    change_parent('RESTRICT')


def change_parent(action):
    name='publishing_records_platform_draft_id_fkey'; t='publishing_records'
    op.drop_constraint(name,t,type_='foreignkey'); op.create_foreign_key(name,t,'platform_drafts',['platform_draft_id'],['id'],ondelete=action)


def downgrade():
    op.drop_table('manual_metrics'); op.drop_table('review_events'); change_parent('CASCADE')
    op.drop_constraint('fk_publishing_revision','publishing_records',type_='foreignkey')
    for k in ('request_id','exported_at','revision_number'): op.drop_column('publishing_records',k)
