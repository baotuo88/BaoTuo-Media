import asyncio

from asyncpg import PostgresError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DatabaseUnavailable


async def check_database(session: AsyncSession, timeout: float) -> None:
    try:
        async with asyncio.timeout(timeout):
            await session.execute(text('SELECT 1'))
    except (OSError, TimeoutError, PostgresError, SQLAlchemyError) as exc:
        raise DatabaseUnavailable from exc
