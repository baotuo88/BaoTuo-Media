import asyncio
import base64
import io
import json
from datetime import timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from PIL import Image
from sqlalchemy import func, select

from app.models import AIModel, AIRun, BackgroundJob, MediaAsset
from app.services.provider_keys import AIError
from app.services.writing_jobs import now
from test_providers import BASE, studio


def png():
    out = io.BytesIO()
    Image.new('RGB', (64, 48), 'navy').save(out, 'PNG')
    return out.getvalue()


def reply(count=1, **extra):
    return httpx.Response(200, json={'data': [{'b64_json': base64.b64encode(png()).decode()}] * count, **extra})


async def configure(c, protocol='images-b64'):
    p = await c.post('providers', json={'name':'image provider','base_url':BASE,'api_key':'test-image-secret'})
    assert p.status_code == 201, p.text
    pid = p.json()['data']['id']
    m = await c.post('providers/'+pid+'/models', json={'name':'image-test','model_type':'image','is_default':True,
        'capabilities':{'image_protocol':protocol,'image_sizes':['1024x1024','1536x1024'],'max_images':4,
                        'image_qualities':['standard'],'image_formats':['png']}})
    assert m.status_code == 201, m.text
    return pid, m.json()['data']['id']


def order(**kwargs):
    return {'prompt':'一片安静的森林','mode':'provider','size':'1024x1024','count':1,
            'request_id':str(uuid4()),'charge_confirmed':True, **kwargs}


async def start(c, body=None):
    response = await c.post('images/jobs', json=body or order())
    assert response.status_code == 202, response.text
    assert 'execution' not in response.text and 'receipt' not in response.text and 'credential_revision' not in response.text
    return response.json()['data']


async def done(c, id):
    for _ in range(250):
        r = await c.get('images/jobs/'+id)
        assert r.status_code == 200, r.text
        j = r.json()['data']
        if j['status'] not in ('running','queued'):
            return j
        await asyncio.sleep(.04)
    pytest.fail('Image job did not finish')


@pytest.fixture
async def lab(studio, tmp_path):
    c, state = studio
    state.images.store.root = tmp_path/'media'
    await configure(c)
    return c, state


async def test_real_image_roundtrip_and_idempotency(lab):
    c, state = lab
    calls = []
    def upstream(req):
        payload = json.loads(req.content)
        assert req.url.path == '/v1/images/generations'
        assert req.headers['authorization'] == 'Bearer test-image-secret'
        assert payload['response_format'] == 'b64_json' and payload['n'] == 2
        assert payload['quality'] == 'standard' and payload['output_format'] == 'png'
        calls.append(payload)
        return reply(2, usage={'input_tokens':7,'output_tokens':11,'total_tokens':18})
    state.ai.transport = httpx.MockTransport(upstream)
    body = order(count=2, quality='standard', output_format='png')
    a, b = await asyncio.gather(start(c, body), start(c, body))
    assert a['id'] == b['id']
    job = await done(c, a['id'])
    assert job['status'] == 'success' and len(job['assets']) == 2 and len(calls) == 1
    assert job['total_tokens'] == 18 and job['input_tokens'] == 7
    assert (await start(c, body))['id'] == job['id'] and len(calls) == 1
    assert (await c.post('images/jobs', json={**body,'prompt':'different'})).status_code == 409
    asset = job['assets'][0]
    detail = (await c.get('images/assets/'+asset)).json()['data']
    assert detail['source_type'] == 'ai' and not detail['adopted_at'] and not detail['provenance']['mock']
    assert (await c.get('images/assets/'+asset+'/file')).content == png()
    doc = (await c.post('writing/documents', json={'title':'图文文章'})).json()['data']
    placement = {'base_version':doc['current_version'],'images':[{'asset_id':asset,'purpose':'body'}]}
    assert (await c.put('images/documents/'+doc['id'], json=placement)).status_code == 409
    await c.patch('images/assets/'+asset, json={'adopt':True})
    linked = await c.put('images/documents/'+doc['id'], json=placement)
    assert linked.status_code == 200 and asset in linked.json()['data']['body_markdown']
    assert (await c.post('images/assets/delete', json={'ids':[asset]})).status_code == 409
    assert (await c.post('images/assets/delete', json={'ids':[job['assets'][1]]})).is_success
    async with state.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(AIRun).where(AIRun.id==UUID(job['id']))) == 1
        assert (await db.get(BackgroundJob,UUID(job['id']))).payload.get('receipt') is None
    assert (await c.get('system/simulation-inventory?kind=assets')).json()['data']['counts']['assets'] == 0


