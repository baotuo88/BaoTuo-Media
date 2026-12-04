"""Single, operator-confirmed samples. No public route, scheduler or upstream discovery."""
import base64
import hashlib
import tempfile
from datetime import timezone
from time import monotonic
from urllib.parse import urlsplit

from sqlalchemy import func, select

from app.adapters.openai_compatible import REGISTRY, Output, malformed
from app.models import AIModel, AIProvider, AppSetting
from app.schemas.ai import clean_base
from app.services.ai import AIService
from app.services.provider_keys import AIError, unseal

TEXT = 'Reply with exactly: OK'
IMAGE = 'One solid blue circle on a plain white background.'
QUOTA = 'provider_acceptance_budget_v1'


async def reserve(sessions):
    # Commit before HTTP: even timeouts and process crashes consume a slot.
    async with sessions.begin() as db:
        await db.execute(select(func.pg_advisory_xact_lock(31003101)))
        now = (await db.scalar(select(func.clock_timestamp()))).astimezone(timezone.utc)
        row = await db.get(AppSetting, QUOTA)
        last = row.value_json if row else {}
        count = last.get('count', 0) if last.get('date') == now.date().isoformat() else 0
        if count >= 6 or now.timestamp() - last.get('time', 0) < 60:
            raise AIError('acceptance_limit', '两次验收至少间隔 60 秒，每个 UTC 自然日最多 6 次。', 429)
        if row is None:
            row = AppSetting(key=QUOTA)
            db.add(row)
        row.value_json = dict(date=now.date().isoformat(), count=count+1, time=now.timestamp())


def visible(value: str) -> str:
    return ''.join(c if c.isprintable() or c == '\n' else ' ' for c in value)


def sample_params(model, mode: str) -> dict:
    if mode not in ('text', 'stream', 'image') or model.model_type != ('image' if mode == 'image' else 'text'):
        raise AIError('unsupported_capability', '所选模型不支持此测试类型。')
    if mode == 'stream' and not model.capabilities.get('streaming'):
        raise AIError('unsupported_capability', '所选模型未声明流式能力。')
    if mode == 'image':
        size = model.parameters.get('size') or '256x256'
        if size not in ('256x256', '512x512', '1024x1024'):
            raise AIError('size_not_allowed', '验收只允许显式小尺寸方图（256、512 或 1024）；不会自动放大。')
        return {'size': size}
    return {'max_tokens': min(32, int(model.parameters.get('max_tokens') or 32))}


def image_receipt(result: Output, key: str) -> str:
    if result.format == 'url':
        parsed = urlsplit(result.value)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            raise malformed()
        # Signed paths and queries can themselves be credentials. Never fetch or display them.
        return f'供应商返回 HTTPS 图片链接；主机 {visible(parsed.hostname.replace(key, "[已隐藏]"))}；链接不保存，请在供应商控制台核验。'
    if result.format != 'b64_json' or len(result.value) > 12*1024*1024:
        raise malformed()
    data = base64.b64decode(result.value, validate=True)
    if key.encode() in data:
        raise AIError('unsafe_response', '图片数据含凭据，已拒绝输出。')
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        ext = '.png'
    elif data.startswith(b'\xff\xd8\xff'):
        ext = '.jpg'
    elif data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        ext = '.webp'
    else:
        raise malformed()
    with tempfile.NamedTemporaryFile(prefix='baotuo-sample-', suffix=ext, delete=False) as file:
        file.write(data)
    return f'本机临时图片：{file.name}；{len(data)} 字节；SHA256={hashlib.sha256(data).hexdigest()}'


