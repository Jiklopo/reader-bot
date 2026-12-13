import asyncio
from pathlib import Path

import httpx
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from reader.app import App
from reader.articles.callbacks import RetrySave
from tests.conftest import Feed, open_app
from tests.support.articles import CHAT, Buttons, all_articles, buttons, card_data, edited, load, make_user, sent
from tests.support.fake_session import FakeSession
from tests.support.fakes import DEFAULT_SUMMARY, FakeSummarizer
from tests.support.recorder import Recorder
from tests.support.updates import callback, command, link, message

FIXTURES = Path(__file__).parent / "fixtures"
HABR_URL = "https://habr.com/ru/articles/1119024/"
HABR_TITLE = "Qwen4 вставляет иероглифы в русский текст. Нашёл причину и убрал одним параметром"
HTML = {"content-type": "text/html; charset=utf-8"}
HINT = "Пришли ссылку или перешли пост"


def habr_page() -> httpx.Response:
    return httpx.Response(200, headers=HTML, content=(FIXTURES / "habr_ru_1119024.html").read_bytes())


def long_page(words: int) -> httpx.Response:
    paragraphs = "".join(
        f"<p>{' '.join(f'w{index}' for index in range(start, min(start + 50, words)))}.</p>"
        for start in range(0, words, 50)
    )
    body = f"<html><head><title>Long read</title></head><body><article>{paragraphs}</article></body></html>"
    return httpx.Response(200, headers=HTML, content=body.encode())


def retry_button(article_id: int) -> Buttons:
    return [[("🔄 Повторить", RetrySave(id=article_id).pack())]]


async def test_link_is_acknowledged_then_saved_with_text_title_and_summary(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder
) -> None:
    _ = await make_user(app)
    http_recorder.responses = [habr_page()]

    await feed(link(CHAT, HABR_URL))

    [saving] = session.of(SendMessage)
    assert (saving.chat_id, saving.text) == (CHAT, "⏳ Сохраняю…")
    await app.processor.drain()
    [article] = await all_articles(app)
    assert (article.source, article.url, article.title) == ("http", HABR_URL, HABR_TITLE)
    assert (article.processing_status, article.status, article.summary) == ("done", "unread", DEFAULT_SUMMARY)
    assert article.content.startswith("Китайские слова в ответах Qwen4")
    assert "Подписаться" not in article.content
    assert (article.status_chat_id, article.status_message_id) == (CHAT, 1)
    [done] = session.of(EditMessageText)
    assert (done.chat_id, done.message_id, done.text, done.reply_markup) == (CHAT, 1, f"✅ {HABR_TITLE}", None)
    assert [str(request.url) for request in http_recorder.requests] == [HABR_URL]


async def test_message_is_saved_by_its_first_http_link_only(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder
) -> None:
    _ = await make_user(app)
    http_recorder.responses = [habr_page()]

    await feed(link(CHAT, f"Интересная статья {HABR_URL} и ещё https://example.com/other"))
    await app.processor.drain()

    [article] = await all_articles(app)
    assert article.url == HABR_URL
    assert len(http_recorder.requests) == 1
    assert [call.text for call in session.of(SendMessage)] == ["⏳ Сохраняю…"]


async def test_message_without_link_gets_hint_and_saves_nothing(app: App, feed: Feed, session: FakeSession) -> None:
    _ = await make_user(app)

    await feed(message(CHAT, "просто текст без ссылки habr.com"))
    await feed(command(CHAT, "unknown"))

    assert [(call.chat_id, call.text) for call in session.of(SendMessage)] == [(CHAT, HINT), (CHAT, HINT)]
    assert await all_articles(app) == []


async def test_long_page_summary_input_is_head_and_tail(
    app: App, feed: Feed, http_recorder: Recorder, summarizer: FakeSummarizer
) -> None:
    _ = await make_user(app)
    http_recorder.responses = [long_page(2600)]

    await feed(link(CHAT, "https://example.com/long"))
    await app.processor.drain()

    [article] = await all_articles(app)
    words = article.content.split()
    assert len(words) == 2600
    assert summarizer.inputs == [" ".join([*words[:1300], "[…]", *words[-700:]])]


