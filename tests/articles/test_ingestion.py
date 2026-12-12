from datetime import UTC, datetime, timedelta
from typing import override

import pytest
from aiogram.types import Chat, MessageOriginChannel, MessageOriginHiddenUser
from sqlalchemy import select

from reader.app import App
from reader.articles.helpers import text_hash
from reader.articles.ingestion import (
    Candidate,
    IngestionService,
    IngestResult,
    link_candidate,
    post_candidate,
)
from reader.articles.models import Article
from reader.articles.repository import ArticleRepository
from reader.core.middleware import UserCtx
from reader.users.repository import UserRepository
from tests.conftest import add_user
from tests.support.fake_session import FIXED_DT

T0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
LINK = "https://Habr.com/ru/articles/1/?utm_source=tg#comments"


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        self.now += timedelta(minutes=1)
        return self.now


async def reader(app: App, telegram_id: int = 1001) -> UserCtx:
    await add_user(app, telegram_id, f"u{telegram_id}@example.com")
    async with app.sessions.begin() as session:
        user = await UserRepository(session).by_telegram_id(telegram_id)
    assert user is not None
    return UserCtx(id=user.id, telegram_id=user.telegram_id, email=user.email)


async def ingest(app: App, user: UserCtx, candidate: Candidate, clock: Clock) -> IngestResult:
    async with app.sessions.begin() as session:
        return await IngestionService(ArticleRepository(session), clock).ingest(user, candidate)


async def article(app: App, article_id: int) -> Article:
    async with app.sessions.begin() as session:
        found = await session.get(Article, article_id)
    assert found is not None
    return found


async def all_articles(app: App) -> list[Article]:
    async with app.sessions.begin() as session:
        return list((await session.scalars(select(Article).order_by(Article.id))).all())


async def test_new_link_is_saved_pending_with_url_as_title_and_empty_content(app: App) -> None:
    user = await reader(app)

    result = await ingest(app, user, link_candidate(LINK), Clock())

    saved = await article(app, result.article_id)
    assert result.outcome == "saved"
    assert saved.user_id == user.id
    assert saved.source == "http"
    assert saved.dedup_key == "http:https://habr.com/ru/articles/1/"
    assert saved.url == "https://habr.com/ru/articles/1/"
    assert saved.title == "https://habr.com/ru/articles/1/"
    assert saved.content == ""
    assert saved.summary is None
    assert (saved.processing_status, saved.status) == ("pending", "unread")
    assert saved.queued_at == saved.created_at == T0 + timedelta(minutes=1)
    assert (saved.read_at, saved.deleted_at, saved.telegraph_url) == (None, None, None)
    assert (saved.status_chat_id, saved.status_message_id) == (None, None)


async def test_same_link_with_tracking_noise_is_already_queued(app: App) -> None:
    user = await reader(app)
    clock = Clock()
    first = await ingest(app, user, link_candidate(LINK), clock)

    again = await ingest(app, user, link_candidate("https://habr.com/ru/articles/1/?utm_medium=x"), clock)

    assert again == IngestResult("already_queued", first.article_id)
    assert (await article(app, first.article_id)).queued_at == T0 + timedelta(minutes=1)
    assert len(await all_articles(app)) == 1


@pytest.mark.parametrize("status", ["read", "deleted"])
async def test_read_or_deleted_duplicate_is_restored_to_the_end_of_the_queue(app: App, status: str) -> None:
    user = await reader(app)
    clock = Clock()
    first = await ingest(app, user, link_candidate(LINK), clock)
    async with app.sessions.begin() as session:
        row = await session.get(Article, first.article_id)
        assert row is not None
        row.status = "read" if status == "read" else "deleted"
        row.read_at = T0
        row.deleted_at = T0
        row.processing_status = "failed"
        row.summary = "old"

    restored = await ingest(app, user, link_candidate(LINK), clock)

    row = await article(app, first.article_id)
    assert restored == IngestResult("restored", first.article_id)
    assert row.status == "unread"
    assert row.queued_at == T0 + timedelta(minutes=2)
    assert row.created_at == T0 + timedelta(minutes=1)
    assert (row.read_at, row.deleted_at) == (None, None)
    assert (row.processing_status, row.summary) == ("failed", "old")


