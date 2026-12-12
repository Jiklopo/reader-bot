import asyncio
import os

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

import reader.articles.models  # pyright: ignore[reportUnusedImport]
import reader.users.models  # noqa: F401  # pyright: ignore[reportUnusedImport]
from reader.core.db import Base

DEFAULT_DATABASE_PATH = "/data/reader.db"


def database_url() -> str:
    url = context.config.attributes.get("url")
    if isinstance(url, str):
        return url
    return f"sqlite+aiosqlite:///{os.environ.get('DATABASE_PATH', DEFAULT_DATABASE_PATH)}"


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    engine = create_async_engine(database_url(), poolclass=pool.NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=database_url(), target_metadata=Base.metadata, literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(run_async_migrations())
