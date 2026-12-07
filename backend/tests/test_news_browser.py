"""Real Chrome + isolated PostgreSQL; feed bytes are explicitly controlled.

This is UI acceptance, not a public RSS/platform/AI or Ubuntu deployment test.
"""
import asyncio
from contextlib import asynccontextmanager
import os
import secrets
import socket
import threading
from types import SimpleNamespace

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import pytest
import uvicorn

from app.core.config import Settings
from app.db.session import Database
from app.main import create_app
from app.services.auth import create_admin
from conftest import BACKEND
from test_news_worker import MockFetcher

pytestmark = pytest.mark.skipif(not os.getenv('BT_TEST_CHROME'), reason='Opt-in real Chrome UI verification')
FEED = b'''<rss><channel><item><guid>browser-news-1</guid><title>Controlled browser news record</title>
<link>https://publisher.example.org/story/browser-1</link><description>Controlled RSS summary</description>
</item></channel></rss>'''


@asynccontextmanager
async def news_server(url):
    dist = BACKEND.parent / 'frontend/dist'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        origin = 'http://127.0.0.1:' + str(sock.getsockname()[1])
        settings = Settings(database_url=url, public_origin=origin)
        app = create_app(settings)
        app.mount('/assets', StaticFiles(directory=dist / 'assets'))
        loop = None

        @app.middleware('http')
        async def capture_loop(request, call_next):
            nonlocal loop
            loop = asyncio.get_running_loop()
            return await call_next(request)

        @app.get('/{path:path}')
        async def spa(path: str):
            return FileResponse(dist / 'index.html')

        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        db = Database(settings)
        try:
            for _ in range(200):
                if server.started:
                    break
                await asyncio.sleep(.025)
            assert server.started
            password = secrets.token_urlsafe(24)
            async with db.sessions() as session:
                await create_admin(session, 'news-browser-admin', password)
            from playwright.async_api import async_playwright
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(executable_path=os.environ['BT_TEST_CHROME'], headless=True)
                try:
                    page = await browser.new_page(viewport={'width': 1280, 'height': 900})
                    await page.goto(origin + '/admin/news')
                    yield app, page, origin, password, lambda: loop
                finally:
                    await browser.close()
        finally:
            server.should_exit = True
            await asyncio.to_thread(thread.join, 15)
            assert not thread.is_alive()
            await db.engine.dispose()


