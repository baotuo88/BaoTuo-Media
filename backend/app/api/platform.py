import asyncio
import io
import zipfile
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select

from app.api.auth import Current, Session, require_admin
from app.schemas.operations import Action, Decision
from app.services.review import decide
from app.services.publications import save_record
from app.models import ReviewEvent
from app.models import PlatformImage
from app.schemas.operations import DeskFields
from app.services.review import APPROVED
from app.models import BackgroundJob, PlatformDefinition as P, PlatformDraft as D, PlatformRevision as V, PublishingRecord
from app.schemas.common import ErrorResponse, Result
from app.schemas.platform import Adapt, DraftCreate, DraftDetail, DraftItem, Edit, History, Images, Job, Profile, Publication, PublicationView, Rules
from app.schemas.writing import Listing, Revision
from app.services.drafts import fields, required
from app.services.platform_drafts import CONTENT, append, check_version, create, detail, editable, images, profile, replacement
from app.services.platform_export import NOTICE, files, inspect, package
from app.services.platform_jobs import enqueue
from app.services.platform_crop import derive
from app.schemas.platform import Crop, ExportBatch, PreviewData
from app.services.provider_keys import AIError
from app.services.writing_jobs import now

router=APIRouter(prefix='/api/v1/platform',tags=['平台内容中心'],dependencies=[Depends(require_admin)],
    responses={n:{'model':ErrorResponse} for n in (401,403,404,409,413,422,429)})
Page=Annotated[int,Query(ge=1,le=100000)]


async def listing(db,q,page,mappings=False):
    result=await db.execute(q.offset((page-1)*20).limit(21)); rows=(result.mappings() if mappings else result.scalars()).all()
    return {'data':rows[:20],'more':len(rows)>20}


@router.get('/profiles',response_model=Listing[Profile])
async def profiles(db:Session,page:Page=1): return await listing(db,select(P).order_by(P.region,P.platform_key),page)


@router.get('/profiles/{key}',response_model=Result[Profile])
async def read_profile(key:str,db:Session): return {'data':await profile(db,key)}


@router.put('/profiles/{key}/rules',response_model=Result[Profile])
async def set_rules(key:str,b:Rules,db:Session):
    p=await profile(db,key); p.constraints_json={**p.constraints_json,**b.model_dump()}; p.updated_at=now(); await db.commit(); return {'data':p}


class DeskItem(DraftItem,DeskFields): pass


@router.get('/drafts',response_model=Listing[DeskItem])
async def drafts(db:Session,page:Page=1,source:UUID|None=None,platform:str|None=None,status:str|None=None,since:date|None=None,until:date|None=None,
                 keyword:str=Query('',max_length=160),updated_since:date|None=None,updated_until:date|None=None,published_since:date|None=None,published_until:date|None=None,
                 ready:bool=False,review_state:str|None=None,publication_state:str|None=None):
    e,r=ReviewEvent,PublishingRecord
    def event_col(col): return select(col).where(e.draft_id==D.id).order_by(e.created_at.desc(),e.id).limit(1).scalar_subquery()
    def pub_col(col): return select(col).where(r.platform_draft_id==D.id).scalar_subquery()
    last_time=select(func.max(r.published_at)).where(r.platform_draft_id==D.id,r.status=='published').scalar_subquery()
    last_state=select(r.status).where(r.platform_draft_id==D.id,r.revision_number==D.adaptation_version).order_by(r.created_at.desc(),r.id).limit(1).scalar_subquery()
    q=select(D.id,D.title,D.status,D.adaptation_version,D.created_at,D.updated_at,P.platform_key.label('platform'),
        D.source_snapshot['document_id'].astext.label('source_id'),D.source_snapshot['version'].as_integer().label('source_version')).join(P,D.platform_id==P.id)
    q=q.add_columns(D.source_snapshot['title'].astext.label('source_title'),D.last_exported_at,
        select(func.count()).select_from(PlatformImage).where(PlatformImage.draft_id==D.id,PlatformImage.number==D.adaptation_version).scalar_subquery().label('image_count'),
        event_col(e.actor_name).label('reviewer'),event_col(e.created_at).label('reviewed_at'),
        select(func.max(e.created_at)).where(e.draft_id==D.id,e.version==D.adaptation_version,e.action=='approve').scalar_subquery().label('approved_at'),
        pub_col(func.count(r.id)).label('publication_count'),last_time.label('last_published_at'),last_state.label('publication_status'))
    if ready: q=q.where(D.status.in_(APPROVED))
    if keyword: q=q.where(D.title.icontains(keyword,autoescape=True)|D.body.icontains(keyword,autoescape=True))
    if review_state: q=q.where(D.status.in_(APPROVED) if review_state=='approved' else D.status==review_state)
    if publication_state: q=q.where(func.coalesce(last_state,'ready')==publication_state)
    for col,low,high in ((D.updated_at,updated_since,updated_until),(last_time,published_since,published_until)):
        if low: q=q.where(col>=datetime.combine(low,time.min,timezone.utc))
        if high: q=q.where(col<=datetime.combine(high,time.max,timezone.utc))
    if source: q=q.where(D.source_snapshot['document_id'].astext==str(source))
    if platform: q=q.where(P.platform_key==platform)
    if status: q=q.where(D.status==status)
    if since: q=q.where(D.created_at>=datetime.combine(since,time.min,timezone.utc))
    if until: q=q.where(D.created_at<datetime.combine(until,time.max,timezone.utc))
    return await listing(db,q.order_by(D.updated_at.desc(),D.id),page,True)


