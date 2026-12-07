import asyncio
import os
from contextlib import asynccontextmanager
from time import monotonic
from uuid import UUID

import httpx
from sqlalchemy import select

from app.adapters.openai_compatible import REGISTRY, Output, malformed
from app.models import AIModel, AIProvider, AIRun
from app.schemas.ai import ModelView, Probe, clean_base
from app.services.provider_keys import AIError, unseal
from app.adapters.mock_writer import MockWriter
from app.adapters.mock_image import render_sample


class AIService:
    """Uses its own sessions. No application transaction spans network I/O."""

    def __init__(self, sessions, transport=None):
        self.sessions, self.transport = sessions, transport
        self.writer = MockWriter()

    async def mock_image(self,size,seed):
        from app.services.generation_policy import reject_simulation
        reject_simulation()
        return await asyncio.to_thread(render_sample,size,seed)

    async def writing_route(self, db, model_id=None, provider_id=None, mode='provider'):
        try:
            model, provider = await self._resolve(db, 'text', model_id)
        except AIError:
            if mode == 'provider' or model_id or provider_id:
                raise
            return {'provider_id': None, 'model_id': None, 'model': 'local-fixture', 'provider': '本地 Mock'}
        if provider_id and provider.id != provider_id:
            raise AIError('model_mismatch', '所选模型不属于该供应商。', 422)
        return {'provider_id': str(provider.id), 'model_id': str(model.id), 'model': model.name, 'provider': provider.name}

    async def writing_snapshot(self, db, route):
        model, provider = await self._resolve(db, 'text', UUID(route['model_id']))
        self.connection(provider)  # Validate credentials and allowlist before enqueueing.
        return {'base_url': provider.base_url, 'protocol': provider.protocol,
                'parameters': model.parameters, 'timeout': provider.config_json.get('timeout', 30)}

    async def writing(self, route, task, prompt, brief, source, mode='provider', snapshot=None):
        if mode == 'mock':
            from app.services.generation_policy import reject_simulation
            reject_simulation()
            return await self.writer.generate(task, prompt, brief, source, route['model'])
        # Resolve the explicit queued selection; never follow a newly changed default.
        model, provider = await self.resolve('text', UUID(route['model_id']))
        current = {'base_url': provider.base_url, 'protocol': provider.protocol,
                   'parameters': model.parameters, 'timeout': provider.config_json.get('timeout', 30)}
        if str(provider.id) != route['provider_id'] or model.name != route['model'] or current != snapshot:
            raise AIError('configuration_changed', '模型或连接配置已变化，请重新检查后创建任务。', 409)
        if task in ('ideas', 'titles'):
            prompt += ('\n\n输出格式：仅返回 JSON 数组，不要代码围栏或说明。每项包含 title 和 summary 字符串；'
                       f'共 1 至 {brief["count"]} 项，title 不超过 300 字，summary 不超过 10000 字。')
        # The writing worker owns the single audit row, including validation and cancellation.
        async with self.call(provider, model.name, 'writing.' + task, Output(), record=False) as adapter:
            return await adapter.text(model.name, prompt, model.parameters)

    async def resolve(self, kind: str, model_id: UUID | None):
        async with self.sessions() as db:
            return await self._resolve(db,kind,model_id)

    @staticmethod
    async def _resolve(db, kind, model_id):
        row = (await db.execute(select(AIModel, AIProvider).join(AIProvider).where(
            AIModel.model_type == kind, AIModel.is_enabled, AIProvider.is_enabled,
            AIModel.id == model_id if model_id else AIModel.is_default))).first()
        if not row:
            raise AIError('model_unavailable', '没有可用的所选模型或默认模型。', 409)
        return row

    async def capabilities(self, kind: str, model_id: UUID | None = None):
        model, _ = await self.resolve(kind, model_id)
        return ModelView.model_validate(model)

    @staticmethod
    def connection(provider):
        if not provider.is_enabled:
            raise AIError('provider_disabled', '供应商已停用。', 409)
        factory = REGISTRY.get(provider.protocol)
        if not factory:
            raise AIError('unknown_protocol', '请先选择支持的协议。', 409)
        key = unseal(provider.id, provider.api_key_ciphertext)
        base = clean_base(provider.base_url or '')
        allowed = {x.strip().rstrip('/') for x in os.getenv('AI_ALLOWED_BASE_URLS', '').split(',')}
        if base not in allowed:
            raise AIError('endpoint_not_allowed', '该 Base URL 未列入服务端出站白名单。', 403)
        timeout = int(provider.config_json.get('timeout', 30))
        retries = int(provider.config_json.get('retries', 1))
        if not 1 <= timeout <= 900 or not 0 <= retries <= 2:
            raise AIError('invalid_config', '请重新保存连接配置。', 409)
        return factory, key, base, timeout, retries

    @asynccontextmanager
    async def call(self, provider, model, task, totals, record=True):
        start = monotonic()
        error = 'interrupted'
        try:
            factory, key, base, timeout, retries = self.connection(provider)
            async with asyncio.timeout(timeout), httpx.AsyncClient(base_url=base+'/', timeout=timeout,
                    follow_redirects=False, trust_env=False, transport=self.transport,
                    headers={'Authorization': 'Bearer '+key}) as client:
                yield factory(client, retries)
            error = None
        except AIError as exc:
            error = exc.code
            raise
        except (TimeoutError, httpx.TimeoutException):
            error = 'upstream_timeout'
            raise AIError(error, '供应商请求超时。', 504) from None
        except httpx.HTTPError:
            error = 'upstream_network'
            raise AIError(error, '无法连接供应商。', 502) from None
        except (KeyError, ValueError, TypeError, AttributeError, IndexError):
            error = malformed().code
            raise malformed() from None
        finally:
            if record:
                await self.record_call(provider, model, task, totals, start, error)

    async def record_call(self, provider, model, task, totals, start, error):
        async with self.sessions.begin() as db:
            # Provider deletion may race a long call; preserve historical metrics without the FK.
            pid = await db.scalar(select(AIProvider.id).where(AIProvider.id == provider.id).with_for_update(read=True))
            db.add(AIRun(provider_id=pid, model=model, task_type=task, status='failed' if error else 'success',
                         latency_ms=int((monotonic()-start)*1000), error_code=error,
                         input_tokens=totals.input_tokens, output_tokens=totals.output_tokens))

    async def probe(self, provider_id: UUID) -> Probe:
        async with self.sessions() as db:
            p = await db.get(AIProvider, provider_id)
        if not p:
            raise AIError('not_found', '供应商不存在。', 404)
        start = monotonic()
        async with self.call(p, None, 'probe', Output()) as adapter:
            count = await adapter.probe()
        return Probe(model_count=count, latency_ms=int((monotonic()-start)*1000))

    async def _generate(self, kind, prompt, model_id):
        model, p = await self.resolve(kind, model_id)
        totals = Output()
        async with self.call(p, model.name, kind, totals) as adapter:
            fn = adapter.text if kind == 'text' else adapter.image
            result = await fn(model.name, prompt, model.parameters)
            totals.input_tokens, totals.output_tokens = result.input_tokens, result.output_tokens
            return result

    async def text(self, prompt: str, model_id: UUID | None = None) -> Output:
        return await self._generate('text', prompt, model_id)

    async def image(self, prompt: str, model_id: UUID | None = None) -> Output:
        return await self._generate('image', prompt, model_id)

    async def stream(self, prompt: str, model_id: UUID | None = None):
        model, p = await self.resolve('text', model_id)
        if not model.capabilities.get('streaming'):
            raise AIError('unsupported_capability', '此模型未启用流式能力。', 409)
        totals = Output()
        async with self.call(p, model.name, 'stream', totals) as adapter:
            async for part in adapter.stream(model.name, prompt, model.parameters):
                if part.input_tokens is not None:
                    totals.input_tokens = part.input_tokens
                if part.output_tokens is not None:
                    totals.output_tokens = part.output_tokens
                if part.value:
                    yield part.value
