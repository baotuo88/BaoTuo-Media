import asyncio
from datetime import date, timedelta
from pathlib import PureWindowsPath
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter,Depends,Query,Request,Response
from sqlalchemy import exists,func,or_,select

from app.api.auth import Session,require_admin
from app.models import BackgroundJob,Document,DocumentVersion,MediaAsset,PlatformDraft,VersionImage
from app.schemas.common import ErrorResponse,Result
from app.schemas.writing import DraftView,Listing
from app.schemas.media import AssetDetails,AssetView,ImageRoute,ImageTask,Links,StorageView
from app.schemas.media import AssetEdit,Batch,ImageOrder,Placement
from app.services.drafts import fields,placements,required,save
from app.services.image_jobs import persist,store_lock,submit
from app.services.real_image_jobs import routes as real_routes, submit as submit_real
from app.services.image_store import decode,keys
from app.services.provider_keys import AIError
from app.services.writing_jobs import now
from app.models import PlatformDerivative, PlatformImage

router=APIRouter(prefix='/api/v1/images',tags=['图片与素材'],dependencies=[Depends(require_admin)],
                 responses={n:{'model':ErrorResponse} for n in (401,403,404,409,413,422)})
Page=Annotated[int,Query(ge=1,le=100000)]
ASSET=('id','original_name','mime_type','width','height','size_bytes','sha256','created_at','category','tags','favorite','adopted_at','source_type','job_id')


def job_view(row):
    public = {key:value for key,value in row.payload.items() if key in ImageTask.model_fields}
    return {**fields(row,('id','status','error_message','created_at','updated_at')),**public}


async def image_job(db,id,lock=False):
    r=await required(db,BackgroundJob,id,lock)
    if r.job_type not in ('image.mock','image.generate'): raise AIError('not_found','不是图片任务。',404)
    return r


@router.get('/models',response_model=Result[list[ImageRoute]])
async def models(db:Session,request:Request): return {'data':await real_routes(db,request.app.state.ai)}


@router.post('/jobs',status_code=202,response_model=Result[ImageTask])
async def create_job(body:ImageOrder,db:Session,request:Request):
    if body.mode == 'provider':
        return {'data':job_view(await submit_real(db,request.app.state.real_images,body))}
    return {'data':job_view(await submit(db,request.app.state.images,body))}


@router.get('/jobs',response_model=Listing[ImageTask])
async def jobs(db:Session,request:Request,page:Page=1):
    request.app.state.images.kick()
    request.app.state.real_images.kick()
    rows=(await db.scalars(select(BackgroundJob).where(BackgroundJob.job_type.in_(['image.mock','image.generate'])).order_by(BackgroundJob.created_at.desc()).offset((page-1)*20).limit(21))).all()
    return {'data':[job_view(r) for r in rows[:20]],'more':len(rows)>20}


@router.get('/jobs/{id}',response_model=Result[ImageTask])
async def job(id:UUID,db:Session,request:Request):
    request.app.state.real_images.kick()
    request.app.state.images.kick(); return {'data':job_view(await image_job(db,id))}


@router.post('/jobs/{id}/{action}',response_model=Result[ImageTask])
async def job_action(id:UUID,action:Literal['cancel','retry','recover'],db:Session,request:Request):
    worker=request.app.state.images; row=await image_job(db,id)
    if row.job_type == 'image.generate':
        return {'data':job_view(await request.app.state.real_images.action(db,row,action))}
    if action == 'recover':
        raise AIError('simulation_disabled','历史模拟任务不能恢复。',409)
    if action=='retry':
        return {'data':job_view(await submit(db,worker,ImageOrder(**row.payload['params']),str(id)))}
    await db.refresh(row,with_for_update=True)
    if row.status in ('queued','running'):
        await worker.finish(db,row,'cancelled','cancelled'); await db.commit()
        if id in worker.running: worker.running[id].cancel()
        worker.kick()
    return {'data':job_view(row)}


@router.get('/assets',response_model=Listing[AssetView])
async def assets(db:Session,page:Page=1,q:str='',category:str='',tag:str='',source:str='',after:date|None=None,before:date|None=None,adopted:bool=False,favorites:bool=False):
    query=select(MediaAsset)
    if q: query=query.where(or_(MediaAsset.original_name.icontains(q,autoescape=True),MediaAsset.provenance['params']['prompt'].astext.icontains(q,autoescape=True)))
    if tag: query=query.where(MediaAsset.tags.contains([tag]))
    if category: query=query.where(MediaAsset.category==category)
    if source: query=query.where(MediaAsset.source_type==source)
    if after: query=query.where(func.date(MediaAsset.created_at)>=after)
    if before: query=query.where(func.date(MediaAsset.created_at)<=before)
    if adopted: query=query.where(MediaAsset.adopted_at.is_not(None))
    if favorites: query=query.where(MediaAsset.favorite)
    rows=(await db.scalars(query.order_by(MediaAsset.created_at.desc(),MediaAsset.id).offset((page-1)*20).limit(21))).all()
    return {'data':[fields(r,ASSET) for r in rows[:20]],'more':len(rows)>20}


