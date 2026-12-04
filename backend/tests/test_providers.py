import io
import json
import logging
import secrets
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select

from app.cli import run
from app.core.config import Settings
from app.core.logging import logger
from app.main import create_app
from app.models import AIProvider, AIRun
from app.services.auth import create_admin
from app.services.provider_keys import AIError, seal, unseal
from conftest import migrate
from test_database import connection

BASE = 'https://provider.invalid/v1'
ORIGIN = 'https://workstation.invalid'


@pytest.fixture
async def studio(migrated_url, monkeypatch):
    monkeypatch.setenv('APP_SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setenv('AI_ALLOWED_BASE_URLS', BASE)
    monkeypatch.setenv('DATABASE_URL', migrated_url)
    app = create_app(Settings(database_url=migrated_url, public_origin=ORIGIN))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN+'/api/v1/') as c:
            assert (await c.get('providers')).status_code == 401
            assert (await c.get('models')).status_code == 401
            pw = secrets.token_urlsafe(30)
            async with app.state.db.sessions() as db:
                await create_admin(db, 'test-owner', pw)
            assert (await c.post('auth/login', json={'username':'test-owner','password':pw}, headers={'X-BT-Login':'1'})).is_success
            assert (await c.post('providers', json={'name':'x','base_url':BASE})).status_code == 403
            c.headers['X-CSRF-Token'] = (await c.get('auth/csrf')).json()['data']['token']
            yield c, app.state


def test_cipher(monkeypatch):
    pid, key = uuid4(), secrets.token_urlsafe(32)
    monkeypatch.delenv('APP_SECRET_KEY', raising=False)
    with pytest.raises(AIError, match='master_key_missing'):
        seal(pid, key)
    monkeypatch.setenv('APP_SECRET_KEY', secrets.token_hex(32))
    a = seal(pid,key)
    assert a != seal(pid,key) and key not in a and unseal(pid,a) == key
    with pytest.raises(AIError, match='key_decryption_failed'):
        unseal(uuid4(),a)
    monkeypatch.setenv('APP_SECRET_KEY', secrets.token_hex(32))
    with pytest.raises(AIError, match='key_decryption_failed'):
        unseal(pid,a)


async def test_catalog(studio, monkeypatch):
    c,state = studio
    key = secrets.token_urlsafe(32)
    cfg = {'name':'one','base_url':BASE}
    p = await c.post('providers', json={**cfg,'api_key':key})
    assert p.status_code == 201 and key not in p.text and p.json()['data']['key_mask']
    pid = p.json()['data']['id']; path = 'providers/'+pid
    async with state.db.sessions() as db:
        ciphertext = (await db.get(AIProvider,UUID(pid))).api_key_ciphertext
        assert key not in ciphertext and unseal(UUID(pid),ciphertext) == key
    new = secrets.token_hex(32)
    monkeypatch.setenv('NEXT_APP_SECRET_KEY',new)
    await run('rotate-provider-keys')
    assert (await c.post(path+'/test')).json()['error']['code'] == 'key_decryption_failed'
    monkeypatch.setenv('APP_SECRET_KEY',new)
    async with state.db.sessions() as db:
        assert unseal(UUID(pid),(await db.get(AIProvider,UUID(pid))).api_key_ciphertext) == key
    assert (await c.put(path,json={**cfg,'base_url':BASE+'/other'})).json()['data']['key_mask'] is None
    assert (await c.post(path+'/test')).json()['error']['code'] == 'key_missing'
    assert (await c.put(path,json={**cfg,'base_url':BASE+'/other','api_key':key})).is_success
    assert (await c.post(path+'/test')).json()['error']['code'] == 'endpoint_not_allowed'
    assert (await c.delete(path+'/key')).status_code == 204
    assert (await c.put(path,json={**cfg,'name':'two','api_key':key})).is_success
    model = {'name':'a','model_type':'text','is_default':True}
    for name in ['a','b']:
        assert (await c.post(path+'/models',json={**model,'name':name})).status_code == 201
    assert (await c.post(path+'/models',json=model)).status_code == 409
    rows=(await c.get('models?model_type=text')).json()['data']
    assert [(m['name'],m['is_default']) for m in rows] == [('a',False),('b',True)]
    mid='models/'+rows[-1]['id']
    assert (await c.put(mid,json={**model,'name':'renamed','is_enabled':False,'is_default':False})).is_success
    assert (await c.put(mid,json={**model,'name':'renamed'})).json()['data']['is_default']
    assert (await c.put(path,json={**cfg,'is_enabled':False})).is_success
    assert not any(m['is_default'] for m in (await c.get('models')).json()['data'])
    assert (await c.delete(mid)).status_code == 204
    assert (await c.delete(path)).status_code == 204
    assert not (await c.get('models')).json()['data']


