"""Controlled end-to-end article planning, explicit generation and adoption."""
import json
import secrets

import httpx
from playwright.async_api import expect

from test_providers import BASE
from test_illustrations import PLAN
from test_live_writing import reply
from test_live_images import reply as image_reply


async def check_illustrations(page, app, tmp_path, origin, monkeypatch):
    monkeypatch.setenv('APP_SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setenv('AI_ALLOWED_BASE_URLS', BASE)
    csrf = (await (await page.request.get(origin+'/api/v1/auth/csrf')).json())['data']['token']
    headers = {'X-CSRF-Token': csrf}
    async def post(path, body):
        r = await page.request.post(origin+'/api/v1/'+path, headers=headers, data=body)
        assert r.ok, await r.text()
        return (await r.json())['data']
    provider = await post('providers', {'name': '配图测试供应商', 'base_url': BASE, 'api_key': 'controlled-only'})
    text = await post('providers/'+provider['id']+'/models', {'name': 'planning-model', 'model_type': 'text', 'is_default': True})
    image = await post('providers/'+provider['id']+'/models', {'name': 'illustration-model', 'model_type': 'image', 'is_default': True,
        'capabilities': {'image_protocol': 'images-b64', 'image_sizes': ['1024x1024'], 'max_images': 1}})
    calls = {'text': [], 'image': []}
    def upstream(req):
        body = json.loads(req.content)
        if req.url.path.endswith('chat/completions'):
            calls['text'].append(body)
            return reply(json.dumps(PLAN, ensure_ascii=False))
        calls['image'].append(body)
        return image_reply()
    app.state.ai.transport = httpx.MockTransport(upstream)
    doc = await post('writing/documents', {'title': '田野观察配图验收'})
    await page.set_viewport_size({'width': 1280, 'height': 900})
    await page.goto(origin+'/admin/writing/editor?id='+doc['id'])
    await page.get_by_label('Markdown 正文').fill('## 观察方法'+chr(10)*2+'请以真实记录为准，插图仅作示意。')
    await expect(page.get_by_text('v2', exact=True)).to_be_visible()
    source = await page.get_by_label('Markdown 正文').input_value()
    await page.get_by_text('AI 文章配图规划', exact=True).click()
    area = page.get_by_role('region', name='文章配图规划', exact=True)
    await area.get_by_label('配图规划模型', exact=True).select_option(text['id'])
    await expect(area.get_by_role('button', name='生成配图规划')).to_be_disabled()
    await area.get_by_label('确认发送已保存文章给所选文本模型').check()
    async def lose_ack(route):
        response = await route.fetch()
        assert response.status == 202
        await route.abort()
    path = '**/api/v1/illustrations/documents/'+doc['id']+'/plans'
    async def planning_ack(route):
        if route.request.method == 'POST':
            await lose_ack(route)
        else:
            await route.continue_()
    await page.route(path, planning_ack)
    await area.get_by_role('button', name='生成配图规划').click()
    await expect(area.get_by_role('button', name='查询原规划请求')).to_be_visible()
    await page.unroute(path, planning_ack)
    await page.reload()
    await page.get_by_text('AI 文章配图规划', exact=True).click()
    await area.get_by_role('button', name='查询原规划请求').click()
    result = page.get_by_role('region', name='配图规划结果', exact=True)
    await expect(result.get_by_role('status')).to_have_text('规划已生成，请逐项核查')
    assert len(calls['text']) == 1 and not calls['image']
    assert await page.get_by_label('Markdown 正文').input_value() == source
    await page.get_by_label('Markdown 正文').fill(source+chr(10)*2+'新增人工说明。')
    await expect(page.get_by_text('v3', exact=True)).to_be_visible()
    await expect(result.get_by_text('文章已更新；以下仍是 v2 的规划。', exact=False)).to_be_visible()
    await result.get_by_role('button', name='核对并准备第 2 项生图').click()
    generator = page.get_by_role('region', name='规划项目生图', exact=True)
    await expect(generator.get_by_label('图片描述', exact=True)).to_have_value(PLAN['items'][1]['prompt'])
    await generator.get_by_label('图片描述', exact=True).fill('人工核查后的植物示意，不包含文字')
    await generator.get_by_label('图片模型', exact=True).select_option(image['id'])
    await expect(generator.get_by_role('button', name='开始真实生图')).to_be_disabled()
    await generator.get_by_label('我已确认供应商、模型、图片数量及可能计费').check()
    await page.route('**/api/v1/images/jobs', lose_ack)
    await generator.get_by_role('button', name='开始真实生图').click()
    await expect(generator.get_by_role('button', name='查询或重试原请求')).to_be_enabled()
    await page.unroute('**/api/v1/images/jobs', lose_ack)
    await page.reload()
    await page.get_by_text('AI 文章配图规划', exact=True).click()
    await result.get_by_role('button', name='核对并准备第 2 项生图').click()
    await generator.get_by_role('button', name='查询或重试原请求').click()
    generated = generator.get_by_role('region', name='图片生成结果')
    await expect(generated.get_by_role('status')).to_contain_text('已完成')
    assert len(calls['text']) == len(calls['image']) == 1
    assert calls['image'][0]['prompt'].startswith('人工核查后的植物示意')
    await page.screenshot(path=str(tmp_path/'illustrations-desktop.png'), full_page=True)
    await page.set_viewport_size({'width': 390, 'height': 844})
    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    await page.screenshot(path=str(tmp_path/'illustrations-mobile.png'), full_page=True)
    await generated.get_by_role('button', name='人工采纳图片').click()
    await expect(generated.get_by_role('button', name='已采纳', exact=True)).to_be_disabled()
    jobs = (await (await page.request.get(origin+'/api/v1/images/jobs')).json())['data']
    asset = jobs[0]['assets'][0]
    metadata = (await (await page.request.get(origin+'/api/v1/images/assets/'+asset)).json())['data']
    assert metadata['provenance']['illustration']['source_version'] == 2
    assert metadata['provenance']['illustration']['item'] == 1
    await page.get_by_text('文章配图 ·', exact=False).click()
    await page.get_by_role('button', name='刷新已采纳素材').click()
    await page.get_by_label('选择素材').select_option(asset)
    await page.get_by_label('使用位置').select_option('body')
    page.once('dialog', lambda d: d.accept())
    await page.get_by_role('button', name='插入或设置图片').click()
    await expect(page.get_by_text('v4', exact=True)).to_be_visible()
    await page.reload()
    assert '新增人工说明。' in await page.get_by_label('Markdown 正文').input_value()
    assert asset in await page.get_by_label('Markdown 正文').input_value()
    assert len(calls['text']) == len(calls['image']) == 1
