import base64
import json
import secrets
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.adapters.openai_compatible import Output
from app.cli import run
from app.models import AIRun, AppSetting, AppUser
from app.services.acceptance import QUOTA, choose_sample, image_receipt, reserve, sample_params
from app.services.auth import AuthError, HASHER, verify_operator
from app.services.provider_keys import AIError
from test_providers import BASE, studio


async def test_tty_required(monkeypatch):
    monkeypatch.setattr('sys.stdin.isatty', lambda: False)
    with pytest.raises(ValueError, match='交互终端'):
        await run('accept-provider')


async def test_operator(studio):
    c, state = studio
    password = secrets.token_urlsafe(24)
    async with state.db.sessions.begin() as db:
        user = (await db.scalars(select(AppUser))).one()
        user.password_hash = HASHER.hash(password)
    async with state.db.sessions() as db:
        with pytest.raises(AuthError):
            await verify_operator(db, 'test-owner', 'incorrect')
        await verify_operator(db, 'test-owner', password)
    assert (await c.get('auth/me')).is_success


async def test_manual_samples(studio, monkeypatch, caplog):
    c, state = studio
    other = 'https://other.invalid/v2'
    monkeypatch.setenv('AI_ALLOWED_BASE_URLS', f'{BASE},{other}')
    keys = [secrets.token_urlsafe(32) for _ in range(2)]
    for i, (name, base) in enumerate([('A', BASE), ('B', other)]):
        pid = (await c.post('providers', json=dict(name=name, base_url=base, api_key=keys[i],
                    protocol=['openai-compatible', 'openai-basic'][i]))).json()['data']['id']
        for kind in (['text'] if i == 0 else ['text', 'image']):
            r = await c.post(f'providers/{pid}/models', json=dict(name=name+kind, model_type=kind,
                  is_default=i == 0, capabilities={'streaming':kind == 'text'}))
            assert r.is_success
    calls, screen = [], []
    def upstream(req):
        body = json.loads(req.content)
        is_b = req.url.host == 'other.invalid'
        secret = keys[int(is_b)]
        assert req.headers['authorization'] == 'Bearer '+secret
        calls.append((str(req.url), body['model']))
        if 'size' in body:
            assert body['size'] == '256x256' and body['n'] == 1
            return httpx.Response(200, json={'data':[{'url':'https://cdn.invalid/path?sig='+secret}],
                                             'usage':{'input_tokens':4, 'output_tokens':0, 'total_tokens':4}})
        assert body['max_tokens'] == 32
        if body.get('stream'):
            assert 'stream_options' not in body
            chunks = [dict(choices=[dict(delta={'content':s})]) for s in ('OK ',secret[:5],secret[5:])]
            return httpx.Response(200, text=''.join('data: '+json.dumps(x)+'\n\n' for x in chunks)+'data: [DONE]\n\n')
        return httpx.Response(200, json={'choices':[{'message':{'content':'OK '+secret}}], 'usage':{'total_tokens':5}})
    state.ai.transport = httpx.MockTransport(upstream)
    async def once(index, mode, confirm='RUN'):
        inputs = iter([index, mode, confirm])
        await choose_sample(state.ai, read=lambda _: next(inputs), emit=screen.append)
    async def advance():
        async with state.db.sessions.begin() as db:
            row = await db.get(AppSetting, QUOTA)
            row.value_json = {**row.value_json, 'time':0}
    await once('1','text','NO')
    assert not calls
    await once('1','text')
    with pytest.raises(AIError, match='acceptance_limit'):
        await once('1','text')
    await advance()
    await once('3','stream')
    await advance()
    await once('2','image')
    assert calls == [(BASE+'/chat/completions','Atext'), (other+'/chat/completions','Btext'),
                     (other+'/images/generations','Bimage')]
    output = '\n'.join(screen)
    assert 'OK [已隐藏]' in output and '3 个内容分块' in output and '4 / 0 / 4' in output and 'sig=' not in output
    assert '未返回 / 未返回 / 5' in output and '未返回 / 未返回 / 未返回' in output
    async with state.db.sessions() as db:
        runs = (await db.scalars(select(AIRun))).all()
        assert len(runs) == 3 and all(r.status == 'success' for r in runs)
    assert all(k not in output+caplog.text+str([vars(r) for r in runs]) for k in keys)
    await advance()
    state.ai.transport = httpx.MockTransport(lambda _: httpx.Response(403, text=keys[0]))
    with pytest.raises(AIError, match='upstream_auth') as failure:
        await once('1', 'text')
    assert keys[0] not in failure.value.message + '\n'.join(screen) + caplog.text


async def test_daily_limit(studio):
    _, state = studio
    async with state.db.sessions.begin() as db:
        db.add(AppSetting(key=QUOTA, value_json=dict(date=datetime.now(timezone.utc).date().isoformat(),count=6,time=0)))
    with pytest.raises(AIError, match='acceptance_limit'):
        await reserve(state.db.sessions)


def test_caps_and_image(tmp_path, monkeypatch):
    monkeypatch.setattr('tempfile.tempdir', str(tmp_path))
    m = SimpleNamespace(model_type='text', capabilities={}, parameters={'max_tokens':4})
    assert sample_params(m, 'text') == {'max_tokens':4}
    with pytest.raises(AIError, match='unsupported_capability'):
        sample_params(m,'stream')
    m.model_type, m.parameters = 'image', {'size':'auto'}
    with pytest.raises(AIError, match='size_not_allowed'):
        sample_params(m,'image')
    data = b'\x89PNG\r\n\x1a\n'+b'test'
    assert 'SHA256=' in image_receipt(Output(base64.b64encode(data).decode(), format='b64_json'), 'not-a-real-key')
    assert next(tmp_path.iterdir()).read_bytes() == data
    with pytest.raises(AIError, match='unsafe_response'):
        image_receipt(Output(base64.b64encode(data).decode(), format='b64_json'), 'test')
