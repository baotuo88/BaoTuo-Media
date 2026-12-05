import asyncio
import hashlib
import io
import zipfile
from uuid import UUID, uuid4

import pytest

pytestmark = pytest.mark.usefixtures("legacy_simulation")
from sqlalchemy import delete, select

from app.models import Document, MediaAsset
from conftest import migrate
from test_database import connection
from test_images import lab, start, done
from test_providers import studio


async def data(awaitable):
    r=await awaitable
    assert r.is_success, r.text
    return r.json()['data']


async def source(c):
    d=await data(c.post('writing/documents',json={'title':'源标题'})); path='writing/documents/'+d['id']
    body={'base_version':1,'title':'四季观察','body_markdown':'初秋田野。'*120+'\n\n观察方法。','summary':'记录','tags':['自然']}
    await data(c.put(path,json=body)); return d['id'],body


async def draft(c,doc,key='wechat',version=2):
    return await data(c.post('platform/drafts',json={'request_id':str(uuid4()),'document_id':doc,'platform':key,'version':version}))


async def wait(c,id):
    for _ in range(100):
        j=await data(c.get('platform/jobs/'+id))
        if j['status'] not in ('queued','running'): return j
        await asyncio.sleep(.04)
    pytest.fail('platform job did not finish')


async def test_mock_profiles(studio):
    c,state=studio; doc,src=await source(c); profiles=await data(c.get('platform/profiles')); assert len(profiles)==12
    bodies=set(); versions=[]
    for p in profiles:
        d=await draft(c,doc,p['platform_key']); path='platform/drafts/'+d['id']; versions.append(path)
        b={'base_version':1,'request_id':str(uuid4()),'length':'short'}
        r1,r2=await asyncio.gather(*(data(c.post(path+'/adapt',json=b)) for _ in range(2)))
        assert r1['id']==r2['id'] and (await wait(c,r1['id']))['status']=='success'
        preview=await data(c.get(path+'/preview')); view=preview['draft']; opts=view['platform_options']; assert preview['profile']==p
        assert preview['notice']=='本地模拟预览，不代表平台最终发布效果。' and view['platform']==p['platform_key']
        assert view['title']!=src['title'] and view['summary'] and view['tags'] and opts['hashtags'] and opts['mock'] and opts['adapted_at']
        assert len(view['body'])<len(src['body_markdown']); bodies.add(view['body']); assert view['source_version']==2
    assert len(bodies)==12
    runs=await data(c.get('writing/runs')); assert all(x['mode']=='mock' and x['input_tokens'] is None for x in runs)
    d=await draft(c,doc); path='platform/drafts/'+d['id']; j=await data(c.post(path+'/adapt',json={'base_version':1,'request_id':str(uuid4()),'length':'expanded'}))
    assert (await wait(c,j['id']))['status']=='success' and len((await data(c.get(path)))['body'])>len(src['body_markdown'])
    assert len(await data(c.get('platform/drafts?source='+doc+'&platform=wechat')))==2


