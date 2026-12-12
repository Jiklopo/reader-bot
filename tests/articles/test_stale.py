from datetime import timedelta

import pytest

from reader.app import App
from reader.articles.callbacks import CardAction, OpenArticle, to_qt
from reader.articles.models import Article
from tests.conftest import Feed
from tests.support.articles import (
    CHAT,
    all_articles,
    answers,
    buttons,
    card_data,
    edited,
    load,
    make_user,
    open_data,
    seed,
    shown,
)
from tests.support.fake_session import FakeSession
from tests.support.fakes import FakeTelegraph
from tests.support.updates import callback, link

CARD = 900
STALE = "Уже обновлено"


def state(rows: list[Article]) -> list[tuple[object, ...]]:
    return [(row.status, row.processing_status, row.read_at, row.deleted_at, row.telegraph_url) for row in rows]


@pytest.mark.parametrize("action", ["n", "r", "d", "t", "y"])
async def test_action_on_already_read_article_changes_nothing_and_shows_next(
    app: App, feed: Feed, session: FakeSession, telegraph: FakeTelegraph, action: str
) -> None:
    user = await make_user(app)
    first = await seed(app, user, "first", minute=1, url=None, processing_status="failed", summary=None)
    await feed(callback(CHAT, card_data("r", "q", first), message_id=CARD))
    _ = await seed(app, user, "second", minute=2)
    before = state(await all_articles(app))
    session.clear()

    await feed(callback(CHAT, card_data(action, "q", first), message_id=CARD))
    await app.processor.drain()

    assert state(await all_articles(app)) == before
    assert shown(session).startswith("second\n")
    assert [answer.text for answer in answers(session)] == [STALE]
    assert telegraph.pages == []


async def test_double_tap_on_read_acts_once(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    first = await seed(app, user, "first", minute=1)
    second = await seed(app, user, "second", minute=2)
    _ = await seed(app, user, "third", minute=3)

    await feed(callback(CHAT, card_data("r", "q", first), message_id=CARD))
    read_at = (await load(app, first.id)).read_at
    await feed(callback(CHAT, card_data("r", "q", first), message_id=CARD))

    assert (await load(app, first.id)).read_at == read_at
    assert (await load(app, second.id)).status == "unread"
    assert shown(session).startswith("second\n")
    assert [answer.text for answer in answers(session)] == [None, STALE]


async def test_restored_article_with_new_queue_time_is_stale(app: App, feed: Feed, session: FakeSession) -> None:
    _ = await make_user(app)
    await feed(link(CHAT, "https://example.com/a"))
    await app.processor.drain()
    [old] = await all_articles(app)
    await feed(callback(CHAT, card_data("d", "q", old), message_id=CARD))
    await feed(link(CHAT, "https://example.com/a"))
    [restored] = await all_articles(app)
    assert restored.queued_at > old.queued_at
    session.clear()

    await feed(callback(CHAT, card_data("r", "q", old), message_id=CARD))

    assert (await load(app, old.id)).status == "unread"
    assert shown(session).startswith("https://example.com/a\n")
    assert [answer.text for answer in answers(session)] == [STALE]


async def test_queue_time_mismatch_by_one_microsecond_is_stale(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    article = await seed(app, user, "only")
    data = CardAction(a="r", m="q", id=article.id, qt=to_qt(article.queued_at) + 1).pack()

    await feed(callback(CHAT, data, message_id=CARD))

    assert (await load(app, article.id)).status == "unread"
    assert [answer.text for answer in answers(session)] == [STALE]
    assert edited(session).text == "🎉 Всё прочитано"


async def test_missing_article_shows_next_after_cursor(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    earlier = await seed(app, user, "earlier", minute=1)
    later = await seed(app, user, "later", minute=5)
    data = CardAction(a="d", m="q", id=later.id + 50, qt=to_qt(earlier.queued_at + timedelta(minutes=2))).pack()

    await feed(callback(CHAT, data, message_id=CARD))

    assert shown(session).startswith("later\n")
    assert [answer.text for answer in answers(session)] == [STALE]
    assert [row.status for row in await all_articles(app)] == ["unread", "unread"]


async def test_stale_random_card_shows_a_random_unread_article(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    gone = await seed(app, user, "gone", minute=1, status="deleted")
    left = await seed(app, user, "left", minute=0)

    await feed(callback(CHAT, card_data("r", "r", gone), message_id=CARD))

    assert shown(session).startswith("left\n")
    assert buttons(edited(session).reply_markup)[0] == [("🎲 Ещё случайная", card_data("n", "r", left))]
    assert [answer.text for answer in answers(session)] == [STALE]
    assert (await load(app, gone.id)).status == "deleted"


async def test_stale_list_item_opens_next_after_it(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    gone = await seed(app, user, "gone", minute=1, status="read")
    before = await seed(app, user, "before", minute=0)
    _ = await seed(app, user, "after", minute=2)

    await feed(callback(CHAT, open_data(gone), message_id=CARD))
    assert shown(session).startswith("after\n")

    shifted = OpenArticle(id=before.id, qt=to_qt(before.queued_at) + 1).pack()
    await feed(callback(CHAT, shifted, message_id=CARD))
    assert shown(session).startswith("after\n")
    assert [answer.text for answer in answers(session)] == [STALE, STALE]
