import asyncio
from pathlib import Path

import httpx
import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import CallbackQuery, Update, User

from reader.app import App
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
    seed,
    sent,
    shown,
)
from tests.support.fake_session import FakeSession
from tests.support.fakes import FakeSummarizer
from tests.support.recorder import Recorder
from tests.support.updates import callback, command, link

CARD = 900
FIXTURES = Path(__file__).parent / "fixtures"
HABR_URL = "https://habr.com/ru/articles/1119024/"
HABR_TITLE = "Qwen4 вставляет иероглифы в русский текст. Нашёл причину и убрал одним параметром"


async def test_next_shows_oldest_unread_with_title_summary_link_and_buttons(
    app: App, feed: Feed, session: FakeSession
) -> None:
    user = await make_user(app)
    _ = await seed(app, user, "older read", minute=0, status="read")
    _ = await seed(app, user, "newest", minute=5)
    oldest = await seed(app, user, "oldest", minute=1)

    await feed(command(CHAT, "next"))

    card = sent(session)
    assert card.text == "oldest\n\nСаммари.\n\nhttps://example.com/oldest"
    assert buttons(card.reply_markup) == [
        [("Следующая", card_data("n", "q", oldest))],
        [("Прочитано", card_data("r", "q", oldest)), ("Удалить", card_data("d", "q", oldest))],
    ]


