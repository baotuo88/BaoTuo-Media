"""Opt in with BT_TEST_CHROME, Playwright installed, and a freshly built frontend/dist."""
import os
import json
import asyncio
import re
import secrets
import socket
import threading
import time

import pytest
import uvicorn
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, update

from app.core.config import Settings
from app.db.session import Database
from app.main import create_app
from app.models import AdminSession
from app.services.auth import create_admin
from conftest import BACKEND


async def configure_browser_writing(page, app, origin, monkeypatch):
    import httpx
    from playwright.async_api import expect
    from test_providers import BASE
    await page.get_by_role('link', name='AI 选题', exact=True).click()
    await expect(page.get_by_role('button', name='开始真实生成')).to_be_disabled()
    await expect(page.get_by_label('生成方式')).to_have_count(0)
    monkeypatch.setenv('APP_SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setenv('AI_ALLOWED_BASE_URLS', BASE)
    token = (await (await page.request.get(origin+'/api/v1/auth/csrf')).json())['data']['token']
    headers = {'X-CSRF-Token':token}
    response = await page.request.post(origin+'/api/v1/providers', headers=headers, data={
        'name':'Controlled browser writing', 'base_url':BASE, 'api_key':'controlled-only'})
    assert response.ok
    provider = (await response.json())['data']['id']
    response = await page.request.post(origin+'/api/v1/providers/'+provider+'/models', headers=headers,
                                     data={'name':'controlled-text','model_type':'text','is_default':True})
    assert response.ok
    def upstream(req):
        prompt = json.loads(req.content)['messages'][0]['content']
        text = json.dumps([{'title':'阳台种植指南','summary':'园艺选题'}], ensure_ascii=False) if 'JSON 数组' in prompt else '## 园艺大纲\n\n选择容器，安排日常养护。'
        return httpx.Response(200,json={'choices':[{'message':{'content':text}}], 'usage':{'prompt_tokens':12,'completion_tokens':8}})
    app.state.ai.transport = httpx.MockTransport(upstream)
    await page.reload()


async def check_live_writing(page, app, tmp_path, origin, monkeypatch):
    """Real browser + real queue + controlled provider; lost ACK must not bill twice."""
    import httpx
    from playwright.async_api import expect
    from test_providers import BASE
    monkeypatch.setenv('APP_SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setenv('AI_ALLOWED_BASE_URLS', BASE)
    csrf = (await (await page.request.get(origin+'/api/v1/auth/csrf')).json())['data']['token']
    headers = {'X-CSRF-Token':csrf}
    async def post(path, data):
        response = await page.request.post(origin+'/api/v1/'+path, headers=headers, data=data)
        assert response.ok, await response.text()
        return (await response.json())['data']
    provider = await post('providers', {'name':'Browser controlled provider','base_url':BASE,'api_key':'browser-test-key'})
    model = await post('providers/'+provider['id']+'/models', {'name':'browser-writer','model_type':'text','is_default':True})
    doc = await post('writing/documents', {'title':'阳台种植实用指南'})
    calls = []
    outline = '## 一、选择容器\n\n## 二、日常养护'
    article = '## 开始你的阳台种植\n\n选择有排水孔的容器，根据实际光照安排养护。'
    async def upstream(req):
        body = json.loads(req.content)
        calls.append(body)
        await asyncio.sleep(.5)
        return httpx.Response(200,json={'choices':[{'message':{'content':outline if len(calls)==1 else article}}],
                                       'usage':{'prompt_tokens':21,'completion_tokens':15}})
    app.state.ai.transport = httpx.MockTransport(upstream)
    await page.set_viewport_size({'width':1280,'height':900})
    await page.goto(origin+'/admin/writing/editor?id='+doc['id'])
    await page.get_by_text('AI 编辑与创作',exact=False).click()
    await page.get_by_role('combobox', name=re.compile('^文本模型')).select_option(model['id'])
    # Server accepts the job, but the browser loses the response.
    async def lose_ack(route):
        response = await route.fetch()
        assert response.status==202
        await route.abort()
    await page.route('**/api/v1/writing/jobs',lose_ack)
    await page.get_by_role('button',name='开始真实生成').click()
    retry = page.get_by_role('button',name='查询或重试原请求')
    await expect(retry).to_be_enabled()
    await page.unroute('**/api/v1/writing/jobs',lose_ack)
    await retry.click()
    result = page.get_by_role('region',name='生成结果')
    await expect(result.locator('pre')).to_have_text(outline)
    assert len(calls)==1
    await page.reload()
    await page.get_by_text('AI 编辑与创作',exact=False).click()
    await expect(result.locator('pre')).to_have_text(outline)
    await page.get_by_role('button',name='以此大纲准备正文').click()
    await expect(page.get_by_label('创作任务')).to_have_value('long')
    await page.get_by_role('button',name='开始真实生成').click()
    await expect(result.locator('pre')).to_have_text(article)
    assert len(calls)==2 and outline in calls[1]['messages'][0]['content']
    body = page.get_by_label('Markdown 正文')
    await expect(body).to_have_value('')
    await page.get_by_role('button',name='采纳建议').click()
    await expect(body).to_have_value(article)
    await expect(page.get_by_text('v2',exact=True)).to_be_visible()
    edited = article+'\n\n人工补充：每周观察植株状态。'
    await body.fill(edited)
    await expect(page.get_by_text('v3',exact=True)).to_be_visible()
    async with page.expect_download() as download:
        await page.get_by_role('button',name='导出 Markdown').click()
    exported = tmp_path/'live-writing.md'
    await (await download.value).save_as(exported)
    assert exported.read_text('utf-8')=='# '+doc['title']+'\n\n'+edited
    await page.reload()
    await expect(body).to_have_value(edited)
    await page.get_by_text('AI 编辑与创作',exact=False).click()
    await page.screenshot(path=str(tmp_path/'live-writing-desktop.png'),full_page=True)
    await page.set_viewport_size({'width':390,'height':844})
    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    await page.screenshot(path=str(tmp_path/'live-writing-mobile.png'),full_page=True)


async def check_platform_recovery(page, tmp_path):
    """A failed save must survive refresh and edits until explicitly resolved."""
    from playwright.async_api import expect
    from urllib.parse import parse_qs, urlsplit
    location = urlsplit(page.url)
    origin = f'{location.scheme}://{location.netloc}'
    draft_id = parse_qs(location.query)['draft'][0]
    endpoint = origin + '/api/v1/platform/drafts/' + draft_id
    key = 'bt-platform:' + draft_id
    pattern = '**/api/v1/platform/drafts/*'
    body = page.get_by_label('平台稿 Markdown 正文')
    recovery = page.get_by_role('region', name='未同步的平台稿')

    async def cached():
        return await page.evaluate('(key) => sessionStorage.getItem(key)', key)

    async def choose(button, accept):
        answered = asyncio.get_running_loop().create_future()

        async def answer(dialog):
            try:
                await (dialog.accept() if accept else dialog.dismiss())
                answered.set_result(None)
            except Exception as exc:
                answered.set_exception(exc)

        page.once('dialog', answer)
        await page.get_by_role('button', name=button).click()
        await asyncio.wait_for(answered, 5)

    async def failed_save(text):
        await page.route(pattern, lambda r: r.abort() if r.request.method == 'PUT' else r.continue_())
        await body.fill(text)
        await expect(page.get_by_role('alert')).to_be_visible()
        await expect(body).to_be_enabled()
        await page.unroute(pattern)
        return await cached()

    original = await failed_save('平台稿断网未同步正文')
    await page.reload()
    await expect(recovery).to_be_visible()
    await expect(page.get_by_label('平台稿标题', exact=True)).to_be_disabled()
    await expect(body).to_be_disabled()
    await expect(page.get_by_role('button', name='图片', exact=True)).to_be_disabled()
    assert await cached() == original
    async with page.expect_download() as download:
        await page.get_by_role('button', name='下载本地副本').click()
    exported = tmp_path / 'platform-recovery.json'
    await (await download.value).save_as(exported)
    assert json.loads(exported.read_text('utf-8')) == json.loads(original)
    await expect(body).to_be_disabled()
    assert await cached() == original
    await choose('恢复未同步编辑', False)
    await expect(body).to_be_disabled()
    assert await cached() == original
    await choose('恢复未同步编辑', True)
    await expect(page.get_by_text('平台稿已保存', exact=True)).to_be_visible()
    assert await cached() is None
    await page.reload()
    await expect(body).to_have_value('平台稿断网未同步正文')

    original = await failed_save('版本冲突前的未同步正文')
    server = (await (await page.request.get(endpoint)).json())['data']
    csrf = (await (await page.request.get(origin + '/api/v1/auth/csrf')).json())['data']['token']
    response = await page.request.put(endpoint, headers={'X-CSRF-Token': csrf}, data={
        'base_version': server['adaptation_version'], 'title': '服务器另外保存的标题',
        'body': '服务器另外保存的正文', 'summary': '', 'tags': [], 'hashtags': [],
    })
    assert response.ok
    newer = (await response.json())['data']
    await page.reload()
    await expect(recovery.get_by_text('服务器版本已变化', exact=False)).to_be_visible()
    await expect(body).to_be_disabled()
    assert await cached() == original
    await recovery.get_by_text('对照未同步内容与服务器稿', exact=True).click()
    await expect(recovery.get_by_text('版本冲突前的未同步正文', exact=False)).to_be_visible()
    await expect(recovery.get_by_text('服务器另外保存的正文', exact=False)).to_be_visible()
    await choose('恢复未同步编辑', True)
    await expect(page.get_by_text('平台稿已保存', exact=True)).to_be_visible()
    restored = (await (await page.request.get(endpoint)).json())['data']
    assert restored['body'] == '版本冲突前的未同步正文'
    assert restored['adaptation_version'] == newer['adaptation_version'] + 1
    assert await cached() is None

    original = await failed_save('仅在明确丢弃后删除的副本')
    await page.reload()
    await expect(recovery).to_be_visible()
    await choose('丢弃本地副本，保留服务器稿', False)
    assert await cached() == original
    await choose('丢弃本地副本，保留服务器稿', True)
    await expect(recovery).to_have_count(0)
    await expect(body).to_have_value(restored['body'])
    await expect(body).to_be_enabled()
    assert await cached() is None

    # Invalid storage contents must also be protected, without crashing rendering.
    await page.evaluate('([key, raw]) => sessionStorage.setItem(key, raw)', [key, '{invalid-copy'])
    await page.reload()
    await expect(recovery.get_by_text('本地副本格式无法读取', exact=False)).to_be_visible()
    await expect(page.get_by_role('button', name='恢复未同步编辑')).to_be_disabled()
    await expect(body).to_be_disabled()
    assert await cached() == '{invalid-copy'
    await choose('丢弃本地副本，保留服务器稿', True)
    await expect(body).to_be_enabled()
    await body.fill('本地独立平台稿')
    await expect(page.get_by_text('平台稿已保存', exact=True)).to_be_visible()


@pytest.mark.skipif(not os.getenv('BT_TEST_CHROME'), reason='Opt-in real Chrome UI verification')
@pytest.mark.parametrize('managed', [False, True])
async def test_auth_ui(migrated_url,tmp_path,monkeypatch,managed):
    monkeypatch.setenv('MEDIA_ROOT',str(tmp_path/'media'))
    from playwright.async_api import async_playwright, expect
    dist = BACKEND.parent / 'frontend/dist'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        origin = f'http://127.0.0.1:{sock.getsockname()[1]}'
        settings = Settings(database_url=migrated_url, public_origin=origin)
        app = create_app(settings)
        app.mount('/assets', StaticFiles(directory=dist / 'assets'))

        @app.get('/{path:path}')
        async def spa(path: str):
            return FileResponse(dist / 'index.html')

        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        db = Database(settings)
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            password = secrets.token_urlsafe(24)
            if managed:
                code=secrets.token_hex(32)
                secret=tmp_path/'install_code';secret.write_text(code);secret.chmod(0o400)
                monkeypatch.setenv('BT_MANAGED_SECRETS',str(tmp_path))
            else:
                async with db.sessions() as s:
                    await create_admin(s, 'browser-admin', password)
            async with async_playwright() as p:
                browser = await p.chromium.launch(executable_path=os.environ['BT_TEST_CHROME'], headless=True)
                page = await browser.new_page(viewport={'width': 390, 'height': 844})
                await page.goto(origin + '/admin')
                if managed:
                    await expect(page).to_have_url(origin+'/setup')
                    await page.get_by_label('安装码',exact=True).fill(code)
                    await page.get_by_label('管理员账号',exact=True).fill('browser-admin')
                    await page.get_by_label('管理员密码',exact=True).fill(password)
                    await page.get_by_label('确认密码',exact=True).fill(password)
                    await page.get_by_role('button',name='创建管理员',exact=True).click()
                await expect(page).to_have_url(origin + '/login')
                await page.get_by_label('管理员账号').fill('browser-admin')
                await page.get_by_label('密码').fill('invalid')
                await page.get_by_role('button', name='登录').click()
                await expect(page.get_by_role('alert')).to_have_text('账号或密码不正确。')
                for action in ('logout', 'expire'):
                    await page.get_by_label('管理员账号').fill('browser-admin')
                    await page.get_by_label('密码').fill(password)
                    await page.get_by_role('button', name='登录').click()
                    await expect(page).to_have_url(origin + '/admin')
                    await page.reload()
                    await expect(page.get_by_text('browser-admin')).to_be_visible()
                    if action == 'logout':
                        await page.get_by_role('link',name='系统设置',exact=True).click()
                        await page.get_by_label('容量预警百分比').fill('75')
                        await page.get_by_role('button',name='保存系统设置').click()
                        await expect(page.get_by_text('设置已保存，将用于后续请求和任务；无需重启。')).to_be_visible()
                        await page.reload()
                        await expect(page.get_by_label('容量预警百分比')).to_have_value('75')
                        await page.get_by_role('button',name='查看历史模拟数据清单').click()
                        report = page.get_by_role('region',name='历史模拟数据清单')
                        await expect(report.get_by_text('本页没有匹配数据。')).to_be_visible()
                        await report.get_by_label('清单类别').select_option('assets')
                        await expect(report.get_by_text('本页没有匹配数据。')).to_be_visible()
                        async with page.expect_download() as inventory_download:
                            await report.get_by_role('button',name='下载本页清单 JSON').click()
                        report_path = tmp_path/'simulation-inventory.json'
                        await (await inventory_download.value).save_as(report_path)
                        assert json.loads(report_path.read_text('utf-8'))['read_only']
                        await page.get_by_role('link',name='管理首页').click()
                        assert await page.evaluate("async()=> (await fetch('/api/v1/auth/logout',{method:'POST'})).status") == 403
                        await page.get_by_role('link',name='图片与素材中心').click()
                        await expect(page.get_by_role('button',name='提交 Mock 任务')).to_have_count(0)
                        await page.get_by_role('link',name='AI 生图',exact=True).click()
                        await expect(page.get_by_role('heading',name='真实 AI 图片生成')).to_be_visible()
                        await page.get_by_role('link',name='打开素材库并上传图片').click()
                        from PIL import Image
                        image_path = tmp_path/'browser-upload.png'
                        Image.new('RGB',(256,256),'navy').save(image_path)
                        await page.get_by_label('上传图片').set_input_files(str(image_path))
                        await page.get_by_alt_text('browser-upload.png').click()
                        sample=page.locator('img.asset-full'); await expect(sample).to_be_visible()
                        assert await sample.evaluate('async img=>{await img.decode();return img.naturalWidth>0 && img.naturalHeight>0}')
                        await page.get_by_role('button',name='人工采纳').click()
                        await expect(page.get_by_text('采纳于',exact=False)).to_be_visible()
                        await page.get_by_role('link',name='管理首页').click()
                        await page.get_by_role('link', name='创作工作台').click()
                        await configure_browser_writing(page, app, origin, monkeypatch)
                        await page.get_by_role('link',name='标题工厂').click()
                        await page.get_by_label('主题',exact=True).fill('阳台种植')
                        await page.get_by_role('button',name='开始真实生成').click()
                        await expect(page.get_by_role('button',name='收藏').first).to_be_visible()
                        await page.get_by_role('link', name='AI 选题').click()
                        await page.get_by_label('主题',exact=True).fill('周末园艺')
                        await page.get_by_role('button',name='开始真实生成').click()
                        await page.get_by_role('button',name='创建文章').first.click()
                        await page.get_by_label('Markdown 正文').fill('## 我的草稿\n\n保留人工正文')
                        await expect(page.get_by_text('v2',exact=True)).to_be_visible()
                        await page.reload()
                        await expect(page.get_by_label('Markdown 正文')).to_have_value('## 我的草稿\n\n保留人工正文')
                        await page.get_by_role('button',name='Markdown 预览').click()
                        await expect(page.get_by_role('heading',name='我的草稿')).to_be_visible()
                        await page.get_by_role('button',name='返回编辑').click()
                        await page.route('**/api/v1/writing/documents/*',lambda r: r.abort() if r.request.method=='PUT' else r.continue_())
                        await page.get_by_label('Markdown 正文').fill('故障恢复样稿')
                        await expect(page.get_by_text('未同步，请重试或刷新后恢复本地稿',exact=False)).to_be_visible()
                        await page.unroute('**/api/v1/writing/documents/*')
                        await page.reload()
                        page.once('dialog',lambda dialog:dialog.accept())
                        await page.get_by_role('button',name='恢复本地稿').click()
                        await expect(page.get_by_text('v3',exact=True)).to_be_visible()
                        await expect(page.get_by_label('Markdown 正文')).to_have_value('故障恢复样稿')
                        source_url=page.url
                        await page.get_by_text('AI 编辑与创作',exact=False).click()
                        await page.get_by_role('button',name='开始真实生成').click()
                        await expect(page.get_by_role('button',name='采纳建议')).to_be_visible()
                        await expect(page.get_by_label('Markdown 正文')).to_have_value('故障恢复样稿')
                        await page.get_by_role('button',name=re.compile('^v2 ·')).click()
                        page.once('dialog',lambda dialog:dialog.accept())
                        await page.get_by_role('button',name='恢复此版本').click()
                        await expect(page.get_by_text('v4',exact=True)).to_be_visible()
                        await expect(page.get_by_label('Markdown 正文')).to_have_value('## 我的草稿\n\n保留人工正文')
                        await page.get_by_text('文章配图 · 0').click()
                        selector=page.get_by_label('选择素材'); await selector.select_option(index=1)
                        asset_id=await selector.input_value()
                        await page.get_by_label('使用位置').select_option('cover')
                        page.once('dialog',lambda dialog:dialog.accept())
                        await page.get_by_role('button',name='插入或设置图片').click()
                        await expect(page.get_by_text('v5',exact=True)).to_be_visible()
                        page.once('dialog',lambda dialog:dialog.accept())
                        await page.get_by_title('取消关联').click()
                        await expect(page.get_by_text('v6',exact=True)).to_be_visible()
                        result=await page.evaluate('''async id=>{const token=(await (await fetch('/api/v1/auth/csrf')).json()).data.token;
                            const r=await fetch('/api/v1/images/assets/delete',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':token},body:JSON.stringify({ids:[id]})});return [r.status,(await r.json()).error.code]}''',asset_id)
                        assert result==[409,'asset_referenced']
                        await page.get_by_role('link',name='管理首页').click()
                        await page.get_by_role('link',name='多平台内容中心').click()
                        await page.set_viewport_size({'width':1280,'height':900})
                        await page.get_by_label('源文章',exact=True).select_option(index=1)
                        await page.get_by_label('固定源文版本').select_option('5')
                        center_url=page.url
                        await page.get_by_label('目标平台').select_option('wechat')
                        await page.get_by_role('button',name='创建独立平台稿').click()
                        await expect(page.get_by_role('heading',name='真实 AI 平台改写',exact=True)).to_be_visible()
                        await expect(page.get_by_label('平台稿标题')).not_to_be_empty()
                        await page.get_by_role('button',name='预览与检查').click()
                        await expect(page.get_by_text('本地模拟预览，不代表平台最终发布效果。')).to_be_visible()
                        await expect(page.locator('article.platform-preview img')).to_have_attribute('src',re.compile(asset_id))
                        await page.goto(center_url)
                        await page.get_by_label('源文章',exact=True).select_option(index=1)
                        await page.get_by_label('固定源文版本').select_option('3')
                        await page.get_by_label('目标平台').select_option('xiaohongshu')
                        await page.get_by_role('button',name='创建独立平台稿').click()
                        await expect(page.get_by_role('heading',name='真实 AI 平台改写',exact=True)).to_be_visible()
                        await expect(page.get_by_label('平台稿标题')).not_to_be_empty()
                        await page.get_by_label('平台稿 Markdown 正文').fill('本地独立平台稿')
                        await expect(page.get_by_text('平台稿已保存',exact=True)).to_be_visible()
                        await page.reload()
                        await expect(page.get_by_label('平台稿 Markdown 正文')).to_have_value('本地独立平台稿')
                        await check_platform_recovery(page, tmp_path)
                        await page.get_by_role('button',name='图片',exact=True).click()
                        await page.get_by_label('已采纳素材').select_option(index=1)
                        await page.get_by_role('button',name='插入图片').click()
                        await page.get_by_label('图片说明').fill('浏览器图片')
                        await page.get_by_role('button',name='确认图片安排').click()
                        await page.get_by_text('创建独立裁切图',exact=True).click()
                        await page.get_by_label('输出宽度').fill('96')
                        await page.get_by_label('输出高度').fill('64')
                        async with page.expect_response(lambda r:r.url.endswith('/crop') and r.request.method=='POST') as cropped:
                            await page.get_by_role('button',name='确认居中裁切并用于本稿').click()
                        assert (await cropped.value).ok
                        await page.get_by_role('button',name='预览与检查').click()
                        await expect(page.get_by_text('本地模拟预览，不代表平台最终发布效果。')).to_be_visible()
                        preview_img=page.get_by_alt_text('浏览器图片'); await expect(preview_img).to_be_visible()
                        assert await preview_img.evaluate('async img=>{await img.decode();return img.naturalWidth===96 && img.naturalHeight===64}')
                        await page.get_by_role('button',name='导出与发布').click()
                        await expect(page.get_by_role('button',name='登记发布结果')).to_be_disabled()
                        await page.get_by_role('button',name='送审').click()
                        await page.get_by_role('button',name='确认审核通过').click()
                        async with page.expect_download() as dl: await page.get_by_role('button',name='下载 ZIP').click()
                        assert (await dl.value).suggested_filename.endswith('.zip')
                        await expect(page.get_by_role('button',name='登记发布结果')).to_be_disabled()
                        entry=page.get_by_role('link',name='打开平台入口'); assert await entry.get_attribute('target')=='_blank'
                        await expect(entry).to_have_attribute('href','https://creator.xiaohongshu.com/')
                        await page.get_by_role('link',name='管理首页').click()
                        await page.get_by_role('link',name='审核与发布管理中心').click()
                        await page.locator('article.candidate a').first.click()
                        await expect(page.get_by_role('heading',name='审核历史')).to_be_visible()
                        await page.get_by_label('审核意见').fill('本机浏览器验收')
                        await page.get_by_role('button',name='退回编辑').click()
                        await expect(page.get_by_role('button',name='提交审核')).to_be_visible()
                        review_url=page.url
                        await page.get_by_role('link',name='打开平台稿编辑器').click()
                        await page.get_by_label('平台稿 Markdown 正文').fill('人工退回后的独立修订')
                        await expect(page.get_by_text('平台稿已保存',exact=True)).to_be_visible()
                        await page.goto(review_url)
                        await page.get_by_role('button',name='提交审核').click()
                        await page.get_by_role('button',name='开始审核').click()
                        await page.get_by_role('button',name='审核通过',exact=True).click()
                        # Review history can expose a second loading status while
                        # the action notice is updating; target the actual notice.
                        await expect(page.get_by_role('status').filter(
                            has_text='已记录：审核通过')).to_have_text('已记录：审核通过')
                        await page.get_by_role('link',name='人工发布',exact=True).click()
                        await page.locator('article.candidate a').first.click()
                        await page.get_by_role('button',name='创建发布记录').click()
                        save_pub=page.get_by_role('button',name='保存发布登记')
                        await expect(save_pub).to_be_disabled()
                        await page.get_by_label('发布链接').fill('https://example.invalid/browser-fixture')
                        await page.get_by_label('发布时间').fill('2020-10-01T10:00')
                        await page.get_by_label('我已在第三方平台手动发布').check()
                        await page.get_by_label('发布内容对应审核修订').check()
                        await expect(save_pub).to_be_disabled()
                        await page.get_by_label('确认发布平台为').check()
                        await save_pub.click()
                        await page.get_by_text('发布时的正文',exact=True).click()
                        await expect(page.locator('details pre').filter(has_text='人工退回后的独立修订')).to_be_visible()
                        await page.get_by_label('指标数值').fill('120')
                        await page.get_by_label('统计时间').fill('2021-10-01T10:00')
                        await page.get_by_role('button',name='保存人工指标').click()
                        await expect(page.get_by_text('已保存人工观测值')).to_be_visible()
                        await page.get_by_role('link',name='记录与运营').click()
                        await expect(page.get_by_text('阅读量　120')).to_be_visible()
                        await page.goto(source_url)
                        await expect(page.get_by_label('Markdown 正文')).to_have_value('## 我的草稿\n\n保留人工正文')
                        assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                        await page.set_viewport_size({'width':390,'height':844})
                        await page.get_by_role('link',name='管理首页').click()
                        await page.get_by_role('link', name='AI 供应商管理').click()
                        await page.get_by_role('button', name='新增供应商').click()
                        await page.get_by_label('供应商名称').fill('Browser provider')
                        await page.get_by_label('Base URL').fill('https://provider.invalid/v1')
                        await page.get_by_role('button', name='保存供应商').click()
                        await page.get_by_role('button', name='测试连接').click()
                        await expect(page.get_by_role('alert')).to_contain_text('尚未配置 API Key')
                        await page.get_by_role('button', name='新增模型').click()
                        await page.get_by_label('模型名称').fill('demo-text')
                        await page.get_by_label('同类型默认').check()
                        await page.get_by_role('button', name='保存模型').click()
                        await expect(page.get_by_text('demo-text', exact=True)).to_be_visible()
                        await page.get_by_label('筛选模型类型').select_option('image')
                        await expect(page.get_by_text('没有符合条件的模型。')).to_be_visible()
                        assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                        await check_live_writing(page, app, tmp_path, origin, monkeypatch)
                        await page.get_by_role('link', name='管理首页').click()
                        await page.get_by_role('button', name='退出登录').click()
                    else:
                        async with db.sessions.begin() as s:
                            await s.execute(update(AdminSession).values(expires_at=func.now()))
                        await page.reload()
                    await expect(page).to_have_url(origin + '/login')
                    assert await page.evaluate("async()=> (await fetch('/api/v1/auth/me')).status") == 401
                assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                await browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            await db.engine.dispose()