async def test_tracking_parameters_and_fragment_do_not_duplicate(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder
) -> None:
    _ = await make_user(app)
    http_recorder.responses = [habr_page()]
    await feed(link(CHAT, HABR_URL))
    await app.processor.drain()

    await feed(link(CHAT, f"{HABR_URL}?utm_source=tg&utm_medium=share#comments"))
    await feed(link(CHAT, "https://HABR.com/ru/articles/1119024/"))

    assert [call.text for call in session.of(SendMessage)] == ["⏳ Сохраняю…", "↩️ Уже в очереди", "↩️ Уже в очереди"]
    assert len(await all_articles(app)) == 1
    assert len(http_recorder.requests) == 1


async def test_trailing_slash_and_utm_variants_do_not_duplicate(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder
) -> None:
    _ = await make_user(app)
    http_recorder.responses = [habr_page()]
    await feed(link(CHAT, HABR_URL))
    await app.processor.drain()

    await feed(link(CHAT, HABR_URL.removesuffix("/")))
    await feed(link(CHAT, f"{HABR_URL.removesuffix('/')}?utm=123"))

    assert [call.text for call in session.of(SendMessage)] == ["⏳ Сохраняю…", "↩️ Уже в очереди", "↩️ Уже в очереди"]
    [article] = await all_articles(app)
    assert article.url == HABR_URL


async def test_read_or_deleted_link_returns_to_the_end_of_the_queue(app: App, feed: Feed, session: FakeSession) -> None:
    _ = await make_user(app)
    for path in ("a", "b", "c"):
        await feed(link(CHAT, f"https://example.com/{path}"))
    await app.processor.drain()
    first, second, _third = await all_articles(app)
    await feed(callback(CHAT, card_data("r", "q", first)))
    await feed(callback(CHAT, card_data("d", "q", second)))
    session.clear()

    await feed(link(CHAT, "https://example.com/a"))
    await feed(link(CHAT, "https://example.com/b#top"))

    assert [call.text for call in session.of(SendMessage)] == ["↩️ Возвращено в очередь"] * 2
    rows = await all_articles(app)
    assert [(row.status, row.read_at, row.deleted_at) for row in rows] == [("unread", None, None)] * 3
    assert rows[0].queued_at > rows[2].queued_at
    assert rows[1].queued_at > rows[0].queued_at
    await feed(command(CHAT, "next"))
    assert sent(session).text.startswith("https://example.com/c")


