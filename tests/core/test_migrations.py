from pathlib import Path

from alembic import command
from sqlalchemy import create_engine, inspect

from tests.conftest import alembic_config


def test_per_test_database_has_users_table(db_path: Path) -> None:
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        unique = {tuple(constraint["column_names"]) for constraint in inspector.get_unique_constraints("users")}
    finally:
        engine.dispose()

    assert "users" in tables
    assert {("telegram_id",), ("secret_address",)} <= unique


def test_models_match_migrations(db_path: Path) -> None:
    command.check(alembic_config(f"sqlite+aiosqlite:///{db_path}"))


def test_downgrade_and_upgrade_round_trip(db_path: Path) -> None:
    config = alembic_config(f"sqlite+aiosqlite:///{db_path}")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
