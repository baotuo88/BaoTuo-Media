import asyncio
import base64
import hashlib
import io
from uuid import UUID, uuid4

import httpx
import pytest
from PIL import Image, ImageDraw
from sqlalchemy import func, select

from app.models import AIRun, BackgroundJob, MediaAsset, PlatformDerivative
from app.schemas.covers import CoverDesign
from app.services.covers import render
from test_providers import studio


def background():
    out = io.BytesIO()
    image = Image.new('RGBA', (640, 480), '#bcd4c1')
    draw = ImageDraw.Draw(image)
    draw.ellipse((240, 40, 600, 400), fill='#416659')
    image.save(out, 'PNG')
    return out.getvalue()


@pytest.fixture
async def cover_lab(studio, tmp_path):
    c, state = studio
    state.images.store.root = tmp_path/'media'
    def forbidden(req):
        raise AssertionError('Local typography must not call any provider')
    state.ai.transport = httpx.MockTransport(forbidden)
    r = await c.post('images/upload?name=cover-source.png', content=background(), headers={'Content-Type': 'image/png'})
    assert r.status_code == 201, r.text
    return c, state, r.json()['data']


async def preview(c, id, **extra):
    design = {'title': '四季观察', 'subtitle': '记录真实生活 · 2026', **extra}
    r = await c.post('images/covers/'+id+'/preview', json=design)
    assert r.status_code == 200, r.text
    return design, r.json()['data']


def order(design, pic, **extra):
    return {'request_id': str(uuid4()), 'design': design, 'preview_sha256': pic['sha256'], **extra}


async def test_cover_preview_save_idempotency_and_lineage(cover_lab):
    c, state, parent = cover_lab
    fonts = (await c.get('images/covers/fonts')).json()['data']
    assert all(f['ready'] for f in fonts) and 'C:' not in str(fonts)
    design, pic = await preview(c, parent['id'])
    binary = base64.b64decode(pic['image_base64'])
    assert hashlib.sha256(binary).hexdigest() == pic['sha256']
    assert Image.open(io.BytesIO(binary)).size == (1200, 630)
    assert pic['layout']['font_sha256'] and pic['source_sha256'] == parent['sha256']
    rows = pic['layout']['rows']
    assert ''.join(r['text'] for r in rows if r['kind'] == 'title') == design['title']
    assert all(64 <= r['x'] and r['x']+r['width'] <= 1200-64 and 64 <= r['y'] and r['y']+r['height'] <= 630-64 for r in rows)
    assert len((await c.get('images/assets')).json()['data']) == 1
    body = order(design, pic)
    path = 'images/covers/'+parent['id']+'/save'
    a, b = await asyncio.gather(c.post(path, json=body), c.post(path, json=body))
    assert a.status_code == b.status_code == 201, (a.text, b.text)
    child = a.json()['data']
    assert child['id'] == b.json()['data']['id'] and child['source_type'] == 'derivative'
    assert child['adopted_at'] is None and child['category'] == 'cover'
    assert (await c.get('images/assets/'+child['id']+'/file')).content == binary
    assert (await c.get('images/assets/'+parent['id']+'/file')).content == background()
    details = (await c.get('images/assets/'+child['id'])).json()['data']
    assert details['provenance']['original_id'] == parent['id']
    assert details['provenance']['cover']['layout'] == pic['layout']
    assert not details['provenance']['mock']
    assert (await c.get('images/assets/'+parent['id'])).json()['data']['variants'] == [child['id']]
    assert (await c.post(path, json={**body, 'design': {**design, 'title': '改动'}})).status_code == 409
    assert (await c.post('images/assets/delete', json={'ids': [parent['id']]})).status_code == 409
    # A child can be removed; a replay after deletion must never silently recreate it.
    assert (await c.post('images/assets/delete', json={'ids': [child['id']]})).status_code == 200
    assert (await c.post(path, json=body)).status_code == 410
    assert (await c.post('images/assets/delete', json={'ids': [parent['id']]})).status_code == 200
    async with state.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(AIRun)) == 0
        assert await db.scalar(select(func.count()).select_from(BackgroundJob).where(BackgroundJob.job_type == 'image.cover')) == 1


@pytest.mark.parametrize('kind,fmt,fit,position,align', [
    ('sans','png','cover','top','left'), ('serif','jpeg','contain','center','center'),
    ('sans','png','contain','bottom','center'),
])
async def test_actual_render_repeatability_and_safe_area(cover_lab, kind, fmt, fit, position, align):
    c, state, parent = cover_lab
    design, first = await preview(c, parent['id'], title='标题第一行'+chr(10)+'第二行', font=kind,
        output_format=fmt, fit=fit, position=position, align=align)
    _, second = await preview(c, parent['id'], **design)
    assert first == second
    assert first['mime_type'] == 'image/'+fmt
    assert [r['text'] for r in first['layout']['rows'][:2]] == ['标题第一行','第二行']
    async with state.db.sessions() as db:
        row = await db.get(MediaAsset, UUID(parent['id']))
        blank, _ = render(state.images.store, row, CoverDesign(**{**design, 'title': '不同的标题'}))
    assert blank.digest != first['sha256']