@router.post('/drafts',status_code=201,response_model=Result[DraftDetail])
async def new(b:DraftCreate,db:Session):
    await db.execute(select(func.pg_advisory_xact_lock(60006002)))
    d=await create(db,b); result=await detail(db,d); await db.commit(); return {'data':result}


@router.get('/drafts/{id}',response_model=Result[DraftDetail])
async def get(id:UUID,db:Session): return {'data':await detail(db,await required(db,D,id))}


@router.put('/drafts/{id}',response_model=Result[DraftDetail])
async def edit(id:UUID,b:Edit,db:Session):
    d=await required(db,D,id,True); editable(d,b.base_version)
    await append(db,d,{**b.model_dump(exclude={'base_version','hashtags'}),'platform_options':{**d.platform_options,'hashtags':b.hashtags}},await images(db,d),'edit','draft')
    await db.commit(); return {'data':await detail(db,d)}


@router.delete('/drafts/{id}',response_model=Result[bool])
async def remove(id:UUID,db:Session,base_version:int):
    d=await required(db,D,id,True); check_version(d,base_version)
    if d.status=='adapting': raise AIError('draft_busy','请先结束适配。',409)
    if await db.scalar(select(PublishingRecord.id).where(PublishingRecord.platform_draft_id==id).limit(1)) or await db.scalar(select(ReviewEvent.id).where(ReviewEvent.draft_id==id).limit(1)):
        raise AIError('history_protected','已有审核或发布历史，不能物理删除稿件。',409)
    await db.delete(d); await db.commit(); return {'data':True}


@router.post('/drafts/{id}/copy',response_model=Result[DraftDetail],status_code=201)
async def duplicate(id:UUID,b:Revision,db:Session):
    old=await required(db,D,id,True); editable(old,b.base_version)
    d=D(id=uuid4(),**fields(old,('source_snapshot','document_id','source_version_id','platform_id')),adaptation_version=0)
    db.add(d); await db.flush(); first=await required(db,V,(old.id,1))
    await append(db,d,first.content,await images(db,old,1),'snapshot','draft')
    await append(db,d,fields(old,CONTENT),await images(db,old),'copy','draft'); await db.commit(); return {'data':await detail(db,d)}


@router.put('/drafts/{id}/images',response_model=Result[DraftDetail])
async def change_images(id:UUID,b:Images,db:Session):
    d=await required(db,D,id,True); editable(d,b.base_version)
    await append(db,d,fields(d,CONTENT),await replacement(db,b.images),'images','draft'); await db.commit(); return {'data':await detail(db,d)}