IMAGE_CONTENT={m:{'schema':{'type':'string','format':'binary'}} for m in ('image/png','image/jpeg','image/webp')}


@router.post('/upload',status_code=201,response_model=Result[AssetView],openapi_extra={'requestBody':{'required':True,'content':IMAGE_CONTENT}})
async def upload(db:Session,request:Request,name:Annotated[str,Query(min_length=1,max_length=255)]):
    store=request.app.state.images.store
    safe=PureWindowsPath(name).name
    if not safe or safe!=name or not name.isprintable() or name in ('.','..') or ':' in name: raise AIError('invalid_name','文件名无效。',422)
    # Serialize ingestion before allocating the body buffer, including across web workers.
    await store_lock(db)
    buf=bytearray()
    try:
        async with asyncio.timeout(30):
            async for part in request.stream():
                if len(buf)+len(part)>store.upload_limit: raise AIError('upload_limit','文件过大。',413)
                buf.extend(part)
    except TimeoutError:
        raise AIError('upload_timeout','上传超时。',408) from None
    pic=await asyncio.to_thread(decode,bytes(buf),request.headers.get('content-type',''))
    asset=await persist(db,store,pic,name,[],None); await db.commit()
    return {'data':fields(asset,ASSET)}


@router.get('/assets/{id}',response_model=Result[AssetDetails])
async def detail(id:UUID,db:Session):
    asset=await required(db,MediaAsset,id)
    refs=await db.execute(select(Document.id,Document.title,DocumentVersion.version_no,Document.current_version,VersionImage.purpose,VersionImage.position)
        .select_from(VersionImage).join(DocumentVersion,VersionImage.version_id==DocumentVersion.id).join(Document,DocumentVersion.document_id==Document.id)
        .where(VersionImage.asset_id==id).order_by(Document.title,DocumentVersion.version_no.desc(),VersionImage.position))
    variants=await db.scalars(select(MediaAsset.id).where(MediaAsset.provenance['params']['parent_id'].astext==str(id)))
    return {'data':{**fields(asset,ASSET),'provenance':asset.provenance,'variants':list(variants),'references':[dict(r._mapping) for r in refs]}}


@router.patch('/assets/{id}',response_model=Result[AssetView])
async def edit(id:UUID,body:AssetEdit,db:Session):
    asset=await required(db,MediaAsset,id,True)
    for k,v in body.model_dump(exclude_none=True,exclude={'adopt'}).items(): setattr(asset,k,v)
    if body.adopt and not asset.adopted_at: asset.adopted_at=now()
    await db.commit(); return {'data':fields(asset,ASSET)}


@router.get('/assets/{id}/file',response_class=Response,responses={200:{'content':IMAGE_CONTENT}})
async def file(id:UUID,db:Session,request:Request,thumb:bool=False,download:bool=False):
    a=await required(db,MediaAsset,id)
    if not a.sha256 or not a.thumbnail: raise AIError('legacy_asset','历史文件须先人工核验并重新导入。',409)
    data=await asyncio.to_thread(request.app.state.images.store.read,a.thumbnail if thumb else a.storage_path,a.provenance.get('thumb_sha256') if thumb else a.sha256)
    mime='image/jpeg' if thumb else a.mime_type
    return Response(data,media_type=mime,headers={'X-Content-Type-Options':'nosniff','Cache-Control':'private, no-store','Content-Disposition':f'{"attachment" if download else "inline"}; filename="{id}.{mime.split("/")[-1]}"'})


