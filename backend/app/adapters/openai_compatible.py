"""Wire protocols only: no database access, admin credentials or provider brand routing."""
import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.services.provider_keys import AIError


@dataclass
class Output:
    value: str = ''
    input_tokens: int | None = None
    output_tokens: int | None = None
    format: str = 'text'
    total_tokens: int | None = None


def usage(data: dict) -> dict:
    u = data.get('usage') or {}
    def count(key):
        n = u.get(key)
        return n if type(n) is int and 0 <= n < 2**31 else None
    def first(a, b):
        n = count(a)
        return count(b) if n is None else n
    return {'input_tokens': first('prompt_tokens', 'input_tokens'),
            'output_tokens': first('completion_tokens', 'output_tokens'), 'total_tokens': count('total_tokens')}


class Adapter(Protocol):
    async def probe(self) -> int: ...
    async def text(self, model: str, prompt: str, params: dict) -> Output: ...
    async def image(self, model: str, prompt: str, params: dict) -> Output: ...
    def stream(self, model: str, prompt: str, params: dict) -> AsyncIterator[Output]: ...


def status_error(status: int) -> AIError:
    code, msg = {401: ('upstream_auth', '供应商拒绝凭据。'), 403: ('upstream_auth', '供应商拒绝访问。'),
                 429: ('upstream_limit', '供应商限流。')}.get(status, ('upstream_error', '供应商拒绝请求或服务异常。'))
    return AIError(code, msg, 502)


def malformed() -> AIError:
    return AIError('invalid_upstream_response', '供应商响应与所选协议不匹配。', 502)


class Compatible:
    stream_usage = True

    def __init__(self, client: httpx.AsyncClient, retries: int):
        self.client, self.retries = client, retries

    async def probe(self):
        for attempt in range(self.retries + 1):
            try:
                r = await self.client.get('models')
                if r.status_code not in (429, 502, 503, 504) or attempt == self.retries:
                    if not r.is_success:
                        raise status_error(r.status_code)
                    items = r.json().get('data')
                    if not isinstance(items, list):
                        raise malformed()
                    return len(items)
            except (httpx.TimeoutException, httpx.ConnectError):
                if attempt == self.retries:
                    raise
            await asyncio.sleep(.15 * 2**attempt)

    @staticmethod
    def payload(model, prompt, params):
        return {**params, 'model': model, 'messages': [{'role': 'user', 'content': prompt}]}

    async def post(self, path, payload):
        r = await self.client.post(path, json=payload)
        if not r.is_success:
            raise status_error(r.status_code)
        return r.json()

    async def text(self, model, prompt, params):
        data = await self.post('chat/completions', self.payload(model, prompt, params))
        value = data['choices'][0]['message']['content']
        if not isinstance(value, str):
            raise malformed()
        return Output(value, **usage(data))

    async def image(self, model, prompt, params):
        data = await self.post('images/generations', {**params, 'model': model, 'prompt': prompt, 'n': 1})
        item = data['data'][0]
        for fmt in ('b64_json', 'url'):
            if isinstance(item.get(fmt), str) and item[fmt]:
                return Output(item[fmt], format=fmt, **usage(data))
        raise malformed()

    async def images(self, model, prompt, params, protocol, max_bytes):
        from app.adapters.image_result import ImageResult, InlineImage, RemoteImage
        payload = {**params, 'model': model, 'prompt': prompt}
        if protocol == 'images-b64':
            payload['response_format'] = 'b64_json'
        elif protocol != 'images-native':
            raise AIError('unsupported_image_protocol', '尚未支持此图片协议。', 409)
        # Bound decoded HTTP bytes as well as each image. No redirect or POST retry.
        limit = min(128 * 1024**2, params['n'] * (4 * ((max_bytes + 2) // 3) + 65536))
        async with self.client.stream('POST', 'images/generations', json=payload) as response:
            if not response.is_success:
                raise status_error(response.status_code)
            content = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=65536):
                if len(content) + len(chunk) > limit:
                    raise AIError('image_response_limit', '供应商图片响应超过大小上限。', 502)
                content.extend(chunk)
        data = json.loads(content)
        items = data.get('data')
        if not isinstance(items, list) or len(items) > params['n']:
            raise malformed()
        images = []
        for item in items:
            if isinstance(item, dict) and isinstance(item.get('b64_json'), str):
                images.append(InlineImage(item['b64_json'], 'base64'))
            elif isinstance(item, dict) and isinstance(item.get('url'), str):
                images.append(RemoteImage(item['url']))
            else:
                images.append(InlineImage(b''))
        return ImageResult(tuple(images), **usage(data))

    async def stream(self, model, prompt, params):
        payload = dict(self.payload(model, prompt, params), stream=True)
        if self.stream_usage:
            payload['stream_options'] = {'include_usage': True}
        async with self.client.stream('POST', 'chat/completions', json=payload) as response:
            if not response.is_success:
                raise status_error(response.status_code)
            async for line in response.aiter_lines():
                if not line.startswith('data:'):
                    continue
                body = line[5:].strip()
                if body == '[DONE]':
                    return
                data = json.loads(body)
                chunks = data['choices']
                part = (chunks[0]['delta'].get('content') or '') if chunks else ''
                if not isinstance(part, str):
                    raise malformed()
                yield Output(part, **usage(data))
            raise malformed()  # A truncated stream must not be marked successful or replayed.


class BasicCompatible(Compatible):
    """Servers which implement SSE but reject OpenAI's stream_options field."""
    stream_usage = False


REGISTRY = {'openai-compatible': Compatible, 'openai-basic': BasicCompatible}
