import asyncio
import math
import os
from pathlib import Path
import secrets
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field, SecretStr
from sqlalchemy import func, select

from app.api.auth import Session, check_origin, require_admin
from app.bootstrap import read_secret
from app.models import AppSetting, AppUser
from app.schemas.common import DTO, ErrorResponse, Result
from app.services.auth import AuthError, HASHER, event, validate_password
from app.services.system_settings import KEY, Preferences, preferences
from app.services.simulation_inventory import Inventory, Kind, inventory

router = APIRouter(prefix='/api/v1/system', tags=['初始化与系统设置'],
                   responses={n:{'model':ErrorResponse} for n in (401,403,409,422,429,503)})


class SetupStatus(DTO):
    required: bool


class SetupInput(DTO):
    installation_code: SecretStr = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=80)
    password: SecretStr = Field(min_length=15, max_length=128)


async def closed(db) -> bool:
    return bool(await db.get(AppSetting, 'installation.completed')
                or await db.scalar(select(AppUser.id).limit(1)))


@router.get('/setup', response_model=Result[SetupStatus])
async def setup_status(db: Session):
    return {'data':{'required':bool(os.getenv('BT_MANAGED_SECRETS')) and not await closed(db)}}


@router.post('/setup', status_code=201, response_model=Result[SetupStatus])
async def setup(body: SetupInput, request: Request, db: Session):
    check_origin(request)
    if request.headers.get('x-bt-setup') != '1':
        raise AuthError(403, 'forbidden', '初始化请求未通过安全校验。')
    root = os.getenv('BT_MANAGED_SECRETS')
    if not root:
        raise AuthError(409, 'setup_disabled', '当前部署使用命令行初始化。')
    try:
        if not body.username.isprintable() or body.username != body.username.strip():
            raise ValueError('管理员账号不能有首尾空格或不可见字符。')
        validate_password(body.username, body.password.get_secret_value())
    except ValueError as exc:
        raise AuthError(422, 'invalid_credentials', str(exc)) from None
    error = None
    async with db.begin():
        await db.execute(select(func.pg_advisory_xact_lock(91001001)))
        if await closed(db):
            raise AuthError(409, 'setup_closed', '管理员已初始化，安装入口已关闭。')
        now = await db.scalar(select(func.clock_timestamp()))
        row = await db.get(AppSetting, 'installation.attempts')
        if not row:
            row = AppSetting(key='installation.attempts', value_json={}); db.add(row)
        attempts = row.value_json
        remaining = float(attempts.get('until', 0)) - now.timestamp()
        failures = attempts.get('failures', 0) if remaining > 0 else 0
        if failures >= 5:
            raise AuthError(429, 'setup_throttled', '安装码尝试过多，请稍后重试。', math.ceil(remaining))
        try:
            code = await asyncio.to_thread(read_secret, Path(root) / 'install_code')
        except (OSError, RuntimeError):
            raise AuthError(503, 'setup_unavailable', '安装码文件不可用，请检查部署卷。') from None
        if not secrets.compare_digest(code.encode(), body.installation_code.get_secret_value().encode()):
            row.value_json = {'failures':failures+1, 'until':attempts['until'] if remaining > 0 else (now+timedelta(minutes=15)).timestamp()}
            error = AuthError(403, 'invalid_setup_code', '安装码不正确。')
        else:
            hashed = await asyncio.to_thread(HASHER.hash, body.password.get_secret_value())
            db.add(AppUser(username=body.username, password_hash=hashed))
            db.add(AppSetting(key='installation.completed', value_json={'completed_at':now.isoformat()}))
    if error:
        event('setup_failed'); raise error
    event('setup_completed')
    return {'data':{'required':False}}


@router.get('/preferences', response_model=Result[Preferences], dependencies=[Depends(require_admin)])
async def get_preferences(db: Session):
    return {'data':await preferences(db)}


@router.get('/simulation-inventory', response_model=Result[Inventory], dependencies=[Depends(require_admin)])
async def get_simulation_inventory(db: Session, kind: Kind = 'jobs', page: Annotated[int, Query(ge=1, le=100000)] = 1):
    return {'data':await inventory(db, kind, page)}


@router.put('/preferences', response_model=Result[Preferences], dependencies=[Depends(require_admin)])
async def save_preferences(body: Preferences, db: Session):
    await db.execute(select(func.pg_advisory_xact_lock(91001002)))
    row = await db.get(AppSetting, KEY)
    if row:
        row.value_json = body.model_dump(); row.updated_at = func.now()
    else:
        db.add(AppSetting(key=KEY, value_json=body.model_dump()))
    await db.commit()
    event('preferences_updated')
    return {'data':body}
