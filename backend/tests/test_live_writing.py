"""Provider dispatch uses a controlled HTTP transport, never real keys or paid APIs."""
import asyncio
import json
from uuid import UUID, uuid4

import httpx
from sqlalchemy import select

from app.models import AIRun, BackgroundJob
from test_providers import BASE, studio
from test_writing import send, wait


async def configure(c):
    p = (await c.post('providers', json={'name':'Writing provider','base_url':BASE,
                                       'api_key':'test-only-placeholder'})).json()['data']['id']
    m = (await c.post(f'providers/{p}/models', json={'name':'writing-test','model_type':'text',
                                                  'is_default':True})).json()['data']['id']
    return p, m


def reply(text='生成的正文'):
    return httpx.Response(200, json={'choices':[{'message':{'content':text}}],
                                    'usage':{'prompt_tokens':19,'completion_tokens':7}})


async def test_live_outline_article_and_single_audit(studio):
    c, state = studio
    p, m = await configure(c)
    calls = []
    def upstream(req):
        body = json.loads(req.content)
        assert req.url.path == '/v1/chat/completions'
        assert body['model'] == 'writing-test'
        calls.append(body)
        return reply('一、准备材料' if len(calls)==1 else '完整文章正文')
    state.ai.transport = httpx.MockTransport(upstream)
    outline = await wait(c, await send(c, 'outline', mode='provider', request_id=str(uuid4())))
    assert outline['status']=='success' and outline['mode']=='provider'
    assert outline['input_tokens']==19 and outline['output_tokens']==7
    doc = (await c.post('writing/documents',json={'title':'真实创作流程'})).json()['data']
    article = await wait(c, await send(c, 'long', mode='provider', request_id=str(uuid4()),
                                    source=outline['result'], document_id=doc['id']))
    assert outline['result'] in calls[1]['messages'][0]['content']
    path = 'writing/documents/'+doc['id']
    assert (await c.get(path)).json()['data']['body_markdown']==''  # Explicit adoption only.
    assert (await c.put(path,json={'base_version':1,'title':doc['title'],
                                  'body_markdown':article['result']})).status_code==200
    runs = (await c.get('writing/runs')).json()['data']
    assert len(runs)==2 and all(r['mode']=='provider' and r['provider_id']==p for r in runs)
    assert {r['id'] for r in runs}=={outline['id'],article['id']}
    async with state.db.sessions() as db:
        job = await db.get(BackgroundJob, UUID(article['id']))
        assert not {'prompt','source','brief','execution'} & job.payload.keys()
        assert 'test-only-placeholder' not in str(job.payload)


async def test_duplicate_request_and_retry_after_completion(studio):
    c, state = studio
    await configure(c)
    calls = []
    def upstream(req):
        calls.append(req)
        return reply()
    state.ai.transport = httpx.MockTransport(upstream)
    body = {'task':'long','source':'重复请求保护','mode':'provider','request_id':str(uuid4())}
    responses = await asyncio.gather(*(c.post('writing/jobs',json=body) for _ in range(5)))
    assert all(r.status_code==202 for r in responses)
    ids = {r.json()['data']['id'] for r in responses}
    assert len(ids)==1
    job = await wait(c, ids.pop())
    retry = await c.post('writing/jobs',json=body)
    assert retry.json()['data']['id']==job['id'] and retry.json()['data']['result']==job['result']
    conflict = await c.post('writing/jobs',json={**body,'source':'different'})
    assert conflict.status_code==409
    assert len(calls)==1


async def test_explicit_mode_and_configuration_gates(studio, monkeypatch):
    c, state = studio
    body = {'task':'short','source':'x','mode':'provider','request_id':str(uuid4())}
    assert (await c.post('writing/jobs',json=body)).status_code==409
    p, m = await configure(c)
    calls = []
    state.ai.transport = httpx.MockTransport(lambda req: calls.append(req) or reply())
    mock = await c.post('writing/jobs',json={**body,'mode':'mock'})
    assert mock.status_code==409 and mock.json()['error']['code']=='simulation_disabled' and not calls
    monkeypatch.setenv('AI_ALLOWED_BASE_URLS','')
    assert (await c.post('writing/jobs',json=body)).status_code==403
    monkeypatch.setenv('AI_ALLOWED_BASE_URLS',BASE)
    assert (await c.delete('providers/'+p+'/key')).status_code==204
    assert (await c.post('writing/jobs',json=body)).json()['error']['code']=='key_missing'
    assert not calls


