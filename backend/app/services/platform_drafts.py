import hashlib
from uuid import UUID

from sqlalchemy import select

from app.adapters.mock_platform import ARTICLE_IMAGE
from app.models import Document, DocumentVersion, MediaAsset, PlatformDefinition, PlatformDraft, PlatformImage, PlatformRevision, VersionImage
from app.services.drafts import fields, required
from app.services.provider_keys import AIError
from app.services.writing_jobs import now

CONTENT=('title','body','summary','tags','platform_options')
IMAGE=('asset_id','purpose','caption','sha256')


async def profile(db,key):
    p=await db.scalar(select(PlatformDefinition).where(PlatformDefinition.platform_key==key))
    if not p: raise AIError('unknown_platform','平台不存在。',404)
    return p


async def images(db,d,n=None):
    rows=await db.scalars(select(PlatformImage).where(PlatformImage.draft_id==d.id,
        PlatformImage.number== (d.adaptation_version if n is None else n)).order_by(PlatformImage.position))
    return [fields(r,IMAGE) for r in rows]


def check_version(d,n):
    if n!=d.adaptation_version: raise AIError('version_conflict','版本已变化，请刷新并核对。',409)


def editable(d,n):
    check_version(d,n)
    if d.status=='adapting': raise AIError('draft_busy','请先取消或等待适配任务。',409)
    if d.source_snapshot.get('legacy'): raise AIError('legacy_draft','历史平台稿缺少可验证快照，仅供查阅。',409)


async def append(db,d,content,refs,reason,status):
    for k in CONTENT: setattr(d,k,content[k])
    d.adaptation_version+=1; d.status=status; d.updated_at=now()
    d.last_exported_at=None  # An export belongs to one specific revision.
    d.media_asset_ids=[str(i['asset_id']) for i in refs]
    db.add(PlatformRevision(draft_id=d.id,number=d.adaptation_version,content=content,reason=reason))
    await db.flush()
    db.add_all([PlatformImage(draft_id=d.id,number=d.adaptation_version,position=i,**r) for i,r in enumerate(refs)])
    await db.flush()


async def create(db,b):
    # Client creation UUID is also the primary key. Same key cannot create a second draft.
    d=await db.get(PlatformDraft,b.request_id)
    p=await profile(db,b.platform)
    if d:
        if (d.source_snapshot.get('document_id'),d.source_snapshot.get('version'),d.platform_id)!=(str(b.document_id),b.version,p.id):
            raise AIError('request_conflict','请求编号已用于其他平台稿。',409)
        return d
    if not p.is_enabled: raise AIError('platform_disabled','平台已停用。',409)
    await required(db,Document,b.document_id,True)
    v=await db.scalar(select(DocumentVersion).where(DocumentVersion.document_id==b.document_id,DocumentVersion.version_no==b.version))
    if not v: raise AIError('version_missing','指定的源文版本不存在。',404)
    rows=(await db.execute(select(VersionImage,MediaAsset).join(MediaAsset,VersionImage.asset_id==MediaAsset.id)
        .where(VersionImage.version_id==v.id).order_by(VersionImage.position))).all()
    if any(not a.adopted_at or not a.sha256 for _,a in rows): raise AIError('unverified_image','版本中存在未经核验的图片。',409)
    refs=[{'asset_id':a.id,'purpose':i.purpose,'caption':a.alt_text or '', 'sha256':a.sha256} for i,a in rows]
    s={'document_id':str(b.document_id),'version_id':str(v.id),'version':b.version,'title':v.title,'body':v.body_markdown,
       'hash':hashlib.sha256(v.body_markdown.encode()).hexdigest(),'captured_at':now().isoformat(),'tags':v.details.get('tags',[]),
       'images':[dict(r,asset_id=str(r['asset_id']),position=i.position) for r,(i,_) in zip(refs,rows)]}
    d=PlatformDraft(id=b.request_id,document_id=b.document_id,source_version_id=v.id,source_snapshot=s,platform_id=p.id,adaptation_version=0)
    db.add(d); await db.flush()
    await append(db,d,{'title':v.title,'body':ARTICLE_IMAGE.sub('',v.body_markdown),'summary':v.details.get('summary') or '',
        'tags':s['tags'],'platform_options':{'hashtags':[]}},refs,'snapshot','draft')
    return d


async def replacement(db,items):
    assets={a.id:a for a in await db.scalars(select(MediaAsset).where(MediaAsset.id.in_([i.asset_id for i in items])).with_for_update(read=True))}
    if any(i.asset_id not in assets or not assets[i.asset_id].adopted_at or not assets[i.asset_id].sha256 for i in items):
        raise AIError('invalid_asset','只能使用已采纳、可核验的素材。',422)
    return [dict(i.model_dump(),sha256=assets[i.asset_id].sha256) for i in items]


async def detail(db,d):
    p=await required(db,PlatformDefinition,d.platform_id)
    return {**fields(d,('id','status','adaptation_version','source_snapshot','created_at','updated_at',*CONTENT)),
        'platform':p.platform_key,'source_id':d.source_snapshot.get('document_id'),'source_version':d.source_snapshot.get('version'),
        'images':[dict(r,position=i) for i,r in enumerate(await images(db,d))]}