async def sample(ai: AIService, model, provider, mode: str, *, confirm, emit=print):
    params = sample_params(model, mode)
    key = unseal(provider.id, provider.api_key_ciphertext)
    base = clean_base(provider.base_url or '')
    if provider.protocol not in REGISTRY:
        raise AIError('unknown_protocol', '当前协议没有注册的适配器。')
    if key in model.name or key in base:
        raise AIError('unsafe_config', '路由字段含凭据，请更正配置。')
    path = 'images/generations' if mode == 'image' else 'chat/completions'
    emit(f'单次 POST {base}/{path} | provider={provider.id} | protocol={provider.protocol} | '
         f'model={visible(model.name)} ({model.id}) | mode={mode} | {params} | n=1')
    if not confirm():
        emit('已取消，未发送请求。')
        return
    # Recheck the same selection after confirmation; never substitute a default.
    m, p = await ai.resolve(model.model_type, model.id)
    if ((m.name, m.provider_id, sample_params(m, mode), p.protocol, p.base_url, p.api_key_ciphertext, p.config_json)
            != (model.name, provider.id, params, provider.protocol, provider.base_url, provider.api_key_ciphertext, provider.config_json)):
        raise AIError('selection_changed', '配置已更改，请重新选择并确认。')
    await reserve(ai.sessions)
    totals = Output()
    start = monotonic()
    try:
        async with ai.call(p, m.name, 'accept_'+mode, totals) as adapter:
            if mode == 'stream':
                parts, length = [], 0
                async for part in adapter.stream(m.name, TEXT, params):
                    for field in ('input_tokens', 'output_tokens', 'total_tokens'):
                        n = getattr(part, field)
                        if n is not None:
                            setattr(totals, field, n)
                    if part.value:
                        if not parts:
                            emit(f'首个内容分块：{int(1000*(monotonic()-start))} ms')
                        length += len(part.value)
                        if length > 8192:
                            raise malformed()
                        parts.append(part.value)
                if not parts:
                    raise malformed()
                emit(f'已完整接收 {len(parts)} 个内容分块。')
                value = ''.join(parts)  # Redact only after assembly: credentials can cross SSE chunk boundaries.
            else:
                result = (await adapter.image(m.name, IMAGE, params) if mode == 'image'
                          else await adapter.text(m.name, TEXT, params))
                totals.input_tokens, totals.output_tokens, totals.total_tokens = result.input_tokens, result.output_tokens, result.total_tokens
                value = image_receipt(result, key) if mode == 'image' else result.value
            emit('响应：' + visible(value.replace(key, '[已隐藏]'))[:8192])
    finally:
        counts = [str(n) if n is not None else '未返回' for n in (totals.input_tokens, totals.output_tokens, totals.total_tokens)]
        emit(f'耗时 {int(1000*(monotonic()-start))} ms；上游用量（输入 / 输出 / 合计）：' + ' / '.join(counts))


async def choose_sample(ai, *, read=input, emit=print):
    async with ai.sessions() as db:
        rows = (await db.execute(select(AIModel, AIProvider).join(AIProvider).where(
            AIModel.is_enabled, AIProvider.is_enabled).order_by(AIProvider.name, AIModel.name, AIModel.id))).all()
    if not rows:
        emit('没有启用的供应商及模型；未发起请求。')
        return
    for i, (m, p) in enumerate(rows, 1):
        modes = 'text, stream' if m.capabilities.get('streaming') and m.model_type == 'text' else m.model_type
        emit(f'{i}. {visible(p.name)} / {visible(m.name)} | {modes} | 凭据：' + ('已配置' if p.api_key_ciphertext else '缺失'))
    selection = read('选择一个模型序号（回车取消）：').strip()
    if not selection:
        return
    if not selection.isascii() or not selection.isdigit() or not 1 <= int(selection) <= len(rows):
        raise AIError('invalid_selection', '无效模型序号。')
    m, p = rows[int(selection)-1]
    mode = read('测试类型（text / stream / image）：').strip()
    await sample(ai, m, p, mode, emit=emit, confirm=lambda: read(
        '真实调用可能计费。确认已在供应商侧设置低额度硬限额，输入 RUN 仅执行一次：') == 'RUN')
