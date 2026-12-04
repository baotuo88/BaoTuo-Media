import asyncio
import json
from datetime import datetime, timedelta, timezone
from time import monotonic
from uuid import UUID

from sqlalchemy import func, select

from app.models import AIRun, BackgroundJob, Idea
from app.services.provider_keys import AIError

GENERATION_TIMEOUT = 60


def now():
    return datetime.now(timezone.utc)


class WritingWorker:
    """On-demand single-consumer queue; database claims are shared between instances."""
    kind = 'writing'
    lock = 40004001
    lease = 75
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

    async def claim(self):
        async with self.ai.sessions.begin() as db:
            await db.execute(select(func.pg_advisory_xact_lock(self.lock)))
            q = select(BackgroundJob).where(BackgroundJob.job_type==self.kind)
            active = await db.scalar(q.where(BackgroundJob.status=='running').with_for_update())
            if active:
                if active.locked_at > now()-timedelta(seconds=self.lease):
                    return None
                await self.finish(db, active, 'failed', 'worker_interrupted')
            row = await db.scalar(q.where(BackgroundJob.status=='queued').order_by(BackgroundJob.created_at).limit(1).with_for_update())
            if row:
                row.status, row.locked_at, row.attempts = 'running', now(), 1
            return row

    async def drain(self):
        while True:
            self.wakeup.clear()
            row = await self.claim()
            if row is None:
                if self.wakeup.is_set():
                    continue
                return
            task = asyncio.create_task(self.execute(row))
            self.running[row.id] = task
            try:
                await asyncio.gather(task, return_exceptions=True)
            finally:
                self.running.pop(row.id, None)

    async def finish(self, db, row, status, error=None, result=None, elapsed=None):
        p = row.payload
        route = p['route']
        if status=='success' and p['task'] in ('ideas','titles'):
            items = json.loads(result.value)
            if not isinstance(items,list) or not 1 <= len(items) <= p['brief']['count'] or not all(
                isinstance(x,dict) and isinstance(x.get('title'),str) and 1 <= len(x['title'].strip()) <= 300
                and isinstance(x.get('summary',''),str) for x in items):
                raise ValueError('invalid candidates')
            brief = p['brief']
            db.add_all([Idea(kind='idea' if p['task']=='ideas' else 'title', title=x['title'], summary=x.get('summary'),
                         audience=brief['audience'], content_pillar=brief['direction'], keywords=brief['keywords'],
                         source_notes='Mock · '+str(row.id)) for x in items])
        row.status, row.error_message, row.updated_at = status, error, now()
        row.payload = {k:v for k,v in p.items() if k not in ('prompt','source','brief')}
        if result is not None:
            row.payload = {**row.payload, 'result':result.value}
        # provider_id is deliberately NULL: catalog selection is simulated; Mock actually executed.
        db.add(AIRun(id=row.id, document_id=UUID(p['document_id']) if p.get('document_id') else None,
                     task_type='mock.'+p['task'], model=route['model'], prompt_template_key=p['key'], prompt_version=p['version'],
                     status=status, error_code=error, latency_ms=elapsed, input_tokens=result.input_tokens if result else None,
                     output_tokens=result.output_tokens if result else None))

    async def execute(self, row):
        p = row.payload
        start = monotonic()
        result, error, status = None, None, 'success'
        try:
            async with asyncio.timeout(GENERATION_TIMEOUT):
                result = await self.ai.writing(p['route'], p['task'], p['prompt'], p['brief'], p['source'])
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
                await self.finish(db,locked,status,error,result if status=='success' else None,elapsed)
            except (TypeError, ValueError, KeyError):
                await self.finish(db,locked,'failed','invalid_output',elapsed=elapsed)
