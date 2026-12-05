import asyncio
from time import monotonic
from uuid import UUID

from sqlalchemy import func, select

from app.adapters.mock_platform import MockPlatformAdapter
from app.models import AIRun, BackgroundJob, PlatformDefinition, PlatformDraft
from app.services.drafts import required
from app.services.platform_drafts import append, editable, images
from app.services.provider_keys import AIError
from app.services.writing_jobs import WritingWorker, now


class PlatformWorker(WritingWorker):
    kind='platform.mock'
    lock=60006001
    timeout=30

    def __init__(self,ai):
        super().__init__(ai)
        self.adapter=MockPlatformAdapter()

    async def finish(self,db,row,status,error=None,result=None,elapsed=None):
        d=await required(db,PlatformDraft,UUID(row.payload['draft_id']),True)
        if status=='success':
            result['platform_options']['adapted_at']=now().isoformat()
            await append(db,d,result,await images(db,d),'mock','adapted')
        else: d.status='draft' if status=='cancelled' else 'failed'
        row.status=status; row.updated_at=now(); row.error_message=error
        db.add(AIRun(id=row.id,platform_draft_id=d.id,document_id=d.document_id,task_type='mock.platform',model='local-platform',
                     status=status,error_code=error,latency_ms=elapsed))

    async def execute(self,row):
        start=monotonic(); status='success'; error=result=None
        try:
            from app.services.generation_policy import reject_simulation
            reject_simulation()
            async with asyncio.timeout(self.timeout):
                async with self.ai.sessions() as db:
                    d=await required(db,PlatformDraft,UUID(row.payload['draft_id']))
                    snapshot=d.source_snapshot
                result=await self.adapter.adapt_document(snapshot,row.payload['profile'],row.payload['options'])
        except asyncio.CancelledError: status,error='cancelled','cancelled'
        except TimeoutError: status,error='failed','timeout'
        except AIError as exc: status,error='failed',exc.code
        except Exception: status,error='failed','adaptation_failed'
        async with self.ai.sessions.begin() as db:
            r=await required(db,BackgroundJob,row.id,True)
            if r.status=='running': await self.finish(db,r,status,error,result,int(1000*(monotonic()-start)))


async def enqueue(db,worker,id,b):
    from app.services.generation_policy import reject_simulation
    reject_simulation()
    await db.execute(select(func.pg_advisory_xact_lock(worker.lock)))
    key='platform:'+str(b.request_id); options=b.model_dump(mode='json',exclude={'request_id'})
    old=await db.scalar(select(BackgroundJob).where(BackgroundJob.idempotency_key==key))
    if old:
        if old.payload['draft_id']!=str(id) or old.payload['options']!=options: raise AIError('request_conflict','请求编号已使用。',409)
        return old
    d=await required(db,PlatformDraft,id,True); editable(d,b.base_version)
    p=await required(db,PlatformDefinition,d.platform_id)
    if not p.is_enabled: raise AIError('platform_disabled','平台已停用。',409)
    if await db.scalar(select(func.count()).select_from(BackgroundJob).where(BackgroundJob.job_type==worker.kind,BackgroundJob.status.in_(['queued','running'])))>=32:
        raise AIError('queue_full','队列已满，请稍后重试。',429)
    r=BackgroundJob(job_type=worker.kind,idempotency_key=key,payload={'draft_id':str(id),'mode':'mock','options':options,
        'profile':{'key':p.platform_key,'rules':p.constraints_json}})
    d.status='adapting'; db.add(r); await db.commit(); worker.kick(); return r
