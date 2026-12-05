import asyncio
import hashlib
import io
from datetime import timedelta
from uuid import UUID

import pytest

pytestmark = pytest.mark.usefixtures("legacy_simulation")
from PIL import Image
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.models import Document,MediaAsset
from app.services.image_store import LocalImages
from app.services.provider_keys import AIError
from app.services.writing_jobs import now
from conftest import migrate
from test_database import connection
from test_providers import studio


@pytest.fixture
async def lab(studio,tmp_path):
    c,state=studio; state.images.store.root=tmp_path
    return c,state,tmp_path


async def start(c,**kwargs):
    r=await c.post('images/jobs',json={'prompt':'本地封面','size':'256x256',**kwargs})
    assert r.status_code==202,r.text
    return r.json()['data']['id']


async def done(c,id):
    for _ in range(150):
        j=(await c.get('images/jobs/'+id)).json()['data']
        if j['status'] not in ('queued','running'): return j
        await asyncio.sleep(.04)
    pytest.fail('image job not finished')


async def test_images_versions(lab):
    c,state,root=lab
    job=await done(c,await start(c,count=2)); assert job['status']=='success'
    a,b=job['assets']; path='images/assets/'+a
    detail=(await c.get(path)).json()['data']; assert detail['source_type']=='mock' and detail['provenance']['mock'] and not detail['adopted_at']
    data=(await c.get(path+'/file')).content; assert hashlib.sha256(data).hexdigest()==detail['sha256']
    assert Image.open(io.BytesIO(data)).size==(256,256) and Image.open(io.BytesIO((await c.get(path+'/file?thumb=true')).content)).format=='JPEG'
    docs=[(await c.post('writing/documents',json={})).json()['data']['id'] for _ in range(2)]
    async def link(d,v,asset,role='body'):
        return await c.put('images/documents/'+d,json={'base_version':v,'images':[{'asset_id':asset,'purpose':role}] if asset else []})
    assert (await link(docs[0],1,a)).status_code==409
    for id in (a,b): await c.patch('images/assets/'+id,json={'adopt':True,'tags':['cover']})
    assert (await link(docs[0],1,a)).json()['data']['current_version']==2
    assert (await link(docs[1],1,a,'cover')).is_success
    assert (await link(docs[0],2,b)).json()['data']['body_markdown'].count(b)==1
    assert (await link(docs[0],3,None)).is_success
    assert (await c.post('writing/documents/'+docs[0]+'/versions/2/restore',json={'base_version':4})).json()['data']['current_version']==5
    assert (await c.get('images/documents/'+docs[0])).json()['data']['images']==[{'asset_id':a,'purpose':'body'}]
    assert len((await c.get(path)).json()['data']['references'])==3
    assert (await c.post('images/assets/delete',json={'ids':[b]})).status_code==409 # historical only
    with pytest.raises(IntegrityError):
        async with state.db.sessions.begin() as db: await db.execute(delete(MediaAsset).where(MediaAsset.id==UUID(a)))
    async with state.db.sessions.begin() as db: await db.execute(delete(Document).where(Document.id==UUID(docs[0])))
    assert (await c.get(path+'/file')).status_code==200 and (await c.post('images/assets/delete',json={'ids':[b,a]})).status_code==409
    assert (await c.post('images/assets/delete',json={'ids':[b]})).is_success
    assert not list(root.rglob(UUID(b).hex+'.*'))


