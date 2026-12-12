import re
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from typer.testing import CliRunner

from reader.core.cli import app
from reader.core.config import Settings, get_settings
from tests.conftest import make_settings

ADDRESS = re.compile(r"save-[0-9a-f]{20}@mail\.example\.test")

runner = CliRunner()


def rows(settings: Settings) -> list[tuple[int, str, str]]:
    with closing(sqlite3.connect(settings.database_path)) as connection:
        return connection.execute("SELECT telegram_id, email, secret_address FROM users ORDER BY id").fetchall()


def invoke(settings: Settings, *args: str) -> tuple[int, str, str]:
    result = runner.invoke(app, list(args), obj=settings)
    return result.exit_code, result.stdout, result.stderr


def test_add_prints_secret_address_and_writes_row(settings: Settings) -> None:
    code, out, _ = invoke(settings, "user", "add", "--telegram-id", "1001", "--email", "Reader <Me@Example.COM>")

    assert code == 0
    address = out.strip()
    assert ADDRESS.fullmatch(address)
    assert rows(settings) == [(1001, "me@example.com", address)]


def test_add_generates_distinct_addresses(settings: Settings) -> None:
    _ = invoke(settings, "user", "add", "--telegram-id", "1", "--email", "a@example.com")
    _ = invoke(settings, "user", "add", "--telegram-id", "2", "--email", "b@example.com")

    first, second = (row[2] for row in rows(settings))
    assert first != second


def test_duplicate_add_fails_cleanly(settings: Settings) -> None:
    _ = invoke(settings, "user", "add", "--telegram-id", "1001", "--email", "a@example.com")

    code, out, err = invoke(settings, "user", "add", "--telegram-id", "1001", "--email", "b@example.com")

    assert code == 1
    assert out == ""
    assert err.strip() == "error: user 1001 already exists"
    assert [row[1] for row in rows(settings)] == ["a@example.com"]


@pytest.mark.parametrize("email", ["", "not-an-email", "@example.com", "me@", "Name <>", "a@b@example.com", "a b@c.d"])
def test_add_rejects_invalid_email(settings: Settings, email: str) -> None:
    code, _, err = invoke(settings, "user", "add", "--telegram-id", "1001", "--email", email)

    assert code == 1
    assert err.startswith("error: invalid email")
    assert rows(settings) == []


def test_add_requires_email_domain(db_path: Path) -> None:
    settings = make_settings(db_path, email_domain="")

    code, _, err = invoke(settings, "user", "add", "--telegram-id", "1001", "--email", "a@example.com")

    assert code == 1
    assert err.strip() == "error: EMAIL_DOMAIN is not set"
    assert rows(settings) == []


def test_list_prints_every_user_by_telegram_id(settings: Settings) -> None:
    _ = invoke(settings, "user", "add", "--telegram-id", "2", "--email", "b@example.com")
    _ = invoke(settings, "user", "add", "--telegram-id", "1", "--email", "a@example.com")

    code, out, _ = invoke(settings, "user", "list")

    assert code == 0
    assert out.splitlines() == [f"{t}\t{e}\t{s}" for t, e, s in sorted(rows(settings))]
    assert [line.split("\t")[0] for line in out.splitlines()] == ["1", "2"]


def test_list_empty(settings: Settings) -> None:
    assert invoke(settings, "user", "list") == (0, "", "")


def test_remove_deletes_only_that_user(settings: Settings) -> None:
    _ = invoke(settings, "user", "add", "--telegram-id", "1", "--email", "a@example.com")
    _ = invoke(settings, "user", "add", "--telegram-id", "2", "--email", "b@example.com")

    code, out, _ = invoke(settings, "user", "remove", "--telegram-id", "1")

    assert code == 0
    assert out.strip() == "removed 1"
    assert [row[0] for row in rows(settings)] == [2]


def test_remove_unknown_user_fails(settings: Settings) -> None:
    code, _, err = invoke(settings, "user", "remove", "--telegram-id", "404")

    assert code == 1
    assert err.strip() == "error: user 404 not found"


def test_settings_come_from_env_without_obj(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(settings.database_path))
    monkeypatch.setenv("EMAIL_DOMAIN", "env.example.test")
    get_settings.cache_clear()
    try:
        result = runner.invoke(app, ["user", "add", "--telegram-id", "7", "--email", "a@example.com"])
    finally:
        get_settings.cache_clear()

    assert result.exit_code == 0, result.output
    assert result.stdout.strip().endswith("@env.example.test")