async def test_partial_invalid_and_remote_results(lab):
    c, state = lab
    calls = []
    def upstream(req):
        calls.append(str(req.url))
        return httpx.Response(200, json={'data':[{'b64_json':base64.b64encode(png()).decode()},
            {'url':'https://127.0.0.1/secret?key=PRIVATE'}, {'b64_json':'broken'}]})
    state.ai.transport = httpx.MockTransport(upstream)
    j = await done(c,(await start(c,order(count=4)))['id'])
    assert j['status'] == 'partial' and len(j['assets']) == 1 and not j['can_recover']
    assert [x['error_code'] for x in j['items']] == [None,'remote_image_unsupported','invalid_image_encoding','missing_image']
    assert len(calls) == 1 and j['input_tokens'] is None
    assert 'PRIVATE' not in json.dumps(j)


async def test_storage_recovery_does_not_generate_again(lab, monkeypatch):
    c, state = lab
    calls = []
    state.ai.transport = httpx.MockTransport(lambda req: (calls.append(req),reply())[1])
    original = state.images.store.put
    def disk_full(key, data):
        if key.startswith('thumb/'):
            raise OSError('PRIVATE DISK ERROR')
        return original(key, data)
    with monkeypatch.context() as patch:
        patch.setattr(state.images.store, 'put', disk_full)
        j = await done(c, (await start(c))['id'])
    assert j['status'] == 'failed' and j['can_recover'] and not j['assets']
    assert 'PRIVATE' not in json.dumps(j)
    response = await c.post('images/jobs/'+j['id']+'/recover')
    assert response.status_code == 200, response.text
    j = await done(c,j['id'])
    assert j['status'] == 'success' and not j['can_recover'] and len(calls) == 1
    async with state.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(MediaAsset)) == 1
        assert (await db.get(AIRun, UUID(j['id']))).status == 'success'
    assert not (await c.get('images/storage')).json()['data']['orphans']


@pytest.mark.parametrize('kind', ['timeout','redirect','network'])
async def test_uncertain_calls_never_replay(lab, kind):
    c, state = lab
    calls = []
    def upstream(req):
        calls.append(req)
        if kind == 'timeout': raise httpx.ReadTimeout('PRIVATE', request=req)
        if kind == 'network': raise httpx.ReadError('PRIVATE', request=req)
        return httpx.Response(307, headers={'location':'https://private.invalid/image'})
    state.ai.transport = httpx.MockTransport(upstream)
    body = order()
    j = await done(c,(await start(c,body))['id'])
    assert j['status'] == 'unknown' and not j['can_recover'] and len(calls) == 1
    assert (await start(c,body))['id'] == j['id']
    assert (await c.post('images/jobs/'+j['id']+'/retry')).status_code == 409
    assert (await c.post('images/jobs/'+j['id']+'/recover')).status_code == 409
    assert len(calls) == 1


async def test_confirmation_and_capabilities_before_dispatch(lab):
    c, state = lab
    def forbidden(req): pytest.fail('Invalid input must never dispatch')
    state.ai.transport = httpx.MockTransport(forbidden)
    for change in ({'request_id':None},{'charge_confirmed':False},{'size':'256x256'},
                   {'quality':'unknown'},{'negative':'avoid'},{'parent_id':str(uuid4())}):
        assert (await c.post('images/jobs', json=order(**change))).status_code == 422
    assert (await c.post('images/jobs', json={'prompt':'legacy'})).json()['error']['code'] == 'simulation_disabled'
    c.headers.pop('X-CSRF-Token')
    assert (await c.post('images/jobs',json=order())).status_code == 403
    c.cookies.clear()
    assert (await c.get('images/jobs')).status_code == 401


async def test_configuration_change_stops_queued_call(lab, monkeypatch):
    c, state = lab
    with monkeypatch.context() as patch:
        patch.setattr(state.real_images,'kick',lambda:None)
        j = await start(c)
        async with state.db.sessions.begin() as db:
            model = await db.get(AIModel, UUID(j['route']['model_id']))
            model.name = 'changed'
    state.ai.transport = httpx.MockTransport(lambda req:pytest.fail('Changed selection cannot dispatch'))
    j = await done(c,j['id'])
    assert j['status'] == 'failed' and j['error_message'] == 'configuration_changed'