@router.get('/drafts/{id}/images/{asset}/file',response_class=Response)
async def file(id:UUID,asset:UUID,db:Session,request:Request,download:bool=False):
    for i,a in await files(db,await required(db,D,id)):
        if a.id==asset and i.sha256:
            data=await asyncio.to_thread(request.app.state.images.store.read,a.storage_path,i.sha256)
            return Response(data,media_type=a.mime_type,headers={'Content-Disposition':f'{"attachment" if download else "inline"}; filename="{a.id}.{a.mime_type.split("/")[-1]}"',
                'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
    raise AIError('not_referenced','平台稿当前未引用该素材。',404)


@router.post('/drafts/{id}/crop',response_model=Result[DraftDetail])
async def crop(id:UUID,b:Crop,db:Session,request:Request):
    d=await required(db,D,id,True); await derive(db,d,b,request.app.state.images.store); return {'data':await detail(db,d)}


@router.get('/drafts/{id}/versions',response_model=Listing[History])
async def history(id:UUID,db:Session,page:Page=1):
    await required(db,D,id); return await listing(db,select(V.number,V.reason,V.created_at).where(V.draft_id==id).order_by(V.number.desc()),page,True)


@router.post('/drafts/{id}/versions/{n}/restore',response_model=Result[DraftDetail])
async def restore(id:UUID,n:int,b:Revision,db:Session):
    d=await required(db,D,id,True); editable(d,b.base_version); v=await required(db,V,(id,n))
    await append(db,d,v.content,await images(db,d,n),'restore','draft'); await db.commit(); return {'data':await detail(db,d)}


@router.post('/drafts/{id}/adapt',status_code=202,response_model=Result[Job])
async def adapt(id:UUID,b:Adapt,db:Session,request:Request): return {'data':await enqueue(db,request.app.state.platform,id,b)}


@router.get('/jobs',response_model=Listing[Job])
async def jobs(db:Session,request:Request,page:Page=1,draft:UUID|None=None):
    worker=request.app.state.platform; worker.kick(); q=select(BackgroundJob).where(BackgroundJob.job_type==worker.kind)
    if draft: q=q.where(BackgroundJob.payload['draft_id'].astext==str(draft))
    return await listing(db,q.order_by(BackgroundJob.created_at.desc(),BackgroundJob.id),page)


async def platform_job(db,id,lock=False):
    row=await required(db,BackgroundJob,id,lock)
    if row.job_type!='platform.mock': raise AIError('not_found','平台适配任务不存在。',404)
    return row


@router.get('/jobs/{id}',response_model=Result[Job])
async def job(id:UUID,db:Session,request:Request):
    request.app.state.platform.kick(); return {'data':await platform_job(db,id)}


@router.post('/jobs/{id}/cancel',response_model=Result[Job])
async def cancel(id:UUID,db:Session,request:Request):
    w=request.app.state.platform; row=await platform_job(db,id,True)
    if row.status in ('queued','running'):
        await w.finish(db,row,'cancelled','cancelled'); await db.commit()
        if task:=w.running.get(id): task.cancel()
        w.kick()
    return {'data':row}


@router.get('/drafts/{id}/preview',response_model=Result[PreviewData])
async def preview(id:UUID,db:Session,request:Request):
    d=await required(db,D,id); p=await required(db,P,d.platform_id); rows=await files(db,d)
    return {'data':{'draft':await detail(db,d),'profile':Profile.model_validate(p).model_dump(),'notice':NOTICE,
                    'warnings':inspect(d,p,rows,request.app.state.images.store)}}


@router.post('/drafts/{id}/review/{action}',response_model=Result[DraftDetail])
async def review(id:UUID,action:Action,b:Decision,db:Session,user:Current,request:Request):
    d=await required(db,D,id,True); await decide(db,d,b,action,user,request.app.state.images.store); return {'data':await detail(db,d)}


@router.post('/drafts/{id}/export/{fmt}',response_class=Response)
async def export(id:UUID,fmt:Literal['md','html','txt','zip'],b:Revision,db:Session,request:Request):
    d=await required(db,D,id,True); check_version(d,b.base_version)
    if d.status not in ('approved','exported','published'): raise AIError('review_required','请先完成人工审核。',409)
    data=await package(d,await required(db,P,d.platform_id),await files(db,d),request.app.state.images.store,fmt)
    if d.status!='published': d.status='exported'
    d.updated_at=d.last_exported_at=now(); await db.commit()
    return Response(data,media_type={'zip':'application/zip','md':'text/markdown','txt':'text/plain','html':'text/html'}[fmt],
        headers={'Content-Disposition':f'attachment; filename="{id}-v{b.base_version}.{fmt}"','X-Content-Type-Options':'nosniff','Cache-Control':'no-store'})


@router.post('/exports',response_class=Response,responses={200:{'content':{'application/zip':{'schema':{'type':'string','format':'binary'}}}}})
async def batch(b:ExportBatch,db:Session,request:Request):
    from app.services.platform_export import LIMIT
    if len({i.id for i in b.drafts})!=len(b.drafts): raise AIError('duplicate_draft','不可重复选择平台稿。',422)
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w') as z:
        for item in sorted(b.drafts,key=lambda i:i.id):
            d=await required(db,D,item.id,True); check_version(d,item.base_version)
            if d.status not in ('approved','exported','published'): raise AIError('review_required','整批未导出：存在未审核稿件。',409)
            data=await package(d,await required(db,P,d.platform_id),await files(db,d),request.app.state.images.store,'zip')
            if buffer.tell()+len(data)+8192>LIMIT: raise AIError('export_limit','批量包上限 32 MiB。',413)
            z.writestr(f'{d.id}-v{d.adaptation_version}.zip',data)
            if d.status!='published': d.status='exported'
            d.updated_at=d.last_exported_at=now()
    await db.commit()
    return Response(buffer.getvalue(),media_type='application/zip',headers={'Content-Disposition':'attachment; filename="platform-drafts.zip"','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})


@router.post('/drafts/{id}/publications',response_model=Result[PublicationView],status_code=201)
async def record(id:UUID,b:Publication,db:Session,request:Request): return {'data':await save_record(db,id,b,request.app.state.images.store)}


@router.put('/drafts/{id}/publications/{record}',response_model=Result[PublicationView])
async def update_record(id:UUID,record:UUID,b:Publication,db:Session,request:Request): return {'data':await save_record(db,id,b,request.app.state.images.store,record)}


@router.get('/publications',response_model=Listing[PublicationView])
async def records(db:Session,page:Page=1,draft:UUID|None=None,status:str|None=None,platform:str|None=None):
    q=select(PublishingRecord)
    if draft: q=q.where(PublishingRecord.platform_draft_id==draft)
    if status: q=q.where(PublishingRecord.status==status)
    if platform: q=q.join(D,D.id==PublishingRecord.platform_draft_id).join(P,P.id==D.platform_id).where(P.platform_key==platform)
    return await listing(db,q.order_by(PublishingRecord.created_at.desc(),PublishingRecord.id),page)