async def test_platform_lifecycle(lab):
    c,state,root=lab; doc,src=await source(c); a,b=(await done(c,await start(c,count=2)))['assets']
    for id in (a,b): await data(c.patch('images/assets/'+id,json={'adopt':True}))
    await data(c.put('images/documents/'+doc,json={'base_version':2,'images':[{'asset_id':a,'purpose':'cover'},{'asset_id':b,'purpose':'body'}]}))
    d=await draft(c,doc,version=3); path='platform/drafts/'+d['id']; snap=d['source_snapshot']
    assert d['source_version']==3 and hashlib.sha256(snap['body'].encode()).hexdigest()==snap['hash']
    assert [i['asset_id'] for i in snap['images']]==[a,b] and snap['images']==d['images']
    other=await draft(c,doc,'x',3); copy=await data(c.post(path+'/copy',json={'base_version':1})); assert copy['images']==d['images']
    await data(c.put('images/documents/'+doc,json={'base_version':3,'images':[{'asset_id':b,'purpose':'cover'}]}))
    assert (await data(c.get(path)))['source_snapshot']==snap
    reorder=[{'asset_id':b,'purpose':'cover','caption':'封面说明'},{'asset_id':a,'purpose':'body'}]
    changed=await data(c.put(path+'/images',json={'base_version':1,'images':reorder})); assert [p['asset_id'] for p in changed['images']]==[b,a]
    restored=await data(c.post(path+'/versions/1/restore',json={'base_version':2})); assert restored['images']==d['images'] and restored['adaptation_version']==3
    await data(c.put(path+'/images',json={'base_version':3,'images':[]})); assert (await c.get(path+'/images/'+a+'/file')).status_code==404
    assert (await data(c.get('platform/drafts/'+other['id'])))['images']==d['images']
    await data(c.delete('platform/drafts/'+other['id']+'?base_version=1')); assert (await data(c.get('writing/documents/'+doc)))['current_version']==4
    await data(c.delete('platform/drafts/'+copy['id']+'?base_version=2'))
    async with state.db.sessions.begin() as db: await db.execute(delete(Document).where(Document.id==UUID(doc)))
    assert (await data(c.get(path)))['source_snapshot']==snap and (await c.post('images/assets/delete',json={'ids':[a]})).status_code==409
    restored=await data(c.post(path+'/versions/2/restore',json={'base_version':4})); assert restored['images']==changed['images']
    payload={'base_version':5,'title':'<b>title</b>','body':'<b>sample</b>'+'A'*3600,'summary':'brief','tags':['a'],'hashtags':['#a']}
    assert (await data(c.put(path,json=payload)))['adaptation_version']==6 and (await c.put(path,json=payload)).status_code==409
    base={'base_version':6}; assert (await c.post(path+'/export/zip',json=base)).status_code==409
    assert (await c.post(path+'/review/approve',json=base)).status_code==409
    await data(c.post(path+'/review/submit',json=base)); await data(c.post(path+'/review/approve',json=base))
    for ext in ('md','html','txt','zip'):
        r=await c.post(path+'/export/'+ext,json=base); assert r.status_code==200 and 'attachment' in r.headers['content-disposition']
        if ext=='html': assert '<b>' not in r.text and '&lt;b&gt;' in r.text
        elif ext=='zip':
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                assert len(z.namelist())==6 and b'images/' in z.read('article.html')
                assert hashlib.sha256(z.read(next(n for n in z.namelist() if b in n))).hexdigest()==restored['images'][0]['sha256']
        else: assert 'brief' in r.text
    assert (await data(c.get(path)))['status']=='exported' and await data(c.get('platform/publications'))==[]
    rec=await data(c.post(path+'/publications',json={**base,'request_id':str(uuid4()),'status':'ready'})); pub={**base,'status':'published','confirmed_version':6,'confirmed_platform':'wechat','published_url':'https://example.invalid/post','published_at':'2020-12-02T10:00:00Z'}
    endpoint=path+'/publications/'+rec['id']; assert (await c.put(endpoint,json=pub)).status_code==422
    assert (await c.put(endpoint,json={**pub,'confirmed':True,'published_url':'javascript:bad'})).status_code==422
    await data(c.put(endpoint,json={**pub,'confirmed':True})); assert (await data(c.get(path)))['status']=='published'
    async with state.db.sessions() as db: asset=await db.get(MediaAsset,UUID(b)); (root/asset.storage_path).unlink()
    preview=await data(c.get(path+'/preview')); warnings=' '.join(preview['warnings']); assert '文件缺失' in warnings and '超长段落' in warnings
    assert (await c.post(path+'/export/zip',json=base)).status_code==404
    assert len(await data(c.get(path+'/versions')))==6 and (await c.put(path,json={**payload,'body':'x'*200001})).status_code==422
    c.headers.pop('X-CSRF-Token'); assert (await c.delete(path+'?base_version=6')).status_code==403
    c.cookies.clear(); assert (await c.get(path+'/preview')).status_code==401


async def test_platform_queue(studio,monkeypatch):
    c,state=studio; doc,_=await source(c); ds=[await draft(c,doc) for _ in range(3)]; w=state.platform; started=asyncio.Event(); gate=asyncio.Event()
    async def hold(*args): started.set(); await gate.wait()
    monkeypatch.setattr(w.adapter,'adapt_document',hold)
    async def submit(i): return await data(c.post('platform/drafts/'+ds[i]['id']+'/adapt',json={'request_id':str(uuid4()),'base_version':1}))
    a=await submit(0); await asyncio.wait_for(started.wait(),4); b=await submit(1)
    assert (await data(c.get('platform/jobs/'+b['id'])))['status']=='queued'
    for j in (b,a): assert (await data(c.post('platform/jobs/'+j['id']+'/cancel')))['status']=='cancelled'
    with monkeypatch.context() as timeout_case:
        timeout_case.setattr(w,'timeout',.02)
        assert (await wait(c,(await submit(1))['id']))['error_message']=='timeout'
    async def broken(*args): raise ValueError('sensitive upstream body')
    monkeypatch.setattr(w.adapter,'adapt_document',broken); r=await wait(c,(await submit(2))['id']); assert r['error_message']=='adaptation_failed'
    assert (await data(c.get('platform/drafts/'+ds[2]['id'])))['status']=='failed'