async def test_news_browser_config_verification_collection_and_history(migrated_url, tmp_path):
    from playwright.async_api import expect
    async with news_server(migrated_url) as (app, page, origin, password, server_loop):
        await page.get_by_label('管理员账号').fill('news-browser-admin')
        await page.get_by_label('密码', exact=True).fill(password)
        await page.get_by_role('button', name='登录', exact=True).click()
        await page.get_by_role('link', name='新闻情报中心', exact=True).click()
        await expect(page.get_by_role('heading', name='新闻情报中心', exact=True)).to_be_visible()
        await expect(page.get_by_text('未接入', exact=True)).to_have_count(9)
        await expect(page.get_by_text('暂无新闻记录。', exact=True)).to_be_visible()
        # Deterministic queue execution, without changing production startup code.
        async def prepare():
            await app.state.news_hotlist_worker.close()
            app.state.news_fetcher = MockFetcher(body=FEED)
            app.state.news_hotlist_worker.fetcher = app.state.news_fetcher
        await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(prepare(), server_loop()))
        await page.get_by_role('link', name='来源管理', exact=True).click()
        await page.get_by_role('button', name='添加来源', exact=True).click()
        form = page.get_by_role('region', name='添加新闻来源')
        await form.get_by_label('来源名称').fill('Browser RSS fixture')
        await form.get_by_label('RSS / Atom 地址').fill('https://feeds.example.org/browser.xml')
        await form.get_by_label('来源条款地址').fill('https://publisher.example.org/terms')
        await form.get_by_label('我已审核来源及平台条款', exact=False).check()
        await form.get_by_role('button', name='创建停用来源', exact=True).click()
        await expect(page.get_by_role('heading', name='Browser RSS fixture', exact=True)).to_be_visible()
        await expect(page.get_by_role('button', name='启用', exact=True)).to_be_disabled()
        assert not app.state.news_fetcher.calls
        await page.get_by_role('button', name='编辑来源', exact=True).click()
        editor = page.get_by_role('region', name='编辑新闻来源')
        await editor.get_by_label('新闻分类').fill('technology')
        await editor.get_by_label('关键词过滤').fill('Controlled\nResearch')
        await editor.get_by_role('button', name='保存来源', exact=True).click()
        await expect(page.get_by_text('关键词：Controlled、Research', exact=False)).to_be_visible()
        await page.get_by_role('button', name='验证接口', exact=True).click()
        await expect(page.get_by_role('button', name='启用', exact=True)).to_be_enabled()
        assert len(app.state.news_fetcher.calls) == 1
        await page.get_by_role('button', name='启用', exact=True).click()
        await expect(page.get_by_role('button', name='立即采集', exact=True)).to_be_enabled()
        await page.get_by_role('button', name='立即采集', exact=True).click()
        await expect(page.get_by_role('button', name='立即采集', exact=True)).to_be_enabled()
        async def execute():
            claim, _ = await app.state.news_hotlist_worker.claim()
            assert claim is not None
            await app.state.news_hotlist_worker.execute(claim)
        await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(execute(), server_loop()))
        assert len(app.state.news_fetcher.calls) == 2
        await page.get_by_role('link', name='新闻资讯', exact=True).click()
        await expect(page.get_by_role('heading', name='Controlled browser news record', exact=True)).to_be_visible()
        await page.get_by_role('button', name='收藏', exact=True).click()
        await expect(page.get_by_role('button', name='已收藏', exact=True)).to_be_visible()
        await page.get_by_label('收藏状态').select_option('true')
        await page.get_by_role('button', name='查询新闻', exact=True).click()
        await expect(page.get_by_role('heading', name='Controlled browser news record', exact=True)).to_be_visible()
        await page.reload()
        await expect(page.get_by_role('button', name='已收藏', exact=True)).to_be_visible()
        assert await page.get_by_role('link', name='打开原文', exact=True).get_attribute('rel') == 'noopener noreferrer'
        # The full-text bytes below are explicit browser fixtures, not public
        # content. Exercise separate permission, queue, saved body and revoke.
        content_text = 'Controlled browser full article for private extraction verification. ' * 4
        class InlineContentFetcher:
            async def fetch(self, url, **kwargs):
                body = ('<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>'
                        '<guid>browser-news-1</guid><title>Controlled browser news record</title>'
                        '<content:encoded>' + content_text + '</content:encoded></item></channel></rss>').encode()
                return SimpleNamespace(status_code=200, body=body, headers={}, final_url=url)
        async def prepare_content():
            await app.state.news_content_worker.close()
            app.state.news_content_worker.fetcher = InlineContentFetcher()
        await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(prepare_content(), server_loop()))
        await page.get_by_role('button', name='正文与提取', exact=True).click()
        panel = page.get_by_role('region', name='新闻正文管理')
        await expect(panel.get_by_role('button', name='提取或重新提取正文')).to_be_disabled()
        await panel.get_by_label('正文授权依据地址').fill('https://publisher.example.org/licence')
        await panel.get_by_label('授权说明', exact=True).fill('Controlled browser permission fixture')
        await panel.get_by_label('我已确认有权采集', exact=False).check()
        await panel.get_by_role('button', name='提取或重新提取正文').click()
        await expect(panel.get_by_text('排队中', exact=False)).to_be_visible()
        async def execute_content():
            claim = await app.state.news_content_worker.claim()
            assert claim is not None
            await app.state.news_content_worker.execute(claim)
        await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(execute_content(), server_loop()))
        await expect(panel.locator('pre')).to_contain_text('Controlled browser full article')
        await page.set_viewport_size({'width': 390, 'height': 844})
        assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        await page.screenshot(path=str(tmp_path / 'news-content-mobile.png'), full_page=True)
        await page.set_viewport_size({'width': 1280, 'height': 900})
        await panel.get_by_role('button', name='清除正文并撤回授权').click()
        await expect(panel.locator('pre')).to_have_count(0)
        await expect(panel.get_by_text('正文状态：未提取', exact=False)).to_be_visible()
        await panel.get_by_role('button', name='关闭正文', exact=True).click()
        await page.get_by_role('link', name='采集任务', exact=True).click()
        await expect(page.get_by_role('heading', name='新闻采集 · 成功', exact=True)).to_be_visible()
        await page.get_by_role('button', name='查看任务详情', exact=True).first.click()
        await expect(page.get_by_role('region', name='新闻任务详情')).to_be_visible()
        await page.get_by_role('link', name='新闻总览', exact=True).click()
        await expect(page.get_by_text('Controlled browser news record', exact=True)).to_be_visible()
        await page.screenshot(path=str(tmp_path / 'news-desktop.png'), full_page=True)
        await page.set_viewport_size({'width': 390, 'height': 844})
        assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        await page.screenshot(path=str(tmp_path / 'news-mobile.png'), full_page=True)
        await page.get_by_role('link', name='来源管理', exact=True).click()
        await page.get_by_role('button', name='停用', exact=True).click()
        await expect(page.get_by_role('button', name='立即采集', exact=True)).to_be_disabled()
        await page.get_by_role('button', name='编辑来源', exact=True).click()
        await page.get_by_label('RSS / Atom 地址').fill('https://feeds.example.org/replacement.xml')
        await page.get_by_role('button', name='保存来源', exact=True).click()
        await expect(page.get_by_role('button', name='启用', exact=True)).to_be_disabled()
        page.once('dialog', lambda dialog: dialog.accept())
        await page.get_by_role('button', name='归档来源', exact=True).click()
        await expect(page.get_by_text('暂无匹配记录。', exact=False)).to_be_visible()
        await page.get_by_role('link', name='新闻资讯', exact=True).click()
        await expect(page.get_by_role('heading', name='Controlled browser news record', exact=True)).to_be_visible()
        assert len(app.state.news_fetcher.calls) == 2
