from aiogram.methods import EditMessageText

from reader.app import App
from reader.articles.callbacks import RetrySave
from tests.conftest import Feed
from tests.support.articles import (
    CHAT,
    OTHER_CHAT,
    all_articles,
    answers,
    card_data,
    edited,
    make_user,
    open_data,
    seed,
    sent,
)
from tests.support.fake_session import FakeSession
from tests.support.fakes import FakeTelegraph
from tests.support.updates import callback, command, link

CARD = 900


async def test_each_user_sees_only_their_own_queue(app: App, feed: Feed, session: FakeSession) -> None:
    owner = await make_user(app, CHAT)
    _ = await make_user(app, OTHER_CHAT)
    _ = await seed(app, owner, "private")

    for name in ("next", "random", "list"):
        await feed(command(OTHER_CHAT, name))

        assert (sent(session).chat_id, sent(session).text) == (OTHER_CHAT, "🎉 Всё прочитано")


async def test_callbacks_on_someone_elses_article_change_nothing(
    app: App, feed: Feed, session: FakeSession, telegraph: FakeTelegraph
) -> None:
    owner = await make_user(app, CHAT)
    _ = await make_user(app, OTHER_CHAT)
    article = await seed(app, owner, "private", url=None, source="telegram", content="text", processing_status="failed")
    before = [(row.status, row.processing_status, row.telegraph_url) for row in await all_articles(app)]

    for action in ("n", "r", "d", "t", "y"):
        await feed(callback(OTHER_CHAT, card_data(action, "q", article), message_id=CARD))
        assert edited(session).text == "🎉 Всё прочитано"
    await feed(callback(OTHER_CHAT, open_data(article), message_id=CARD))
    await feed(callback(OTHER_CHAT, RetrySave(id=article.id).pack(), message_id=CARD))
    await app.processor.drain()

    after = [(row.status, row.processing_status, row.telegraph_url) for row in await all_articles(app)]
    assert after == before
    assert telegraph.pages == []
    assert [answer.text for answer in answers(session)] == ["Уже обновлено"] * 6 + [None]
    assert "private" not in " ".join(call.text or "" for call in session.of(EditMessageText))


async def test_same_link_is_saved_separately_per_user(app: App, feed: Feed, session: FakeSession) -> None:
    _ = await make_user(app, CHAT)
    _ = await make_user(app, OTHER_CHAT)

    await feed(link(CHAT, "https://example.com/shared"))
    await feed(link(OTHER_CHAT, "https://example.com/shared"))
    await app.processor.drain()

    rows = await all_articles(app)
    assert len({row.user_id for row in rows}) == 2
    assert [call.text for call in session.of(EditMessageText)] == [
        "⚠️ https://example.com/shared сохранён без саммари"
    ] * 2
