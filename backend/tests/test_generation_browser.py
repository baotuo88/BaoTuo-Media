import os
import asyncio
import secrets
import socket
import threading
import time

import pytest
import uvicorn
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import Settings
from app.db.session import Database
from app.main import create_app
from app.services.auth import create_admin
from conftest import BACKEND


@pytest.mark.skipif(not os.getenv('BT_TEST_CHROME'), reason='Requires local Chrome')
@pytest.mark.parametrize('flow', ['images', 'illustrations', 'covers', 'versions'])
async def test_real_generation_browser(migrated_url,tmp_path,monkeypatch,flow):
    from playwright.async_api import async_playwright
    from browser_images import check_live_images
    from browser_illustrations import check_illustrations
    from browser_covers import check_covers
    from browser_versions import check_versions
    monkeypatch.setenv('MEDIA_ROOT',str(tmp_path/'media'))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        origin='http://127.0.0.1:'+str(sock.getsockname()[1])
        settings=Settings(database_url=migrated_url,public_origin=origin)
        app=create_app(settings)
        dist=BACKEND.parent/'frontend/dist'
        app.mount('/assets',StaticFiles(directory=dist/'assets'))
        @app.get('/{path:path}')
        async def spa(path:str): return FileResponse(dist/'index.html')
        db=Database(settings)
        password=secrets.token_urlsafe(24)
        async with db.sessions() as session: await create_admin(session,'browser-owner',password)
        server=uvicorn.Server(uvicorn.Config(app,access_log=False,log_level='error',timeout_graceful_shutdown=5))
        thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started: break
                time.sleep(.05)
            assert server.started
            async with async_playwright() as p:
                browser=await p.chromium.launch(executable_path=os.environ['BT_TEST_CHROME'],headless=True)
                page=await browser.new_page()
                errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                response=await page.request.post(origin+'/api/v1/auth/login',headers={'X-BT-Login':'1','Origin':origin},data={'username':'browser-owner','password':password})
                assert response.ok,await response.text()
                try:
                    check = {'images': check_live_images, 'illustrations': check_illustrations, 'covers': check_covers, 'versions': check_versions}[flow]
                    await check(page,app,tmp_path,origin,monkeypatch)
                    assert not errors,errors
                except Exception:
                    await page.screenshot(path=str(tmp_path/'failure.png'),full_page=True)
                    (tmp_path/'failure.txt').write_text('\n'.join(errors)+'\n'+await page.locator('body').inner_text(),encoding='utf-8')
                    raise
                finally:
                    await browser.close()
        finally:
            server.should_exit=True
            await asyncio.to_thread(thread.join,30)
            assert not thread.is_alive(), 'Browser test server did not release its database connections'
            await db.engine.dispose()
