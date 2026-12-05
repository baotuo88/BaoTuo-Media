import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

pytestmark = pytest.mark.usefixtures("legacy_simulation")
from types import SimpleNamespace
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.models import PlatformDraft, PlatformRevision
from conftest import migrate
from test_database import connection
from test_platform import data, draft, source
from test_providers import studio
from app.services.platform_export import render


async def setup(c,platform='wechat'):
    doc,_=await source(c); d=await draft(c,doc,platform); return d,'platform/drafts/'+d['id']


def test_export_remains_escaped():
    d=SimpleNamespace(title='<script>title</script>',summary='<b>summary</b>',body='<img onerror="bad">',platform_options={},tags=[])
    out=render(d,'html',[]).decode(); assert '<script>' not in out and '&lt;script&gt;' in out and '&lt;img onerror=' in out


async def approve(c,path,n=1):
    for a in ('submit','start','approve'): await data(c.post(path+'/review/'+a,json={'base_version':n,'note':'核对完成'}))


def published(d,n=1):
    return {'status':'published','confirmed':True,'confirmed_platform':d['platform'],'confirmed_version':n,'base_version':n,'notes':'手工记录',
        'published_at':'2020-01-01T12:30:00Z','published_url':'https://example.invalid/item','request_id':str(uuid4())}


async def test_decision_history(studio):
    c,state=studio; d,path=await setup(c); base={'base_version':1}
    async def act(a,**kw): return await c.post(path+'/review/'+a,json={**base,**kw})
    assert (await act('approve')).status_code==409
    assert (await c.post(path+'/publications',json=published(d))).status_code==409
    assert (await act('submit')).is_success and (await act('submit')).status_code==409
    assert (await act('withdraw')).is_success and (await act('submit')).is_success and (await act('start')).is_success
    assert (await act('reject',note=' ')).status_code==422 and (await act('reject',note='需补充依据')).is_success
    assert (await act('submit')).status_code==409
    edit={**base,'title':d['title'],'body':d['body'],'summary':d['summary'],'tags':d['tags']}
    await data(c.put(path,json=edit)); assert (await act('submit',base_version=2)).status_code==409
    await data(c.put(path,json={**edit,'base_version':2,'summary':'新增摘要'})); base['base_version']=3
    assert (await act('submit')).is_success and (await act('revise')).status_code==422 and (await act('revise',note='请核对配图')).is_success
    await data(c.put(path,json={**edit,'base_version':3,'body':'作者核对修订'})); await approve(c,path,4)
    events=await data(c.get(path+'/review-history')); assert events[0]['version']==4 and events[0]['after']=='approved' and events[0]['actor_name']
    assert any(e['version']==1 and e['note']=='需补充依据' for e in events)
    rows=await data(c.get('platform/drafts',params={'ready':True,'keyword':'核对','review_state':'approved'})); assert rows[0]['approved_at'] and rows[0]['reviewer']
    await data(c.put(path,json={**edit,'base_version':4,'body':'再次编辑'})); assert (await c.post(path+'/publications',json=published(d,5))).status_code==409
    assert events==await data(c.get(path+'/review-history')) and (await c.delete(path+'?base_version=5')).status_code==409
    c.headers.pop('X-CSRF-Token'); assert (await act('submit',base_version=5)).status_code==403
    c.cookies.clear(); assert (await c.get(path+'/quality')).status_code==401 and (await act('submit')).status_code==401


async def test_quality_gate(studio):
    c,state=studio; d,path=await setup(c)
    f={'base_version':1,'title':'','body':'','summary':'','hashtags':['bad tag']}; await data(c.put(path,json=f))
    problems=await data(c.get(path+'/quality')); errors=[p['message'] for p in problems if p['level']=='error']; assert '标题为空' in errors and '正文为空' in errors
    await data(c.put(path,json={**f,'base_version':2,'title':'<script>unsafe</script>','body':'![]()\n```'}))
    await data(c.post(path+'/review/submit',json={'base_version':3})); r=await c.post(path+'/review/approve',json={'base_version':3,'note':'忽略警告'})
    assert r.status_code==409 and r.json()['error']['code']=='quality_blocked'
    async with state.db.sessions.begin() as db:
        obj=await db.get(PlatformDraft,UUID(d['id'])); obj.source_snapshot={**obj.source_snapshot,'hash':'invalid','images':[{}]}
    findings=' '.join(x['message'] for x in await data(c.get(path+'/quality')))
    for term in ('不安全','快照不完整','图片快照','话题标签','未闭合','未关联'): assert term in findings


