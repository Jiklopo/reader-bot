from collections.abc import Callable

import pytest
from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import MessageOriginUnion, Update

from reader.app import App
from reader.articles.helpers import text_hash
from tests.conftest import Feed
from tests.support.articles import CHAT, all_articles, make_user, sent
from tests.support.fake_session import FakeSession
from tests.support.fakes import DEFAULT_SUMMARY, FakeSummarizer
from tests.support.recorder import Recorder
from tests.support.updates import (
    channel,
    command,
    forward,
    from_group,
    from_hidden_user,
    from_user,
    photo,
    video,
)

type Media = Callable[[int, str | None, MessageOriginUnion | None], Update]

SHORT = "Заголовок поста\nНесколько слов и ссылка https://example.com/inside"
HINT = "Пришли ссылку или перешли пост"


def long_post(words: int) -> str:
    return "Длинный пост\n" + " ".join(f"слово{index}" for index in range(words))


@pytest.mark.parametrize(
    "case",
    [
        (channel(42, username="habr_com"), "https://t.me/habr_com/42", "telegram:-1001234567890/42"),
        (channel(43, chat_id=-1009988776655), "https://t.me/c/9988776655/43", "telegram:-1009988776655/43"),
        (from_user(), None, f"telegram:{text_hash(SHORT)}"),
        (from_hidden_user(), None, f"telegram:{text_hash(SHORT)}"),
        (from_group(), None, f"telegram:{text_hash(SHORT)}"),
    ],
)
async def test_forward_is_saved_as_the_post_ignoring_inner_links(
    app: App,
    feed: Feed,
    session: FakeSession,
    http_recorder: Recorder,
    case: tuple[MessageOriginUnion, str | None, str],
) -> None:
    origin, url, key = case
    _ = await make_user(app)

    await feed(forward(CHAT, SHORT, origin))
    await app.processor.drain()

    [article] = await all_articles(app)
    assert (article.source, article.url, article.dedup_key) == ("telegram", url, key)
    assert (article.title, article.content) == ("Заголовок поста", SHORT)
    assert (article.processing_status, article.summary) == ("done", None)
    assert http_recorder.requests == []
    assert sent(session).text == "⏳ Сохраняю…"
    assert session.last(EditMessageText).text == "✅ Заголовок поста"


async def test_same_text_forwarded_twice_without_link_is_a_duplicate(
    app: App, feed: Feed, session: FakeSession
) -> None:
    _ = await make_user(app)

    await feed(forward(CHAT, SHORT, from_user(1)))
    await feed(forward(CHAT, SHORT, from_hidden_user()))
    await feed(forward(CHAT, SHORT + " ещё", from_user(1)))

    assert [call.text for call in session.of(SendMessage)] == ["⏳ Сохраняю…", "↩️ Уже в очереди", "⏳ Сохраняю…"]
    assert len(await all_articles(app)) == 2
    await app.processor.drain()


async def test_same_channel_post_forwarded_twice_is_a_duplicate_even_if_edited(
    app: App, feed: Feed, session: FakeSession
) -> None:
    _ = await make_user(app)

    await feed(forward(CHAT, SHORT, channel(42, username="habr_com")))
    await feed(forward(CHAT, SHORT + " (ред.)", channel(42, username="habr_com")))
    await feed(forward(CHAT, SHORT, channel(43, username="habr_com")))

    assert [call.text for call in session.of(SendMessage)] == ["⏳ Сохраняю…", "↩️ Уже в очереди", "⏳ Сохраняю…"]
    assert [row.url for row in await all_articles(app)] == ["https://t.me/habr_com/42", "https://t.me/habr_com/43"]
    await app.processor.drain()


async def test_long_post_is_summarized_from_head_and_tail(
    app: App, feed: Feed, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    _ = await make_user(app)
    text = long_post(2500)

    await feed(forward(CHAT, text, channel(7, username="chan")))
    await app.processor.drain()

    [article] = await all_articles(app)
    words = text.split()
    assert summarizer.inputs == [" ".join([*words[:1300], "[…]", *words[-700:]])]
    assert (article.content, article.summary, article.title) == (text, DEFAULT_SUMMARY, "Длинный пост")
    assert session.last(EditMessageText).text == "✅ Длинный пост"


@pytest.mark.parametrize(("words", "calls"), [(77, 0), (78, 1), (100, 1)])
async def test_posts_under_80_words_are_not_summarized(
    app: App, feed: Feed, summarizer: FakeSummarizer, words: int, calls: int
) -> None:
    _ = await make_user(app)
    text = long_post(words)

    await feed(forward(CHAT, text, from_user()))
    await app.processor.drain()

    [article] = await all_articles(app)
    assert summarizer.inputs == [text] * calls
    assert article.summary == (DEFAULT_SUMMARY if calls else None)


@pytest.mark.parametrize("media", [photo, video])
async def test_media_caption_is_the_post_text(app: App, feed: Feed, media: Media) -> None:
    _ = await make_user(app)

    await feed(media(CHAT, SHORT, channel(5, username="chan")))
    await app.processor.drain()

    [article] = await all_articles(app)
    assert (article.content, article.title, article.url) == (SHORT, "Заголовок поста", "https://t.me/chan/5")


@pytest.mark.parametrize("caption", [None, "  \n "])
async def test_forward_without_text_gets_hint_and_saves_nothing(
    app: App, feed: Feed, session: FakeSession, caption: str | None
) -> None:
    _ = await make_user(app)

    await feed(photo(CHAT, caption, from_user()))
    await feed(forward(CHAT, caption, channel(1, username="chan")))

    assert [call.text for call in session.of(SendMessage)] == [HINT, HINT]
    assert await all_articles(app) == []


async def test_plain_photo_with_link_in_caption_is_saved_as_link(app: App, feed: Feed) -> None:
    _ = await make_user(app)

    await feed(photo(CHAT, "Смотри https://example.com/pic"))
    await app.processor.drain()

    [article] = await all_articles(app)
    assert (article.source, article.url) == ("http", "https://example.com/pic")


async def test_short_post_card_shows_text_and_post_link(app: App, feed: Feed, session: FakeSession) -> None:
    _ = await make_user(app)
    await feed(forward(CHAT, SHORT, channel(42, username="habr_com")))
    await app.processor.drain()

    await feed(command(CHAT, "next"))

    assert sent(session).text == f"Заголовок поста\n\n{SHORT}\n\nhttps://t.me/habr_com/42"
