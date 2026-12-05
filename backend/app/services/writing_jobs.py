import asyncio
import json
from datetime import datetime, timedelta, timezone
from time import monotonic
from uuid import UUID

from sqlalchemy import func, select

from app.models import AIProvider, AIRun, BackgroundJob, Document, Idea
from app.services.provider_keys import AIError

GENERATION_TIMEOUT = 60


def now():
    return datetime.now(timezone.utc)


class WritingWorker:
    """On-demand single-consumer queue; database claims are shared between instances."""
    kind = 'writing'
    lock = 40004001
    lease = 210
    def __init__(self, ai):
        self.ai = ai
        self.loop = None
        self.wakeup = asyncio.Event()
        self.running = {}

    def kick(self):
        self.wakeup.set()
        if self.loop is None or self.loop.done():
            self.loop = asyncio.create_task(self.drain())

    async def close(self):
        if self.loop and not self.loop.done():
            self.loop.cancel()
            await asyncio.gather(self.loop, return_exceptions=True)
        tasks = list(self.running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.running.clear()

    async def claim(self):
        async with self.ai.sessions.begin() as db:
            await db.execute(select(func.pg_advisory_xact_lock(self.lock)))
            q = select(BackgroundJob).where(BackgroundJob.job_type==self.kind)
            from app.services.system_settings import preferences
            limit = (await preferences(db)).queue_concurrency
            active = (await db.scalars(q.where(BackgroundJob.status=='running').with_for_update())).all()
            live = 0
            for job in active:
                if job.locked_at > now()-timedelta(seconds=self.lease):
                    live += 1
                else:
                    await self.finish(db, job, 'failed', 'worker_interrupted')
            if live >= limit:
                return None
            row = await db.scalar(q.where(BackgroundJob.status=='queued').order_by(BackgroundJob.created_at).limit(1).with_for_update())
            if row:
                row.status, row.locked_at, row.attempts = 'running', now(), 1
            return row

    async def drain(self):
        while True:
            self.wakeup.clear()
            while (row := await self.claim()) is not None:
                self.running[row.id] = asyncio.create_task(self.execute(row))
            if not self.running:
                if self.wakeup.is_set():
                    continue
                return
            await asyncio.wait(self.running.values(), return_when=asyncio.FIRST_COMPLETED)
            for id, task in list(self.running.items()):
                if task.done():
                    await asyncio.gather(task, return_exceptions=True)
                    self.running.pop(id, None)

    async def finish(self, db, row, status, error=None, result=None, elapsed=None):
        p = row.payload
        route = p['route']
        if status=='success' and p['task'] in ('ideas','titles'):
            raw = result.value.strip()
            if raw.startswith('```json') and raw.endswith('```'):
                raw = raw[7:-3].strip()
            items = json.loads(raw)
            if not isinstance(items,list) or not 1 <= len(items) <= p['brief']['count'] or not all(
                isinstance(x,dict) and isinstance(x.get('title'),str) and 1 <= len(x['title'].strip()) <= 300
                and isinstance(x.get('summary',''),str) and len(x.get('summary','')) <= 10000 for x in items):
                raise ValueError('invalid candidates')
            brief = p['brief']
            db.add_all([Idea(kind='idea' if p['task']=='ideas' else 'title', title=x['title'], summary=x.get('summary'),
                         audience=brief['audience'], content_pillar=brief['direction'], keywords=brief['keywords'],
                         source_notes=('真实生成' if p.get('mode')=='provider' else 'Mock')+' · '+str(row.id)) for x in items])
        row.status, row.error_message, row.updated_at = status, error, now()
        row.payload = {k:v for k,v in p.items() if k not in ('prompt','source','brief','execution')}
        row.payload = {**row.payload, 'input_tokens':result.input_tokens if result else None,
                       'output_tokens':result.output_tokens if result else None, 'latency_ms':elapsed}
        if result is not None and status=='success':
            row.payload = {**row.payload, 'result':result.value}
        provider_id = None
        if p.get('mode')=='provider' and route.get('provider_id'):
            provider_id = await db.scalar(select(AIProvider.id).where(AIProvider.id==UUID(route['provider_id'])).with_for_update(read=True))
        doc_id = await db.scalar(select(Document.id).where(Document.id==UUID(p['document_id'])).with_for_update(read=True)) if p.get('document_id') else None
        db.add(AIRun(id=row.id, provider_id=provider_id, document_id=doc_id,
                     task_type=('writing.' if p.get('mode')=='provider' else 'mock.')+p['task'], model=route['model'], prompt_template_key=p['key'], prompt_version=p['version'],
                     status=status, error_code=error, latency_ms=elapsed, input_tokens=result.input_tokens if result else None,
                     output_tokens=result.output_tokens if result else None))

    async def execute(self, row):
        p = row.payload
        start = monotonic()
        result, error, status = None, None, 'success'
        try:
            async with asyncio.timeout(190 if p.get('mode')=='provider' else GENERATION_TIMEOUT):
                result = await self.ai.writing(p['route'], p['task'], p['prompt'], p['brief'], p['source'],
                                               mode=p.get('mode','mock'), snapshot=p.get('execution'))
                if not result.value.strip() or len(result.value)>200000:
                    raise ValueError('invalid output')
        except asyncio.CancelledError:
            status, error = 'cancelled', 'cancelled'
        except TimeoutError:
            status, error = 'failed', 'timeout'
        except Exception as exc:
            status, error = 'failed', exc.code if isinstance(exc,AIError) else 'generation_failed'
        async with self.ai.sessions.begin() as db:
            locked = await db.get(BackgroundJob,row.id,with_for_update=True)
            if locked.status!='running':
                return
            elapsed = int((monotonic()-start)*1000)
            try:
                await self.finish(db,locked,status,error,result,elapsed)
            except (TypeError, ValueError, KeyError):
                await self.finish(db,locked,'failed','invalid_output',result=result,elapsed=elapsed)