@pytest.mark.parametrize('protocol', ['openai-compatible','openai-basic'])
async def test_gateway(studio, protocol):
    c,state=studio
    key=secrets.token_urlsafe(32)
    pid=(await c.post('providers',json={'name':protocol,'protocol':protocol,'base_url':BASE,'api_key':key})).json()['data']['id']
    for kind in ['text','image']:
        assert (await c.post(f'providers/{pid}/models', json={'name':'configured-'+kind,'model_type':kind,
            'is_default':True,'capabilities':{'streaming':kind=='text'}})).is_success
    calls=[]
    def upstream(req):
        assert req.headers['authorization']=='Bearer '+key
        calls.append(req.url.path)
        if req.method=='GET':
            return httpx.Response(503) if len(calls)==1 else httpx.Response(200,json={'data':[{}]})
        body=json.loads(req.content)
        if req.url.path.endswith('generations'):
            assert body['model']=='configured-image'
            return httpx.Response(200,json={'data':[{'b64_json':'cGlj'}]})
        assert body['model']=='configured-text'
        if body.get('stream'):
            assert ('stream_options' in body)==(protocol=='openai-compatible')
            return httpx.Response(200,text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
        return httpx.Response(200,json={'choices':[{'message':{'content':'ok'}}],'usage':{'prompt_tokens':3,'completion_tokens':1}})
    ai=state.ai
    ai.transport=httpx.MockTransport(upstream)
    assert (await c.post(f'providers/{pid}/test')).json()['data']['model_count']==1 and len(calls)==2
    assert (await ai.capabilities('text')).capabilities.streaming
    assert (await ai.text('private prompt')).value=='ok'
    assert [part async for part in ai.stream('s')] == ['ok']
    assert (await ai.image('i')).format=='b64_json'
    attempts=[]
    def timeout(req):
        attempts.append(1)
        raise httpx.ReadTimeout('private error')
    ai.transport=httpx.MockTransport(timeout)
    assert (await c.post(f'providers/{pid}/test')).status_code==504 and len(attempts)==2
    with pytest.raises(AIError,match='upstream_timeout'):
        await ai.text('private prompt')
    assert len(attempts)==3
    stream=io.StringIO(); handler=logging.StreamHandler(stream); logger.addHandler(handler)
    try:
        ai.transport=httpx.MockTransport(lambda _:httpx.Response(401,text=key))
        resp=await c.post(f'providers/{pid}/test')
        assert resp.json()['error']['code']=='upstream_auth' and key not in resp.text
    finally:
        logger.removeHandler(handler)
    assert key not in stream.getvalue() and 'private prompt' not in stream.getvalue()
    ai.transport=httpx.MockTransport(lambda _:httpx.Response(200,text='data: {"choices":[{"delta":{"content":"a"}}]}\n\n'))
    with pytest.raises(AIError,match='invalid_upstream_response'):
        _=[part async for part in ai.stream('s')]
    async with state.db.sessions() as db:
        runs=(await db.scalars(select(AIRun))).all()
        assert any(r.input_tokens==3 and r.output_tokens==1 and r.status=='success' for r in runs)
        assert all(r.latency_ms>=0 for r in runs) and any(r.error_code=='upstream_timeout' for r in runs)
        assert all(key not in str(vars(r)) and 'private prompt' not in str(vars(r)) for r in runs)


async def test_legacy_migration(new_database):
    with new_database() as url:
        migrate(url,'upgrade','0002_admin_auth')
        async with connection(url) as db:
            await db.execute("INSERT INTO ai_providers(name,provider_type,protocol,default_model,is_default,api_key_ciphertext) VALUES ('old','image','legacy','old-model',true,'opaque')")
        migrate(url,'upgrade','head')
        async with connection(url) as db:
            assert tuple(await db.fetchrow('SELECT name,model_type,is_default FROM ai_models'))==('old-model','image',True)
            assert await db.fetchval('SELECT api_key_ciphertext FROM ai_providers')=='opaque'
