"""Real image jobs: one paid dispatch, durable receipts, storage-only recovery."""
import asyncio
import base64
import hashlib
from datetime import timedelta
from uuid import UUID, uuid4, uuid5

from sqlalchemy import func, select

from app.adapters.image_result import InlineImage
from app.adapters.openai_compatible import Output
from app.models import AIModel, AIProvider, AIRun, BackgroundJob, MediaAsset
from app.schemas.media import ImageOrder
from app.services.image_jobs import store_lock
from app.services.image_results import inline_picture, validate_images
from app.services.image_store import keys
from app.services.provider_keys import AIError
from app.services.system_settings import configure_store, preferences
from app.services.writing_jobs import WritingWorker, now

KIND = 'image.generate'


def snapshot(model, provider):
    return {'base_url': provider.base_url, 'protocol': provider.protocol, 'model': model.name,
            'parameters': model.parameters, 'capabilities': model.capabilities,
            'timeout': provider.config_json.get('timeout', 30),
            'credential_revision': hashlib.sha256((provider.api_key_ciphertext or '').encode()).hexdigest()}


async def routes(db, ai):
    entries = []
    for model, provider in await db.execute(select(AIModel, AIProvider).join(AIProvider).where(
            AIModel.model_type == 'image', AIModel.is_enabled, AIProvider.is_enabled).order_by(AIProvider.name, AIModel.name)):
        caps = model.capabilities
        reason = None
        if not caps.get('image_protocol') or not caps.get('image_sizes'):
            reason = '请声明图片生成协议和支持尺寸。'
        else:
            try:
                ai.connection(provider)
            except AIError as exc:
                reason = exc.message
        entries.append(dict(model_id=str(model.id), provider_id=str(provider.id), model=model.name, provider=provider.name,
                            sizes=caps.get('image_sizes', []), negative=caps.get('negative_prompt', False),
                            max_count=caps.get('max_images', 1), default=model.is_default,
                            image_protocol=caps.get('image_protocol'), qualities=caps.get('image_qualities', []),
                            formats=caps.get('image_formats', []), ready=reason is None, unavailable_reason=reason))
    return entries


async def submit(db, worker, body):
    if not body.request_id or not body.charge_confirmed:
        raise AIError('image_confirmation_required', '请确认供应商、模型、数量及可能计费，并提供请求编号。', 422)
    params = body.model_dump(mode='json')
    key = 'image.generate:' + str(body.request_id)
    await db.execute(select(func.pg_advisory_xact_lock(worker.lock)))
    existing = await db.scalar(select(BackgroundJob).where(BackgroundJob.idempotency_key == key))
    if existing:
        if ImageOrder.model_validate(existing.payload['params']).model_dump(mode='json') != params:
            raise AIError('request_conflict', '此请求编号已用于其他图片参数。', 409)
        await db.commit()
        worker.kick()
        return existing
    model, provider = await worker.ai._resolve(db, 'image', body.model_id)
    route = next(r for r in await routes(db, worker.ai) if r['model_id'] == str(model.id))
    if not route['ready']:
        raise AIError('image_not_configured', route['unavailable_reason'], 409)
    if body.provider_id and provider.id != body.provider_id:
        raise AIError('model_mismatch', '模型不属于所选供应商。', 422)
    if (not body.prompt.strip() or body.size not in route['sizes'] or body.count > route['max_count']
            or (body.negative and not route['negative'])
            or (body.quality and body.quality not in route['qualities'])
            or (body.output_format and body.output_format not in route['formats'])):
        raise AIError('unsupported_parameter', '图片参数未在所选模型能力中声明。', 422)
    if body.parent_id:
        raise AIError('image_edit_unsupported', '此接口仅支持文生图，不接受参考图或图像编辑。', 422)
    from app.services.illustrations import image_source
    illustration = await image_source(db, body)
    waiting = await db.scalar(select(func.count()).select_from(BackgroundJob).where(
        BackgroundJob.job_type == KIND, BackgroundJob.status.in_(['queued', 'running'])))
    if waiting >= 32:
        raise AIError('queue_full', '图片队列已满。', 429)
    row = BackgroundJob(id=uuid4(), job_type=KIND, max_attempts=1, idempotency_key=key, payload={
        'mode': 'provider', 'params': params, 'route': route, 'retry_of': None, 'assets': [], 'items': [],
        'phase': 'prepared', 'execution': snapshot(model, provider), 'can_recover': False, 'illustration': illustration})
    db.add(row)
    await db.commit()
    worker.kick()
    return row


