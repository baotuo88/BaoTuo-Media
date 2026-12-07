import asyncio
import json
from datetime import timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import func, select

from app.models import AIRun, BackgroundJob, MediaAsset
from app.services.writing_jobs import now
from test_providers import studio
from test_live_writing import configure, reply
from test_platform import source
from test_live_images import configure as image_configure, reply as image_reply, order, start, done as image_done

PLAN = {'items': [
    {'purpose': 'cover', 'location': '文章封面', 'prompt': '自然光下的田野远景，顶部留白供人工排版', 'ratio': '16:9', 'style': '自然摄影'},
    {'purpose': 'body', 'location': '观察方法段后', 'prompt': '观察植物的手绘示意，不包含文字或数据', 'ratio': '4:3', 'style': '简洁手绘'},
], 'notes': ['仅为示意图，不作为实地照片或事实证据']}


def request(**extra):
    return {'request_id': str(uuid4()), 'base_version': 2, 'charge_confirmed': True, 'count': 2, **extra}


async def submit(c, doc, body=None):
    r = await c.post('illustrations/documents/'+doc+'/plans', json=body or request())
    assert r.status_code == 202, r.text
    assert not any(s in r.text for s in ('execution', 'credential_revision', 'test-only-placeholder'))
    return r.json()['data']


async def done(c, id):
    for _ in range(150):
        r = await c.get('illustrations/plans/'+id)
        assert r.status_code == 200, r.text
        j = r.json()['data']
        if j['status'] not in ('queued', 'running'):
            return j
        await asyncio.sleep(.04)
    pytest.fail('Plan did not finish')


async def test_fixed_plan_explicit_image_generation_and_reuse(studio, tmp_path):
    c, state = studio
    state.images.store.root = tmp_path/'media'
    await configure(c)
    await image_configure(c)
    doc, original = await source(c)
    calls = []
    def upstream(req):
        payload = json.loads(req.content)
        calls.append(str(req.url.path))
        if req.url.path.endswith('chat/completions'):
            data = json.loads(payload['messages'][0]['content'].split('输入数据：\n', 1)[1])
            assert data['source'] == {'title': original['title'], 'body': original['body_markdown'], 'version': 2}
            return reply(json.dumps(PLAN, ensure_ascii=False))
        assert payload['prompt'].startswith('人工调整后的画面')
        return image_reply()
    state.ai.transport = httpx.MockTransport(upstream)
    body = request()
    a, b = await asyncio.gather(submit(c, doc, body), submit(c, doc, body))
    assert a['id'] == b['id']
    plan = await done(c, a['id'])
    assert plan['status'] == 'success' and plan['result'] == PLAN and len(calls) == 1
    assert (await c.get('images/assets')).json()['data'] == []
    assert (await c.get('writing/documents/'+doc)).json()['data']['body_markdown'] == original['body_markdown']
    assert (await c.post('illustrations/documents/'+doc+'/plans', json={**body, 'count': 1})).status_code == 409
    changed = {**original, 'base_version': 2, 'body_markdown': '人工更新后的正文'}
    assert (await c.put('writing/documents/'+doc, json=changed)).status_code == 200
    assert (await submit(c, doc, body))['id'] == plan['id']
    assert (await c.get('illustrations/documents/'+doc+'/plans')).json()['data'][0]['source']['version'] == 2
    image_order = order(plan_id=plan['id'], plan_item=1, prompt='人工调整后的画面', purpose='body')
    assert (await c.post('images/jobs', json={**image_order, 'charge_confirmed': False})).status_code == 422
    image = await image_done(c, (await start(c, image_order))['id'])
    assert image['status'] == 'success' and len(calls) == 2
    asset = image['assets'][0]
    detail = (await c.get('images/assets/'+asset)).json()['data']
    assert detail['provenance']['illustration'] == {
        'plan_id': plan['id'], 'item': 1, 'document_id': doc, 'source_version': 2, 'suggestion': PLAN['items'][1]}
    assert detail['provenance']['params']['prompt'] == '人工调整后的画面' and detail['adopted_at'] is None
    assert (await start(c, image_order))['id'] == image['id'] and len(calls) == 2
    assert (await c.patch('images/assets/'+asset, json={'adopt': True})).status_code == 200
    second = (await c.post('writing/documents', json={'title': '第二篇文章'})).json()['data']
    for target, version in ((doc, 3), (second['id'], 1)):
        r = await c.put('images/documents/'+target, json={'base_version': version, 'images': [{'asset_id': asset, 'purpose': 'body'}]})
        assert r.status_code == 200, r.text
    assert (await c.put('images/documents/'+doc, json={'base_version': 4, 'images': []})).status_code == 200
    assert (await c.post('images/assets/delete', json={'ids': [asset]})).status_code == 409
    restored = await c.post('writing/documents/'+doc+'/versions/4/restore', json={'base_version': 5})
    assert restored.status_code == 200 and asset in restored.json()['data']['body_markdown']
    assert (await c.get('illustrations/plans/'+plan['id'])).json()['data']['source']['body'] == original['body_markdown']
    async with state.db.sessions() as db:
        run = await db.get(AIRun, UUID(plan['id']))
        assert run.document_id == UUID(doc) and run.input_tokens == 19 and run.output_tokens == 7
        assert await db.scalar(select(func.count()).select_from(MediaAsset)) == 1


