"""Real Chrome/PG session UI regression, with controlled transport failures."""
import os

import pytest

from test_news_browser import news_server


pytestmark = pytest.mark.skipif(not os.getenv('BT_TEST_CHROME'), reason='Requires local Chrome')


@pytest.mark.parametrize('failure', ['network', 'unavailable'])
async def test_session_refresh_failure_preserves_unsaved_form(migrated_url, failure):
    from playwright.async_api import expect
    async with news_server(migrated_url) as (_, page, origin, password, _):
        await page.get_by_label('管理员账号').fill('news-browser-admin')
        await page.get_by_label('密码', exact=True).fill(password)
        await page.get_by_role('button', name='登录', exact=True).click()
        await page.get_by_role('link', name='系统设置', exact=True).click()
        field = page.get_by_label('容量预警百分比')
        await field.fill('72')
        path = page.url
        pattern = '**/api/v1/auth/me'

        async def fail_refresh(route):
            if failure == 'network':
                await route.abort()
            else:
                await route.fulfill(status=503, content_type='application/json', body='{}')

        await page.route(pattern, fail_refresh)
        await page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        await expect(page.get_by_role('alert')).to_contain_text('无法连接工作站')
        # A transport/server failure is not proof that the session expired.
        await expect(page).to_have_url(path)
        await expect(field).to_have_value('72')
        await expect(page.get_by_role('button', name='退出登录')).to_be_visible()
        await page.unroute(pattern, fail_refresh)
        async with page.expect_response(lambda r: r.url.endswith('/auth/me') and r.status == 200):
            await page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        await expect(page.get_by_text('无法连接工作站，请稍后重试。', exact=True)).to_have_count(0)
        await expect(field).to_have_value('72')
        # An explicit 401 still clears the UI, even when setup status is down.
        await page.route(pattern, lambda route: route.fulfill(
            status=401, content_type='application/json', body='{}'))
        await page.route('**/api/v1/system/setup', lambda route: route.fulfill(
            status=503, content_type='application/json', body='{}'))
        await page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        await expect(page).to_have_url(origin + '/login')
        await expect(page.get_by_role('button', name='退出登录')).to_have_count(0)
