import asyncio
import hashlib
from time import monotonic
from uuid import uuid4

from sqlalchemy import func,select

from app.models import AIRun,AIModel,AIProvider,BackgroundJob,MediaAsset
from app.schemas.media import SIZES
from app.services.image_store import ImageStorage,decode,keys
from app.services.provider_keys import AIError
from app.services.writing_jobs import WritingWorker,now


async def catalog(db, include_legacy=False):
    local=dict(model_id=None,provider_id=None,model='local-image',provider='本地 Mock',sizes=SIZES,negative=True,max_count=4,default=False)
    entries=[]
    for m,p in await db.execute(select(AIModel,AIProvider).join(AIProvider).where(AIModel.model_type=='image',AIModel.is_enabled,AIProvider.is_enabled).order_by(AIProvider.name,AIModel.name)):
        caps=m.capabilities
        sizes=caps.get('image_sizes') or [m.parameters.get('size')]
        entries.append(dict(model_id=str(m.id),provider_id=str(p.id),model=m.name,provider=p.name,
            sizes=[s for s in sizes if s in SIZES],negative=caps.get('negative_prompt',False),max_count=min(4,caps.get('max_images',1)),default=m.is_default))
    return [local,*entries] if include_legacy else entries


async def submit(db,worker,body,retry=None):
    from app.services.generation_policy import reject_simulation
    reject_simulation()
    routes=await catalog(db, include_legacy=True)
    r=next((x for x in routes if x['model_id']==(str(body.model_id) if body.model_id else None)),None)
    if not r or (body.provider_id and str(body.provider_id)!=r['provider_id']): raise AIError('invalid_route','所选模型不可用。',409)
    if body.size not in r['sizes'] or body.count>r['max_count'] or (body.negative and not r['negative']):
        raise AIError('unsupported_parameter','所选模型未声明该尺寸、数量或负面提示词能力。',422)
    if body.parent_id and not await db.get(MediaAsset,body.parent_id): raise AIError('parent_missing','变体来源不存在。',404)
    await db.execute(select(func.pg_advisory_xact_lock(worker.lock)))
    waiting=await db.scalar(select(func.count()).select_from(BackgroundJob).where(BackgroundJob.job_type==worker.kind,BackgroundJob.status.in_(['queued','running'])))
    if waiting>=32: raise AIError('queue_full','图片队列已满。',429)
    row=BackgroundJob(job_type=worker.kind,max_attempts=1,payload={'params':body.model_dump(mode='json'),'route':r,'retry_of':retry,'assets':[],'mode':'mock'})
    db.add(row); await db.commit(); worker.kick(); return row


async def store_lock(db):
    await db.execute(select(func.pg_advisory_xact_lock(50005002)))


async def persist(db,store,pic,name,created,job=None):
    id=uuid4(); original,thumb=keys(id,pic.fmt,bool(job)); await store_lock(db)
    await asyncio.to_thread(store.check_space,len(pic.original)+len(pic.thumb))
    for key,data in [(original,pic.original),(thumb,pic.thumb)]:
        store.put(key,data); created.append(key)
    provenance={'mock':bool(job),'thumb_sha256':hashlib.sha256(pic.thumb).hexdigest()}
    if job: provenance.update(executor='MockImage',route=job.payload['route'],params=job.payload['params'])
    asset=MediaAsset(id=id,original_name=name,storage_path=original,thumbnail=thumb,mime_type='image/'+pic.fmt,
        size_bytes=len(pic.original),width=pic.width,height=pic.height,sha256=pic.digest,source_type='mock' if job else 'upload',
        provenance=provenance,job_id=job.id if job else None,category=job.payload['params']['purpose'] if job else 'general')
    db.add(asset); return asset


class ImageWorker(WritingWorker):
    kind='image.mock'
    lock=50005001
    timeout=60

    def __init__(self,ai,store:ImageStorage):
        super().__init__(ai); self.store=store

    async def finish(self,db,row,status,error=None,elapsed=None):
        row.status,row.error_message,row.updated_at=status,error,now()
        db.add(AIRun(id=row.id,task_type='mock.image',model=row.payload['route']['model'],status=status,error_code=error,latency_ms=elapsed))

    async def execute(self,row):
        start=monotonic(); created=[]; p=row.payload['params']
        try:
            from app.services.generation_policy import reject_simulation
            reject_simulation()
            from app.services.system_settings import configure_store
            async with self.ai.sessions() as db:
                await configure_store(db, self.store)
            async with asyncio.timeout(self.timeout):
                pictures=[]
                for i in range(p['count']):
                    data=await self.ai.mock_image(p['size'],f'{row.id}:{i}:{p}')
                    pictures.append(await asyncio.to_thread(decode,data,'image/png'))
                async with self.ai.sessions.begin() as db:
                    locked=await db.get(BackgroundJob,row.id,with_for_update=True)
                    if locked.status!='running': return
                    assets=[await persist(db,self.store,pic,f'mock-{row.id.hex[:8]}-{i+1}.png',created,locked) for i,pic in enumerate(pictures)]
                    locked.payload={**locked.payload,'assets':[str(a.id) for a in assets]}
                    await self.finish(db,locked,'success',elapsed=int((monotonic()-start)*1000))
            return
        except asyncio.CancelledError: status,code='cancelled','cancelled'
        except TimeoutError: status,code='failed','timeout'
        except Exception as exc: status,code='failed',exc.code if isinstance(exc,AIError) else 'image_failed'
        # Commit outcome can be uncertain on disconnect. Inventory detects leftovers;
        # never unlink a file while its owning transaction outcome is uncertain.
        async with self.ai.sessions.begin() as db:
            locked=await db.get(BackgroundJob,row.id,with_for_update=True)
            if locked.status=='running': await self.finish(db,locked,status,code,int((monotonic()-start)*1000))
