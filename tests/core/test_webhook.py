from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import pytest
from aiogram.methods import SendMessage
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from reader.app import App
from tests.conftest import WEBHOOK_PATH, WEBHOOK_SECRET, add_user, make_settings, open_app
from tests.support.fake_session import FakeSession
from tests.support.recorder import Recorder
from tests.support.updates import command

KNOWN = 1001
HOOK = f"/tg/{WEBHOOK_PATH}"
type Client = TestClient[web.Request, web.Application]
SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


@pytest.fixture
async def webhook_app(db_path: Path, http_recorder: Recorder) -> AsyncIterator[App]:
    app = open_app(make_settings(db_path, bot_mode="webhook"), http_recorder)
    yield app
    await app.engine.dispose()
    await app.http_client.aclose()


@pytest.fixture
async def client(webhook_app: App) -> AsyncIterator[Client]:
    async with TestClient(TestServer(webhook_app.web)) as client:
        yield client


def start_update() -> str:
    return command(KNOWN, "start").model_dump_json(exclude_none=True)


@pytest.mark.parametrize("headers", [{}, {SECRET_HEADER: "wrong-secret-0123456789"}])
async def test_webhook_rejects_missing_or_wrong_secret(
    webhook_app: App, client: Client, headers: dict[str, str]
) -> None:
    await add_user(webhook_app, KNOWN)

    response = await client.post(HOOK, data=start_update(), headers=headers)

    assert response.status == 401
    assert cast(FakeSession, webhook_app.bot.session).calls == []


async def test_webhook_wrong_path_is_404(webhook_app: App, client: Client) -> None:
    await add_user(webhook_app, KNOWN)

    response = await client.post(
        "/tg/not-the-secret-path-000", data=start_update(), headers={SECRET_HEADER: WEBHOOK_SECRET}
    )

    assert response.status == 404


async def test_webhook_with_secret_feeds_dispatcher(webhook_app: App, client: Client) -> None:
    session = webhook_app.bot.session
    assert isinstance(session, FakeSession)
    await add_user(webhook_app, KNOWN)

    response = await client.post(HOOK, data=start_update(), headers={SECRET_HEADER: WEBHOOK_SECRET})

    assert response.status == 200
    assert await response.json() == {}
    [reply] = session.calls
    assert isinstance(reply, SendMessage)
    assert reply.chat_id == KNOWN


@pytest.mark.parametrize(("padding", "status"), [(2 * 1024 * 1024, 200), (10 * 1024 * 1024, 413)])
async def test_webhook_accepts_bodies_up_to_10_mib(webhook_app: App, client: Client, padding: int, status: int) -> None:
    await add_user(webhook_app, KNOWN)

    body = start_update() + " " * padding
    response = await client.post(HOOK, data=body, headers={SECRET_HEADER: WEBHOOK_SECRET})

    assert response.status == status


async def test_healthz(client: Client) -> None:
    response = await client.get("/healthz")

    assert response.status == 200
    assert await response.text() == "ok"


async def test_polling_mode_has_no_webhook_route(app: App) -> None:
    async with TestClient(TestServer(app.web)) as client:
        response = await client.post(HOOK, data=start_update(), headers={SECRET_HEADER: WEBHOOK_SECRET})

    assert response.status == 404