class RealImageWorker(WritingWorker):
    kind = KIND
    lock = 50005003
    lease = 60
    heartbeat_seconds = 10

    def __init__(self, ai, store):
        super().__init__(ai)
        self.store = store

    async def finish(self, db, row, status, error=None):
        row.status, row.error_message, row.updated_at = status, error, now()
        route = row.payload['route']
        run = await db.get(AIRun, row.id)
        if run is None:
            pid = await db.scalar(select(AIProvider.id).where(AIProvider.id == UUID(route['provider_id'])).with_for_update(read=True))
            run = AIRun(id=row.id, provider_id=pid, task_type=KIND, model=route['model'])
            db.add(run)
        run.status, run.error_code = status, error
        run.input_tokens, run.output_tokens = row.payload.get('input_tokens'), row.payload.get('output_tokens')

    async def claim(self):
        async with self.ai.sessions.begin() as db:
            await db.execute(select(func.pg_advisory_xact_lock(self.lock)))
            query = select(BackgroundJob).where(BackgroundJob.job_type == KIND)
            active = (await db.scalars(query.where(BackgroundJob.status == 'running').with_for_update())).all()
            live = 0
            for row in active:
                if row.locked_at and row.locked_at > now() - timedelta(seconds=self.lease):
                    live += 1
                elif row.payload.get('receipt') is not None or row.payload['phase'] == 'prepared':
                    row.status = 'queued'  # Receipt recovery cannot dispatch another request.
                else:
                    await self.finish(db, row, 'unknown', 'worker_interrupted')
            if live >= (await preferences(db)).queue_concurrency:
                return None
            await db.flush()
            row = await db.scalar(query.where(BackgroundJob.status == 'queued').order_by(BackgroundJob.created_at).limit(1).with_for_update())
            if row:
                row.status, row.locked_at = 'running', now()
            return row

    async def heartbeat(self, id, owner):
        try:
            while True:
                await asyncio.sleep(self.heartbeat_seconds)
                async with self.ai.sessions.begin() as db:
                    row = await db.get(BackgroundJob, id, with_for_update=True)
                    if row.status != 'running':
                        owner.cancel()
                        return
                    row.locked_at = now()
        except asyncio.CancelledError:
            raise
        except Exception:
            # Losing our lease must stop work, not allow two workers to ingest.
            owner.cancel()

    async def generate(self, row):
        p = row.payload
        model, provider = await self.ai.resolve('image', UUID(p['route']['model_id']))
        if str(provider.id) != p['route']['provider_id'] or snapshot(model, provider) != p['execution']:
            raise AIError('configuration_changed', '供应商或模型配置已变化，请检查后重新创建任务。', 409)
        self.ai.connection(provider)
        args = {**model.parameters, 'size': p['params']['size'], 'n': p['params']['count']}
        for key in ('quality', 'output_format'):
            if p['params'].get(key):
                args[key] = p['params'][key]
        if p['params']['negative']:
            args['negative_prompt'] = p['params']['negative']
        prompt = p['params']['prompt']
        if p['params']['style']:
            prompt += '\n风格要求：' + p['params']['style']
        async with self.ai.sessions.begin() as db:
            await configure_store(db, self.store)
            await store_lock(db)
            await asyncio.to_thread(self.store.check_space, args['n'] * (self.store.upload_limit + 65536))
            locked = await db.get(BackgroundJob, row.id, with_for_update=True)
            if locked.status != 'running' or locked.payload['phase'] != 'prepared':
                raise AIError('image_dispatch_stopped', '任务已停止。', 409)
            locked.payload = {**locked.payload, 'phase': 'dispatched', 'byte_limit': self.store.upload_limit}
            locked.attempts = 1
        async with self.ai.call(provider, model.name, KIND, Output(), record=False) as adapter:
            result = await adapter.images(model.name, prompt, args, p['route']['image_protocol'], self.store.upload_limit)
        validated = await asyncio.to_thread(validate_images, result, args['n'], self.store.upload_limit)
        receipt = [{'index': item.index, 'error_code': item.error_code,
                    **({'data': base64.b64encode(item.picture.original).decode('ascii')} if item.picture else {})}
                   for item in validated]
        async with self.ai.sessions.begin() as db:
            locked = await db.get(BackgroundJob, row.id, with_for_update=True)
            if locked.status != 'running':
                return
            locked.payload = {**locked.payload, 'receipt': receipt, 'phase': 'received', 'can_recover': True,
                              'input_tokens': result.input_tokens, 'output_tokens': result.output_tokens,
                              'total_tokens': result.total_tokens}

    async def materialize(self, id):
        async with self.ai.sessions() as db:
            row = await db.get(BackgroundJob, id)
            if row.status != 'running' or row.payload.get('receipt') is None:
                return
            p = row.payload
        items = []
        for slot in p['receipt']:
            index = slot['index']
            if slot.get('asset_id'):
                async with self.ai.sessions() as db:
                    existing = await db.get(MediaAsset, UUID(slot['asset_id']))
                items.append({'index': index, 'asset_id': slot['asset_id'] if existing else None,
                              'error_code': None if existing else 'asset_removed'})
                continue
            if slot.get('error_code'):
                items.append({'index': index, 'error_code': slot['error_code'], 'asset_id': None})
                continue
            asset_id = uuid5(id, 'image:' + str(index))
            try:
                pic = await asyncio.to_thread(inline_picture, InlineImage(slot['data'], 'base64'), p['byte_limit'])
                async with self.ai.sessions.begin() as db:
                    await store_lock(db)
                    locked = await db.get(BackgroundJob, id, with_for_update=True)
                    if locked.status != 'running':
                        return
                    existing = await db.get(MediaAsset, asset_id)
                    if existing is None:
                        await configure_store(db, self.store)
                        original, thumb = keys(asset_id, pic.fmt, True)
                        inventory = await asyncio.to_thread(self.store.inventory)
                        missing = sum(len(data) for key, data in ((original, pic.original), (thumb, pic.thumb)) if key not in inventory)
                        await asyncio.to_thread(self.store.check_space, missing)
                        for key, data in ((original, pic.original), (thumb, pic.thumb)):
                            if key in inventory:
                                await asyncio.to_thread(self.store.read, key, hashlib.sha256(data).hexdigest())
                            else:
                                await asyncio.to_thread(self.store.put, key, data)
                        db.add(MediaAsset(id=asset_id, original_name=f'ai-{id.hex[:8]}-{index+1}.{pic.fmt}',
                            storage_path=original, thumbnail=thumb, mime_type='image/' + pic.fmt,
                            size_bytes=len(pic.original), width=pic.width, height=pic.height, sha256=pic.digest,
                            source_type='ai', job_id=id, category=p['params']['purpose'],
                            provenance={'mock': False, 'executor': 'image.generate', 'route': p['route'],
                                        'params': p['params'], 'illustration': p.get('illustration'),
                                        'thumb_sha256': hashlib.sha256(pic.thumb).hexdigest()}))
                    item = {'index': index, 'asset_id': str(asset_id), 'error_code': None}
                    # Checkpoint each independently committed asset, including partial success.
                    stored = {x['index']: x for x in locked.payload.get('items', [])}
                    stored[index] = item
                    successful = [x['asset_id'] for x in sorted(stored.values(), key=lambda x: x['index']) if x.get('asset_id')]
                    receipt = [({'index': index, 'asset_id': str(asset_id)} if x['index'] == index else x)
                               for x in locked.payload['receipt']]
                    locked.payload = {**locked.payload, 'items': list(stored.values()), 'assets': successful, 'receipt': receipt}
                items.append(item)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                items.append({'index': index, 'asset_id': None, 'error_code': exc.code if isinstance(exc, AIError) else 'image_storage_failed'})
        async with self.ai.sessions.begin() as db:
            locked = await db.get(BackgroundJob, id, with_for_update=True)
            if locked.status != 'running':
                return
            assets = [x['asset_id'] for x in items if x['asset_id']]
            pending = [slot for slot in p['receipt'] if slot.get('data') and not items[slot['index']]['asset_id']]
            payload = {**locked.payload, 'items': items, 'assets': assets, 'can_recover': bool(pending)}
            if not pending:
                payload.pop('receipt', None)
                payload['phase'] = 'complete'
            locked.payload = payload
            status = 'success' if len(assets) == p['params']['count'] else ('partial' if assets else 'failed')
            await self.finish(db, locked, status, None if status == 'success' else 'image_items_failed')

    async def execute(self, row):
        heartbeat = asyncio.create_task(self.heartbeat(row.id, asyncio.current_task()))
        try:
            if row.payload.get('receipt') is None:
                if row.payload['phase'] != 'prepared':
                    raise AIError('image_result_unknown', '供应商结果未知，不能自动重发。', 409)
                await self.generate(row)
            await self.materialize(row.id)
        except BaseException as exc:
            if not isinstance(exc, (Exception, asyncio.CancelledError)):
                raise
            async with self.ai.sessions.begin() as db:
                locked = await db.get(BackgroundJob, row.id, with_for_update=True)
                if locked.status == 'running':
                    code = exc.code if isinstance(exc, AIError) else ('worker_interrupted' if isinstance(exc, asyncio.CancelledError) else 'image_failed')
                    uncertain = locked.payload['phase'] == 'dispatched'
                    if code in ('upstream_auth', 'upstream_limit'):
                        uncertain = False
                    locked.payload = {**locked.payload, 'can_recover': locked.payload.get('receipt') is not None}
                    await self.finish(db, locked, 'unknown' if uncertain else 'failed', code)
        finally:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)

    async def action(self, db, row, action):
        await db.refresh(row, with_for_update=True)
        if action == 'recover':
            if not row.payload.get('can_recover') or row.status in ('queued', 'running'):
                raise AIError('image_not_recoverable', '没有待恢复的已获取图片。', 409)
            row.status, row.error_message = 'queued', None
        elif action == 'retry':
            raise AIError('image_retry_requires_confirmation', '不能重发可能计费的调用，请核对后创建新请求。', 409)
        elif row.status in ('queued', 'running'):
            uncertain = row.payload['phase'] == 'dispatched'
            await self.finish(db, row, 'unknown' if uncertain else 'cancelled', 'cancelled_after_dispatch' if uncertain else 'cancelled')
        await db.commit()
        if action == 'cancel' and row.id in self.running:
            self.running[row.id].cancel()
        self.kick()
        return row
