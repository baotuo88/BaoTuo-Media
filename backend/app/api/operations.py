from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select

from app.api.auth import Session, require_admin
from app.api.platform import Page, listing
from app.models import ManualMetric, PlatformDefinition as P, PlatformDraft as D, PlatformRevision as V, PublishingRecord as R, ReviewEvent as E
from app.schemas.common import Result
from app.schemas.operations import EventView, Finding, MetricInput, MetricTotal, MetricView
from app.schemas.platform import PublicationView
from app.schemas.writing import Listing
from app.services.drafts import required
from app.services.provider_keys import AIError
from app.services.review import quality

router=APIRouter(prefix='/api/v1/platform',tags=['人工审核运营'],dependencies=[Depends(require_admin)])


@router.get('/drafts/{id}/review-history',response_model=Listing[EventView])
async def history(id:UUID,db:Session,page:Page=1):
    await required(db,D,id); return await listing(db,select(E).where(E.draft_id==id).order_by(E.created_at.desc(),E.id),page)


@router.get('/drafts/{id}/quality',response_model=Result[list[Finding]])
async def checks(id:UUID,db:Session,request:Request):
    return {'data':await quality(db,await required(db,D,id),request.app.state.images.store)}


class RecordDetail(PublicationView):
    platform: str
    revision_content: dict | None


@router.get('/publications/{id}',response_model=Result[RecordDetail])
async def record(id:UUID,db:Session):
    r=await required(db,R,id); d=await required(db,D,r.platform_draft_id); p=await required(db,P,d.platform_id)
    revision=await db.get(V,(d.id,r.revision_number)) if r.revision_number else None
    return {'data':{**PublicationView.model_validate(r).model_dump(),'platform':p.platform_key,'revision_content':revision.content if revision else None}}


@router.post('/publications/{id}/metrics',status_code=201,response_model=Result[MetricView])
async def add_metric(id:UUID,b:MetricInput,db:Session):
    r=await required(db,R,id,True)
    if r.status!='published' or not r.published_at or b.observed_at<r.published_at: raise AIError('metric_date','指标必须属于已发布记录且统计时间不早于发布。',409)
    old=await db.scalar(select(ManualMetric).where(ManualMetric.record_id==id,ManualMetric.observed_at==b.observed_at,ManualMetric.kind==b.kind))
    if old:
        if old.value!=b.value or old.notes!=b.notes: raise AIError('metric_conflict','同一时间点的该项指标已录入。',409)
        return {'data':old}
    m=ManualMetric(record_id=id,**b.model_dump()); db.add(m); await db.commit(); return {'data':m}


@router.get('/publications/{id}/metrics',response_model=Listing[MetricView])
async def metrics(id:UUID,db:Session,page:Page=1,kind:str|None=Query(None,max_length=64)):
    await required(db,R,id); q=select(ManualMetric).where(ManualMetric.record_id==id)
    if kind: q=q.where(ManualMetric.kind==kind)
    return await listing(db,q.order_by(ManualMetric.observed_at.desc(),ManualMetric.id),page)


@router.get('/statistics',response_model=Listing[MetricTotal])
async def totals(db:Session,page:Page=1,platform:str|None=None):
    # Cumulative observations: sum only the most recent value per record and metric.
    m=ManualMetric
    latest=select(m.record_id,m.kind,m.value,func.row_number().over(partition_by=(m.record_id,m.kind),order_by=m.observed_at.desc()).label('rank')).subquery()
    q=select(P.platform_key.label('platform'),latest.c.kind,func.sum(latest.c.value).label('value'),func.count().label('records')).select_from(latest).join(R,R.id==latest.c.record_id).join(D,D.id==R.platform_draft_id).join(P,P.id==D.platform_id).where(R.status=='published')
    q=q.where(latest.c.rank==1)
    if platform: q=q.where(P.platform_key==platform)
    return await listing(db,q.group_by(P.platform_key,latest.c.kind).order_by(P.platform_key,latest.c.kind),page,True)
