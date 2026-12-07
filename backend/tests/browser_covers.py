"""Local cover typography through Chrome, without any AI configuration or calls."""
import hashlib
import io
import zipfile
from uuid import uuid4

import httpx
from playwright.async_api import expect

from test_covers import background


async def check_covers(page, app, tmp_path, origin, monkeypatch):
    def forbidden(req):
        raise AssertionError('Cover flow must not call AI')
    app.state.ai.transport = httpx.MockTransport(forbidden)
    csrf = (await (await page.request.get(origin+'/api/v1/auth/csrf')).json())['data']['token']
    headers = {'X-CSRF-Token': csrf}
    async def send(path, body, method='POST'):
        r = await page.request.fetch(origin+'/api/v1/'+path, method=method, headers=headers, data=body)
        assert r.ok, await r.text()
        return (await r.json())['data']
    r = await page.request.post(origin+'/api/v1/images/upload?name=cover-source.png', headers={**headers, 'Content-Type': 'image/png'}, data=background())
    assert r.ok, await r.text()
    parent = (await r.json())['data']
    await page.set_viewport_size({'width': 1280, 'height': 900})
    await page.goto(origin+'/admin/images/library?id='+parent['id'])
    await page.get_by_text('封面文字排版（本地）', exact=True).click()
    studio = page.get_by_role('region', name='封面排版工作台', exact=True)
    await studio.get_by_label('封面标题', exact=True).fill('阳台上的四季'+chr(10)+'把观察写成故事')
    await studio.get_by_label('封面副标题', exact=True).fill('真实记录 · 慢慢生长')
    await studio.get_by_label('封面字体', exact=True).select_option('sans')
    await studio.get_by_label('封面文件格式', exact=True).select_option('jpeg')
    await studio.get_by_role('button', name='预览封面排版', exact=True).click()
    image = studio.get_by_alt_text('封面排版预览', exact=True)
    await expect(image).to_be_visible()
    assert await image.evaluate('async img=>{await img.decode();return img.naturalWidth===1200&&img.naturalHeight===630}')
    # Editing invalidates the old preview and its save button.
    await studio.get_by_label('文字位置', exact=True).select_option('center')
    await expect(studio.get_by_role('button', name='保存为新封面（不覆盖原图）')).to_have_count(0)
    await studio.get_by_role('button', name='预览封面排版', exact=True).click()
    await expect(image).to_be_visible()
    await page.screenshot(path=str(tmp_path/'covers-desktop.png'), full_page=True)
    await page.set_viewport_size({'width': 390, 'height': 844})
    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    await page.screenshot(path=str(tmp_path/'covers-mobile.png'), full_page=True)
    async def lose_ack(route):
        response = await route.fetch()
        assert response.status == 201
        await route.abort()
    path = '**/api/v1/images/covers/'+parent['id']+'/save'
    await page.route(path, lose_ack)
    await studio.get_by_role('button', name='保存为新封面（不覆盖原图）').click()
    await expect(studio.get_by_role('button', name='查询或重试封面保存')).to_be_enabled()
    await page.unroute(path, lose_ack)
    await page.reload()
    await page.get_by_text('封面文字排版（本地）', exact=True).click()
    await studio.get_by_role('button', name='查询或重试封面保存').click()
    saved = page.get_by_role('region', name='已保存封面', exact=True)
    await expect(saved.get_by_role('heading', name='已保存独立封面素材')).to_be_visible()
    response = await page.request.get(origin+'/api/v1/images/assets')
    assets = (await response.json())['data']
    assert len(assets) == 2
    child = next(a for a in assets if a['id'] != parent['id'])
    assert child['adopted_at'] is None
    original = await page.request.get(origin+'/api/v1/images/assets/'+parent['id']+'/file')
    assert await original.body() == background()
    async with page.expect_download() as downloading:
        await saved.get_by_role('link', name='下载封面', exact=True).click()
    target = tmp_path/'saved-cover.jpeg'
    await (await downloading.value).save_as(target)
    assert hashlib.sha256(target.read_bytes()).hexdigest() == child['sha256']
    await saved.get_by_role('button', name='人工采纳此封面').click()
    await expect(saved.get_by_role('button', name='封面已采纳')).to_be_disabled()
    doc = await send('writing/documents', {'title': '阳台上的四季'})
    await send('writing/documents/'+doc['id'], {'base_version': 1, 'title': doc['title'], 'body_markdown': '记录植物生长，配图仅为排版示意，不作为实地照片。'*40}, 'PUT')
    await page.goto(origin+'/admin/writing/editor?id='+doc['id'])
    await page.get_by_text('文章配图 ·', exact=False).click()
    await page.get_by_label('选择素材').select_option(child['id'])
    await page.get_by_label('使用位置').select_option('cover')
    page.once('dialog', lambda d: d.accept())
    await page.get_by_role('button', name='插入或设置图片').click()
    await expect(page.get_by_text('v3', exact=True)).to_be_visible()
    platform = await send('platform/drafts', {'request_id': str(uuid4()), 'document_id': doc['id'], 'version': 3, 'platform': 'wechat'})
    await page.goto(origin+'/admin/platform?draft='+platform['id'])
    await page.get_by_role('button', name='导出与发布', exact=True).click()
    await page.get_by_role('button', name='送审', exact=True).click()
    await page.get_by_role('button', name='确认审核通过', exact=True).click()
    async with page.expect_download() as downloading:
        await page.get_by_role('button', name='下载 ZIP', exact=True).click()
    archive = tmp_path/'cover-platform.zip'
    await (await downloading.value).save_as(archive)
    with zipfile.ZipFile(io.BytesIO(archive.read_bytes())) as z:
        images = [name for name in z.namelist() if name.startswith('images/')]
        assert len(images) == 1 and z.read(images[0]) == target.read_bytes()
        assert images[0] in z.read('article.html').decode('utf-8')
