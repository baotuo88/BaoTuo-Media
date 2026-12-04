from sqlalchemy import func, select

from app.models import ManualMetric, PlatformDefinition, PlatformDraft, PublishingRecord
from app.services.drafts import required
from app.services.platform_drafts import check_version
from app.services.provider_keys import AIError
from app.services.review import APPROVED, ensure_safe
from app.services.writing_jobs import now


async def save_record(db,id,b,store,record=None):
    d=await required(db,PlatformDraft,id,True); p=await required(db,PlatformDefinition,d.platform_id)
    if b.status=='published' and b.confirmed_platform!=p.platform_key: raise AIError('platform_mismatch','确认的平台与稿件不符。',422)
    url=str(b.published_url) if b.published_url else None
    if record is None:
        if not b.request_id: raise AIError('request_id_required','创建记录需要请求编号。',422)
        await db.execute(select(func.pg_advisory_xact_lock(b.request_id.int % (2**63))))
        old=await db.scalar(select(PublishingRecord).where(PublishingRecord.request_id==b.request_id))
        if old:
            if (old.platform_draft_id,old.revision_number,old.status,old.published_url,old.published_at,old.notes)!=(id,b.base_version,b.status,url,b.published_at,b.notes):
                raise AIError('request_conflict','请求编号已经使用。',409)
            return old
        if b.status=='deleted': raise AIError('invalid_transition','不能创建已删除记录。',409)
        r=PublishingRecord(platform_draft_id=id,revision_number=b.base_version,request_id=b.request_id,exported_at=d.last_exported_at,
            metrics_json={'platform':p.platform_key,'version':b.base_version}); db.add(r)
    else:
        r=await required(db,PublishingRecord,record,True)
        if r.platform_draft_id!=id or r.revision_number!=b.base_version: raise AIError('record_conflict','记录不属于该稿件修订。',409)
        if r.status=='deleted' or (r.status=='published' and b.status not in ('published','deleted')): raise AIError('record_locked','不能撤销发布事实或覆盖已删除记录。',409)
        if b.published_at and b.status=='published':
            first=await db.scalar(select(func.min(ManualMetric.observed_at)).where(ManualMetric.record_id==r.id))
            if first and first<b.published_at: raise AIError('metric_date','发布时间不能晚于已登记的指标。',409)
    if record is None or (b.status=='published' and r.status!='published'):
        check_version(d,b.base_version)
        if d.status not in APPROVED: raise AIError('review_required','须先完成人工审核。',409)
        if b.status=='published': await ensure_safe(db,d,store)
    if b.status!='deleted': r.published_url=url; r.published_at=b.published_at; r.notes=b.notes
    r.status=b.status; r.updated_at=now()
    if b.status=='published' and d.adaptation_version==b.base_version and d.status in APPROVED: d.status='published'; d.updated_at=now()
    await db.commit(); return r