async def test_queue_pins_model_and_rejects_changed_endpoint(studio, monkeypatch):
    c, state = studio
    p, m = await configure(c)
    calls = []
    state.ai.transport = httpx.MockTransport(lambda req: calls.append(json.loads(req.content)) or reply())
    with monkeypatch.context() as patch:
        patch.setattr(state.writing,'kick',lambda:None)
        first = await send(c,'short',mode='provider',request_id=str(uuid4()))
        await c.post(f'providers/{p}/models',json={'name':'new-default','model_type':'text','is_default':True})
    assert (await wait(c,first))['status']=='success'
    assert calls[0]['model']=='writing-test'
    with monkeypatch.context() as patch:
        patch.setattr(state.writing,'kick',lambda:None)
        changed = await send(c,'short',mode='provider',request_id=str(uuid4()))
        await c.put('providers/'+p,json={'name':'changed','base_url':BASE+'/changed','api_key':'replacement-test-key'})
    assert (await wait(c,changed))['error_message']=='configuration_changed'
    assert len(calls)==1


async def test_invalid_candidates_preserve_usage_without_partial_writes(studio):
    c, state = studio
    await configure(c)
    state.ai.transport = httpx.MockTransport(lambda _:reply('[{"title":"valid"},{"title":42}]'))
    job = await wait(c,await send(c,'ideas',mode='provider',request_id=str(uuid4())))
    assert job['status']=='failed' and job['error_message']=='invalid_output'
    assert job['result'] is None and job['input_tokens']==19
    assert (await c.get('writing/candidates')).json()['data']==[]
    runs = (await c.get('writing/runs')).json()['data']
    assert len(runs)==1 and runs[0]['status']=='failed' and runs[0]['output_tokens']==7
    state.ai.transport = httpx.MockTransport(lambda _:reply('[{"title":"真实选题","summary":"描述"}]'))
    assert (await wait(c,await send(c,'ideas',mode='provider',request_id=str(uuid4()))))['status']=='success'
    assert (await c.get('writing/candidates')).json()['data'][0]['source_notes'].startswith('真实生成')


async def test_timeout_never_retries_or_leaks_upstream_text(studio):
    c, state = studio
    await configure(c)
    calls = []
    def timeout(req):
        calls.append(req)
        raise httpx.ReadTimeout('PRIVATE provider response')
    state.ai.transport = httpx.MockTransport(timeout)
    job = await wait(c,await send(c,'long',mode='provider',request_id=str(uuid4())))
    assert job['error_message']=='upstream_timeout' and len(calls)==1
    assert job['input_tokens'] is None
    runs = (await c.get('writing/runs')).json()['data']
    assert len(runs)==1 and 'PRIVATE' not in str(runs)


async def test_cancel_live_and_queued_jobs_have_one_audit_each(studio):
    c, state = studio
    await configure(c)
    started, stopped = asyncio.Event(), asyncio.Event()
    calls = []
    async def hold(req):
        calls.append(req)
        started.set()
        try:
            await asyncio.sleep(30)
            return reply()
        finally:
            stopped.set()
    state.ai.transport = httpx.MockTransport(hold)
    first = await send(c,'long',mode='provider',request_id=str(uuid4()))
    await asyncio.wait_for(started.wait(),5)
    second = await send(c,'short',mode='provider',request_id=str(uuid4()))
    for job in (second, first):
        assert (await c.post('writing/jobs/'+job+'/cancel')).json()['data']['status']=='cancelled'
    await asyncio.wait_for(stopped.wait(),5)
    assert len(calls)==1
    async with state.db.sessions() as db:
        runs = (await db.scalars(select(AIRun))).all()
        assert len(runs)==2 and all(r.status=='cancelled' for r in runs)