async def test_unreachable_page_is_saved_with_warning_and_retry_button(
    app: App, feed: Feed, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    _ = await make_user(app)

    await feed(link(CHAT, "https://example.com/gone"))
    await app.processor.drain()

    [article] = await all_articles(app)
    assert (article.processing_status, article.status, article.title, article.content) == (
        "failed",
        "unread",
        "https://example.com/gone",
        "",
    )
    assert summarizer.inputs == []
    warning = edited(session)
    assert (warning.message_id, warning.text) == (1, "⚠️ https://example.com/gone сохранён без саммари")
    assert buttons(warning.reply_markup) == retry_button(article.id)


async def test_retry_on_warning_reprocesses_and_edits_it_to_title(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder
) -> None:
    _ = await make_user(app)
    await feed(link(CHAT, HABR_URL))
    await app.processor.drain()
    [article] = await all_articles(app)
    session.clear()
    http_recorder.responses = [habr_page()]

    await feed(callback(CHAT, RetrySave(id=article.id).pack(), message_id=1))

    [answer] = session.of(AnswerCallbackQuery)
    assert answer.text is None
    [saving] = session.of(EditMessageText)
    assert (saving.message_id, saving.text, saving.reply_markup) == (1, "⏳ Сохраняю…", None)
    await app.processor.drain()
    row = await load(app, article.id)
    assert (row.processing_status, row.title, row.summary) == ("done", HABR_TITLE, DEFAULT_SUMMARY)
    done = edited(session)
    assert (done.chat_id, done.message_id, done.text) == (CHAT, 1, f"✅ {HABR_TITLE}")


async def test_retry_that_fails_again_offers_retry_again(app: App, feed: Feed, session: FakeSession) -> None:
    _ = await make_user(app)
    await feed(link(CHAT, "https://example.com/gone"))
    await app.processor.drain()
    [article] = await all_articles(app)

    await feed(callback(CHAT, RetrySave(id=article.id).pack(), message_id=1))
    await app.processor.drain()

    assert [call.text for call in session.of(EditMessageText)] == [
        "⚠️ https://example.com/gone сохранён без саммари",
        "⏳ Сохраняю…",
        "⚠️ https://example.com/gone сохранён без саммари",
    ]
    assert buttons(edited(session).reply_markup) == retry_button(article.id)


async def test_retry_on_article_that_is_not_failed_is_only_answered(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder
) -> None:
    _ = await make_user(app)
    http_recorder.responses = [habr_page()]
    await feed(link(CHAT, HABR_URL))
    await app.processor.drain()
    [before] = await all_articles(app)
    session.clear()

    await feed(callback(CHAT, RetrySave(id=before.id).pack(), message_id=1))
    await feed(callback(CHAT, RetrySave(id=before.id + 100).pack(), message_id=1))
    await app.processor.drain()

    assert [type(call) for call in session.calls] == [AnswerCallbackQuery, AnswerCallbackQuery]
    assert [call.text for call in session.of(AnswerCallbackQuery)] == [None, None]
    [after] = await all_articles(app)
    assert (after.processing_status, after.summary, after.title) == (
        before.processing_status,
        before.summary,
        before.title,
    )
    assert len(http_recorder.requests) == 1


async def test_link_is_processed_even_if_saving_message_fails(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder
) -> None:
    _ = await make_user(app)
    http_recorder.responses = [habr_page()]
    session.fail_next(SendMessage, TelegramNetworkError(SendMessage(chat_id=CHAT, text="x"), "timeout"))

    await feed(link(CHAT, HABR_URL))
    await app.processor.drain()

    [article] = await all_articles(app)
    assert (article.processing_status, article.title, article.status_message_id) == ("done", HABR_TITLE, None)
    assert session.of(EditMessageText) == []


async def test_retry_is_processed_even_if_the_query_is_too_old(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder
) -> None:
    _ = await make_user(app)
    await feed(link(CHAT, HABR_URL))
    await app.processor.drain()
    [article] = await all_articles(app)
    http_recorder.responses = [habr_page()]
    session.fail_next(
        AnswerCallbackQuery,
        TelegramBadRequest(AnswerCallbackQuery(callback_query_id="x"), "Bad Request: query is too old"),
    )

    await feed(callback(CHAT, RetrySave(id=article.id).pack(), message_id=1))
    await app.processor.drain()

    row = await load(app, article.id)
    assert (row.processing_status, row.title) == ("done", HABR_TITLE)
    assert edited(session).text == f"✅ {HABR_TITLE}"


async def test_restart_finishes_pending_link_and_edits_its_saving_message(
    app: App, feed: Feed, http_recorder: Recorder, summarizer: FakeSummarizer
) -> None:
    _ = await make_user(app)
    http_recorder.responses = [habr_page()]
    summarizer.gate = asyncio.Event()
    await feed(link(CHAT, HABR_URL))
    await summarizer.wait_for_calls(1)
    await app.processor.shutdown()
    assert (await all_articles(app))[0].processing_status == "pending"

    restarted = open_app(app.settings, http_recorder)
    try:
        await restarted.dispatcher.emit_startup(bot=restarted.bot)
        await restarted.processor.drain()
        [article] = await all_articles(restarted)
        assert (article.processing_status, article.title) == ("done", HABR_TITLE)
        restarted_session = restarted.bot.session
        assert isinstance(restarted_session, FakeSession)
        [done] = restarted_session.of(EditMessageText)
        assert (done.chat_id, done.message_id, done.text) == (CHAT, 1, f"✅ {HABR_TITLE}")
    finally:
        await restarted.close()


async def test_bot_answers_new_links_while_pages_are_processing(
    app: App, feed: Feed, session: FakeSession, http_recorder: Recorder, summarizer: FakeSummarizer
) -> None:
    _ = await make_user(app)
    http_recorder.responses = [long_page(300)]
    summarizer.gate = asyncio.Event()
    await feed(link(CHAT, "https://example.com/one"))
    await summarizer.wait_for_calls(1)

    await feed(link(CHAT, "https://example.com/two"))

    assert [call.text for call in session.of(SendMessage)] == ["⏳ Сохраняю…", "⏳ Сохраняю…"]
    assert [row.processing_status for row in await all_articles(app)] == ["pending", "pending"]
    summarizer.gate.set()
    await app.processor.drain()
    assert [row.processing_status for row in await all_articles(app)] == ["done", "done"]
