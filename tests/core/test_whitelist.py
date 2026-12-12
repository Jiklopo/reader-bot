import pytest
from aiogram import Router
from aiogram.methods import SendMessage
from aiogram.types import Message

from reader.app import App
from reader.core.middleware import UserCtx
from reader.users.repository import UserRepository
from reader.users.service import UserService
from tests.conftest import Feed, add_user
from tests.support.fake_session import FakeSession
from tests.support.updates import callback, command, message

KNOWN = 1001
UNKNOWN = 2002


async def test_start_from_whitelisted_user_gets_greeting(app: App, feed: Feed, session: FakeSession) -> None:
    await add_user(app, KNOWN)

    await feed(command(KNOWN, "start"))

    [reply] = session.calls
    assert isinstance(reply, SendMessage)
    assert reply.chat_id == KNOWN
    assert reply.text == "Пришли ссылку или перешли пост. Команды: /next /random /list"


async def test_whitelisted_user_plain_text_is_not_a_start(app: App, feed: Feed, session: FakeSession) -> None:
    await add_user(app, KNOWN)

    await feed(message(KNOWN, "hello"))

    assert session.calls == []


async def test_handlers_receive_the_whitelisted_user(app: App, feed: Feed) -> None:
    await add_user(app, KNOWN, "Reader@Example.com")
    seen: list[UserCtx] = []

    async def capture(_message: Message, user: UserCtx) -> None:
        seen.append(user)

    router = Router()
    _ = router.message.register(capture)
    _ = app.dispatcher.include_router(router)

    await feed(message(KNOWN, "hello"))

    assert seen == [UserCtx(id=1, telegram_id=KNOWN, email="reader@example.com")]


async def test_unknown_user_start_gets_no_bot_api_call(
    app: App, feed: Feed, session: FakeSession, caplog: pytest.LogCaptureFixture
) -> None:
    await add_user(app, KNOWN)

    await feed(command(UNKNOWN, "start"))
    await feed(message(UNKNOWN, "https://example.com"))

    assert session.calls == []
    assert caplog.records == []


async def test_unknown_user_callback_gets_no_bot_api_call(
    feed: Feed, session: FakeSession, caplog: pytest.LogCaptureFixture
) -> None:
    await feed(callback(UNKNOWN, "c:n:q:1:1"))

    assert session.calls == []
    assert caplog.records == []


async def test_removed_user_is_no_longer_served(app: App, feed: Feed, session: FakeSession) -> None:
    await add_user(app, KNOWN)
    async with app.sessions.begin() as db:
        await UserService(UserRepository(db)).remove(KNOWN)

    await feed(command(KNOWN, "start"))

    assert session.calls == []
