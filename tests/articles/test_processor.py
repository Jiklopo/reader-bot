import asyncio
import logging
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import Chat, InlineKeyboardButton, InlineKeyboardMarkup, MessageOriginChannel
from sqlalchemy import select

from reader.app import App
from reader.articles.helpers import head_tail
from reader.articles.ingestion import Candidate, IngestionService, IngestResult, Outcome, link_candidate, post_candidate
from reader.articles.models import Article
from reader.articles.queue import QueueService
from reader.articles.repository import ArticleRepository
from reader.articles.summarizer import SummarizeError
from reader.core.middleware import UserCtx
from reader.users.repository import UserRepository
from tests.conftest import add_user
from tests.support.fake_session import FIXED_DT, FakeSession
from tests.support.fakes import DEFAULT_SUMMARY, FakeSummarizer
from tests.support.recorder import Recorder

FIXTURES = Path(__file__).parent / "fixtures"
HABR_URL = "https://habr.com/ru/articles/1119024/"
HABR_TITLE = "Qwen4 вставляет иероглифы в русский текст. Нашёл причину и убрал одним параметром"
CHAT = 1001
HTML = {"content-type": "text/html; charset=utf-8"}


def habr_page() -> httpx.Response:
    return httpx.Response(200, headers=HTML, content=(FIXTURES / "habr_ru_1119024.html").read_bytes())


def long_text(count: int) -> str:
    return "Длинный пост\n" + " ".join(f"слово{index}" for index in range(count))


def email_candidate(content: str, key: str = "email:abc") -> Candidate:
    return Candidate(source="email", dedup_key=key, url=None, title="Newsletter", content=content)


@pytest.fixture
async def user(app: App) -> UserCtx:
    await add_user(app, CHAT)
    async with app.sessions.begin() as session:
        found = await UserRepository(session).by_telegram_id(CHAT)
    assert found is not None
    return UserCtx(id=found.id, telegram_id=found.telegram_id, email=found.email)


async def save(app: App, user: UserCtx, candidate: Candidate, message_id: int | None = 500) -> int:
    async with app.sessions.begin() as session:
        service = IngestionService(ArticleRepository(session))
        result = await service.ingest(user, candidate)
    if message_id is not None:
        await app.processor.attach_status(result.article_id, CHAT, message_id)
    return result.article_id


async def load(app: App, article_id: int) -> Article:
    async with app.sessions.begin() as session:
        found = await session.get(Article, article_id)
    assert found is not None
    return found


def retry_markup(article_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🔄 Повторить", callback_data=f"s:{article_id}")]]
    )


async def process(app: App, article_id: int) -> None:
    _ = app.processor.schedule(article_id)
    await app.processor.drain()


async def test_link_is_fetched_extracted_summarized_and_save_message_edited(
    app: App, user: UserCtx, session: FakeSession, http_recorder: Recorder, summarizer: FakeSummarizer
) -> None:
    http_recorder.responses = [habr_page()]
    article_id = await save(app, user, link_candidate(HABR_URL))

    await process(app, article_id)

    row = await load(app, article_id)
    assert (row.processing_status, row.status) == ("done", "unread")
    assert row.title == HABR_TITLE
    assert row.content.startswith("Китайские слова в ответах Qwen4")
    assert row.summary == DEFAULT_SUMMARY
    assert summarizer.inputs == [head_tail(row.content)]
    [edit] = session.of(EditMessageText)
    assert (edit.chat_id, edit.message_id) == (CHAT, 500)
    assert edit.text == f"✅ {HABR_TITLE}"
    assert edit.reply_markup is None


async def test_untitled_page_keeps_url_as_title(
    app: App, user: UserCtx, session: FakeSession, http_recorder: Recorder
) -> None:
    paragraphs = "".join(f"<p>Paragraph {index} with enough words to count as article text.</p>" for index in range(40))
    body = f"<html><body><article>{paragraphs}</article></body></html>"
    http_recorder.responses = [httpx.Response(200, headers=HTML, content=body.encode())]
    article_id = await save(app, user, link_candidate("https://example.com/untitled"))

    await process(app, article_id)

    row = await load(app, article_id)
    assert row.processing_status == "done"
    assert row.title == "https://example.com/untitled"
    assert session.last(EditMessageText).text == "✅ https://example.com/untitled"


