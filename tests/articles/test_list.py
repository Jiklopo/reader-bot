from aiogram.methods import SendMessage

from reader.app import App
from reader.articles.callbacks import ListPage, to_qt
from reader.articles.models import Article
from reader.core.middleware import UserCtx
from tests.conftest import Feed
from tests.support.articles import (
    CHAT,
    Buttons,
    answers,
    buttons,
    card_data,
    edited,
    make_user,
    open_data,
    seed,
    sent,
    shown,
)
from tests.support.fake_session import FakeSession
from tests.support.updates import callback, command

LIST = 800


async def seed_many(app: App, user: UserCtx, count: int) -> list[Article]:
    return [await seed(app, user, f"article {index:02d}", minute=index) for index in range(count)]


def page_data(direction: str, article: Article) -> str:
    return ListPage(dir=direction, id=article.id, qt=to_qt(article.queued_at)).pack()  # pyright: ignore[reportArgumentType]


def expected(items: list[Article], back: Article | None = None, forward: Article | None = None) -> Buttons:
    rows: Buttons = [[(item.title, open_data(item))] for item in items]
    paging: list[tuple[str, str | None]] = [("◀️", page_data("b", back))] if back else []
    paging += [("▶️", page_data("f", forward))] if forward else []
    return [*rows, paging] if paging else rows


async def test_list_on_empty_queue_says_all_read(app: App, feed: Feed, session: FakeSession) -> None:
    _ = await make_user(app)

    await feed(command(CHAT, "list"))

    assert (sent(session).text, sent(session).reply_markup) == ("🎉 Всё прочитано", None)


async def test_list_pages_forward_and_back_by_ten(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    items = await seed_many(app, user, 25)

    await feed(command(CHAT, "list"))

    assert sent(session).text == "📚 Очередь"
    assert buttons(sent(session).reply_markup) == expected(items[:10], forward=items[9])

    await feed(callback(CHAT, page_data("f", items[9]), message_id=LIST))
    assert buttons(edited(session).reply_markup) == expected(items[10:20], back=items[10], forward=items[19])
    assert edited(session).message_id == LIST

    await feed(callback(CHAT, page_data("f", items[19]), message_id=LIST))
    assert buttons(edited(session).reply_markup) == expected(items[20:], back=items[20])

    await feed(callback(CHAT, page_data("b", items[20]), message_id=LIST))
    assert buttons(edited(session).reply_markup) == expected(items[10:20], back=items[10], forward=items[19])

    await feed(callback(CHAT, page_data("b", items[10]), message_id=LIST))
    assert buttons(edited(session).reply_markup) == expected(items[:10], forward=items[9])
    assert len(answers(session)) == 4
    assert len(session.of(SendMessage)) == 1


async def test_exactly_ten_unread_have_no_paging(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    items = await seed_many(app, user, 10)

    await feed(command(CHAT, "list"))

    assert buttons(sent(session).reply_markup) == expected(items)


async def test_list_skips_read_and_deleted_and_includes_pending(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    _ = await seed(app, user, "read", minute=1, status="read")
    _ = await seed(app, user, "deleted", minute=2, status="deleted")
    pending = await seed(app, user, "pending", minute=3, processing_status="pending", summary=None)
    failed = await seed(app, user, "failed", minute=4, processing_status="failed", summary=None)

    await feed(command(CHAT, "list"))

    assert buttons(sent(session).reply_markup) == expected([pending, failed])


async def test_long_titles_are_cut_to_forty_characters(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    _ = await seed(app, user, "x" * 40, minute=1)
    _ = await seed(app, user, "y" * 41, minute=2)

    await feed(command(CHAT, "list"))

    assert [row[0][0] for row in buttons(sent(session).reply_markup)] == ["x" * 40, "y" * 40 + "…"]


async def test_opened_card_continues_next_from_that_article(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    items = await seed_many(app, user, 5)

    await feed(callback(CHAT, open_data(items[2]), message_id=LIST))

    card = edited(session)
    assert (card.message_id, card.text) == (LIST, "article 02\n\nСаммари.\n\nhttps://example.com/article-02")
    assert buttons(card.reply_markup)[0] == [("Следующая", card_data("n", "q", items[2]))]
    assert [answer.text for answer in answers(session)] == [None]

    await feed(callback(CHAT, card_data("n", "q", items[2]), message_id=LIST))
    assert shown(session).startswith("article 03\n")


async def test_page_whose_neighbours_are_gone_falls_back_to_first_page(
    app: App, feed: Feed, session: FakeSession
) -> None:
    user = await make_user(app)
    items = await seed_many(app, user, 3)
    gone = await seed(app, user, "gone", minute=10, status="read")

    await feed(callback(CHAT, page_data("f", gone), message_id=LIST))
    assert buttons(edited(session).reply_markup) == expected(items)

    await feed(callback(CHAT, page_data("b", items[0]), message_id=LIST))
    assert buttons(edited(session).reply_markup) == expected(items)


async def test_page_after_everything_was_read_says_all_read(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    gone = await seed(app, user, "gone", status="read")

    await feed(callback(CHAT, page_data("f", gone), message_id=LIST))

    assert (edited(session).text, edited(session).reply_markup) == ("🎉 Всё прочитано", None)


async def test_pages_follow_queue_time_then_id_not_insertion_order(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    inserted = [await seed(app, user, f"article {index:02d}", minute=(30 - index) // 2) for index in range(24)]
    items = sorted(inserted, key=lambda item: (item.queued_at, item.id))
    assert items != inserted

    await feed(command(CHAT, "list"))
    assert buttons(sent(session).reply_markup) == expected(items[:10], forward=items[9])

    await feed(callback(CHAT, page_data("f", items[9]), message_id=LIST))
    assert buttons(edited(session).reply_markup) == expected(items[10:20], back=items[10], forward=items[19])

    await feed(callback(CHAT, page_data("f", items[19]), message_id=LIST))
    await feed(callback(CHAT, page_data("b", items[20]), message_id=LIST))
    assert buttons(edited(session).reply_markup) == expected(items[10:20], back=items[10], forward=items[19])

    await feed(callback(CHAT, page_data("b", items[10]), message_id=LIST))
    assert buttons(edited(session).reply_markup) == expected(items[:10], forward=items[9])
