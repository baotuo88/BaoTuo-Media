import asyncio
import io
import logging
import secrets
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select, update

from app.core.config import Settings
from app.core.logging import logger
from app.main import create_app
from app.models import AdminSession, AppUser, LoginWindow
from app.services.auth import create_admin, digest, validate_password

BASE = '/api/v1/auth/'
ORIGIN = 'https://studio.example.test'
HEADERS = {'X-BT-Login': '1', 'Origin': ORIGIN}


@pytest.fixture
async def studio(migrated_url):
    app = create_app(Settings(database_url=migrated_url, public_origin=ORIGIN))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as c:
            password = secrets.token_urlsafe(24)
            async with app.state.db.sessions() as s:
                await create_admin(s, 'local-admin', password)
            yield c, app.state.db, {'username': 'local-admin', 'password': password}


async def test_lifecycle(studio):
    c, db, credentials = studio
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    logger.addHandler(handler)
    try:
        for route in ('me', 'csrf'):
            assert (await c.get(BASE + route)).status_code == 401
        assert (await c.post(BASE + 'logout')).status_code == 401
        assert (await c.post(BASE + 'login', json=credentials, headers={**HEADERS, 'Origin': 'https://other.test'})).status_code == 403
        assert (await c.post(BASE + 'login', json=credentials)).status_code == 422
        assert (await c.post(BASE + 'login', json={**credentials, 'password': 'wrong'}, headers=HEADERS)).status_code == 401
        r = await c.post(BASE + 'login', json=credentials, headers=HEADERS)
        assert r.status_code == 200 and set(r.json()['data']) == {'id', 'username'}
        assert all(k in r.headers['set-cookie'].lower() for k in ('httponly', 'secure', 'samesite=strict', 'max-age=28800'))
        old = c.cookies.get('bt_session')
        old_csrf = (await c.get(BASE + 'csrf')).json()['data']['token']
        assert (await c.post(BASE + 'login', json=credentials, headers=HEADERS)).status_code == 200
        raw = c.cookies.get('bt_session')
        assert old != raw
        assert (await c.get(BASE + 'me', headers={'Cookie': 'bt_session=' + old})).status_code == 401
        assert (await c.get(BASE + 'me')).json()['data']['username'] == 'local-admin'
        token_response = await c.get(BASE + 'csrf')
        assert token_response.headers['cache-control'] == 'no-store'
        csrf = token_response.json()['data']['token']
        async with db.sessions() as s:
            assert (await s.scalars(select(AdminSession.digest))).all() == [digest(raw)]
            stored = await s.scalar(select(AppUser.password_hash))
            assert stored.startswith('$argon2id$') and credentials['password'] not in stored
        for headers in ({}, {'X-CSRF-Token': old_csrf}, {'X-CSRF-Token': csrf, 'Origin': 'https://other.test'}):
            assert (await c.post(BASE + 'logout', headers=headers)).status_code == 403
        assert (await c.post(BASE + 'logout', headers={'X-CSRF-Token': csrf})).status_code == 204
        assert not c.cookies.get('bt_session')
        assert (await c.get(BASE + 'me', headers={'Cookie': 'bt_session=' + raw})).status_code == 401
    finally:
        logger.removeHandler(handler)
    logs = stream.getvalue()
    assert 'login_failed' in logs and 'logged_out' in logs
    for secret in (credentials['password'], old_csrf, csrf, old, raw, 'bt_session='):
        assert secret not in logs


async def test_expiry(studio, migrated_url, monkeypatch):
    c, db, credentials = studio
    await c.post(BASE + 'login', json=credentials, headers=HEADERS)
    async with db.sessions.begin() as s:
        await s.execute(update(AdminSession).values(expires_at=func.now() - timedelta(seconds=1)))
    assert (await c.get(BASE + 'me')).status_code == 401
    from app.cli import run
    monkeypatch.setenv('DATABASE_URL', migrated_url)
    await run('cleanup-sessions')
    async with db.sessions() as s:
        assert await s.scalar(select(func.count()).select_from(AdminSession)) == 0


async def test_cli_create_admin(migrated_url, monkeypatch, capsys):
    from app import cli
    monkeypatch.setenv('DATABASE_URL', migrated_url)
    monkeypatch.setattr(cli.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr('builtins.input', lambda _: 'cli-admin')
    password = secrets.token_urlsafe(24)
    monkeypatch.setattr(cli.getpass, 'getpass', lambda _: password)
    await cli.run('create-admin')
    assert '管理员账户已创建' in capsys.readouterr().out
    with pytest.raises(ValueError, match='已存在'):
        await cli.run('create-admin')


async def test_shared_rate_limit(studio):
    c, db, credentials = studio
    for i in range(5):
        assert (await c.post(BASE + 'login', json={'username': str(i), 'password': 'invalid'}, headers=HEADERS)).status_code == 401
    locked = await c.post(BASE + 'login', json=credentials, headers=HEADERS)
    assert locked.status_code == 429 and 1 <= int(locked.headers['Retry-After']) <= 900
    async with db.sessions.begin() as s:
        await s.execute(update(LoginWindow).values(resets_at=func.now() - timedelta(seconds=1)))
    assert (await c.post(BASE + 'login', json=credentials, headers=HEADERS)).status_code == 200


async def test_concurrent_admin_creation(migrated_url):
    app = create_app(Settings(database_url=migrated_url))
    async with app.router.lifespan_context(app):
        async def create(name):
            async with app.state.db.sessions() as s:
                await create_admin(s, name, secrets.token_urlsafe(24))
        results = await asyncio.gather(create('first'), create('second'), return_exceptions=True)
        assert sum(x is None for x in results) == 1
        assert sum(isinstance(x, ValueError) for x in results) == 1
        async with app.state.db.sessions() as s:
            assert await s.scalar(select(func.count()).select_from(AppUser)) == 1


@pytest.mark.parametrize('weak', ['short', 'a' * 40, 'x' * 129])
def test_password_policy(weak):
    with pytest.raises(ValueError):
        validate_password('admin', weak)