@pytest.mark.parametrize('bad', [
    {'items': []}, {'items': [{**PLAN['items'][0], 'prompt': '   '}]},
    {'items': [{**PLAN['items'][0], 'ratio': 'invalid'}]},
    {'items': [PLAN['items'][0], PLAN['items'][0]]}, {'items': PLAN['items']*2},
    {'items': [{**PLAN['items'][0], 'style': 'x'*81}]},
])
async def test_invalid_plan_does_not_generate_images(studio, bad):
    c, state = studio
    await configure(c)
    doc, _ = await source(c)
    state.ai.transport = httpx.MockTransport(lambda req: reply(json.dumps(bad)))
    j = await done(c, (await submit(c, doc))['id'])
    assert j['status'] == 'failed' and j['error_message'] == 'invalid_structured_output' and j['result'] is None
    assert j['input_tokens'] == 19 and j['output_tokens'] == 7
    assert (await c.get('images/jobs')).json()['data'] == []
    assert (await c.get('writing/documents/'+doc)).json()['data']['current_version'] == 2


async def test_confirmation_versions_references_and_security(studio):
    c, state = studio
    await configure(c)
    await image_configure(c)
    doc, _ = await source(c)
    path = 'illustrations/documents/'+doc+'/plans'
    for body, status in ((request(charge_confirmed=False), 422), (request(base_version=1), 409), (request(count=7), 422)):
        assert (await c.post(path, json=body)).status_code == status
    empty = (await c.post('writing/documents', json={'title': 'empty'})).json()['data']
    assert (await c.post('illustrations/documents/'+empty['id']+'/plans', json=request(base_version=1))).status_code == 422
    state.ai.transport = httpx.MockTransport(lambda req: reply(json.dumps(PLAN)))
    plan = await done(c, (await submit(c, doc))['id'])
    for extra, status in (({'plan_id': plan['id']}, 422), ({'plan_item': 0}, 422),
                          ({'plan_id': plan['id'], 'plan_item': -1}, 422),
                          ({'plan_id': plan['id'], 'plan_item': 2}, 422),
                          ({'plan_id': str(uuid4()), 'plan_item': 0}, 404)):
        assert (await c.post('images/jobs', json=order(**extra))).status_code == status
    async with state.db.sessions.begin() as db:
        row = BackgroundJob(job_type='image.mock', payload={})
        db.add(row)
        await db.flush()
        other = str(row.id)
    assert (await c.get('illustrations/plans/'+other)).status_code == 404
    assert (await c.post('images/jobs', json=order(plan_id=other, plan_item=0))).status_code == 409
    c.headers.pop('X-CSRF-Token')
    assert (await c.post(path, json=request())).status_code == 403
    c.cookies.clear()
    assert (await c.get('illustrations/plans/'+plan['id'])).status_code == 401


async def test_timeout_and_interrupted_plan_never_resend(studio, monkeypatch):
    c, state = studio
    await configure(c)
    doc, _ = await source(c)
    calls = []
    def upstream(req):
        calls.append(req)
        raise httpx.ReadTimeout('PRIVATE', request=req)
    state.ai.transport = httpx.MockTransport(upstream)
    body = request()
    j = await done(c, (await submit(c, doc, body))['id'])
    assert j['status'] == 'unknown' and 'PRIVATE' not in json.dumps(j)
    assert (await submit(c, doc, body))['id'] == j['id'] and len(calls) == 1
    monkeypatch.setattr(state.illustrations, 'kick', lambda: None)
    queued = await submit(c, doc)
    async with state.db.sessions.begin() as db:
        row = await db.get(BackgroundJob, UUID(queued['id']))
        row.status = 'running'
        row.locked_at = now()-timedelta(seconds=300)
    assert await state.illustrations.claim() is None
    interrupted = await done(c, queued['id'])
    assert interrupted['status'] == 'unknown' and interrupted['error_message'] == 'worker_interrupted' and len(calls) == 1


async def test_old_image_request_remains_idempotent_after_upgrade(studio, tmp_path):
    c, state = studio
    state.images.store.root = tmp_path/'media'
    await image_configure(c)
    calls = []
    state.ai.transport = httpx.MockTransport(lambda req: (calls.append(req), image_reply())[1])
    body = order()
    image = await image_done(c, (await start(c, body))['id'])
    async with state.db.sessions.begin() as db:
        row = await db.get(BackgroundJob, UUID(image['id']))
        row.payload = {**row.payload, 'params': {k: v for k, v in row.payload['params'].items() if k not in ('plan_id', 'plan_item')}}
    assert (await start(c, body))['id'] == image['id'] and len(calls) == 1
