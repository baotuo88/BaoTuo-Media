import asyncio
import io
import logging
import secrets
from pathlib import Path

import httpx
import pytest
from sqlalchemy import delete, select

from app.bootstrap import FILES, provision, read_secret
from app.core.config import Settings
from app.core.logging import logger
from app.main import create_app
from app.models import AppSetting, AppUser, BackgroundJob
from app.services.system_settings import KEY, Preferences


@pytest.fixture
async def installer(migrated_url, tmp_path, monkeypatch):
    code = secrets.token_hex(32)
    path = tmp_path / 'install_code'; path.write_text(code); path.chmod(0o400)
    monkeypatch.setenv('BT_MANAGED_SECRETS', str(tmp_path))
    origin = 'https://studio.example.test'
    app = create_app(Settings(database_url=migrated_url, public_origin=origin))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=origin,
                                     headers={'Origin':origin,'X-BT-Setup':'1'}) as client:
            yield client, app.state, {'installation_code':code,'username':'owner','password':secrets.token_urlsafe(24)}


async def test_installation_and_settings(installer):
    c, state, payload = installer
    stream=io.StringIO(); handler=logging.StreamHandler(stream); logger.addHandler(handler)
    try:
        r = await c.get('/api/v1/system/setup')
        assert r.json()['data'] == {'required':True} and r.headers['cache-control']=='no-store'
        assert (await c.get('/api/v1/system/preferences')).status_code == 401
        assert (await c.post('/api/v1/system/setup',json=payload,headers={'Origin':'https://attacker.invalid'})).status_code==403
        assert (await c.post('/api/v1/system/setup',json={**payload,'password':'weak'})).status_code==422
        assert (await c.post('/api/v1/system/setup',json={**payload,'installation_code':'invalid'})).status_code==403
        assert (await c.post('/api/v1/system/setup',json=payload)).status_code==201
        assert (await c.post('/api/v1/system/setup',json=payload)).status_code==409
        assert (await c.get('/api/v1/system/setup')).json()['data']=={'required':False}
        async with state.db.sessions() as db:
            user=await db.scalar(select(AppUser)); assert user.password_hash.startswith('$argon2id$')
            assert payload['password'] not in user.password_hash
        assert (await c.post('/api/v1/auth/login',json={k:payload[k] for k in ('username','password')},headers={'X-BT-Login':'1'})).status_code==200
        settings=Preferences(media_quota_mib=64,media_upload_mib=2,queue_concurrency=2,keep_daily=3).model_dump()
        assert (await c.put('/api/v1/system/preferences',json=settings)).status_code==403
        csrf=(await c.get('/api/v1/auth/csrf')).json()['data']['token']
        c.headers['X-CSRF-Token']=csrf
        assert (await c.put('/api/v1/system/preferences',json={**settings,'queue_concurrency':5})).status_code==422
        assert (await c.put('/api/v1/system/preferences',json={**settings,'APP_SECRET_KEY':'forbidden'})).status_code==422
        assert (await c.put('/api/v1/system/preferences',json=settings)).json()['data']==settings
        assert (await c.get('/api/v1/system/preferences')).json()['data']==settings
        assert state.images.store.quota==64*1024**2 and state.images.store.upload_limit==2*1024**2
        # The installation remains closed even if an administrator record is removed externally.
        async with state.db.sessions.begin() as db:
            await db.execute(delete(AppUser))
        assert (await c.get('/api/v1/system/setup')).json()['data']=={'required':False}
        assert (await c.post('/api/v1/system/setup',json=payload)).status_code==409
    finally:
        logger.removeHandler(handler)
    for value in (payload['installation_code'],payload['password'],csrf):
        assert value not in stream.getvalue()


async def test_install_code_rate_limit(installer):
    c, state, payload=installer
    for _ in range(5):
        assert (await c.post('/api/v1/system/setup',json={**payload,'installation_code':'错误码'})).status_code==403
    r=await c.post('/api/v1/system/setup',json=payload)
    assert r.status_code==429 and int(r.headers['retry-after'])>0
    async with state.db.sessions.begin() as db:
        row=await db.get(AppSetting,'installation.attempts'); row.value_json={'failures':5,'until':0}
    assert (await c.post('/api/v1/system/setup',json=payload)).status_code==201


async def test_concurrent_installation(installer):
    c,state,payload=installer
    results=await asyncio.gather(*(c.post('/api/v1/system/setup',json=payload) for _ in range(2)))
    assert sorted(r.status_code for r in results)==[201,409]


async def test_queue_preference_limits_database_claims(installer):
    _,state,_=installer
    async with state.db.sessions.begin() as db:
        db.add(AppSetting(key=KEY,value_json=Preferences(queue_concurrency=2).model_dump()))
        db.add_all([BackgroundJob(job_type='writing',payload={}) for _ in range(3)])
    worker=state.writing
    a,b=await asyncio.gather(worker.claim(),worker.claim())
    assert a and b and a.id!=b.id and await worker.claim() is None
    async with state.db.sessions.begin() as db:
        row=await db.get(BackgroundJob,a.id); row.status='success'
    assert await worker.claim() is not None


def volumes(tmp_path):
    root=tmp_path/'secrets'; root.mkdir()
    for part in FILES: (root/part).mkdir()
    data=[tmp_path/name for name in ('pg','media','backup','drills')]
    for path in data: path.mkdir()
    return root,data


def test_bootstrap_idempotent_and_missing_secrets_fail_closed(tmp_path):
    root,data=volumes(tmp_path)
    # This function's chown is exercised by Linux container smoke tests; avoid
    # altering ownership in the non-root Linux pytest runner.
    from unittest.mock import patch
    with patch('app.bootstrap.os.chown',create=True):
        provision(root,data)
        initial={str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
        (data[0]/'PG_VERSION').write_text('16')
        provision(root,data)
        assert initial=={str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
        assert read_secret(root/'app/app_key')!=read_secret(root/'ops/backup_key')
        target=root/'app/app_key'; target.chmod(0o600); target.unlink()
        with pytest.raises((RuntimeError,OSError)): provision(root,data)
        assert not target.exists()


def test_bootstrap_refuses_existing_data(tmp_path):
    root,data=volumes(tmp_path)
    (data[0]/'PG_VERSION').write_text('16')
    with pytest.raises(RuntimeError,match='existing'): provision(root,data)
    assert not list((root/'app').iterdir())


def test_bootstrap_rejects_secret_links(tmp_path):
    path=tmp_path/'secret';path.write_text(secrets.token_hex(32));path.chmod(0o600)
    import os
    os.link(path,tmp_path/'alias')
    with pytest.raises(RuntimeError,match='Unsafe'):read_secret(path)