async def test_storage(lab):
    c,state,root=lab; store=state.images.store
    for key in ('../outside','generated/../../outside','C:/example.img'):
        with pytest.raises(AIError): store.read(key,None)
    data=await state.ai.mock_image('256x256','upload')
    hdr={'Content-Type':'image/png'}
    for name,body in [('../x.png',data),('x.png',b'not an image')]:
        assert (await c.post('images/upload',params={'name':name},content=body,headers=hdr)).status_code==422
    store.upload_limit=1; assert (await c.post('images/upload?name=x.png',content=data,headers=hdr)).status_code==413
    store.upload_limit=100000; store.quota=1; assert (await c.post('images/upload?name=x.png',content=data,headers=hdr)).status_code==409
    store.quota=2**20
    a=(await c.post('images/upload?name=x.png',content=data,headers=hdr)).json()['data']; assert a['job_id'] is None and a['source_type']=='upload'
    store.put('original/'+'a'*32+'.png',data)
    info=(await c.get('images/storage')).json()['data']; assert info['used']>len(data)*2 and len(info['orphans'])==1
    (root/'original'/(UUID(a['id']).hex+'.png')).write_bytes(b'changed'); assert (await c.get('images/assets/'+a['id']+'/file')).status_code==409
    b=(await done(c,await start(c)))['assets'][0]
    async with state.db.sessions.begin() as db: (await db.get(MediaAsset,UUID(b))).created_at=now()-timedelta(days=50)
    assert (await c.get('images/storage')).json()['data']['candidates'][0]['id']==b
    await c.patch('images/assets/'+b,json={'favorite':True}); assert (await c.post('images/storage/clean',json={'ids':[b]})).status_code==409
    await c.patch('images/assets/'+b,json={'favorite':False}); assert (await c.post('images/storage/clean',json={'ids':[b]})).is_success
    c.headers.pop('X-CSRF-Token'); assert (await c.post('images/jobs',json={'prompt':'x'})).status_code==403
    c.cookies.clear(); assert (await c.get('images/assets/'+a['id']+'/file')).status_code==401


async def test_image_queue(lab,monkeypatch):
    c,state,_=lab; active=asyncio.Event(); release=asyncio.Event(); original=state.ai.mock_image
    async def hold(*args): active.set(); await release.wait(); return await original(*args)
    monkeypatch.setattr(state.ai,'mock_image',hold); a=await start(c); await asyncio.wait_for(active.wait(),5); b=await start(c)
    assert (await c.get('images/jobs/'+b)).json()['data']['status']=='queued'
    for id in (b,a): assert (await c.post(f'images/jobs/{id}/cancel')).json()['data']['status']=='cancelled'
    monkeypatch.setattr(state.images,'timeout',.03); assert (await done(c,await start(c)))['error_message']=='timeout'
    async def broken(*args): raise RuntimeError('private')
    monkeypatch.setattr(state.ai,'mock_image',broken); j=await done(c,await start(c)); assert j['error_message']=='image_failed'
    monkeypatch.setattr(state.images,'timeout',60); monkeypatch.setattr(state.ai,'mock_image',original)
    retry=(await c.post('images/jobs/'+j['id']+'/retry')).json()['data']; assert retry['retry_of']==j['id'] and (await done(c,retry['id']))['status']=='success'
    p=(await c.post('providers',json={'name':'limited','base_url':'https://example.invalid/v1'})).json()['data']['id']
    model=(await c.post(f'providers/{p}/models',json={'name':'image-demo','model_type':'image','capabilities':{'image_sizes':['256x256']}})).json()['data']['id']
    req={'prompt':'sample','size':'256x256','model_id':model,'provider_id':p}
    for change in ({'count':2},{'negative':'avoid'},{'size':'512x512'}):
        assert (await c.post('images/jobs',json={**req,**change})).status_code==422
    variant=await done(c,await start(c,**req,parent_id=(await done(c,retry['id']))['assets'][0])); assert variant['route']['model']=='image-demo' and variant['mode']=='mock'


async def test_legacy_media(new_database):
    with new_database() as url:
        migrate(url,'upgrade','0004_writing')
        async with connection(url) as db: await db.execute("INSERT INTO media_assets(original_name,storage_path,mime_type,size_bytes) VALUES ('old','old/path','image/png',5)")
        migrate(url,'upgrade','head')
        async with connection(url) as db: assert tuple(await db.fetchrow('SELECT original_name,sha256,job_id FROM media_assets'))==('old',None,None)
        migrate(url,'downgrade','0004_writing')
        async with connection(url) as db: assert await db.fetchval('SELECT storage_path FROM media_assets')=='old/path'
