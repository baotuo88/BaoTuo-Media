import secrets
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response, Security
from fastapi.security import APIKeyCookie
from pydantic import Field, SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models import AdminSession, AppUser
from app.schemas.common import DTO, ErrorResponse, Result
from app.services.auth import AuthError, LIFETIME, csrf_token, digest, event, login

COOKIE = 'bt_session'
PATH = '/api/v1'
cookie = APIKeyCookie(name=COOKIE, auto_error=False, scheme_name='adminSession')
Session = Annotated[AsyncSession, Depends(get_session)]
Token = Annotated[str | None, Security(cookie)]
router = APIRouter(prefix='/api/v1/auth', tags=['管理员认证'])


class Credentials(DTO):
    username: str = Field(min_length=1, max_length=80)
    password: SecretStr = Field(min_length=1, max_length=128)


class Admin(DTO):
    id: UUID
    username: str


class CSRF(DTO):
    token: str


def forbidden() -> None:
    event('request_forbidden')
    raise AuthError(403, 'forbidden', '请求未通过安全校验。')


def check_origin(request: Request) -> None:
    if (request.headers.get('origin') not in (None, request.app.state.settings.public_origin)
            or request.headers.get('sec-fetch-site') == 'cross-site'):
        forbidden()


async def require_admin(request: Request, db: Session, raw: Token) -> AppUser:
    user = None
    if raw and len(raw) == 43:
        user = await db.scalar(select(AppUser).join(AdminSession).where(
            AdminSession.digest == digest(raw), AdminSession.expires_at > func.clock_timestamp(), AppUser.is_active))
    if user is None:
        raise AuthError(401, 'unauthenticated', '请先登录。')
    if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
        check_origin(request)
        supplied = request.headers.get('x-csrf-token', '')
        if not secrets.compare_digest(supplied.encode(), csrf_token(raw).encode()):
            forbidden()
    from app.services.system_settings import configure_store
    await configure_store(db, request.app.state.images.store)
    return user


Current = Annotated[AppUser, Depends(require_admin)]
errors = {status: {'model': ErrorResponse} for status in (401, 403, 422)}


def cookie_options(request: Request) -> dict:
    return dict(path=PATH, httponly=True, samesite='strict', secure=(request.url.scheme == 'https'
                or request.app.state.settings.public_origin.startswith('https://')))


@router.post('/login', responses={**errors, 429: {'model': ErrorResponse, 'headers': {
    'Retry-After': {'schema': {'type': 'integer'}, 'description': 'Seconds until unlock'}}}})
async def sign_in(body: Credentials, request: Request, response: Response, db: Session,
                  x_bt_login: Annotated[str, Header(description='Same-origin login header; value: 1')]) -> Result[Admin]:
    check_origin(request)
    if x_bt_login != '1' or request.headers.get('content-type', '').split(';')[0].lower() != 'application/json':
        forbidden()
    user, raw = await login(db, body.username, body.password.get_secret_value())
    response.set_cookie(COOKIE, raw, max_age=int(LIFETIME.total_seconds()), **cookie_options(request))
    return Result(data=Admin.model_validate(user))


@router.get('/me', responses={401: {'model': ErrorResponse}})
async def me(user: Current) -> Result[Admin]:
    return Result(data=Admin.model_validate(user))


@router.get('/csrf', responses={401: {'model': ErrorResponse}})
async def csrf(user: Current, raw: Token) -> Result[CSRF]:
    return Result(data=CSRF(token=csrf_token(raw)))


@router.post('/logout', status_code=204, responses=errors)
async def logout(request: Request, user: Current, raw: Token, db: Session,
                 x_csrf_token: Annotated[str, Header(description='Obtain from GET /auth/csrf')]) -> Response:
    await db.execute(delete(AdminSession).where(AdminSession.digest == digest(raw)))
    await db.commit()
    event('logged_out')
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, **cookie_options(request))
    return response