async def test_fetch_failure_marks_failed_keeps_url_title_and_offers_retry(
    app: App, user: UserCtx, session: FakeSession, http_recorder: Recorder, summarizer: FakeSummarizer
) -> None:
    http_recorder.responses = [httpx.Response(404)]
    article_id = await save(app, user, link_candidate("https://habr.com/gone"))

    await process(app, article_id)

    row = await load(app, article_id)
    assert (row.processing_status, row.title, row.content, row.summary) == (
        "failed",
        "https://habr.com/gone",
        "",
        None,
    )
    assert summarizer.inputs == []
    [edit] = session.of(EditMessageText)
    assert (edit.chat_id, edit.message_id) == (CHAT, 500)
    assert edit.text == "⚠️ https://habr.com/gone сохранён без саммари"
    assert edit.reply_markup == retry_markup(article_id)


async def test_extract_failure_marks_failed(
    app: App, user: UserCtx, session: FakeSession, http_recorder: Recorder, caplog: pytest.LogCaptureFixture
) -> None:
    http_recorder.responses = [httpx.Response(200, headers=HTML, content=b"<html><body></body></html>")]
    article_id = await save(app, user, link_candidate("https://example.com/empty"))

    await process(app, article_id)

    row = await load(app, article_id)
    assert (row.processing_status, row.content) == ("failed", "")
    assert session.last(EditMessageText).text == "⚠️ https://example.com/empty сохранён без саммари"
    assert f"article {article_id} failed: no article text at https://example.com/empty" in caplog.messages


async def test_summary_failure_keeps_extracted_text(
    app: App, user: UserCtx, http_recorder: Recorder, summarizer: FakeSummarizer, caplog: pytest.LogCaptureFixture
) -> None:
    http_recorder.responses = [habr_page()]
    summarizer.error = SummarizeError("overloaded")
    article_id = await save(app, user, link_candidate(HABR_URL))

    await process(app, article_id)

    row = await load(app, article_id)
    assert (row.processing_status, row.title, row.summary) == ("failed", HABR_TITLE, None)
    assert row.content.startswith("Китайские слова")
    assert f"article {article_id} failed: overloaded" in caplog.messages


