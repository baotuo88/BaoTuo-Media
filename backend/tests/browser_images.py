"""Browser acceptance for real image jobs using an isolated controlled provider."""
import asyncio
import json
import secrets
import io
import zipfile
from uuid import uuid4

import httpx
from playwright.async_api import expect

from test_live_images import reply
from test_providers import BASE


async def check_live_images(page, app, tmp_path, origin, monkeypatch):
    monkeypatch.setenv('APP_SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setenv('AI_ALLOWED_BASE_URLS', BASE)
    csrf = (await (await page.request.get(origin+'/api/v1/auth/csrf')).json())['data']['token']
    headers = {'X-CSRF-Token':csrf}
    async def post(path, body):
        response = await page.request.post(origin+'/api/v1/'+path, headers=headers, data=body)
        assert response.ok, await response.text()
        return (await response.json())['data']
    p = await post('providers', {'name':'Browser image provider','base_url':BASE,'api_key':'controlled-only'})
    m = await post('providers/'+p['id']+'/models', {'name':'browser-image','model_type':'image','is_default':True,
        'capabilities':{'image_protocol':'images-b64','image_sizes':['1024x1024'],'max_images':2}})
    calls = []
    async def upstream(req):
        calls.append(json.loads(req.content))
        await asyncio.sleep(.2)
        return reply(usage={'input_tokens':8,'output_tokens':9,'total_tokens':17})
    app.state.ai.transport = httpx.MockTransport(upstream)
    await page.set_viewport_size({'width':1280,'height':900})
    await page.goto(origin+'/admin/images/generate')
    await page.get_by_label('图片模型',exact=True).select_option(m['id'])
    await page.get_by_label('图片描述',exact=True).fill('阳台植物插图，柔和自然光')
    await expect(page.get_by_role('button',name='开始真实生图')).to_be_disabled()
    await page.get_by_label('我已确认供应商、模型、图片数量及可能计费').check()
    async def lose_ack(route):
        response = await route.fetch()
        assert response.status == 202
        await route.abort()
    await page.route('**/api/v1/images/jobs', lose_ack)
    await page.get_by_role('button',name='开始真实生图').click()
    await expect(page.get_by_role('button',name='查询或重试原请求')).to_be_enabled()
    await page.unroute('**/api/v1/images/jobs',lose_ack)
    await page.reload()
    await page.get_by_role('button',name='查询或重试原请求').click()
    result = page.get_by_role('region',name='图片生成结果')
    await expect(result.get_by_role('status')).to_contain_text('已完成')
    assert len(calls) == 1
    await page.reload()
    await expect(result.get_by_role('status')).to_contain_text('已完成')
    assert len(calls) == 1
    image = result.get_by_alt_text('生成图片预览')
    assert await image.evaluate('async img=>{await img.decode();return img.naturalWidth>0}')
    await page.screenshot(path=str(tmp_path/'real-images-desktop.png'), full_page=True)
    await page.set_viewport_size({'width':390,'height':844})
    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    await page.screenshot(path=str(tmp_path/'real-images-mobile.png'), full_page=True)
    await result.get_by_role('button',name='人工采纳图片').click()
    await expect(result.get_by_role('button',name='已采纳',exact=True)).to_be_disabled()
    receipt = await page.evaluate("JSON.parse(sessionStorage.getItem('bt-real-image-submission'))")
    job = (await (await page.request.get(origin+'/api/v1/images/jobs/'+receipt['jobId'])).json())['data']
    asset = job['assets'][0]
    doc = await post('writing/documents', {'title':'真实图片浏览器验收'})
    await page.goto(origin+'/admin/writing/editor?id='+doc['id'])
    await page.get_by_label('Markdown 正文').fill('## 记录阳台植物\n\n人工确认正文。')
    await expect(page.get_by_text('v2',exact=True)).to_be_visible()
    await page.get_by_text('文章配图 ·',exact=False).click()
    await page.get_by_label('选择素材').select_option(asset)
    await page.get_by_label('使用位置').select_option('body')
    page.once('dialog',lambda dialog:dialog.accept())
    await page.get_by_role('button',name='插入或设置图片').click()
    await expect(page.get_by_text('v3',exact=True)).to_be_visible()
    await page.reload()
    body = await page.get_by_label('Markdown 正文').input_value()
    assert '/api/v1/images/assets/'+asset+'/file' in body
    async with page.expect_download() as downloading:
        await page.get_by_role('button',name='导出 Markdown').click()
    path = tmp_path/'real-images-article.md'
    await (await downloading.value).save_as(path)
    assert asset in path.read_text('utf-8') and '人工确认正文' in path.read_text('utf-8')
    assert len(calls) == 1
    # Continue with the generated asset through a real platform suggestion and offline export.
    text_provider = await post('providers', {'name':'Browser rewrite provider','base_url':BASE,'api_key':'controlled-only'})
    text_model = await post('providers/'+text_provider['id']+'/models', {'name':'browser-rewrite','model_type':'text','is_default':True})
    platform = await post('platform/drafts', {'request_id':str(uuid4()),'document_id':doc['id'],'version':3,'platform':'wechat'})
    from test_platform_ai import SUGGESTION
    from test_live_writing import reply as text_reply
    rewrites=[]
    def rewrite(req):
        rewrites.append(json.loads(req.content))
        return text_reply(json.dumps(SUGGESTION,ensure_ascii=False))
    app.state.ai.transport=httpx.MockTransport(rewrite)
    await page.goto(origin+'/admin/platform?draft='+platform['id'])
    await page.get_by_label('平台改写模型',exact=True).select_option(text_model['id'])
    await page.get_by_label('确认发送源文至所选模型，可能产生费用').check()
    await page.get_by_role('button',name='生成平台改写建议').click()
    result=page.get_by_role('region',name='平台改写结果')
    await expect(result.get_by_role('status')).to_contain_text('建议已生成')
    await expect(page.get_by_label('平台稿 Markdown 正文')).not_to_have_value(SUGGESTION['body'])
    await page.reload()
    await expect(result.get_by_role('status')).to_contain_text('建议已生成')
    assert len(rewrites)==1
    page.once('dialog',lambda dialog:dialog.accept())
    await page.get_by_role('button',name='核查并采纳平台建议').click()
    await expect(page.get_by_label('平台稿 Markdown 正文')).to_have_value(SUGGESTION['body'])
    await expect(page.get_by_role('button',name='已采纳为 v2')).to_be_disabled()
    await expect(result.get_by_role('status')).to_have_text('建议已采纳')
    await page.screenshot(path=str(tmp_path/'real-platform-adopted.png'),full_page=True)
    await page.get_by_role('button',name='导出与发布',exact=True).click()
    await page.get_by_role('button',name='送审',exact=True).click()
    await page.get_by_role('button',name='确认审核通过',exact=True).click()
    async with page.expect_download() as downloading:
        await page.get_by_role('button',name='下载 ZIP',exact=True).click()
    archive=tmp_path/'real-images-platform.zip'
    await (await downloading.value).save_as(archive)
    with zipfile.ZipFile(io.BytesIO(archive.read_bytes())) as z:
        image_paths=[n for n in z.namelist() if n.startswith('images/')]
        assert len(image_paths)==1 and z.read(image_paths[0])
        assert image_paths[0] in z.read('article.html').decode('utf-8')
    original=(await (await page.request.get(origin+'/api/v1/writing/documents/'+doc['id'])).json())['data']
    assert original['body_markdown']==body and len(calls)==1 and len(rewrites)==1
