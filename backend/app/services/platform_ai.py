"""Structured platform suggestions from a fixed source; explicit adoption only."""
import asyncio
import json
from time import monotonic
from uuid import UUID, uuid4

from pydantic import Field
from sqlalchemy import func, select

from app.models import AIProvider, AIRun, BackgroundJob, PlatformDefinition, PlatformDraft
from app.schemas.common import DTO
from app.schemas.writing import Label, Revision
from app.services.drafts import required
from app.services.platform_drafts import append, editable, images
from app.services.provider_keys import AIError
from app.services.writing_jobs import WritingWorker, now


class SuggestionOrder(Revision):
    request_id: UUID
    model_id: UUID | None = None
    charge_confirmed: bool = False
    tone: Label = '自然'
    length: Label = '保持主要信息，按平台编辑建议调整'


class Suggestion(DTO):
    title: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=200000)
    summary: str = Field(max_length=10000)
    tags: list[Label] = Field(max_length=30)
    hashtags: list[Label] = Field(max_length=30)
    image_suggestions: list[str] = Field(max_length=12)
    fact_checks: list[str] = Field(max_length=20)


def view(row):
    p = row.payload
    return {'id':str(row.id),'status':row.status,'error_message':row.error_message,
            **{k:p.get(k) for k in ('draft_id','route','result','source','applied_version','input_tokens','output_tokens')}}


async def enqueue(db, worker, draft_id, body):
    if not body.charge_confirmed:
        raise AIError('confirmation_required', '请确认真实模型调用及可能计费。', 422)
    options = body.model_dump(mode='json')
    await db.execute(select(func.pg_advisory_xact_lock(worker.lock)))
    key = 'platform.ai:' + str(body.request_id)
    old = await db.scalar(select(BackgroundJob).where(BackgroundJob.idempotency_key==key))
    if old:
        if old.payload['options'] != options or old.payload['draft_id'] != str(draft_id):
            raise AIError('request_conflict','请求编号已用于其他参数。',409)
        await db.commit()
        worker.kick()
        return old
    draft = await required(db, PlatformDraft, draft_id, True)
    editable(draft, body.base_version)
    profile = await required(db, PlatformDefinition, draft.platform_id)
    if not profile.is_enabled or draft.source_snapshot.get('legacy'):
        raise AIError('source_unavailable','平台或固定源稿不可用。',409)
    route = await worker.ai.writing_route(db, body.model_id)
    execution = await worker.ai.writing_snapshot(db, route)
    if await db.scalar(select(func.count()).select_from(BackgroundJob).where(
            BackgroundJob.job_type==worker.kind,BackgroundJob.status.in_(['queued','running']))) >= 32:
        raise AIError('queue_full','平台改写队列已满。',429)
    row = BackgroundJob(id=uuid4(),job_type=worker.kind,idempotency_key=key,max_attempts=1,payload={
        'mode':'provider','draft_id':str(draft_id),'options':options,'route':route,'execution':execution,
        'source':draft.source_snapshot,'profile':{'name':profile.display_name,'rules':profile.constraints_json}})
    db.add(row)
    await db.commit()
    worker.kick()
    return row


class PlatformAIWorker(WritingWorker):
    kind = 'platform.ai'
    lock = 60006002

    async def finish(self, db, row, status, error=None, result=None, elapsed=None):
        if error == 'worker_interrupted':
            status = 'unknown'
        p = row.payload
        structured = None
        if result is not None:
            row.payload = {**p,'input_tokens':result.input_tokens,'output_tokens':result.output_tokens}
            raw = result.value.strip()
            if raw.startswith(chr(96)*3+'json') and raw.endswith(chr(96)*3):
                raw = raw[7:-3].strip()
            structured = Suggestion.model_validate_json(raw)
            if not structured.title.strip() or not structured.body.strip() or any(len(s)>2000 for s in structured.image_suggestions+structured.fact_checks):
                raise ValueError('invalid suggestion')
        row.status, row.error_message, row.updated_at = status, error, now()
        if structured:
            row.payload = {**p,'result':structured.model_dump(),'input_tokens':result.input_tokens,'output_tokens':result.output_tokens}
        pid = await db.scalar(select(AIProvider.id).where(AIProvider.id==UUID(p['route']['provider_id'])).with_for_update(read=True))
        draft = await db.get(PlatformDraft, UUID(p['draft_id']))
        db.add(AIRun(id=row.id,provider_id=pid,platform_draft_id=draft.id if draft else None,
                     document_id=draft.document_id if draft else None,task_type=self.kind,model=p['route']['model'],
                     status=status,error_code=error,latency_ms=elapsed,input_tokens=row.payload.get('input_tokens'),
                     output_tokens=row.payload.get('output_tokens')))

    async def execute(self, row):
        start = monotonic()
        p = row.payload
        result, status, code = None, 'success', None
        prompt = ('根据固定源稿为目标平台改写。平台规则仅为内部编辑建议，不是官方限制。'
                  '不要添加源稿没有的事实；可能新增、推断或需要核对的信息列入 fact_checks。'
                  '仅返回 JSON 对象，必须包含 title、body、summary 字符串，tags、hashtags、'
                  'image_suggestions、fact_checks 字符串数组。正文使用 Markdown，图片仅建议，不伪造链接。'
                  '输入数据：\n' + json.dumps({k:p[k] for k in ('source','profile','options')},ensure_ascii=False))
        try:
            async with asyncio.timeout(190):
                result = await self.ai.writing(p['route'],'platform',prompt,{},'',mode='provider',snapshot=p['execution'])
                if len(result.value) > 250000:
                    result = None
                    raise ValueError('response too large')
        except asyncio.CancelledError:
            status, code = 'unknown', 'cancelled_after_dispatch'
        except TimeoutError:
            status, code = 'unknown', 'upstream_timeout'
        except Exception as exc:
            code = exc.code if isinstance(exc,AIError) else 'adaptation_failed'
            status = 'unknown' if code in ('upstream_timeout','upstream_network') else 'failed'
        async with self.ai.sessions.begin() as db:
            locked = await db.get(BackgroundJob,row.id,with_for_update=True)
            if locked.status != 'running':
                return
            try:
                await self.finish(db,locked,status,code,result,int((monotonic()-start)*1000))
            except (ValueError,TypeError):
                await self.finish(db,locked,'failed','invalid_structured_output',elapsed=int((monotonic()-start)*1000))


async def apply(db, job_id, body):
    row = await required(db,BackgroundJob,job_id,True)
    if row.job_type!='platform.ai' or row.status!='success' or not row.payload.get('result'):
        raise AIError('suggestion_unavailable','没有可采纳的完整平台建议。',409)
    draft = await required(db,PlatformDraft,UUID(row.payload['draft_id']),True)
    if row.payload.get('applied_version'):
        return draft
    if body.base_version != row.payload['options']['base_version']:
        raise AIError('version_conflict','平台稿已变化，请对照建议手动合并或重新生成。',409)
    editable(draft,body.base_version)
    result = row.payload['result']
    values = {k:result[k] for k in ('title','body','summary','tags')}
    values['platform_options'] = {**draft.platform_options,'mock':False,'hashtags':result['hashtags'],
        'image_suggestions':result['image_suggestions'],'fact_checks':result['fact_checks'],
        'ai_job_id':str(row.id),'adapted_at':now().isoformat()}
    await append(db,draft,values,await images(db,draft),'ai_adopted','adapted')
    row.payload = {**row.payload,'applied_version':draft.adaptation_version}
    await db.commit()
    return draft