@pytest.mark.parametrize('extra', [
    {'title': ' '}, {'title': 'x'+chr(0)+'y'}, {'title': '标题'+chr(0x202e)+'逆向'},
    {'size': '99999x99999'}, {'font': '../../secret'}, {'panel_opacity': 101},
    {'text_color': 'url(secret)'}, {'margin': 0}, {'output_format': 'svg'},
    {'title': '长'*120, 'title_size': 160, 'margin': 160}, {'title': 'a'+chr(10)*5+'b'},
    {'title': '缺少字形'+chr(0x0378)},
])
async def test_invalid_or_overflow_never_saves(cover_lab, extra):
    c, state, parent = cover_lab
    r = await c.post('images/covers/'+parent['id']+'/preview', json={'title': '封面标题', **extra})
    assert r.status_code == 422, r.text
    assert len((await c.get('images/assets')).json()['data']) == 1


async def test_stale_preview_missing_font_and_security(cover_lab, monkeypatch):
    c, state, parent = cover_lab
    design, pic = await preview(c, parent['id'])
    path = 'images/covers/'+parent['id']
    body = order(design, pic)
    r = await c.post(path+'/save', json={**body, 'design': {**design, 'title': '重新排版'}})
    assert r.status_code == 409 and r.json()['error']['code'] == 'cover_preview_changed'
    monkeypatch.setenv('BT_COVER_FONT_SANS', 'Z:/unavailable-font.ttf')
    assert not (await c.get('images/covers/fonts')).json()['data'][0]['ready']
    r = await c.post(path+'/preview', json=design)
    assert r.status_code == 409 and 'Z:' not in r.text
    monkeypatch.delenv('BT_COVER_FONT_SANS')
    state.images.store.upload_limit = 10
    assert (await c.post(path+'/preview', json=design)).status_code == 413
    state.images.store.upload_limit = 8*1024**2
    state.images.store.quota = 1
    assert (await c.post(path+'/save', json=body)).status_code == 409
    assert len((await c.get('images/assets')).json()['data']) == 1
    c.headers.pop('X-CSRF-Token')
    assert (await c.post(path+'/preview', json=design)).status_code == 403
    assert (await c.post(path+'/save', json=body)).status_code == 403
    c.cookies.clear()
    assert (await c.get('images/covers/fonts')).status_code == 401


async def test_cover_multi_article_history_and_mock_ancestry(cover_lab):
    c, state, parent = cover_lab
    async with state.db.sessions.begin() as db:
        original = await db.get(MediaAsset, UUID(parent['id']))
        original.provenance = {**original.provenance, 'mock': True}
    design, pic = await preview(c, parent['id'])
    r = await c.post('images/covers/'+parent['id']+'/save', json=order(design, pic))
    assert r.status_code == 201, r.text
    child = r.json()['data']['id']
    doc = (await c.post('writing/documents', json={'title': '第一篇'})).json()['data']
    images = [{'asset_id': child, 'purpose': 'cover'}]
    assert (await c.put('images/documents/'+doc['id'], json={'base_version': 1, 'images': images})).status_code == 409
    await c.patch('images/assets/'+child, json={'adopt': True})
    for title in ('第二篇', '第三篇'):
        other = (await c.post('writing/documents', json={'title': title})).json()['data']
        assert (await c.put('images/documents/'+other['id'], json={'base_version': 1, 'images': images})).status_code == 200
    assert (await c.put('images/documents/'+doc['id'], json={'base_version': 1, 'images': images})).status_code == 200
    assert (await c.put('images/documents/'+doc['id'], json={'base_version': 2, 'images': []})).status_code == 200
    assert (await c.post('writing/documents/'+doc['id']+'/versions/2/restore', json={'base_version': 3})).status_code == 200
    assert (await c.get('images/documents/'+doc['id'])).json()['data']['images'] == images
    assert (await c.post('images/assets/delete', json={'ids': [child]})).status_code == 409
    report = (await c.get('system/simulation-inventory?kind=assets')).json()['data']
    assert report['counts']['assets'] == 2
    async with state.db.sessions() as db:
        assert (await db.get(PlatformDerivative, UUID(child))).original_id == UUID(parent['id'])
