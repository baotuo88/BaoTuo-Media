"""Real Chrome/PG, controlled model replies; no public or paid-provider acceptance."""
import asyncio
import json
import os
import secrets

import httpx
import pytest

from test_live_writing import reply
from test_news_browser import news_server
from test_news_intelligence import inputs, topics
from test_providers import BASE

pytestmark = pytest.mark.skipif(not os.getenv('BT_TEST_CHROME'), reason='Opt-in real Chrome UI verification')


async def test_news_events_topics_and_existing_editor(migrated_url, monkeypatch, tmp_path):
    from playwright.async_api import expect
    monkeypatch.setenv('APP_SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setenv('AI_ALLOWED_BASE_URLS', BASE)
    async with news_server(migrated_url) as (app, page, origin, password, server_loop):
        await page.get_by_label('管理员账号').fill('news-browser-admin')
        await page.get_by_label('密码', exact=True).fill(password)
        await page.get_by_role('button', name='登录', exact=True).click()
        await expect(page.get_by_role('link', name='新闻情报中心', exact=True)).to_be_visible()
        async def prepare():
            ids = await inputs(app.state, 2)
            calls = []
            def upstream(req):
                calls.append(req)
                assert 'PRIVATE_FULL_TEXT' not in req.content.decode()
                return reply(json.dumps(topics(ids), ensure_ascii=False))
            app.state.ai.transport = httpx.MockTransport(upstream)
            return ids, calls
        ids, calls = await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(prepare(), server_loop()))
        token = (await (await page.request.get(origin + '/api/v1/auth/csrf')).json())['data']['token']
        headers = {'X-CSRF-Token': token}
        provider = await page.request.post(origin + '/api/v1/providers', headers=headers,
            data={'name':'Controlled news browser provider','base_url':BASE,'api_key':'controlled-only'})
        assert provider.ok
        provider_id = (await provider.json())['data']['id']
        model = await page.request.post(origin + '/api/v1/providers/' + provider_id + '/models', headers=headers,
            data={'name':'controlled-news','model_type':'text','is_default':True})
        assert model.ok
        await page.goto(origin + '/admin/news?view=news')
        await page.get_by_role('button', name='相似新闻与标签', exact=True).first.click()
        taxonomy = page.get_by_role('region', name='相似新闻候选')
        await taxonomy.get_by_label('调整新闻分类', exact=True).fill('科技')
        await taxonomy.get_by_label('新闻标签（逗号分隔）', exact=True).fill('大会, 日程')
        await taxonomy.get_by_role('button', name='保存分类与标签', exact=True).click()
        await expect(taxonomy.get_by_text('分类与标签已保存。', exact=True)).to_be_visible()
        await taxonomy.get_by_role('button', name='关闭相似新闻', exact=True).click()
        await page.get_by_label('选择新闻：区域科技大会公布日程0', exact=True).check()
        await page.get_by_label('选择新闻：区域科技大会公布日程1', exact=True).check()
        await page.get_by_label('标题', exact=True).fill('经人工核对的大会事件')
        await page.get_by_label('摘要 / 选题理由').fill('仅保留短摘要和原始来源。')
        await page.get_by_role('button', name='确认属于同一事件', exact=True).click()
        await expect(page.get_by_role('heading', name='已选 2 条新闻', exact=True)).to_have_count(0)
        await page.get_by_role('link', name='事件追踪', exact=True).click()
        await page.get_by_role('button', name='经人工核对的大会事件', exact=True).click()
        await expect(page.get_by_role('heading', name='新闻观察时间线', exact=True)).to_be_visible()
        await page.get_by_label('分析用途').select_option('topics')
        await page.get_by_label('确认有权将这些标题', exact=False).check()
        await page.get_by_label('确认真实调用，可能产生费用', exact=True).check()
        await page.get_by_role('button', name='提交分析', exact=True).click()
        result = page.get_by_role('article', name='新闻分析结果')
        await expect(result).to_contain_text('已生成，须核查')
        await expect(result).to_contain_text('controlled-news')
        assert len(calls) == 1
        page.once('dialog', lambda dialog: dialog.accept())
        await result.get_by_role('button', name='核查并保存选题', exact=True).click()
        await expect(result.get_by_role('button', name='已保存为选题', exact=True)).to_be_disabled()
        await page.get_by_role('link', name='智能选题', exact=True).click()
        await expect(page.get_by_role('heading', name='大会日程应关注哪些信息', exact=True)).to_be_visible()
        await page.get_by_label('选题标题', exact=True).fill('人工编辑的新闻选题')
        await page.get_by_label('处理状态', exact=True).select_option('selected')
        await page.get_by_label('收藏选题', exact=True).check()
        await page.get_by_role('button', name='保存选题', exact=True).click()
        await expect(page.get_by_role('heading', name='人工编辑的新闻选题', exact=True)).to_be_visible()
        await page.set_viewport_size({'width':390, 'height':844})
        assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        await page.screenshot(path=str(tmp_path / 'news-topics-mobile.png'), full_page=True)
        page.once('dialog', lambda dialog: dialog.accept())
        await page.get_by_role('button', name='进入内容创作', exact=True).click()
        await page.wait_for_url('**/admin/writing/editor?id=*')
        await expect(page.get_by_label('文章标题', exact=True)).to_have_value('人工编辑的新闻选题')
        await expect(page.get_by_label('Markdown 正文', exact=True)).to_have_value('')
        provenance = page.get_by_role('complementary', name='新闻来源关联')
        await expect(provenance).to_contain_text('Controlled news inputs')
        await expect(provenance.get_by_role('link', name='区域科技大会公布日程0', exact=True)).to_have_attribute('rel','noopener noreferrer')
        assert len(calls) == 1
        await page.screenshot(path=str(tmp_path / 'news-editor-provenance.png'), full_page=True)