async def test_platform_crop_and_warnings(lab):
    c,state,root=lab; doc,_=await source(c); original=(await done(c,await start(c)))['assets'][0]
    await data(c.patch('images/assets/'+original,json={'adopt':True})); d=await draft(c,doc,'x'); path='platform/drafts/'+d['id']
    await data(c.put(path+'/images',json={'images':[{'asset_id':original,'purpose':'cover'}],'base_version':1}))
    before=(await c.get(path+'/images/'+original+'/file')).content
    d=await data(c.post(path+'/crop',json={'base_version':2,'position':0,'width':320,'height':160})); child=d['images'][0]['asset_id']
    assert child!=original and (await c.get('images/assets/'+original+'/file')).content==before
    asset=await data(c.get('images/assets/'+child)); assert (asset['width'],asset['height'])==(320,160) and asset['provenance']['original_id']==original
    assert asset['provenance']['mock'] and asset['sha256']==d['images'][0]['sha256']
    body={'base_version':3,'title':'T'*120,'body':'**note** <em>text</em>','summary':''}; await data(c.put(path,json=body))
    w=(await data(c.get(path+'/preview')))['warnings']; assert any('标题超过' in x for x in w) and any('HTML' in x for x in w) and any('Markdown' in x for x in w)
    await data(c.delete(path+'?base_version=4')); assert (await c.post('images/assets/delete',json={'ids':[original]})).status_code==409
    assert (await c.post('images/assets/delete',json={'ids':[child]})).is_success


async def test_platform_upgrade_legacy(new_database):
    with new_database() as url:
        migrate(url,'upgrade','0005_media')
        async with connection(url) as db:
            doc=await db.fetchval("INSERT INTO documents(title) VALUES('old') RETURNING id")
            p=await db.fetchval("INSERT INTO platform_definitions(platform_key,display_name,region) VALUES('legacy','legacy','cn') RETURNING id")
            d=await db.fetchval("INSERT INTO platform_drafts(document_id,platform_id,body) VALUES($1,$2,'original draft') RETURNING id",doc,p)
        migrate(url,'upgrade','head'); migrate(url,'downgrade','0005_media'); migrate(url,'upgrade','head'); migrate(url,'check')
        async with connection(url) as db:
            assert await db.fetchval('SELECT body FROM platform_drafts WHERE id=$1',d)=='original draft'
            assert await db.fetchval("SELECT source_snapshot->>'legacy' FROM platform_drafts WHERE id=$1",d)=='true'
            assert await db.fetchval('SELECT reason FROM platform_revisions WHERE draft_id=$1',d)=='legacy'


async def test_batch_rules_and_idempotency(studio):
    c,_=studio; doc,src=await source(c); req={'request_id':str(uuid4()),'document_id':doc,'version':2,'platform':'medium'}
    a,b=await asyncio.gather(*(data(c.post('platform/drafts',json=req)) for _ in range(2))); assert a['id']==b['id']
    assert (await c.post('platform/drafts',json={**req,'version':1})).status_code==409
    old=await data(c.get('platform/profiles/medium')); rules={**old['constraints_json'],'title':2,'voice':'实践手记'}
    assert (await data(c.put('platform/profiles/medium/rules',json=rules)))['constraints_json']==rules
    assert (await c.put('platform/profiles/medium/rules',json={**rules,'ratio':'n/a'})).status_code==422
    p='platform/drafts/'+a['id']; d=await data(c.post(p+'/copy',json={'base_version':1})); q='platform/drafts/'+d['id']
    await data(c.put(q,json={'base_version':2,'title':'编辑','body':'独立正文'})); assert (await data(c.get('writing/documents/'+doc)))['body_markdown']==src['body_markdown']
    for step in ('submit','approve'): await data(c.post(p+'/review/'+step,json={'base_version':1}))
    batch={'drafts':[{'id':a['id'],'base_version':1},{'id':d['id'],'base_version':3}]}
    assert (await c.post('platform/exports',json=batch)).status_code==409 and (await data(c.get(p)))['status']=='approved'
    for step in ('submit','approve'): await data(c.post(q+'/review/'+step,json={'base_version':3}))
    res=await c.post('platform/exports',json=batch); assert res.is_success
    with zipfile.ZipFile(io.BytesIO(res.content)) as z: assert set(z.namelist())=={a['id']+'-v1.zip',d['id']+'-v3.zip'}
    assert (await data(c.get(p)))['status']=='exported' and (await data(c.get(q)))['status']=='exported'
    assert (await data(c.get('platform/drafts?page=2')))==[] and await data(c.get('platform/publications'))==[]