async def test_expired_dispatched_job_becomes_unknown(lab, monkeypatch):
    c, state = lab
    with monkeypatch.context() as patch:
        patch.setattr(state.real_images,'kick',lambda:None)
        j = await start(c)
        async with state.db.sessions.begin() as db:
            row = await db.get(BackgroundJob, UUID(j['id']))
            row.status, row.locked_at = 'running', now()-timedelta(seconds=90)
            row.payload = {**row.payload,'phase':'dispatched'}
    state.ai.transport = httpx.MockTransport(lambda req:pytest.fail('Uncertain request cannot dispatch'))
    j = await done(c,j['id'])
    assert j['status'] == 'unknown' and j['error_message'] == 'worker_interrupted'


async def test_cancel_queued_and_running(lab, monkeypatch):
    c, state = lab
    with monkeypatch.context() as patch:
        patch.setattr(state.real_images,'kick',lambda:None)
        j = await start(c)
        assert (await c.post('images/jobs/'+j['id']+'/cancel')).json()['data']['status'] == 'cancelled'
    entered, release = asyncio.Event(), asyncio.Event()
    async def upstream(req):
        entered.set()
        await release.wait()
        return reply()
    state.ai.transport = httpx.MockTransport(upstream)
    j = await start(c)
    await asyncio.wait_for(entered.wait(), 5)
    response = await c.post('images/jobs/'+j['id']+'/cancel')
    assert response.json()['data']['status'] == 'unknown'
    release.set()
    assert (await done(c,j['id']))['assets'] == []


async def test_native_base64_protocol(studio, tmp_path):
    c, state = studio
    state.images.store.root = tmp_path/'media'
    await configure(c,'images-native')
    def upstream(req):
        assert 'response_format' not in json.loads(req.content)
        return reply()
    state.ai.transport = httpx.MockTransport(upstream)
    assert (await done(c,(await start(c))['id']))['status'] == 'success'


async def test_live_lease_renewal_and_receipt_recovery(lab,monkeypatch):
    c,state=lab
    calls=[]
    entered,release=asyncio.Event(),asyncio.Event()
    async def upstream(req):
        calls.append(req)
        entered.set()
        await release.wait()
        return reply()
    state.ai.transport=httpx.MockTransport(upstream)
    monkeypatch.setattr(state.real_images,'heartbeat_seconds',.04)
    j=await start(c)
    await asyncio.wait_for(entered.wait(),5)
    async with state.db.sessions() as db:
        first=(await db.get(BackgroundJob,UUID(j['id']))).locked_at
    await asyncio.sleep(.15)
    async with state.db.sessions() as db:
        assert (await db.get(BackgroundJob,UUID(j['id']))).locked_at>first
    release.set()
    assert (await done(c,j['id']))['status']=='success'
    # A terminal DB state can precede the worker loop exiting. Stop the first
    # consumer before staging a crashed second job: suppressing kick alone
    # does not prevent that still-running consumer from claiming the new job.
    await state.real_images.close()
    # Emulate an interruption after receipt persistence, before ingestion.
    with monkeypatch.context() as patch:
        patch.setattr(state.real_images,'kick',lambda:None)
        j=await start(c)
        async with state.db.sessions.begin() as db:
            row=await db.get(BackgroundJob,UUID(j['id']))
            row.status,row.locked_at='running',now()-timedelta(seconds=90)
            row.payload={**row.payload,'phase':'received','byte_limit':1024,'can_recover':True,
                         'receipt':[{'index':0,'data':base64.b64encode(png()).decode()}]}
    recovered = await done(c,j['id'])
    assert recovered['status']=='success', recovered
    assert len(calls)==1


async def test_quota_preflight_and_authorization_failure(lab,monkeypatch):
    c,state=lab
    calls=[]
    state.ai.transport=httpx.MockTransport(lambda req:(calls.append(req),httpx.Response(403,text='PRIVATE'))[1])
    with monkeypatch.context() as patch:
        patch.setattr(state.images.store,'quota',1)
        j=await done(c,(await start(c))['id'])
    assert j['status']=='failed' and j['error_message']=='media_quota' and not calls
    j=await done(c,(await start(c))['id'])
    assert j['status']=='failed' and j['error_message']=='upstream_auth' and len(calls)==1
