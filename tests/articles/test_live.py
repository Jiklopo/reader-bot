import os
import re
from collections.abc import AsyncIterator
from pathlib import Path

import httpcore
import pytest

from reader.app import App, build_app
from reader.articles.fetcher import SystemResolver, fetch_client
from reader.articles.summarizer import AnthropicSummarizer
from reader.articles.telegraph import TelegraphClient
from reader.core.bot import make_bot
from tests.conftest import Feed, make_settings
from tests.support.articles import CHAT, all_articles, card_data, load, make_user, seed
from tests.support.fake_session import FakeSession
from tests.support.updates import callback, link

ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
TELEGRAPH_TOKEN = os.environ.get("TELEGRAPH_TOKEN", "")
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
LATIN = re.compile(r"[A-Za-z]")
SENTENCE_END = re.compile(r"[.!?…](?=\s|$)")
INTROS = ("в статье", "статья", "автор рассказывает", "the article", "this article", "the author")

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not (ANTHROPIC_KEY and TELEGRAPH_TOKEN), reason="ANTHROPIC_API_KEY and TELEGRAPH_TOKEN not set"),
]


@pytest.fixture
async def live_app(db_path: Path) -> AsyncIterator[App]:
    settings = make_settings(db_path, anthropic_api_key=ANTHROPIC_KEY, telegraph_token=TELEGRAPH_TOKEN)
    resolver = SystemResolver()
    client = fetch_client(resolver, httpcore.AnyIOBackend())  # pyright: ignore[reportArgumentType]
    app = build_app(
        settings,
        bot=make_bot(settings, session=FakeSession()),
        http_client=client,
        resolver=resolver,
        summarizer=AnthropicSummarizer(ANTHROPIC_KEY, settings.anthropic_model),
        telegraph=TelegraphClient(client, TELEGRAPH_TOKEN, settings.telegraph_author),
    )
    yield app
    await app.close()


@pytest.mark.parametrize(
    ("url", "language"),
    [("https://habr.com/ru/articles/1119024/", CYRILLIC), ("https://habr.com/en/articles/1102926/", LATIN)],
)
async def test_habr_article_is_summarized_in_its_language(live_app: App, url: str, language: re.Pattern[str]) -> None:
    _ = await make_user(live_app)

    await Feed(live_app)(link(CHAT, url))
    await live_app.processor.drain()

    [article] = await all_articles(live_app)
    assert article.processing_status == "done", article.title
    assert len(article.content.split()) > 200
    summary = article.summary or ""
    letters = CYRILLIC.findall(summary) + LATIN.findall(summary)
    assert len(language.findall(summary)) > len(letters) * 0.8, summary
    assert 1 <= len(SENTENCE_END.findall(summary)) <= 3, summary
    assert not summary.lower().startswith(INTROS), summary


async def test_read_creates_a_real_telegraph_page(live_app: App) -> None:
    user = await make_user(live_app)
    content = "Проверка Telegraph\n" + "Живой тест страницы. " * 30
    post = await seed(live_app, user, "Проверка Telegraph", url=None, source="telegram", content=content, summary=None)

    await Feed(live_app)(callback(CHAT, card_data("t", "q", post), message_id=900))

    url = (await load(live_app, post.id)).telegraph_url
    assert url is not None
    assert url.startswith("https://telegra.ph/")
