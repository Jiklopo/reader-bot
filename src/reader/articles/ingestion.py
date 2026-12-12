from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from aiogram.types import MessageOrigin, MessageOriginChannel

from reader.articles.helpers import dedup_key, normalize_url, post_link, text_hash, title_from_text
from reader.articles.models import Article, Source
from reader.articles.repository import ArticleRepository
from reader.core.db import utcnow
from reader.core.middleware import UserCtx

type Outcome = Literal["saved", "already_queued", "restored"]


@dataclass(frozen=True)
class Candidate:
    source: Source
    dedup_key: str
    url: str | None
    title: str
    content: str


@dataclass(frozen=True)
class IngestResult:
    outcome: Outcome
    article_id: int


def link_candidate(url: str) -> Candidate:
    normalized = normalize_url(url)
    return Candidate(
        source="http", dedup_key=dedup_key("http", normalized), url=normalized, title=normalized, content=""
    )


def post_candidate(text: str, origin: MessageOrigin | None) -> Candidate:
    key = f"{origin.chat.id}/{origin.message_id}" if isinstance(origin, MessageOriginChannel) else text_hash(text)
    return Candidate(
        source="telegram",
        dedup_key=dedup_key("telegram", key),
        url=post_link(origin),
        title=title_from_text(text),
        content=text,
    )


class IngestionService:
    def __init__(self, articles: ArticleRepository, clock: Callable[[], datetime] = utcnow) -> None:
        self.articles = articles
        self.clock = clock

    async def ingest(self, user: UserCtx, candidate: Candidate) -> IngestResult:
        existing = await self.articles.by_dedup_key(user.id, candidate.dedup_key)
        if existing is None:
            now = self.clock()
            article = Article(
                user_id=user.id,
                source=candidate.source,
                dedup_key=candidate.dedup_key,
                url=candidate.url,
                title=candidate.title,
                content=candidate.content,
                queued_at=now,
                created_at=now,
            )
            if await self.articles.insert(article):
                return IngestResult("saved", article.id)
            existing = await self.articles.by_dedup_key(user.id, candidate.dedup_key)
            if existing is None:
                raise LookupError(f"article {candidate.dedup_key} vanished after a unique conflict")
        return self._requeue(existing)

    def _requeue(self, article: Article) -> IngestResult:
        if article.status == "unread":
            return IngestResult("already_queued", article.id)
        article.status = "unread"
        article.queued_at = self.clock()
        article.read_at = None
        article.deleted_at = None
        return IngestResult("restored", article.id)

    async def attach_status(self, article_id: int, chat_id: int, message_id: int) -> None:
        article = await self.articles.get(article_id)
        if article is None:
            return
        article.status_chat_id = chat_id
        article.status_message_id = message_id
