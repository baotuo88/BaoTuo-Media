import asyncio

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.models import Base

url = Settings.from_env().database_url.get_secret_value()


def run(connection: Connection | None = None) -> None:
    context.configure(connection=connection, url=url if connection is None else None,
                      target_metadata=Base.metadata, compare_type=True,
                      compare_server_default=True, literal_binds=connection is None)
    with context.begin_transaction():
        context.run_migrations()


async def online() -> None:
    engine = create_async_engine(url, poolclass=pool.NullPool)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run()
else:
    asyncio.run(online())
