import asyncio
import logging
import socket
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import cast

import httpx
import pytest
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import DeleteWebhook, GetUpdates, SetWebhook
from typer.testing import CliRunner

from reader import app as composition
from reader.app import App
from reader.core import runner
from reader.core.cli import app as cli
from reader.core.config import get_settings
from reader.core.runner import serve
from tests.conftest import WEBHOOK_PATH, WEBHOOK_SECRET, make_settings, open_app
from tests.support.fake_session import FakeSession
from tests.support.recorder import Recorder


@pytest.fixture
async def webhook_app(db_path: Path, http_recorder: Recorder) -> AsyncIterator[App]:
    app = open_app(make_settings(db_path, bot_mode="webhook"), http_recorder)
    yield app
    await app.engine.dispose()
    await app.http_client.aclose()


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(runner.asyncio, "sleep", fake_sleep)
    return delays


@pytest.fixture
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    access = logging.getLogger("aiohttp.access")
    handlers, root_level, access_level = list(root.handlers), root.level, access.level
    yield
    for handler in set(root.handlers) - set(handlers):
        root.removeHandler(handler)
    root.setLevel(root_level)
    access.setLevel(access_level)


def fake_session(app: App) -> FakeSession:
    session = app.bot.session
    assert isinstance(session, FakeSession)
    return session


def lifecycle_counter(app: App) -> dict[str, int]:
    counts = {"startup": 0, "shutdown": 0}

    async def on_startup() -> None:
        counts["startup"] += 1

    async def on_shutdown() -> None:
        counts["shutdown"] += 1

    app.dispatcher.startup.register(on_startup)
    app.dispatcher.shutdown.register(on_shutdown)
    return counts


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return cast(tuple[str, int], probe.getsockname())[1]


async def test_polling_deletes_webhook_once_and_polls_used_update_types(app: App) -> None:
    session = fake_session(app)
    counts = lifecycle_counter(app)
    settings = app.settings.model_copy(update={"http_port": free_port()})
    task = asyncio.create_task(serve(settings, app.dispatcher, app.bot, app.web, handle_signals=False))

    poll = await session.wait_for(GetUpdates)
    async with httpx.AsyncClient() as client:
        health = await client.get(f"http://127.0.0.1:{settings.http_port}/healthz")
    await app.dispatcher.stop_polling()
    await task

    assert len(session.of(DeleteWebhook)) == 1
    assert session.of(SetWebhook) == []
    assert poll.allowed_updates == app.dispatcher.resolve_used_update_types() == ["callback_query", "message"]
    assert health.status_code == 200
    assert counts == {"startup": 1, "shutdown": 1}
    assert app.http_client.is_closed


async def test_webhook_sets_url_and_secret_on_start(webhook_app: App) -> None:
    session = fake_session(webhook_app)
    counts = lifecycle_counter(webhook_app)
    settings = webhook_app.settings
    task = asyncio.create_task(
        serve(settings, webhook_app.dispatcher, webhook_app.bot, webhook_app.web, handle_signals=False)
    )

    call = await session.wait_for(SetWebhook)
    _ = task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert call.url == f"https://reader.example.test/tg/{WEBHOOK_PATH}"
    assert call.secret_token == WEBHOOK_SECRET
    assert call.allowed_updates == ["callback_query", "message"]
    assert session.of(DeleteWebhook) == []
    assert session.of(GetUpdates) == []
    assert counts == {"startup": 1, "shutdown": 1}
    assert webhook_app.http_client.is_closed


async def test_set_webhook_retries_once_after_flood_control(
    webhook_app: App, sleeps: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    session = fake_session(webhook_app)
    session.fail_next(SetWebhook, TelegramRetryAfter(method=SetWebhook(url="x"), message="Flood", retry_after=7))

    await runner.set_webhook(webhook_app.bot, webhook_app.settings, ["message"])

    assert sleeps == [7]
    assert caplog.messages == ["setWebhook flood control, retrying in 7s"]
    assert [call.url for call in session.of(SetWebhook)] == [webhook_app.settings.webhook_url] * 2
    assert session.last(SetWebhook).secret_token == WEBHOOK_SECRET
    assert session.last(SetWebhook).allowed_updates == ["message"]


async def test_set_webhook_gives_up_after_second_flood_control(webhook_app: App, sleeps: list[float]) -> None:
    session = fake_session(webhook_app)
    flood = TelegramRetryAfter(method=SetWebhook(url="x"), message="Flood", retry_after=3)
    session.fail_next(SetWebhook, flood)
    session.fail_next(SetWebhook, flood)

    with pytest.raises(TelegramRetryAfter):
        await runner.set_webhook(webhook_app.bot, webhook_app.settings, ["message"])

    assert sleeps == [3]
    assert len(session.of(SetWebhook)) == 2


def test_run_exits_when_database_dir_is_not_writable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o555)
    monkeypatch.setenv("DATABASE_PATH", str(locked / "reader.db"))
    monkeypatch.setenv("BOT_MODE", "polling")
    get_settings.cache_clear()

    try:
        result = CliRunner().invoke(cli, ["run"])
    finally:
        get_settings.cache_clear()
        locked.chmod(0o755)

    assert result.exit_code == 1
    assert f"DATABASE_PATH directory not writable: {locked}, see docs/deploy.md" in result.output


def test_check_database_dir_accepts_writable_dir(tmp_path: Path) -> None:
    runner.check_database_dir(tmp_path / "reader.db")


def test_run_in_webhook_mode_exits_without_telegraph_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = {
        "DATABASE_PATH": str(tmp_path / "reader.db"),
        "BOT_MODE": "webhook",
        "BOT_TOKEN": "1:ENV",
        "WEBHOOK_SECRET": WEBHOOK_SECRET,
        "WEBHOOK_PATH": WEBHOOK_PATH,
        "PUBLIC_BASE_URL": "https://reader.example.test",
        "ANTHROPIC_API_KEY": "test-anthropic-key",
        "TELEGRAPH_TOKEN": "",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()

    try:
        result = CliRunner().invoke(cli, ["run"])
    finally:
        get_settings.cache_clear()

    assert result.exit_code == 1
    assert "TELEGRAPH_TOKEN is required in webhook mode, see docs/deploy.md" in result.output


@pytest.mark.usefixtures("restore_logging")
def test_run_logs_info_records_but_not_access_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "reader.db"))
    monkeypatch.setenv("BOT_MODE", "polling")
    get_settings.cache_clear()

    async def fake_run(_settings: object) -> None:
        logging.getLogger("reader.email.api").info("email dropped: unknown recipient or sender")
        logging.getLogger("aiohttp.access").info("POST /tg/secret-path")

    monkeypatch.setattr(composition, "run", fake_run)
    try:
        result = CliRunner().invoke(cli, ["run"])
    finally:
        get_settings.cache_clear()

    assert result.exit_code == 0
    assert "INFO reader.email.api: email dropped: unknown recipient or sender" in result.output
    assert "secret-path" not in result.output
