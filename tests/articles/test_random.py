from aiogram.methods import SendMessage

from reader.app import App
from tests.conftest import Feed
from tests.support.articles import CHAT, answers, buttons, card_data, edited, load, make_user, seed, sent, shown
from tests.support.fake_session import FakeSession
from tests.support.updates import callback, command

CARD = 900


async def test_random_on_empty_queue_says_all_read(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    _ = await seed(app, user, "done", status="read")

    await feed(command(CHAT, "random"))

    assert (sent(session).text, sent(session).reply_markup) == ("🎉 Всё прочитано", None)


async def test_random_shows_only_unread_with_random_mode_buttons(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    _ = await seed(app, user, "read", minute=1, status="read")
    _ = await seed(app, user, "deleted", minute=2, status="deleted")
    unread = await seed(app, user, "unread", minute=3, processing_status="pending", summary=None)

    for _ in range(10):
        await feed(command(CHAT, "random"))

        assert sent(session).text == "unread\n\n⏳ саммари готовится\n\nhttps://example.com/unread"
    assert buttons(sent(session).reply_markup) == [
        [("🎲 Ещё случайная", card_data("n", "r", unread))],
        [("Прочитано", card_data("r", "r", unread)), ("Удалить", card_data("d", "r", unread))],
    ]


async def test_random_eventually_shows_every_unread_article(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    for index in range(3):
        _ = await seed(app, user, f"a{index}", minute=index)

    for _ in range(60):
        await feed(command(CHAT, "random"))

    assert {call.text.partition("\n")[0] for call in session.of(SendMessage)} == {"a0", "a1", "a2"}


async def test_another_random_shows_a_different_article(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    first = await seed(app, user, "first", minute=1)
    second = await seed(app, user, "second", minute=2)

    for current, other in [(first, "second"), (second, "first")] * 3:
        await feed(callback(CHAT, card_data("n", "r", current), message_id=CARD))

        assert shown(session).startswith(f"{other}\n")
        assert edited(session).message_id == CARD
    assert [answer.text for answer in answers(session)] == [None] * 6


async def test_another_random_with_single_article_shows_it_again(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    only = await seed(app, user, "only")

    await feed(callback(CHAT, card_data("n", "r", only), message_id=CARD))

    assert shown(session).startswith("only\n")
    assert buttons(edited(session).reply_markup)[0] == [("🎲 Ещё случайная", card_data("n", "r", only))]


async def test_read_in_random_mode_marks_read_and_shows_another_random(
    app: App, feed: Feed, session: FakeSession
) -> None:
    user = await make_user(app)
    first = await seed(app, user, "first", minute=1)
    second = await seed(app, user, "second", minute=2)

    await feed(callback(CHAT, card_data("r", "r", second), message_id=CARD))

    assert (await load(app, second.id)).status == "read"
    assert shown(session).startswith("first\n")
    assert buttons(edited(session).reply_markup)[0] == [("🎲 Ещё случайная", card_data("n", "r", first))]

    await feed(callback(CHAT, card_data("d", "r", first), message_id=CARD))

    assert (await load(app, first.id)).status == "deleted"
    assert edited(session).text == "🎉 Всё прочитано"
