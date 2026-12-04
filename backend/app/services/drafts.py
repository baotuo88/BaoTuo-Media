import re
from uuid import UUID
from sqlalchemy import select

from app.models import Document, DocumentVersion, VersionImage, MediaAsset
from app.services.provider_keys import AIError
from app.services.writing_jobs import now


async def required(db, cls, item_id, lock=False):
    row = await db.get(cls,item_id,with_for_update=lock)
    if row is None:
        raise AIError('not_found','记录不存在。',404)
    return row


FIELDS = ('title','body_markdown','summary','tags','status')


def fields(row, names):
    return {k:getattr(row,k) for k in names}


async def placements(db,version_id):
    rows=await db.scalars(select(VersionImage).where(VersionImage.version_id==version_id).order_by(VersionImage.position))
    return [fields(r,('asset_id','purpose')) for r in rows]


async def snapshot(db, doc, note, images=()):
    version=DocumentVersion(document_id=doc.id, version_no=doc.current_version, title=doc.title,
                           body_markdown=doc.body_markdown, details=fields(doc, ('summary','tags','status')), change_note=note)
    db.add(version); await db.flush()
    db.add_all([VersionImage(version_id=version.id,position=i,**item) for i,item in enumerate(images)])


async def save(db, doc_id, version, changes, note, images=None):
    doc = await required(db, Document, doc_id, True)
    if doc.current_version != version:
        raise AIError('version_conflict','其他页面已更新草稿。请保留本地稿并核对服务器版本。',409)
    old = await db.scalar(select(DocumentVersion.id).where(DocumentVersion.document_id==doc.id,
                                                              DocumentVersion.version_no==version))
    previous=await placements(db,old) if old else []
    if images is None and 'body_markdown' in changes:
        paths=re.findall(r'/api/v1/images/assets/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/file',changes['body_markdown'])
        images=list(previous)
        for id in dict.fromkeys(map(UUID,paths)):
            item={'asset_id':id,'purpose':'body'}
            if item not in images: images.append(item)
    if images is not None:
        for id in sorted({x['asset_id'] for x in images}):
            if not (await required(db,MediaAsset,id,True)).adopted_at:
                raise AIError('not_adopted','请先人工采纳素材。',409)
    if any(getattr(doc,k)!=v for k,v in changes.items()) or (images is not None and images!=previous):
        if not old:
            await snapshot(db,doc,'旧稿快照')
        for k,v in changes.items():
            setattr(doc,k,v)
        doc.current_version += 1
        doc.updated_at = now()
        await snapshot(db, doc, note, previous if images is None else images)
    await db.commit()
    return fields(doc, ('id','current_version',*FIELDS))