async def test_unexpected_error_is_logged_and_marks_failed(
    app: App, user: UserCtx, session: FakeSession, summarizer: FakeSummarizer, caplog: pytest.LogCaptureFixture
) -> None:
    summarizer.error = RuntimeError("boom")
    article_id = await save(app, user, email_candidate("text"))

    await process(app, article_id)

    assert (await load(app, article_id)).processing_status == "failed"
    [record] = [r for r in caplog.records if r.message == f"article {article_id} failed unexpectedly"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None
    assert session.last(EditMessageText).text == "⚠️ Newsletter сохранён без саммари"


async def test_short_post_is_done_without_summary(
    app: App, user: UserCtx, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    article_id = await save(app, user, post_candidate("Короткий пост\nпро всё", None))

    await process(app, article_id)

    row = await load(app, article_id)
    assert (row.processing_status, row.summary) == ("done", None)
    assert summarizer.inputs == []
    assert session.last(EditMessageText).text == "✅ Короткий пост"


@pytest.mark.parametrize("count", [100, 2500])
async def test_long_post_summary_input_is_head_tail(
    app: App, user: UserCtx, summarizer: FakeSummarizer, count: int
) -> None:
    text = long_text(count)
    article_id = await save(app, user, post_candidate(text, None))

    await process(app, article_id)

    row = await load(app, article_id)
    assert (row.processing_status, row.summary, row.content) == ("done", DEFAULT_SUMMARY, text)
    assert summarizer.inputs == [head_tail(text)]
    assert ("[…]" in summarizer.inputs[0]) is (count > 2000)


async def test_email_summary_input_is_head_tail(app: App, user: UserCtx, summarizer: FakeSummarizer) -> None:
    text = long_text(3000)
    article_id = await save(app, user, email_candidate(text))

    await process(app, article_id)

    assert summarizer.inputs == [head_tail(text)]
    assert len(summarizer.inputs[0].split()) == 2001
    assert (await load(app, article_id)).processing_status == "done"


async def test_failed_post_without_link_reports_its_title(
    app: App, user: UserCtx, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    summarizer.error = SummarizeError("refusal")
    article_id = await save(app, user, post_candidate(long_text(100), None))

    await process(app, article_id)

    assert session.last(EditMessageText).text == "⚠️ Длинный пост сохранён без саммари"


async def test_status_text_is_capped_at_telegram_limit(
    app: App, user: UserCtx, session: FakeSession, http_recorder: Recorder
) -> None:
    http_recorder.responses = [httpx.Response(404)]
    url = "https://example.com/" + "a" * 5000
    article_id = await save(app, user, link_candidate(url))

    await process(app, article_id)

    text = session.last(EditMessageText).text
    assert text == f"⚠️ {url} сохранён без саммари"[:4096]


async def test_without_save_message_nothing_is_edited(app: App, user: UserCtx, session: FakeSession) -> None:
    article_id = await save(app, user, email_candidate("text"), message_id=None)

    await process(app, article_id)

    assert (await load(app, article_id)).processing_status == "done"
    assert session.of(EditMessageText) == []


@pytest.mark.parametrize("error", ["bad_request", "network"])
async def test_edit_errors_are_logged_never_fatal(
    app: App, user: UserCtx, session: FakeSession, caplog: pytest.LogCaptureFixture, error: str
) -> None:
    edit = EditMessageText(text="x")
    failure = (
        TelegramBadRequest(method=edit, message="Bad Request: message to edit not found")
        if error == "bad_request"
        else TelegramNetworkError(method=edit, message="down")
    )
    session.fail_next(EditMessageText, failure)
    first = await save(app, user, email_candidate("one", "email:1"))
    second = await save(app, user, email_candidate("two", "email:2"), message_id=501)

    await process(app, first)
    await process(app, second)

    assert (await load(app, first)).processing_status == "done"
    assert session.last(EditMessageText).message_id == 501
    expected = (
        f"cannot edit status of article {first}: Telegram server says - Bad Request: message to edit not found"
        if error == "bad_request"
        else f"processing article {first} crashed"
    )
    assert expected in caplog.messages


async def test_missing_or_finished_articles_are_skipped(
    app: App, user: UserCtx, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    article_id = await save(app, user, email_candidate("text"))
    await process(app, article_id)
    session.clear()

    await process(app, article_id)
    await process(app, 999_999)

    assert summarizer.inputs == ["text"]
    assert session.calls == []


async def test_schedule_returns_the_in_flight_task(app: App, user: UserCtx, summarizer: FakeSummarizer) -> None:
    summarizer.gate = asyncio.Event()
    article_id = await save(app, user, email_candidate("text"))

    task = app.processor.schedule(article_id)
    again = app.processor.schedule(article_id)

    assert again is task
    summarizer.gate.set()
    await app.processor.drain()
    assert summarizer.inputs == ["text"]
    assert app.processor.schedule(article_id) is not task
    await app.processor.drain()


async def test_schedule_right_after_a_run_finished_starts_a_new_run(
    app: App, user: UserCtx, session: FakeSession
) -> None:
    article_id = await save(app, user, email_candidate("text"))
    first = app.processor.schedule(article_id)
    _ = await session.wait_for(EditMessageText)

    second = app.processor.schedule(article_id)

    assert first.done()
    assert second is not first
    assert not second.done()
    await app.processor.drain()
    assert second.done()


async def test_retry_while_failure_is_being_reported_runs_again(
    app: App, user: UserCtx, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    summarizer.error = SummarizeError("down")
    article_id = await save(app, user, email_candidate("text"))
    gate = session.gates[EditMessageText] = asyncio.Event()
    first = app.processor.schedule(article_id)
    _ = await session.wait_for(EditMessageText)
    summarizer.error = None
    async with app.sessions.begin() as db:
        assert await QueueService(ArticleRepository(db)).retry_owned(user, article_id)

    again = app.processor.schedule(article_id)

    assert again is first
    gate.set()
    await app.processor.drain()
    assert (await load(app, article_id)).processing_status == "done"
    assert summarizer.inputs == ["text", "text"]
    assert [call.text for call in session.of(EditMessageText)] == [
        "⚠️ Newsletter сохранён без саммари",
        "✅ Newsletter",
    ]


async def test_schedule_while_running_does_not_run_a_finished_article_again(
    app: App, user: UserCtx, summarizer: FakeSummarizer
) -> None:
    summarizer.gate = asyncio.Event()
    article_id = await save(app, user, email_candidate("text"))
    _ = app.processor.schedule(article_id)
    await summarizer.wait_for_calls(1)

    _ = app.processor.schedule(article_id)
    summarizer.gate.set()
    await app.processor.drain()

    assert summarizer.inputs == ["text"]
    assert (await load(app, article_id)).processing_status == "done"


async def test_row_committed_before_schedule_is_processed_and_visible(app: App, user: UserCtx) -> None:
    article_id = await save(app, user, email_candidate("text"))

    await process(app, article_id)

    async with app.sessions() as session:
        row = await session.get(Article, article_id)
        assert row is not None
        assert (row.processing_status, row.summary) == ("done", DEFAULT_SUMMARY)


async def test_at_most_three_articles_are_processed_concurrently(
    app: App, user: UserCtx, summarizer: FakeSummarizer
) -> None:
    summarizer.gate = asyncio.Event()
    ids = [await save(app, user, email_candidate(f"text {index}", f"email:{index}")) for index in range(5)]

    for article_id in ids:
        _ = app.processor.schedule(article_id)
    await summarizer.wait_for_calls(3)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(summarizer.wait_for_calls(4), timeout=0.2)
    summarizer.gate.set()
    await app.processor.drain()

    assert summarizer.max_active == 3
    assert len(summarizer.inputs) == 5
    assert {(await load(app, article_id)).processing_status for article_id in ids} == {"done"}


async def test_startup_resumes_pending_articles_and_edits_their_messages(
    app: App, user: UserCtx, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    first = await save(app, user, email_candidate("one", "email:1"), message_id=600)
    second = await save(app, user, post_candidate(long_text(100), None), message_id=601)
    done = await save(app, user, email_candidate("done", "email:3"), message_id=602)
    async with app.sessions.begin() as db:
        row = await db.get(Article, done)
        assert row is not None
        row.processing_status = "done"

    await app.dispatcher.emit_startup(bot=app.bot)
    await app.processor.drain()

    assert summarizer.inputs == ["one", head_tail(long_text(100))]
    assert [(await load(app, article_id)).processing_status for article_id in (first, second, done)] == ["done"] * 3
    assert sorted(edit.message_id or 0 for edit in session.of(EditMessageText)) == [600, 601]


async def test_shutdown_leaves_rows_pending_and_next_start_finishes_them(
    app: App, user: UserCtx, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    summarizer.gate = asyncio.Event()
    article_id = await save(app, user, email_candidate("text"))
    task = app.processor.schedule(article_id)
    await summarizer.wait_for_calls(1)

    await app.processor.shutdown()

    assert task.done()
    assert (await load(app, article_id)).processing_status == "pending"
    assert session.of(EditMessageText) == []
    summarizer.gate.set()
    await app.processor.resume_pending()
    await app.processor.drain()
    row = await load(app, article_id)
    assert (row.processing_status, row.summary) == ("done", DEFAULT_SUMMARY)
    assert session.last(EditMessageText).text == "✅ Newsletter"


async def test_app_close_shuts_down_processor_and_clients(app: App, user: UserCtx, summarizer: FakeSummarizer) -> None:
    summarizer.gate = asyncio.Event()
    article_id = await save(app, user, email_candidate("text"))
    task = app.processor.schedule(article_id)
    await summarizer.wait_for_calls(1)

    await app.dispatcher.emit_shutdown(bot=app.bot)

    assert task.cancelled()
    assert summarizer.closed
    assert app.http_client.is_closed
    assert (await load(app, article_id)).processing_status == "pending"


async def test_channel_post_with_link_is_never_fetched(
    app: App, user: UserCtx, http_recorder: Recorder, summarizer: FakeSummarizer
) -> None:
    origin = MessageOriginChannel(date=FIXED_DT, chat=Chat(id=-1001, type="channel", username="chan"), message_id=9)
    article_id = await save(app, user, post_candidate(long_text(100), origin))

    await process(app, article_id)

    row = await load(app, article_id)
    assert (row.url, row.processing_status, row.content) == ("https://t.me/chan/9", "done", long_text(100))
    assert http_recorder.requests == []
    assert summarizer.inputs == [long_text(100)]


async def test_drain_tolerates_cancelled_tasks(app: App, user: UserCtx, summarizer: FakeSummarizer) -> None:
    summarizer.gate = asyncio.Event()
    article_id = await save(app, user, email_candidate("text"))
    task = app.processor.schedule(article_id)
    await summarizer.wait_for_calls(1)

    _ = task.cancel()
    await app.processor.drain()

    assert (await load(app, article_id)).processing_status == "pending"
    summarizer.gate.set()
    assert app.processor.schedule(article_id) is not task
    await app.processor.drain()
    assert (await load(app, article_id)).processing_status == "done"


async def test_pending_ids_follow_queue_order(app: App, user: UserCtx) -> None:
    first = await save(app, user, email_candidate("one", "email:1"))
    second = await save(app, user, email_candidate("two", "email:2"))
    third = await save(app, user, email_candidate("three", "email:3"))
    async with app.sessions.begin() as session:
        rows = {row.id: row for row in await session.scalars(select(Article))}
        rows[first].queued_at = rows[third].queued_at + timedelta(minutes=1)
        rows[second].queued_at = rows[third].queued_at

    async with app.sessions.begin() as session:
        ids = await ArticleRepository(session).pending_ids()

    assert list(ids) == [second, third, first]


async def test_status_attached_after_processing_finished_is_edited_at_once(
    app: App, user: UserCtx, session: FakeSession
) -> None:
    article_id = await save(app, user, email_candidate("text"), message_id=None)
    await process(app, article_id)
    assert session.of(EditMessageText) == []

    await app.processor.attach_status(article_id, CHAT, 700)

    row = await load(app, article_id)
    assert (row.status_chat_id, row.status_message_id) == (CHAT, 700)
    [edit] = session.of(EditMessageText)
    assert (edit.chat_id, edit.message_id, edit.text) == (CHAT, 700, "✅ Newsletter")


async def test_status_attached_after_failure_offers_retry_at_once(
    app: App, user: UserCtx, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    summarizer.error = SummarizeError("down")
    article_id = await save(app, user, email_candidate("text"), message_id=None)
    await process(app, article_id)

    await app.processor.attach_status(article_id, CHAT, 701)

    [edit] = session.of(EditMessageText)
    assert (edit.message_id, edit.text) == (701, "⚠️ Newsletter сохранён без саммари")
    assert edit.reply_markup == retry_markup(article_id)


async def test_status_attached_while_pending_is_edited_once_by_the_processor(
    app: App, user: UserCtx, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    summarizer.gate = asyncio.Event()
    article_id = await save(app, user, email_candidate("text"), message_id=None)
    _ = app.processor.schedule(article_id)
    await summarizer.wait_for_calls(1)

    await app.processor.attach_status(article_id, CHAT, 702)
    assert session.of(EditMessageText) == []
    summarizer.gate.set()
    await app.processor.drain()

    [edit] = session.of(EditMessageText)
    assert (edit.message_id, edit.text) == (702, "✅ Newsletter")


async def test_attach_status_to_missing_article_does_nothing(app: App, session: FakeSession) -> None:
    await app.processor.attach_status(999_999, CHAT, 703)

    assert session.calls == []


async def test_announce_saved_sends_status_then_edits_it(
    app: App, user: UserCtx, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    summarizer.gate = asyncio.Event()
    article_id = await save(app, user, email_candidate("text"), message_id=None)

    await app.processor.announce(CHAT, IngestResult("saved", article_id))
    await summarizer.wait_for_calls(1)
    summarizer.gate.set()
    await app.processor.drain()

    [sent] = session.of(SendMessage)
    assert (sent.chat_id, sent.text) == (CHAT, "⏳ Сохраняю…")
    row = await load(app, article_id)
    [edit] = session.of(EditMessageText)
    assert (edit.chat_id, edit.message_id, edit.text) == (CHAT, row.status_message_id, "✅ Newsletter")


@pytest.mark.parametrize(
    ("outcome", "text"), [("already_queued", "↩️ Уже в очереди"), ("restored", "↩️ Возвращено в очередь")]
)
async def test_announce_duplicate_only_replies(
    app: App, user: UserCtx, session: FakeSession, outcome: Outcome, text: str
) -> None:
    article_id = await save(app, user, email_candidate("text"), message_id=None)

    await app.processor.announce(CHAT, IngestResult(outcome, article_id))
    await app.processor.drain()

    assert [(call.chat_id, call.text) for call in session.of(SendMessage)] == [(CHAT, text)]
    assert session.of(EditMessageText) == []
    assert (await load(app, article_id)).processing_status == "pending"
