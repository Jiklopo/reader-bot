import pytest
from aiogram.methods import EditMessageText

from reader.app import App
from reader.articles.telegraph import TelegraphError
from tests.conftest import Feed
from tests.support.articles import (
    CHAT,
    answers,
    buttons,
    card_data,
    edited,
    load,
    make_user,
    seed,
    sent,
    shown,
    texts,
)
from tests.support.fake_session import FakeSession
from tests.support.fakes import FakeTelegraph
from tests.support.updates import callback, command

CARD = 900
POST = "Пост без ссылки\nс полным текстом"


async def test_read_creates_telegraph_page_once_and_reuses_it(
    app: App, feed: Feed, session: FakeSession, telegraph: FakeTelegraph
) -> None:
    user = await make_user(app)
    post = await seed(app, user, "Пост без ссылки", url=None, source="telegram", content=POST, summary=None)
    await feed(command(CHAT, "next"))
    assert buttons(sent(session).reply_markup)[-1] == [("📖 Читать", card_data("t", "q", post))]
    assert telegraph.pages == []

    await feed(callback(CHAT, card_data("t", "q", post), message_id=CARD))

    assert telegraph.pages == [("Пост без ссылки", POST)]
    assert (await load(app, post.id)).telegraph_url == "https://telegra.ph/fake-1"
    card = edited(session)
    assert (card.message_id, card.text) == (CARD, f"Пост без ссылки\n\n{POST}\n\nhttps://telegra.ph/fake-1")
    assert buttons(card.reply_markup)[-1] == [("📖 Читать", "https://telegra.ph/fake-1")]
    assert [answer.text for answer in answers(session)] == [None]

    await feed(callback(CHAT, card_data("t", "q", post), message_id=CARD))
    await feed(command(CHAT, "next"))

    assert len(telegraph.pages) == 1
    assert buttons(sent(session).reply_markup)[-1] == [("📖 Читать", "https://telegra.ph/fake-1")]
    assert [answer.text for answer in answers(session)] == [None, None]


async def test_email_without_link_gets_read_button(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    email = await seed(app, user, "Newsletter", url=None, source="email", content="Body")

    await feed(command(CHAT, "next"))

    assert buttons(sent(session).reply_markup)[-1] == [("📖 Читать", card_data("t", "q", email))]


async def test_web_article_keeps_its_link_and_never_gets_a_page(
    app: App, feed: Feed, session: FakeSession, telegraph: FakeTelegraph
) -> None:
    user = await make_user(app)
    article = await seed(app, user, "web", content="text")
    post = await seed(app, user, "post", minute=1, url="https://t.me/chan/1", source="telegram", content="post")

    await feed(command(CHAT, "next"))
    await feed(callback(CHAT, card_data("t", "q", article), message_id=CARD))
    await feed(callback(CHAT, card_data("t", "q", post), message_id=CARD))

    assert "📖 Читать" not in texts(sent(session).reply_markup)
    assert sent(session).text.endswith("\n\nhttps://example.com/web")
    assert telegraph.pages == []
    assert (await load(app, article.id)).telegraph_url is None
    assert shown(session).endswith("\n\nhttps://t.me/chan/1")


async def test_telegraph_error_shows_toast_and_leaves_card_unchanged(
    app: App, feed: Feed, session: FakeSession, telegraph: FakeTelegraph, caplog: pytest.LogCaptureFixture
) -> None:
    user = await make_user(app)
    post = await seed(app, user, "Пост", url=None, source="telegram", content=POST, summary=None)
    telegraph.error = TelegraphError("FLOOD_WAIT_5")

    await feed(callback(CHAT, card_data("t", "q", post), message_id=CARD))

    assert [answer.text for answer in answers(session)] == ["Не удалось создать страницу, попробуй позже"]
    assert session.of(EditMessageText) == []
    assert (await load(app, post.id)).telegraph_url is None
    assert f"telegraph page for article {post.id} failed: FLOOD_WAIT_5" in caplog.messages

    telegraph.error = None
    await feed(callback(CHAT, card_data("t", "q", post), message_id=CARD))

    assert (await load(app, post.id)).telegraph_url == "https://telegra.ph/fake-1"
    assert buttons(edited(session).reply_markup)[-1] == [("📖 Читать", "https://telegra.ph/fake-1")]


async def test_article_read_while_page_was_created_is_stale(
    app: App, feed: Feed, session: FakeSession, telegraph: FakeTelegraph
) -> None:
    user = await make_user(app)
    post = await seed(app, user, "Пост", url=None, source="telegram", content=POST, summary=None)

    async def read_meanwhile() -> None:
        async with app.sessions.begin() as db:
            row = await db.merge(post)
            row.status = "read"

    telegraph.meanwhile = read_meanwhile

    await feed(callback(CHAT, card_data("t", "q", post), message_id=CARD))

    row = await load(app, post.id)
    assert (row.status, row.telegraph_url) == ("read", None)
    assert [answer.text for answer in answers(session)] == ["Уже обновлено"]
    assert edited(session).text == "🎉 Всё прочитано"


async def test_page_created_concurrently_is_kept(
    app: App, feed: Feed, session: FakeSession, telegraph: FakeTelegraph
) -> None:
    user = await make_user(app)
    post = await seed(app, user, "Пост", url=None, source="telegram", content=POST, summary=None)

    async def other_tap_meanwhile() -> None:
        async with app.sessions.begin() as db:
            row = await db.merge(post)
            row.telegraph_url = "https://telegra.ph/first"

    telegraph.meanwhile = other_tap_meanwhile

    await feed(callback(CHAT, card_data("t", "q", post), message_id=CARD))

    assert (await load(app, post.id)).telegraph_url == "https://telegra.ph/first"
    assert buttons(edited(session).reply_markup)[-1] == [("📖 Читать", "https://telegra.ph/first")]
