import asyncio
import hashlib
import hmac
import json
import math
import secrets
from datetime import timedelta

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import logger
from app.models import AdminSession, AppUser, LoginWindow

HASHER = PasswordHasher(type=Type.ID, memory_cost=65536, time_cost=3, parallelism=2)
LIFETIME = timedelta(hours=8)
WINDOW = timedelta(minutes=15)
LIMIT = 5


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str, retry: int = 0):
        self.status, self.code, self.message, self.retry = status, code, message, retry


def event(name: str) -> None:
    logger.info(json.dumps({'event': 'security', 'action': name}))


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token(token: str) -> str:
    # Domain-separated proof: knowing this result or the stored lookup digest is not a session ID.
    return hmac.digest(token.encode(), b'baotuo:csrf:v1', 'sha256').hex()


def validate_password(username: str, password: str) -> None:
    if not (15 <= len(password) <= 128 and len(set(password)) >= 6
            and username.casefold() != password.casefold() and password.strip() == password):
        raise ValueError('密码须为 15 至 128 个字符，至少 6 种不同字符，且不能与账号相同或有首尾空格。')


async def create_admin(db: AsyncSession, username: str, password: str) -> None:
    if not (1 <= len(username) <= 80 and username.isprintable() and username == username.strip()):
        raise ValueError('管理员账号须为 1 至 80 个可见字符，不能有首尾空格。')
    validate_password(username, password)
    hashed = await asyncio.to_thread(HASHER.hash, password)
    try:
        async with db.begin():
            db.add(AppUser(username=username, password_hash=hashed))
    except IntegrityError as exc:
        if exc.orig.sqlstate != '23505':
            raise
        raise ValueError('管理员已存在；未创建第二个账号。') from None
    event('admin_created')


def matches(encoded: str, password: str) -> bool:
    try:
        return HASHER.verify(encoded, password)
    except (InvalidHashError, VerificationError):
        return False


async def _authenticate(db: AsyncSession, username: str, password: str, *, issue_session: bool):
    # One administrator: serialize the decision across workers and persist failures before returning 401.
    async with db.begin():
        window = (await db.scalars(select(LoginWindow).where(LoginWindow.slot == 1).with_for_update())).one()
        now = await db.scalar(select(func.clock_timestamp()))
        if window.resets_at <= now:
            window.failures = 0
        if window.failures >= LIMIT:
            event('login_throttled')
            raise AuthError(429, 'login_throttled', '请稍后重试。', math.ceil((window.resets_at - now).total_seconds()))
        user = (await db.scalars(select(AppUser).with_for_update())).one_or_none()
        valid = user is not None and await asyncio.to_thread(matches, user.password_hash, password)
        valid = bool(valid and user.is_active and user.username == username)
        raw = None
        if valid:
            if issue_session:
                raw = secrets.token_urlsafe(32)
                await db.execute(delete(AdminSession).where(AdminSession.user_id == user.id))
                db.add(AdminSession(digest=digest(raw), user_id=user.id, expires_at=now + LIFETIME))
            window.failures = 0
        else:
            if not window.failures:
                window.resets_at = now + WINDOW
            window.failures += 1
    if not valid:
        event('login_failed')
        raise AuthError(401, 'invalid_credentials', '账号或密码不正确。')
    event('login_succeeded')
    return user, raw


async def login(db: AsyncSession, username: str, password: str) -> tuple[AppUser, str]:
    user, raw = await _authenticate(db, username, password, issue_session=True)
    assert raw is not None
    return user, raw


async def verify_operator(db: AsyncSession, username: str, password: str) -> None:
    await _authenticate(db, username, password, issue_session=False)
