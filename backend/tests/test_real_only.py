"""Production defaults, blocked legacy clients, and read-only historical inventory."""
import io
from uuid import UUID, uuid4

from PIL import Image
from sqlalchemy import func, select

from app.models import AIRun, BackgroundJob, Document, MediaAsset
from test_providers import studio
from test_writing import send, wait
from test_images import start, done
from test_platform import data, draft, source, wait as platform_wait
from test_live_writing import configure, reply


async def test_production_rejects_all_simulation_and_defaults_to_real(studio):
    import httpx
    c, state = studio
    for path, body in [('writing/jobs', {'mode':'mock','task':'short','source':'x'}),
                       ('images/jobs', {'prompt':'x','size':'256x256'})]:
        response = await c.post(path,json=body)
        assert response.status_code == 409 and response.json()['error']['code'] == 'simulation_disabled'
    doc, _ = await source(c)
    platform = await draft(c, doc)
    response = await c.post('platform/drafts/'+platform['id']+'/adapt',json={'base_version':1,'request_id':str(uuid4())})
    assert response.status_code == 409 and response.json()['error']['code'] == 'simulation_disabled'
    body = {'task':'short','source':'x','request_id':str(uuid4())}
    response = await c.post('writing/jobs',json=body)
    assert response.status_code == 409 and response.json()['error']['code'] == 'model_unavailable'
    async with state.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(BackgroundJob)) == 0
        assert await db.scalar(select(func.count()).select_from(AIRun)) == 0
    assert (await c.get('images/models')).json()['data'] == []
    await configure(c)
    state.ai.transport = httpx.MockTransport(lambda _:reply())
    response = await c.post('writing/jobs',json=body)
    job = await wait(c,response.json()['data']['id'])
    assert job['mode']=='provider' and job['status']=='success'


async def test_inventory_is_read_only_and_preserves_references(studio, monkeypatch, tmp_path):
    c, state = studio
    state.images.store.root = tmp_path/'media'
    with monkeypatch.context() as legacy:
        legacy.setattr('app.services.generation_policy.reject_simulation',lambda:None)
        await wait(c,await send(c,'ideas'))
        idea = (await c.get('writing/candidates')).json()['data'][0]
        doc = await data(c.post('writing/documents',json={'idea_id':idea['id']}))
        asset = (await done(c,await start(c)))['assets'][0]
        await data(c.patch('images/assets/'+asset,json={'adopt':True}))
        await data(c.put('images/documents/'+doc['id'],json={'base_version':1,'images':[{'asset_id':asset,'purpose':'cover'}]}))
        platform = await draft(c,doc['id'])
        path = 'platform/drafts/'+platform['id']
        task = await data(c.post(path+'/adapt',json={'base_version':1,'request_id':str(uuid4())}))
        assert (await platform_wait(c,task['id']))['status']=='success'
        cropped = await data(c.post(path+'/crop',json={'base_version':2,'position':0,'width':96,'height':64}))
        await data(c.post(path+'/crop',json={'base_version':3,'position':0,'width':64,'height':64}))
    clean_doc = await data(c.post('writing/documents',json={'title':'纯人工文章，不删除'}))
    image = io.BytesIO(); Image.new('RGB',(32,32),'white').save(image,'PNG')
    upload = await c.post('images/upload?name=manual.png',content=image.getvalue(),headers={'Content-Type':'image/png'})
    assert upload.status_code==201
    clean_asset = upload.json()['data']['id']
    # A pending historical job must not be executed by the inventory endpoint.
    with monkeypatch.context() as legacy:
        legacy.setattr('app.services.generation_policy.reject_simulation',lambda:None)
        legacy.setattr(state.writing,'kick',lambda:None)
        queued = await send(c,'long',document_id=doc['id'])
    before_files = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob('*') if p.is_file())
    for kind in ['jobs','candidates','assets','documents','platform_drafts','runs']:
        response = await c.get('system/simulation-inventory?kind='+kind)
        assert response.status_code==200, response.text
        report = response.json()['data']
        assert report['read_only'] and report['entries']
        assert report['counts']['assets']==3 and report['counts']['documents']==1
        assert clean_doc['id'] not in {r['id'] for r in report['entries']}
        assert clean_asset not in {r['id'] for r in report['entries']}
        if kind == 'assets':
            original = next(x for x in report['entries'] if x['id']==asset)
            assert original['reference_count']>=3
            assert {'document_version','platform_revision','derived_asset'} <= {r['kind'] for r in original['references']}
        if kind == 'documents':
            assert {r['kind'] for r in report['entries'][0]['references']} >= {'platform_draft','document_version'}
    assert before_files == sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob('*') if p.is_file())
    async with state.db.sessions() as db:
        assert (await db.get(BackgroundJob,UUID(queued))).status=='queued'
        assert await db.get(AIRun,UUID(queued)) is None
        assert await db.get(Document,UUID(clean_doc['id']))
        assert await db.get(MediaAsset,UUID(clean_asset))
    # Old queued work is rejected at execution, not converted to a real paid call.
    assert (await wait(c,queued))['error_message']=='simulation_disabled'
    c.cookies.clear()
    assert (await c.get('system/simulation-inventory')).status_code==401


async def test_legacy_image_platform_work_and_retry_are_blocked(studio, monkeypatch, tmp_path):
    c, state = studio
    state.images.store.root = tmp_path/'media'
    doc, _ = await source(c)
    platform = await draft(c,doc)
    with monkeypatch.context() as legacy:
        legacy.setattr('app.services.generation_policy.reject_simulation',lambda:None)
        legacy.setattr(state.images,'kick',lambda:None)
        legacy.setattr(state.platform,'kick',lambda:None)
        image_id = await start(c)
        task = await data(c.post('platform/drafts/'+platform['id']+'/adapt',json={'base_version':1,'request_id':str(uuid4())}))
    assert (await done(c,image_id))['error_message']=='simulation_disabled'
    assert (await platform_wait(c,task['id']))['error_message']=='simulation_disabled'
    assert (await c.post('images/jobs/'+image_id+'/retry')).json()['error']['code']=='simulation_disabled'
    assert (await c.get('images/assets')).json()['data']==[]
    assert not list(tmp_path.rglob('*.png'))


async def test_inventory_pagination_validation_and_no_prompt_leak(studio):
    c, state = studio
    async with state.db.sessions.begin() as db:
        db.add_all([BackgroundJob(job_type='writing',payload={'prompt':'PRIVATE ORIGINAL TEXT','task':'short'},status='failed') for _ in range(23)])
        db.add(BackgroundJob(job_type='writing',payload={'mode':'provider','prompt':'PRIVATE REAL TEXT'},status='failed'))
    report = await c.get('system/simulation-inventory')
    assert report.status_code==200 and 'PRIVATE' not in report.text
    first = report.json()['data']
    assert first['counts']['jobs']==23 and len(first['entries'])==20 and first['more']
    second = (await c.get('system/simulation-inventory?page=2')).json()['data']
    assert len(second['entries'])==3 and not second['more']
    assert not ({x['id'] for x in first['entries']} & {x['id'] for x in second['entries']})
    assert (await c.get('system/simulation-inventory?page=0')).status_code==422
    assert (await c.get('system/simulation-inventory?kind=unknown')).status_code==422
