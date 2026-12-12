import os
import sqlite3
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path
from typing import cast

import httpx
import pytest
from aiogram.types import Update
from alembic import command
from alembic.config import Config

from reader.app import App, build_app
from reader.core.bot import make_bot
from reader.core.config import Settings
from reader.core.db import sqlite_url
from reader.users.repository import UserRepository
from reader.users.service import UserService
from tests.support.fake_session import FakeSession
from tests.support.fakes import FakeResolver, FakeSummarizer, FakeTelegraph
from tests.support.recorder import Recorder

ROOT = Path(__file__).resolve().parent.parent
TEST_BOT_TOKEN = "42:TEST"
WEBHOOK_SECRET = "test-secret_0123456789"
WEBHOOK_PATH = "test-path_0123456789abcdef"
WORKER_SECRET = "worker-secret_0123456789"


def alembic_config(url: str) -> Config:
    config = Config(toml_file=str(ROOT / "pyproject.toml"))
    config.attributes["url"] = url
    return config


def make_settings(database_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "env": "test",
        "bot_token": TEST_BOT_TOKEN,
        "bot_mode": "polling",
        "webhook_secret": WEBHOOK_SECRET,
        "webhook_path": WEBHOOK_PATH,
        "public_base_url": "https://reader.example.test",
        "http_port": 0,
        "database_path": database_path,
        "email_domain": "mail.example.test",
        "anthropic_api_key": "test-anthropic-key",
        "telegraph_token": "test-telegraph-token",
        "worker_secret": WORKER_SECRET,
    }
    return Settings(_env_file=None, **{**values, **overrides})  # pyright: ignore[reportCallIssue]


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if os.environ.get("ENV") != "test":
        pytest.exit("refusing to run tests without ENV=test, use `make test`", returncode=2)
    path = tmp_path_factory.mktemp("template") / "template.db"
    command.upgrade(alembic_config(sqlite_url(path)), "head")
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    return path


@pytest.fixture
def db_path(template_db: Path, tmp_path: Path) -> Path:
    path = tmp_path / "reader.db"
    with closing(sqlite3.connect(template_db)) as source, closing(sqlite3.connect(path)) as target:
        source.backup(target)
    return path


@pytest.fixture
def settings(db_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Settings:
    settings = make_settings(db_path)
    guard(settings, tmp_path_factory)
    return settings


def guard(settings: Settings, tmp_path_factory: pytest.TempPathFactory) -> None:
    unsafe = (
        os.environ.get("ENV") != "test"
        or settings.bot_token.get_secret_value() != TEST_BOT_TOKEN
        or not settings.database_path.is_relative_to(tmp_path_factory.getbasetemp())
    )
    if unsafe:
        pytest.exit(f"refusing to run tests against {settings.database_path}", returncode=2)


@pytest.fixture
def http_recorder() -> Recorder:
    return Recorder(httpx.Response(404))


@pytest.fixture
def summarizer() -> FakeSummarizer:
    return FakeSummarizer()


@pytest.fixture
def telegraph() -> FakeTelegraph:
    return FakeTelegraph()


@pytest.fixture
def resolver() -> FakeResolver:
    return FakeResolver()


def open_app(
    settings: Settings,
    recorder: Recorder,
    *,
    summarizer: FakeSummarizer | None = None,
    telegraph: FakeTelegraph | None = None,
    resolver: FakeResolver | None = None,
) -> App:
    return build_app(
        settings,
        bot=make_bot(settings, session=FakeSession()),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(recorder)),
        resolver=resolver or FakeResolver(),
        summarizer=summarizer or FakeSummarizer(),
        telegraph=telegraph or FakeTelegraph(),
    )


@pytest.fixture
async def app(
    settings: Settings,
    http_recorder: Recorder,
    summarizer: FakeSummarizer,
    telegraph: FakeTelegraph,
    resolver: FakeResolver,
) -> AsyncIterator[App]:
    app = open_app(settings, http_recorder, summarizer=summarizer, telegraph=telegraph, resolver=resolver)
    yield app
    await app.close()


@pytest.fixture
def session(app: App) -> FakeSession:
    return cast(FakeSession, app.bot.session)


class Feed:
    def __init__(self, app: App) -> None:
        self.app = app

    async def __call__(self, update: Update) -> None:
        _ = await self.app.dispatcher.feed_update(self.app.bot, update)  # pyright: ignore[reportAny]


@pytest.fixture
def feed(app: App) -> Feed:
    return Feed(app)


async def add_user(app: App, telegram_id: int, email: str = "reader@example.com") -> None:
    async with app.sessions.begin() as session:
        _ = await UserService(UserRepository(session)).add(telegram_id, email, app.settings.email_domain)
