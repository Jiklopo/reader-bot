import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from sqlalchemy import create_engine, inspect
from typer.testing import CliRunner

from reader.core.cli import app as cli
from reader.core.config import Settings
from tests.conftest import alembic_config


def test_per_test_database_has_users_and_articles_tables(db_path: Path) -> None:
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        unique = {tuple(constraint["column_names"]) for constraint in inspector.get_unique_constraints("users")}
    finally:
        engine.dispose()

    assert {"users", "articles"} <= set(tables)
    assert {("telegram_id",), ("secret_address",)} <= unique


def test_models_match_migrations(db_path: Path) -> None:
    command.check(alembic_config(f"sqlite+aiosqlite:///{db_path}"))


def test_downgrade_and_upgrade_round_trip(db_path: Path) -> None:
    config = alembic_config(f"sqlite+aiosqlite:///{db_path}")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)


def test_articles_table_has_unique_dedup_key_per_user_and_queue_index(db_path: Path) -> None:
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        inspector = inspect(engine)
        unique = [tuple(constraint["column_names"]) for constraint in inspector.get_unique_constraints("articles")]
        indexes = [(index["column_names"], index["unique"]) for index in inspector.get_indexes("articles")]
        [foreign_key] = inspector.get_foreign_keys("articles")
    finally:
        engine.dispose()

    assert unique == [("user_id", "dedup_key")]
    assert indexes == [(["user_id", "status", "queued_at"], 0)]
    assert (foreign_key["referred_table"], foreign_key.get("options")) == ("users", {"ondelete": "CASCADE"})


def test_user_remove_cascades_to_articles(settings: Settings) -> None:
    runner = CliRunner()
    assert (
        runner.invoke(cli, ["user", "add", "--telegram-id", "7", "--email", "a@example.com"], obj=settings).exit_code
        == 0
    )
    with closing(sqlite3.connect(settings.database_path)) as connection, connection:
        _ = connection.execute(
            "INSERT INTO articles (user_id, source, dedup_key, title, content, processing_status, status, queued_at,"
            " created_at) SELECT id, 'http', 'http:x', 'x', '', 'pending', 'unread', '2026-01-01', '2026-01-01'"
            " FROM users"
        )

    result = runner.invoke(cli, ["user", "remove", "--telegram-id", "7"], obj=settings)

    assert result.exit_code == 0
    with closing(sqlite3.connect(settings.database_path)) as connection:
        assert connection.execute("SELECT count(*) FROM articles").fetchone() == (0,)
