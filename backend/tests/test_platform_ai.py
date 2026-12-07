import asyncio
import json
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select

from app.models import AIRun, BackgroundJob, Document
from test_providers import studio
from test_live_writing import configure, reply
from test_platform import source, draft


SUGGESTION = {'title':'阳台植物观察','body':'## 平台建议\n\n人工核查后使用。','summary':'观察笔记',
              'tags':['植物'],'hashtags':['阳台'],'image_suggestions':['保留原始植物照片'],
              'fact_checks':['核对光照与浇水描述']}


async def submit(c, d, **extra):
    response = await c.post('platform/drafts/'+d['id']+'/suggestions',json={
        'base_version':d['adaptation_version'],'request_id':str(uuid4()),'charge_confirmed':True,**extra})
    assert response.status_code == 202, response.text
    assert 'execution' not in response.text
    return response.json()['data']


async def done(c,id):
    for _ in range(150):
        r = await c.get('platform/suggestions/'+id)
        assert r.status_code == 200, r.text
        j = r.json()['data']
        if j['status'] not in ('queued','running'): return j
        await asyncio.sleep(.04)
    pytest.fail('Suggestion not finished')


@pytest.mark.parametrize('platform', ['wechat','xiaohongshu','zhihu'])
async def test_suggestion_adoption_and_fixed_source(studio, platform):
    c, state = studio
    await configure(c)
    doc, original = await source(c)
    d = await draft(c,doc,platform)
    calls = []
    def upstream(req):
        calls.append(json.loads(req.content))
        assert json.loads(calls[-1]['messages'][0]['content'].split('输入数据：\n',1)[1])['source']['body']==original['body_markdown']
        return reply(json.dumps(SUGGESTION,ensure_ascii=False))
    state.ai.transport = httpx.MockTransport(upstream)
    key = str(uuid4())
    a,b = await asyncio.gather(submit(c,d,request_id=key),submit(c,d,request_id=key))
    assert a['id']==b['id']
    j = await done(c,a['id'])
    assert j['status']=='success' and len(calls)==1 and j['result']==SUGGESTION
    path = 'platform/drafts/'+d['id']
    before = (await c.get(path)).json()['data']
    assert before['body']==d['body'] and before['adaptation_version']==1
    accepted = await c.post('platform/suggestions/'+j['id']+'/apply',json={'base_version':1})
    assert accepted.status_code==200,accepted.text
    result = accepted.json()['data']
    assert result['body']==SUGGESTION['body'] and result['adaptation_version']==2 and result['status']=='adapted'
    assert not result['platform_options']['mock']
    assert (await c.post('platform/suggestions/'+j['id']+'/apply',json={'base_version':1})).json()['data']['adaptation_version']==2
    async with state.db.sessions() as db:
        assert (await db.get(Document,UUID(doc))).body_markdown==original['body_markdown']
        runs=(await db.scalars(select(AIRun).where(AIRun.id==UUID(j['id'])))).all()
        assert len(runs)==1 and runs[0].input_tokens==19
    assert (await c.post(path+'/export/md',json={'base_version':2})).status_code==409


async def test_invalid_structure_never_changes_draft(studio):
    c,state=studio
    await configure(c)
    doc,_=await source(c)
    d=await draft(c,doc)
    state.ai.transport=httpx.MockTransport(lambda req:reply('{"title":"partial"}'))
    j=await done(c,(await submit(c,d))['id'])
    assert j['status']=='failed' and j['result'] is None
    async with state.db.sessions() as db:
        run=await db.get(AIRun,UUID(j['id']))
        assert run.input_tokens==19 and run.output_tokens==7
    assert (await c.get('platform/drafts/'+d['id'])).json()['data']['adaptation_version']==1
    assert (await c.post('platform/suggestions/'+j['id']+'/apply',json={'base_version':1})).status_code==409


async def test_manual_changes_require_merge(studio):
    c,state=studio
    await configure(c)
    doc,_=await source(c)
    d=await draft(c,doc)
    state.ai.transport=httpx.MockTransport(lambda req:reply(json.dumps(SUGGESTION)))
    j=await done(c,(await submit(c,d))['id'])
    changed=await c.put('platform/drafts/'+d['id'],json={'base_version':1,'title':'人工新标题','body':'保留人工修改'})
    assert changed.status_code==200
    for version in (1,2):
        assert (await c.post('platform/suggestions/'+j['id']+'/apply',json={'base_version':version})).status_code==409
    assert (await c.get('platform/drafts/'+d['id'])).json()['data']['body']=='保留人工修改'


async def test_unknown_no_retry_and_authorization(studio):
    c,state=studio
    await configure(c)
    doc,_=await source(c)
    d=await draft(c,doc)
    calls=[]
    def upstream(req):
        calls.append(req)
        raise httpx.ReadTimeout('PRIVATE',request=req)
    state.ai.transport=httpx.MockTransport(upstream)
    key=str(uuid4())
    j=await done(c,(await submit(c,d,request_id=key))['id'])
    assert j['status']=='unknown'
    assert (await submit(c,d,request_id=key))['id']==j['id'] and len(calls)==1
    assert (await c.post('platform/drafts/'+d['id']+'/suggestions',json={
        'base_version':1,'request_id':str(uuid4()),'charge_confirmed':False})).status_code==422
    c.headers.pop('X-CSRF-Token')
    assert (await c.post('platform/suggestions/'+j['id']+'/apply',json={'base_version':1})).status_code==403
    c.cookies.clear()
    assert (await c.get('platform/suggestions/'+j['id'])).status_code==401
