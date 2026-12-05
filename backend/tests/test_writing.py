import asyncio
from uuid import uuid4

import pytest

pytestmark = pytest.mark.usefixtures("legacy_simulation")

from app.adapters.openai_compatible import Output
from app.services.provider_keys import AIError
from app.services.writing_text import render
from test_providers import studio
from conftest import migrate
from test_database import connection


async def send(c, task, **kw):
    r = await c.post('writing/jobs',json={'task':task,'mode':'mock','brief':{'theme':'家庭园艺','count':2}, **kw})
    assert r.status_code==202, r.text
    return r.json()['data']['id']


async def wait(c,j):
    for _ in range(100):
        row = (await c.get('writing/jobs/'+j)).json()['data']
        if row['status'] not in ('running','queued'):
            return row
        await asyncio.sleep(.04)
    pytest.fail('job did not finish')


def test_substitution():
    assert render('{{style}}','{{body}}',dict(style='简单', body='{{style}}'))=='简单\n\n{{style}}'
    with pytest.raises(AIError,match='missing_variable'):
        render('','{{body}}',{})


async def test_writing_flow(studio):
    c,state=studio
    tasks='ideas titles plan outline long short continue section expand shorten polish rewrite correct tone summary lead seo check'.split()
    ids=await asyncio.gather(*(send(c,t,source='素材') for t in tasks))
    for j in ids:
        r=await wait(c,j)
        assert r['status']=='success' and r['result'] and r['mode']=='mock'
    runs=(await c.get('writing/runs')).json()['data']
    assert len(runs)==len(tasks) and all(r['input_tokens'] is None and r['output_tokens'] is None and r['latency_ms']>=0 for r in runs)
    ideas=(await c.get('writing/candidates')).json()['data']; titles=(await c.get('writing/candidates?kind=title')).json()['data']
    assert len(ideas)==len(titles)==2
    key=ideas[0]['id']; assert (await c.patch('writing/candidates/'+key,json={'favorite':True,'status':'selected'})).json()['data']['favorite']
    d=(await c.post('writing/documents',json={'idea_id':key})).json()['data']; path='writing/documents/'+d['id']
    form={'title':'人工稿','body_markdown':'作者原文','summary':'摘要','tags':['草稿'],'status':'review','base_version':1}
    assert (await c.put(path,json=form)).json()['data']['current_version']==2
    assert (await c.put(path,json=form)).status_code==409
    assert (await wait(c,await send(c,'rewrite',document_id=d['id'],source='作者原文')))['status']=='success'
    assert (await c.get(path)).json()['data']['body_markdown']=='作者原文'
    assert (await c.post(path+'/versions/1/restore',json={'base_version':2})).json()['data']['current_version']==3
    assert (await c.get(path+'/versions/2')).json()['data']['details']['tags']==['草稿']


async def test_routes_and_templates(studio):
    c,_=studio
    p=(await c.post('providers',json={'name':'test','base_url':'https://mock.invalid/v1'})).json()['data']['id']
    m=(await c.post(f'providers/{p}/models',json={'name':'custom','model_type':'text','is_default':True})).json()['data']['id']
    for args in ({},{'model_id':m,'provider_id':p}):
        row=await wait(c,await send(c,'short',**args)); assert row['route']['model_id']==m and row['route']['provider_id']==p
    assert (await c.post('writing/jobs',json={'mode':'mock','task':'short','source':'x','model_id':m,'provider_id':str(uuid4())})).status_code==422
    assert (await c.post('writing/jobs',json={'task':'short'})).status_code==422
    form={'template_key':'custom.a','category':'short','name':'A','system_prompt':'{{voice}}','user_template':'{{source}}'}
    row=(await c.post('writing/templates',json=form)).json()['data']; assert row['variables']==['source','voice']
    assert (await c.post('writing/templates/'+row['id']+'/preview',json={'values':{'voice':'hi','source':'world'}})).json()['data']=='hi\n\nworld'
    assert (await wait(c,await send(c,'short',template_key='custom.a',values={'voice':'hi'})))['version']==1
    assert (await c.post('writing/templates',json={**form,'base_version':1,'is_active':False})).json()['data']['version']==2
    assert (await c.post('writing/jobs',json={'mode':'mock','task':'short','source':'x','template_key':'custom.a'})).status_code==409
    assert len((await c.get('writing/templates?key=custom.a')).json()['data'])==2
    assert (await c.delete('writing/templates/custom.a')).is_success
    c.headers.pop('X-CSRF-Token'); assert (await c.post('writing/documents',json={})).status_code==403
    c.cookies.clear(); assert (await c.get('writing/jobs')).status_code==401


async def test_cancel_failure_usage(studio,monkeypatch):
    c,state=studio
    started=asyncio.Event(); release=asyncio.Event()
    async def hold(*args):
        started.set(); await release.wait(); return Output('ok',0,1)
    monkeypatch.setattr(state.ai.writer,'generate',hold)
    a=await send(c,'long'); await asyncio.wait_for(started.wait(),5); b=await send(c,'short')
    assert (await c.post('writing/jobs/'+b+'/cancel')).json()['data']['status']=='cancelled'
    assert (await c.post('writing/jobs/'+a+'/cancel')).json()['data']['status']=='cancelled'
    release.set(); assert (await wait(c,await send(c,'short')))['status']=='success'
    runs=(await c.get('writing/runs')).json()['data']; assert any(r['input_tokens']==0 and r['output_tokens']==1 for r in runs)
    async def broken(*args): raise RuntimeError('PRIVATE')
    monkeypatch.setattr(state.ai.writer,'generate',broken)
    row=await wait(c,await send(c,'short')); assert row['status']=='failed' and row['error_message']=='generation_failed'
    monkeypatch.setattr('app.services.writing_jobs.GENERATION_TIMEOUT',.01)
    release.clear(); monkeypatch.setattr(state.ai.writer,'generate',hold)
    assert (await wait(c,await send(c,'short')))['error_message']=='timeout'


async def test_upgrade_legacy_draft(new_database):
    with new_database() as url:
        migrate(url,'upgrade','0003_ai_models')
        async with connection(url) as db:
            await db.execute("INSERT INTO documents(title, body_markdown) VALUES('legacy','original'); INSERT INTO ideas(title) VALUES('topic')")
        migrate(url,'upgrade','head')
        async with connection(url) as db:
            assert await db.fetchval('SELECT tags::text FROM documents')=='[]'
            assert tuple(await db.fetchrow('SELECT kind,favorite FROM ideas'))==('idea',False)
            assert await db.fetchval("SELECT count(*) FROM prompt_templates WHERE template_key LIKE 'writing.%'")==18
        migrate(url,'downgrade','0003_ai_models')
        async with connection(url) as db:
            assert await db.fetchval('SELECT body_markdown FROM documents')=='original'
