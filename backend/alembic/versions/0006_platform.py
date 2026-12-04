"""Pin source snapshots and give each platform draft its own image-bearing revisions."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, insert

revision = '0006_platform'
down_revision = '0005_media'
branch_labels = depends_on = None

# Editorial starting points, not official publishing limits. Do not overwrite custom profiles.
PROFILES = [
    ('wechat','微信公众号','cn','深度图文','编辑手记','导读','延伸阅读','16:9',48,3500,'html','mp.weixin.qq.com'),
    ('xiaohongshu','小红书','cn','多图笔记','体验笔记','这次的发现','收藏清单','3:4',20,800,'txt','creator.xiaohongshu.com'),
    ('zhihu','知乎','cn','问答文章','问题解析','为什么值得讨论？','讨论与边界','16:9',42,3000,'md','www.zhihu.com'),
    ('toutiao','今日头条','cn','资讯图文','要点速读','核心信息','后续观察','16:9',30,1800,'html','mp.toutiao.com'),
    ('douyin','抖音图文','cn','图组脚本','分镜','第一屏','最后一屏','9:16',24,600,'txt','creator.douyin.com'),
    ('weibo','微博','cn','话题动态','话题速报','正在讨论','你的看法','1:1',28,500,'txt','weibo.com'),
    ('bilibili','B站专栏','cn','专栏','专栏拆解','本期看点','评论区见','16:9',40,2500,'md','member.bilibili.com'),
    ('medium','Medium','global','Essay','Field notes','The premise','Takeaways','16:9',72,5000,'md','medium.com'),
    ('x','X','global','Thread','Thread','1/ Context','End of thread','16:9',60,260,'txt','x.com'),
    ('linkedin','LinkedIn','global','Professional post','Practice brief','Professional context','Discussion','4:3',80,1500,'txt','www.linkedin.com'),
    ('facebook','Facebook','global','Community post','Community notes','From our community','Join the conversation','1:1',60,1000,'txt','www.facebook.com'),
    ('wordpress','WordPress','global','Blog','Editorial guide','Overview','Further reading','16:9',65,4000,'html','wordpress.com'),
]


def upgrade():
    fk = 'platform_drafts_document_id_fkey'
    op.drop_constraint(fk,'platform_drafts',type_='foreignkey')
    op.alter_column('platform_drafts','document_id',nullable=True)
    op.create_foreign_key(fk,'platform_drafts','documents',['document_id'],['id'],ondelete='SET NULL')
    op.add_column('platform_drafts',sa.Column('source_version_id',sa.Uuid(),sa.ForeignKey('document_versions.id',ondelete='SET NULL')))
    op.add_column('platform_drafts',sa.Column('source_snapshot',JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")))
    op.create_table('platform_revisions',sa.Column('draft_id',sa.Uuid(),sa.ForeignKey('platform_drafts.id',ondelete='CASCADE'),primary_key=True),
        sa.Column('number',sa.Integer(),primary_key=True),sa.Column('content',JSONB(),nullable=False),sa.Column('reason',sa.String(32),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()))
    op.create_table('platform_images',sa.Column('draft_id',sa.Uuid(),primary_key=True),sa.Column('number',sa.Integer(),primary_key=True),
        sa.Column('position',sa.Integer(),primary_key=True),sa.Column('asset_id',sa.Uuid(),sa.ForeignKey('media_assets.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('purpose',sa.String(24),nullable=False),sa.Column('caption',sa.Text(),nullable=False),sa.Column('sha256',sa.String(64)),
        sa.ForeignKeyConstraint(['draft_id','number'],['platform_revisions.draft_id','platform_revisions.number'],ondelete='CASCADE'),sa.CheckConstraint('position >= 0'))
    op.create_index('idx_platform_images_asset','platform_images',['asset_id'])
    op.create_table('platform_derivatives',sa.Column('asset_id',sa.Uuid(),sa.ForeignKey('media_assets.id',ondelete='CASCADE'),primary_key=True),
        sa.Column('original_id',sa.Uuid(),sa.ForeignKey('media_assets.id',ondelete='RESTRICT'),nullable=False),sa.Column('crop',JSONB(),nullable=False))
    op.create_index('ix_platform_derivatives_original_id','platform_derivatives',['original_id'])
    op.execute("UPDATE platform_drafts SET source_snapshot=jsonb_build_object('document_id',document_id,'legacy',true,'legacy_image_ids',media_asset_ids)")
    op.execute("""INSERT INTO platform_revisions SELECT id,adaptation_version,jsonb_build_object('title',coalesce(title,''),'body',body,
        'summary',coalesce(summary,''),'tags',tags,'platform_options',platform_options),'legacy',updated_at FROM platform_drafts""")
    op.execute("""INSERT INTO platform_images SELECT d.id,d.adaptation_version,i.n-1,a.id,'body','',a.sha256 FROM platform_drafts d
        CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(d.media_asset_ids)='array' THEN d.media_asset_ids ELSE '[]' END)
        WITH ORDINALITY i(id,n) JOIN media_assets a ON a.id::text=i.id""")
    table=sa.table('platform_definitions',*[sa.column(n,JSONB() if n in ('capabilities','constraints_json') else sa.String()) for n in
        ('platform_key','display_name','region','publish_url','capabilities','constraints_json')])
    for key,name,region,kind,voice,lead,end,ratio,title,body,fmt,host in PROFILES:
        op.execute(insert(table).values(platform_key=key,display_name=name,region=region,publish_url='https://'+host+'/',
            capabilities={'kind':kind,'markdown':fmt=='md','html':fmt=='html','multi_image':True,'captions':True,'format':fmt},
            constraints_json={'voice':voice,'opening':lead,'closing':end,'ratio':ratio,'title':title,'body':body,'tags':5,'images':9,
                              'summary':120,'cover':'建议人工选择一张封面','layout':kind}).on_conflict_do_nothing(index_elements=['platform_key']))


def downgrade():
    if op.get_bind().scalar(sa.text('SELECT EXISTS(SELECT FROM platform_drafts WHERE document_id IS NULL)')):
        raise RuntimeError('Detached platform drafts cannot be represented in Phase 5. Back up and resolve before downgrade.')
    op.drop_table('platform_derivatives'); op.drop_table('platform_images'); op.drop_table('platform_revisions')
    op.drop_column('platform_drafts','source_snapshot'); op.drop_column('platform_drafts','source_version_id')
    fk='platform_drafts_document_id_fkey'
    op.drop_constraint(fk,'platform_drafts',type_='foreignkey'); op.alter_column('platform_drafts','document_id',nullable=False)
    op.create_foreign_key(fk,'platform_drafts','documents',['document_id'],['id'],ondelete='CASCADE')