async def test_publication_consistency(studio):
    c,state=studio; d,path=await setup(c); await approve(c,path); payload=published(d)
    for patch in ({'confirmed_version':2},{'confirmed_platform':'x'},{'confirmed':False},{'published_at':'2200-01-01T00:00:00Z'},{'published_url':'file:///x'}):
        assert (await c.post(path+'/publications',json={**payload,**patch})).status_code==422
    a,b=await asyncio.gather(*(data(c.post(path+'/publications',json=payload)) for _ in range(2))); assert a['id']==b['id']
    another=await data(c.post(path+'/publications',json=published(d))); assert another['id']!=a['id']
    await data(c.put(path,json={'base_version':1,'title':'新标题','body':'新修订'})); endpoint=path+'/publications/'+a['id']
    updated=await data(c.put(endpoint,json={**payload,'notes':'更正备注','published_url':'https://example.invalid/corrected'})); assert updated['notes']=='更正备注'
    old=await data(c.get('platform/publications/'+a['id'])); assert old['revision_number']==1 and old['revision_content']['title']==d['title']
    assert (await data(c.get(path)))['status']=='draft' and (await c.delete(path+'?base_version=2')).status_code==409
    for model,condition in [(PlatformRevision,(PlatformRevision.draft_id==UUID(d['id']))&(PlatformRevision.number==1)),(PlatformDraft,PlatformDraft.id==UUID(d['id']))]:
        with pytest.raises(IntegrityError):
            async with state.db.sessions.begin() as db: await db.execute(delete(model).where(condition))
    deleted=await data(c.put(endpoint,json={'base_version':1,'status':'deleted'})); assert deleted['published_url']==updated['published_url'] and deleted['status']=='deleted'
    assert len(await data(c.get('platform/publications?status=deleted')))==1 and await data(c.get('platform/publications?page=2'))==[]


async def test_manual_metrics(studio):
    c,_=studio
    for platform in ['x','wechat']:
        d,path=await setup(c,platform); await approve(c,path); r=await data(c.post(path+'/publications',json=published(d))); m='platform/publications/'+r['id']+'/metrics'
        for k,v,t in [('reads',50,1),('reads',70,2),('likes',0,2),('自定义',9,2)]:
            payload={'kind':k,'value':v,'observed_at':f'2021-01-0{t}T00:00:00Z','notes':'人工核对'}
            a=await data(c.post(m,json=payload)); assert a['source']=='manual' and (await data(c.post(m,json=payload)))['id']==a['id']
        assert [x['value'] for x in await data(c.get(m+'?kind=reads'))]==[70,50]
        for v in [-1,True,1.5,10**13]: assert (await c.post(m,json={**payload,'value':v})).status_code==422
        assert (await c.post(m,json={**payload,'value':8})).status_code==409
        assert (await c.post(m,json={**payload,'observed_at':'2010-01-01T00:00:00Z'})).status_code==409
    rows=await data(c.get('platform/statistics')); assert len(rows)==6 and sum(x['value'] for x in rows if x['kind']=='reads')==140
    assert not any(x['kind']=='shares' for x in rows) and all(x['records']==1 for x in rows)
    assert {x['platform'] for x in await data(c.get('platform/statistics?platform=x'))}=={'x'}


async def test_operations_legacy(new_database):
    with new_database() as url:
        migrate(url,'upgrade','0006_platform')
        async with connection(url) as db:
            d=await db.fetchval("INSERT INTO platform_drafts(platform_id,title) SELECT id,'old' FROM platform_definitions LIMIT 1 RETURNING id")
            await db.execute("INSERT INTO platform_revisions(draft_id,number,content,reason) VALUES($1,1,'{}','legacy')",d)
            await db.execute("INSERT INTO publishing_records(platform_draft_id,metrics_json) VALUES($1,'{\"version\":1}'),($1,'{}')",d)
        for step in [('upgrade','head'),('downgrade','0006_platform'),('upgrade','head'),('check',)]: migrate(url,*step)
        async with connection(url) as db:
            assert [r[0] for r in await db.fetch('SELECT revision_number FROM publishing_records ORDER BY revision_number')]==[1,None]
            assert await db.fetchval('SELECT count(*) FROM review_events')==0