async def test_dedup_is_per_user(app: App) -> None:
    alice, bob = await reader(app, 1), await reader(app, 2)
    clock = Clock()

    first = await ingest(app, alice, link_candidate(LINK), clock)
    second = await ingest(app, bob, link_candidate(LINK), clock)

    assert (first.outcome, second.outcome) == ("saved", "saved")
    assert first.article_id != second.article_id


class RacingRepository(ArticleRepository):
    raced = False

    @override
    async def by_dedup_key(self, user_id: int, dedup_key: str) -> Article | None:
        if not self.raced:
            self.raced = True
            return None
        return await super().by_dedup_key(user_id, dedup_key)


async def test_unique_conflict_race_is_reported_as_duplicate(app: App) -> None:
    user = await reader(app)
    clock = Clock()
    first = await ingest(app, user, link_candidate(LINK), clock)

    async with app.sessions.begin() as session:
        result = await IngestionService(RacingRepository(session), clock).ingest(user, link_candidate(LINK))

    assert result == IngestResult("already_queued", first.article_id)
    assert len(await all_articles(app)) == 1


async def test_conflict_without_a_row_raises(app: App) -> None:
    class Vanishing(ArticleRepository):
        @override
        async def by_dedup_key(self, user_id: int, dedup_key: str) -> Article | None:
            return None

    user = await reader(app)
    clock = Clock()
    _ = await ingest(app, user, link_candidate(LINK), clock)

    with pytest.raises(
        LookupError, match=r"^article http:https://habr\.com/ru/articles/1/ vanished after a unique conflict$"
    ):
        async with app.sessions.begin() as session:
            _ = await IngestionService(Vanishing(session), clock).ingest(user, link_candidate(LINK))


async def test_attach_status_stores_the_save_message(app: App) -> None:
    user = await reader(app)
    result = await ingest(app, user, link_candidate(LINK), Clock())

    async with app.sessions.begin() as session:
        service = IngestionService(ArticleRepository(session))
        await service.attach_status(result.article_id, 1001, 77)
        await service.attach_status(999_999, 1, 1)

    saved = await article(app, result.article_id)
    assert (saved.status_chat_id, saved.status_message_id) == (1001, 77)


async def test_default_clock_is_aware_utc_now(app: App) -> None:
    user = await reader(app)
    before = datetime.now(UTC)

    async with app.sessions.begin() as session:
        result = await IngestionService(ArticleRepository(session)).ingest(user, link_candidate(LINK))

    assert before <= (await article(app, result.article_id)).queued_at <= datetime.now(UTC)


def channel_origin(username: str | None) -> MessageOriginChannel:
    return MessageOriginChannel(
        date=FIXED_DT, chat=Chat(id=-1001234567890, type="channel", username=username), message_id=42
    )


POST = "Первая строка поста\nhttps://example.com/inside ignored\nещё текст"


@pytest.mark.parametrize(
    ("origin", "url", "key"),
    [
        (channel_origin("durov"), "https://t.me/durov/42", "telegram:-1001234567890/42"),
        (channel_origin(None), "https://t.me/c/1234567890/42", "telegram:-1001234567890/42"),
        (MessageOriginHiddenUser(date=FIXED_DT, sender_user_name="Anon"), None, f"telegram:{text_hash(POST)}"),
        (None, None, f"telegram:{text_hash(POST)}"),
    ],
)
async def test_post_candidates(app: App, origin: MessageOriginChannel | None, url: str | None, key: str) -> None:
    candidate = post_candidate(POST, origin)

    assert candidate == Candidate(source="telegram", dedup_key=key, url=url, title="Первая строка поста", content=POST)

    user = await reader(app)
    result = await ingest(app, user, candidate, Clock())
    saved = await article(app, result.article_id)
    assert (saved.source, saved.url, saved.content, saved.processing_status) == ("telegram", url, POST, "pending")