async def test_next_on_empty_queue_says_all_read(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    _ = await seed(app, user, "done", status="read")
    _ = await seed(app, user, "gone", status="deleted")

    await feed(command(CHAT, "next"))

    assert (sent(session).text, sent(session).reply_markup) == ("🎉 Всё прочитано", None)


async def test_next_button_edits_the_same_card_without_changing_state(
    app: App, feed: Feed, session: FakeSession
) -> None:
    user = await make_user(app)
    first = await seed(app, user, "first", minute=1)
    second = await seed(app, user, "second", minute=2)

    await feed(callback(CHAT, card_data("n", "q", first), message_id=CARD))

    card = edited(session)
    assert (card.chat_id, card.message_id) == (CHAT, CARD)
    assert shown(session).startswith("second\n")
    assert buttons(card.reply_markup)[0] == [("Следующая", card_data("n", "q", second))]
    assert [(row.status, row.read_at, row.deleted_at) for row in await all_articles(app)] == [
        ("unread", None, None)
    ] * 2
    assert [answer.text for answer in answers(session)] == [None]
    assert session.of(SendMessage) == []


async def test_next_breaks_queued_at_ties_by_id(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    first = await seed(app, user, "first", minute=1)
    _ = await seed(app, user, "second", minute=1)

    await feed(command(CHAT, "next"))
    await feed(callback(CHAT, card_data("n", "q", first), message_id=CARD))

    assert sent(session).text.startswith("first\n")
    assert shown(session).startswith("second\n")


async def test_next_at_the_end_of_queue_says_all_read(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    _ = await seed(app, user, "first", minute=1)
    last = await seed(app, user, "last", minute=2)

    await feed(callback(CHAT, card_data("n", "q", last), message_id=CARD))

    assert (edited(session).text, edited(session).reply_markup) == ("🎉 Всё прочитано", None)
    assert len(answers(session)) == 1


async def test_read_marks_article_read_and_shows_next(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    first = await seed(app, user, "first", minute=1)
    _ = await seed(app, user, "second", minute=2)

    await feed(callback(CHAT, card_data("r", "q", first), message_id=CARD))

    row = await load(app, first.id)
    assert (row.status, row.deleted_at) == ("read", None)
    assert row.read_at is not None
    assert row.read_at > first.queued_at
    assert shown(session).startswith("second\n")
    assert edited(session).message_id == CARD
    assert len(answers(session)) == 1


async def test_delete_keeps_row_marks_deleted_and_shows_next(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    only = await seed(app, user, "only", minute=1)

    await feed(callback(CHAT, card_data("d", "q", only), message_id=CARD))

    [row] = await all_articles(app)
    assert (row.id, row.status, row.read_at) == (only.id, "deleted", None)
    assert row.deleted_at is not None
    assert row.deleted_at > only.queued_at
    assert edited(session).text == "🎉 Всё прочитано"


async def test_failed_article_card_shows_link_and_retry(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    failed = await seed(
        app, user, "https://example.com/x", url="https://example.com/x", processing_status="failed", summary=None
    )

    await feed(command(CHAT, "next"))

    card = sent(session)
    assert card.text == "https://example.com/x\n\nhttps://example.com/x"
    assert buttons(card.reply_markup)[-1] == [("🔄 Повторить", card_data("y", "q", failed))]


async def test_failed_post_card_shows_no_body(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    _ = await seed(
        app, user, "Пост", url=None, source="telegram", content="Пост\nтекст", processing_status="failed", summary=None
    )

    await feed(command(CHAT, "next"))

    assert sent(session).text == "Пост"


async def test_pending_article_card_says_summary_is_coming(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    _ = await seed(app, user, "pending", processing_status="pending", summary=None)

    await feed(command(CHAT, "next"))

    assert sent(session).text == "pending\n\n⏳ саммари готовится\n\nhttps://example.com/pending"
    assert "🔄 Повторить" not in str(sent(session).reply_markup)


async def test_short_post_without_link_shows_text_and_read_button(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    post = await seed(app, user, "Пост", url=None, source="telegram", content="Пост\nтекст", summary=None)

    await feed(command(CHAT, "next"))

    assert sent(session).text == "Пост\n\nПост\nтекст"
    assert buttons(sent(session).reply_markup)[-1] == [("📖 Читать", card_data("t", "q", post))]


async def test_card_text_is_capped_and_keeps_title_and_link(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    _ = await seed(app, user, "T" * 300, url="https://example.com/long", summary="s" * 5000)

    await feed(command(CHAT, "next"))

    text = sent(session).text
    assert len(text) == 4096
    assert text.startswith("T" * 255 + "…\n\nsss")
    assert text.endswith("s…\n\nhttps://example.com/long")


async def test_card_with_huge_link_keeps_the_whole_link(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    url = "https://example.com/" + "u" * (4096 - 256 - 4 - 1 - len("https://example.com/"))
    _ = await seed(app, user, "T" * 300, url=url, summary="long summary")

    await feed(command(CHAT, "next"))

    assert sent(session).text == "T" * 255 + "…\n\n…\n\n" + url


async def test_retry_on_failed_card_reprocesses_and_edits_the_save_message(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder, summarizer: FakeSummarizer
) -> None:
    _ = await make_user(app)
    await feed(link(CHAT, HABR_URL))
    await app.processor.drain()
    [failed] = await all_articles(app)
    assert failed.processing_status == "failed"
    http_recorder.responses = [
        httpx.Response(
            200, headers={"content-type": "text/html"}, content=(FIXTURES / "habr_ru_1119024.html").read_bytes()
        )
    ]
    session.clear()
    summarizer.gate = asyncio.Event()

    await feed(callback(CHAT, card_data("y", "q", failed), message_id=CARD))

    await summarizer.wait_for_calls(1)
    assert (await load(app, failed.id)).processing_status == "pending"
    [card] = session.of(EditMessageText)
    assert (card.message_id, card.text) == (CARD, f"{HABR_URL}\n\n⏳ саммари готовится\n\n{HABR_URL}")
    assert "🔄 Повторить" not in str(card.reply_markup)
    assert len(answers(session)) == 1
    summarizer.gate.set()
    await app.processor.drain()
    row = await load(app, failed.id)
    assert (row.processing_status, row.title) == ("done", HABR_TITLE)
    status = edited(session)
    assert (status.chat_id, status.message_id, status.text) == (CHAT, 1, f"✅ {HABR_TITLE}")


async def test_card_retry_is_processed_even_if_the_card_cannot_be_edited(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder
) -> None:
    _ = await make_user(app)
    await feed(link(CHAT, HABR_URL))
    await app.processor.drain()
    [failed] = await all_articles(app)
    http_recorder.responses = [
        httpx.Response(
            200, headers={"content-type": "text/html"}, content=(FIXTURES / "habr_ru_1119024.html").read_bytes()
        )
    ]
    session.fail_next(
        EditMessageText, TelegramBadRequest(EditMessageText(text="x"), "Bad Request: message can't be edited")
    )

    await feed(callback(CHAT, card_data("y", "q", failed), message_id=CARD))
    await app.processor.drain()

    row = await load(app, failed.id)
    assert (row.processing_status, row.title) == ("done", HABR_TITLE)
    status = edited(session)
    assert (status.message_id, status.text) == (1, f"✅ {HABR_TITLE}")


async def test_retry_on_card_that_is_not_failed_only_rerenders(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    article = await seed(app, user, "fine")

    await feed(callback(CHAT, card_data("y", "q", article), message_id=CARD))
    await app.processor.drain()

    assert (await load(app, article.id)).processing_status == "done"
    assert shown(session).startswith("fine\n")
    assert [answer.text for answer in answers(session)] == [None]


async def test_unchanged_card_edit_is_ignored(
    app: App, feed: Feed, session: FakeSession, caplog: pytest.LogCaptureFixture
) -> None:
    user = await make_user(app)
    article = await seed(app, user, "same")
    error = TelegramBadRequest(
        EditMessageText(text="x"), "Bad Request: message is not modified: specified new message content"
    )
    session.fail_next(EditMessageText, error)

    await feed(callback(CHAT, card_data("y", "q", article), message_id=CARD))

    assert len(answers(session)) == 1
    assert not any("failed" in message for message in caplog.messages)


async def test_other_edit_errors_are_logged(
    app: App, feed: Feed, session: FakeSession, caplog: pytest.LogCaptureFixture
) -> None:
    user = await make_user(app)
    article = await seed(app, user, "same")
    session.fail_next(
        EditMessageText, TelegramBadRequest(EditMessageText(text="x"), "Bad Request: message to edit not found")
    )
    update = callback(CHAT, card_data("y", "q", article), message_id=CARD)

    await feed(update)

    assert f"update {update.update_id} failed" in caplog.messages
    assert len(session.of(AnswerCallbackQuery)) == 1


async def test_callback_without_message_is_answered_without_edit(app: App, feed: Feed, session: FakeSession) -> None:
    user = await make_user(app)
    article = await seed(app, user, "only")
    sender = User(id=CHAT, is_bot=False, first_name="u")
    query = CallbackQuery(id="1", from_user=sender, chat_instance="c", data=card_data("r", "q", article))

    await feed(Update(update_id=1, callback_query=query))

    assert [type(call) for call in session.calls] == [AnswerCallbackQuery]
    assert (await load(app, article.id)).status == "read"


@pytest.mark.parametrize("action", ["n", "r", "d"])
async def test_card_actions_other_than_retry_do_not_start_processing(app: App, feed: Feed, action: str) -> None:
    user = await make_user(app)
    post = await seed(
        app, user, "Пост", url=None, source="telegram", content="Пост\nтекст", processing_status="pending", summary=None
    )

    await feed(callback(CHAT, card_data(action, "q", post), message_id=CARD))
    await app.processor.drain()

    assert (await load(app, post.id)).processing_status == "pending"