async def remove(db,store,ids,retention=False):
    await store_lock(db); paths=[]
    for id in sorted(set(ids)):
        a=await required(db,MediaAsset,id,True)
        if await db.scalar(select(exists().where(PlatformDerivative.original_id==id))):
            raise AIError('asset_referenced','素材仍被裁切或封面衍生图引用。',409)
        if (await db.scalar(select(exists().where(PlatformImage.asset_id==id))) or await db.scalar(select(exists().where(VersionImage.asset_id==id))) or await db.scalar(select(exists().where(PlatformDraft.media_asset_ids.contains([str(id)]))))):
            raise AIError('asset_referenced','素材仍被文章、历史版本或平台稿引用，整批未删除。',409)
        if retention and (a.favorite or a.adopted_at or a.source_type!='mock' or a.created_at>=now()-timedelta(days=store.days)):
            raise AIError('retention_changed','清理条件已变化，请重新预览。',409)
        if not a.sha256 or (a.storage_path,a.thumbnail)!=keys(id,a.mime_type.split('/')[-1],a.source_type in ('mock','ai')):
            raise AIError('legacy_asset','不能自动删除未核验的历史文件。',409)
        for key in (a.storage_path,a.thumbnail):
            store.validate_key(key)
            if await db.scalar(select(exists().where(MediaAsset.id!=id,or_(MediaAsset.storage_path==key,MediaAsset.thumbnail==key)))):
                raise AIError('shared_file','文件路径还被其他素材使用。',409)
            paths.append(key)
        await db.delete(a)
    await db.commit()  # Unique UUID keys are never reused. A crash here leaves an orphan, not a broken reference.
    for key in paths: store.remove(key)
    return {'data':len(set(ids))}


@router.post('/assets/delete',response_model=Result[int])
async def delete_batch(body:Batch,db:Session,request:Request): return await remove(db,request.app.state.images.store,body.ids)


@router.get('/documents/{id}',response_model=Result[Links])
async def links(id:UUID,db:Session,version:int|None=None):
    d=await required(db,Document,id); n=version if version is not None else d.current_version
    v=await db.scalar(select(DocumentVersion.id).where(DocumentVersion.document_id==id,DocumentVersion.version_no==n))
    if version is not None and v is None: raise AIError('not_found','版本不存在。',404)
    return {'data':{'version':n,'images':await placements(db,v) if v else []}}


@router.put('/documents/{id}',response_model=Result[DraftView])
async def link(id:UUID,body:Placement,db:Session):
    doc=await required(db,Document,id,True)
    version=await db.scalar(select(DocumentVersion.id).where(DocumentVersion.document_id==id,DocumentVersion.version_no==doc.current_version))
    old=[x['asset_id'] for x in await placements(db,version) if x['purpose']=='body'] if version else []
    new=[x.asset_id for x in body.images if x.purpose=='body']
    def token(asset): return f'![正文配图](/api/v1/images/assets/{asset}/file)'
    text=doc.body_markdown
    removed=[x for x in old if x not in new]; added=[x for x in new if x not in old]
    for asset in removed:
        if token(asset) in text:
            text=text.replace(token(asset),token(added.pop(0)) if added else '')
    # Browser selectionStart uses UTF-16 code units.
    offset=len(text) if body.offset is None else len(text.encode('utf-16-le')[:body.offset*2].decode('utf-16-le','ignore'))
    if added: text=text[:offset]+'\n\n'+'\n\n'.join(map(token,added))+'\n\n'+text[offset:]
    if len(text)>200000: raise AIError('document_limit','正文超过长度上限。',422)
    return {'data':await save(db,id,body.base_version,{'body_markdown':text},'人工调整配图',[x.model_dump() for x in body.images])}


@router.get('/storage',response_model=Result[StorageView])
async def storage(db:Session,request:Request):
    store=request.app.state.images.store; await store_lock(db)
    files=await asyncio.to_thread(store.inventory); known={p for row in await db.execute(select(MediaAsset.storage_path,MediaAsset.thumbnail)) for p in row if p}
    used=sum(files.values()); cutoff=now()-timedelta(days=store.days)
    rows=await db.scalars(select(MediaAsset).where(MediaAsset.source_type=='mock',~MediaAsset.favorite,MediaAsset.adopted_at.is_(None),MediaAsset.created_at<cutoff,
        ~exists().where(PlatformDerivative.original_id==MediaAsset.id),~exists().where(PlatformImage.asset_id==MediaAsset.id),~exists().where(VersionImage.asset_id==MediaAsset.id)).order_by(MediaAsset.created_at).limit(100))
    candidates=[]
    for a in rows:
        if not await db.scalar(select(exists().where(PlatformDraft.media_asset_ids.contains([str(a.id)])))): candidates.append(fields(a,ASSET))
    return {'data':{'used':used,'quota':store.quota,'warning':used*100>=store.warn*store.quota,'warn_percent':store.warn,'retention_days':store.days,
            'orphans':sorted(files.keys()-known),'missing':sorted(known-files.keys()),'candidates':candidates}}


@router.post('/storage/clean',response_model=Result[int])
async def clean(body:Batch,db:Session,request:Request): return await remove(db,request.app.state.images.store,body.ids,True)
