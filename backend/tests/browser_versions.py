"""Manual article edits, real database and Chrome; no generated content or model calls."""
import re
import asyncio
import json
import httpx
from playwright.async_api import expect


async def check_versions(page, app, tmp_path, origin, monkeypatch):
    def forbidden(req):
        raise AssertionError('Manual version tools must not call a model')
    app.state.ai.transport = httpx.MockTransport(forbidden)
    csrf = (await (await page.request.get(origin+'/api/v1/auth/csrf')).json())['data']['token']
    headers = {'X-CSRF-Token': csrf}
    async def choose(button, accept):
        handled = asyncio.get_running_loop().create_future()
        async def answer(dialog):
            try:
                await (dialog.accept() if accept else dialog.dismiss())
                handled.set_result(None)
            except Exception as exc:
                handled.set_exception(exc)
        page.once('dialog', answer)
        await button.click()
        await asyncio.wait_for(handled, 10)
    async def send(path, data, method='POST'):
        r = await page.request.fetch(origin+'/api/v1/writing/'+path, method=method, headers=headers, data=data)
        assert r.ok, await r.text()
        return (await r.json())['data']
    doc = await send('documents', {'title': '手工编辑验收'})
    path = 'documents/'+doc['id']
    first = '开头保持不变\n旧段落：记录今天的观察。\n分隔段保持不变\n旧结尾：下次补充。'
    second = '开头保持不变\n新段落：增加我的说明。\n分隔段保持不变\n新结尾：保留最新编辑。'
    merged = '开头保持不变\n旧段落：记录今天的观察。\n分隔段保持不变\n新结尾：保留最新编辑。'
    await send(path, {'base_version': 1, 'title': '历史标题', 'body_markdown': first, 'summary': '历史摘要', 'tags': ['观察']}, 'PUT')
    await page.set_viewport_size({'width': 1280, 'height': 900})
    await page.goto(origin+'/admin/writing/editor?id='+doc['id'])
    body = page.get_by_label('Markdown 正文', exact=True)
    await body.fill(second)
    await page.get_by_label('文章标题', exact=True).fill('当前标题')
    await expect(page.get_by_text('v3', exact=True)).to_be_visible()
    await page.get_by_role('button', name=re.compile('^v2 ·')).click()
    await page.get_by_role('button', name='与当前版本对照并选择恢复').click()
    panel = page.get_by_role('region', name='文章版本对照', exact=True)
    blocks = panel.get_by_role('checkbox', name='恢复此块为历史内容', exact=True)
    await expect(blocks).to_have_count(2)
    await blocks.nth(0).check()
    await panel.get_by_role('button', name=re.compile('^预览选择性恢复')).click()
    preview = page.get_by_role('region', name='选择性恢复预览', exact=True)
    await expect(preview.locator('pre')).to_have_text(merged)
    assert (await (await page.request.get(origin+'/api/v1/writing/'+path)).json())['data']['current_version'] == 3
    await page.screenshot(path=str(tmp_path/'versions-desktop.png'), full_page=True)
    await page.set_viewport_size({'width': 390, 'height': 844})
    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    await page.screenshot(path=str(tmp_path/'versions-mobile.png'), full_page=True)
    await choose(preview.get_by_role('button', name='应用选择并保存新版本'), True)
    await expect(page.get_by_text('v4', exact=True)).to_be_visible()
    await expect(body).to_have_value(merged)
    await expect(page.get_by_label('文章标题', exact=True)).to_have_value('当前标题')
    async with page.expect_download() as dl:
        await page.get_by_role('button', name='导出 Markdown', exact=True).click()
    exported = tmp_path/'merged.md'
    await (await dl.value).save_as(exported)
    assert exported.read_text('utf-8') == '# 当前标题\n\n'+merged
    # A server edit after the preview must not be overwritten by applying that preview.
    await page.get_by_role('button', name=re.compile('^v2 ·')).click()
    await page.get_by_role('button', name='与当前版本对照并选择恢复').click()
    await panel.get_by_role('checkbox', name='恢复历史标题').check()
    await panel.get_by_role('button', name=re.compile('^预览选择性恢复')).click()
    await send(path, {'base_version': 4, 'title': '另一页面的标题', 'body_markdown': '服务器新正文', 'summary': '不能被悄悄覆盖'}, 'PUT')
    await choose(preview.get_by_role('button', name='应用选择并保存新版本'), True)
    await expect(page.get_by_text('未同步，请重试或刷新后恢复本地稿', exact=False)).to_be_visible()
    await page.get_by_role('button', name='保留本地副本并读取服务器稿对照').click()
    recovery = page.get_by_role('region', name='未同步的文章稿', exact=True)
    await expect(body).to_be_disabled()
    await expect(recovery.get_by_text('服务器版本已变化', exact=False)).to_be_visible()
    await recovery.get_by_text('对照本地正文与服务器稿', exact=True).click()
    await expect(recovery.get_by_text('服务器新正文', exact=True)).to_be_visible()
    key = 'bt-writing:'+doc['id']
    original = await page.evaluate('(k)=>localStorage.getItem(k)', key)
    assert '历史标题' in original and merged == json.loads(original)['body_markdown']
    async with page.expect_download() as dl:
        await recovery.get_by_role('button', name='下载本地恢复副本').click()
    backup = tmp_path/'recovery.json'
    await (await dl.value).save_as(backup)
    assert backup.read_text('utf-8') == original
    await choose(recovery.get_by_role('button', name='恢复本地稿', exact=True), False)
    await expect(recovery.get_by_role('button', name='恢复本地稿', exact=True)).to_be_enabled()
    assert await page.evaluate('(k)=>localStorage.getItem(k)', key) == original
    # Re-check the server at recovery time. A newly changed server requires another review.
    await send(path, {'base_version': 5, 'title': '再次更新的标题', 'body_markdown': '再次更新的服务器正文'}, 'PUT')
    await recovery.get_by_role('button', name='恢复本地稿', exact=True).click()
    await expect(page.get_by_text('服务器又有更新，请重新对照后再次恢复本地稿', exact=False)).to_be_visible()
    assert await page.evaluate('(k)=>localStorage.getItem(k)', key) == original
    await choose(recovery.get_by_role('button', name='恢复本地稿', exact=True), True)
    await expect(page.get_by_text('v7', exact=True)).to_be_visible()
    await expect(body).to_have_value(merged)
    assert await page.evaluate('(k)=>localStorage.getItem(k)', key) is None
    # Invalid JSON must remain downloadable, keep editing locked, and never auto-save.
    await page.evaluate('([k,v])=>localStorage.setItem(k,v)', [key, '{damaged-copy'])
    await page.reload()
    await expect(recovery.get_by_role('button', name='恢复本地稿')).to_be_disabled()
    await expect(body).to_be_disabled()
    await expect(page.get_by_role('button', name='保存', exact=True)).to_be_disabled()
    assert await page.evaluate('(k)=>localStorage.getItem(k)', key) == '{damaged-copy'
    await choose(recovery.get_by_role('button', name='保留服务器稿'), False)
    await expect(recovery.get_by_role('button', name='保留服务器稿')).to_be_enabled()
    assert await page.evaluate('(k)=>localStorage.getItem(k)', key) == '{damaged-copy'
    await choose(recovery.get_by_role('button', name='保留服务器稿'), True)
    await expect(body).to_be_enabled()
    assert await page.evaluate('(k)=>localStorage.getItem(k)', key) is None
    assert (await (await page.request.get(origin+'/api/v1/writing/'+path)).json())['data']['current_version'] == 7
    # Typing during a slow successful save must carry the newer edit into another revision.
    await page.get_by_role('button', name=re.compile('^v2 ·')).click()
    started, release = asyncio.Event(), asyncio.Event()
    async def slow_save(route):
        if route.request.method != 'PUT':
            await route.continue_()
            return
        response = await route.fetch()
        assert response.status == 200
        started.set()
        await release.wait()
        await route.fulfill(response=response)
    endpoint = '**/api/v1/writing/documents/'+doc['id']
    await page.route(endpoint, slow_save)
    await body.fill('第一笔手工编辑')
    await asyncio.wait_for(started.wait(), 10)
    await expect(page.get_by_role('button', name='恢复此版本', exact=True)).to_be_disabled()
    await body.fill('保存进行中输入的第二笔编辑')
    release.set()
    await expect(page.get_by_text('v9', exact=True)).to_be_visible()
    await expect(body).to_have_value('保存进行中输入的第二笔编辑')
    await page.unroute(endpoint, slow_save)
    assert await page.evaluate('(k)=>localStorage.getItem(k)', key) is None
    # The server commits but its acknowledgement is lost. Recovery of identical data is a no-op.
    async def lose_ack(route):
        if route.request.method != 'PUT':
            await route.continue_()
            return
        response = await route.fetch()
        assert response.status == 200
        await route.abort()
    await page.route(endpoint, lose_ack)
    await body.fill('确认响应丢失时仍保留的手工正文')
    await expect(page.get_by_text('未同步，请重试或刷新后恢复本地稿', exact=False)).to_be_visible()
    await page.unroute(endpoint, lose_ack)
    await page.reload()
    await expect(recovery).to_be_visible()
    await expect(body).to_be_disabled()
    await choose(recovery.get_by_role('button', name='恢复本地稿', exact=True), True)
    await expect(page.get_by_text('已保存 ·', exact=False)).to_be_visible()
    assert await page.evaluate('(k)=>localStorage.getItem(k)', key) is None
    result = (await (await page.request.get(origin+'/api/v1/writing/'+path)).json())['data']
    assert result['current_version'] == 10 and result['body_markdown'] == '确认响应丢失时仍保留的手工正文'
    assert (await (await page.request.get(origin+'/api/v1/writing/runs')).json())['data'] == []
