import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from typing import cast

import pytest
from sqlalchemy import text
from sqlalchemy.exc import StatementError

from reader.app import App
from reader.users.models import User

ALMATY = timezone(timedelta(hours=5))


async def test_utc_datetime_round_trip_is_aware_utc(app: App) -> None:
    moment = datetime(2026, 3, 4, 10, 30, 15, 123456, tzinfo=ALMATY)
    async with app.sessions.begin() as session:
        session.add(User(telegram_id=1, email="a@b.c", secret_address="s@d", created_at=moment))

    async with app.sessions.begin() as session:
        user = await session.get_one(User, 1)
        stored = cast(str, await session.scalar(text("SELECT created_at FROM users")))

    assert user.created_at == moment
    assert user.created_at.tzinfo is UTC
    assert stored == "2026-03-04 05:30:15.123456"


async def test_utc_datetime_rejects_naive(app: App) -> None:
    with pytest.raises(StatementError, match="naive datetime"):
        async with app.sessions.begin() as session:
            session.add(User(telegram_id=1, email="a@b.c", secret_address="s@d", created_at=datetime(2026, 1, 1)))  # noqa: DTZ001


async def test_timestamps_set_on_insert_and_updated_at_on_update(app: App) -> None:
    async with app.sessions.begin() as session:
        user = User(telegram_id=1, email="a@b.c", secret_address="s@d")
        session.add(user)
    created = user.created_at

    async with app.sessions.begin() as session:
        (await session.get_one(User, user.id)).email = "new@b.c"
    async with app.sessions.begin() as session:
        user = await session.get_one(User, user.id, populate_existing=True)

    assert created.tzinfo is UTC
    assert user.updated_at > created
    assert user.created_at == created


async def test_connection_pragmas(app: App) -> None:
    async with app.engine.connect() as connection:
        raw = await connection.get_raw_connection()
        isolation_level = cast(object, raw.driver_connection.isolation_level)  # pyright: ignore[reportOptionalMemberAccess, reportAttributeAccessIssue]
        foreign_keys = cast(object, await connection.scalar(text("PRAGMA foreign_keys")))
        journal_mode = cast(object, await connection.scalar(text("PRAGMA journal_mode")))
        busy_timeout = cast(object, await connection.scalar(text("PRAGMA busy_timeout")))

    assert (foreign_keys, journal_mode, busy_timeout) == (1, "wal", 5000)
    assert isolation_level is None


async def test_writers_take_the_write_lock_at_begin(app: App) -> None:
    async with app.sessions.begin() as session:
        _ = await session.execute(text("SELECT 1"))
        with (
            closing(sqlite3.connect(app.settings.database_path, timeout=0)) as other,
            pytest.raises(sqlite3.OperationalError, match="database is locked"),
        ):
            _ = other.execute("BEGIN IMMEDIATE")
