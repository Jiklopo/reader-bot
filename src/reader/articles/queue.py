import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from reader.articles.models import Article
from reader.articles.repository import ArticleRepository, Cursor
from reader.core.db import utcnow
from reader.core.middleware import UserCtx

PAGE_SIZE = 10


@dataclass(frozen=True)
class Page:
    items: Sequence[Article]
    has_prev: bool
    has_next: bool


def cursor_of(article: Article) -> Cursor:
    return Cursor(article.queued_at, article.id)


class QueueService:
    def __init__(
        self,
        articles: ArticleRepository,
        clock: Callable[[], datetime] = utcnow,
        choose: Callable[[int], int] = secrets.randbelow,
    ) -> None:
        self.articles = articles
        self.clock = clock
        self.choose = choose

    async def next_after(self, user: UserCtx, cursor: Cursor | None) -> Article | None:
        found = await self.articles.unread_after(user.id, cursor, 1)
        return found[0] if found else None

    async def random(self, user: UserCtx, exclude: int | None = None) -> Article | None:
        total = await self.articles.count_unread(user.id, exclude)
        if total == 0:
            return None if exclude is None else await self.random(user)
        return await self.articles.unread_at(user.id, self.choose(total), exclude)

    async def page(self, user: UserCtx, cursor: Cursor | None, *, backward: bool = False) -> Page:
        if cursor is not None and backward:
            items = await self.articles.unread_before(user.id, cursor, PAGE_SIZE)
        else:
            items = await self.articles.unread_after(user.id, cursor, PAGE_SIZE)
        if not items:
            if cursor is None:
                return Page(items, has_prev=False, has_next=False)
            return await self.page(user, None)
        has_prev = bool(await self.articles.unread_before(user.id, cursor_of(items[0]), 1))
        has_next = bool(await self.articles.unread_after(user.id, cursor_of(items[-1]), 1))
        return Page(items, has_prev=has_prev, has_next=has_next)

    async def current(self, user: UserCtx, article_id: int, queued_at: datetime) -> Article | None:
        article = await self.articles.owned(user.id, article_id)
        if article is None or article.status != "unread" or article.queued_at != queued_at:
            return None
        return article

    def mark_read(self, article: Article) -> None:
        article.status = "read"
        article.read_at = self.clock()

    def soft_delete(self, article: Article) -> None:
        article.status = "deleted"
        article.deleted_at = self.clock()

    def retry(self, article: Article) -> bool:
        if article.processing_status != "failed":
            return False
        article.processing_status = "pending"
        return True

    async def retry_owned(self, user: UserCtx, article_id: int) -> bool:
        article = await self.articles.owned(user.id, article_id)
        return article is not None and self.retry(article)

    def ensure_telegraph(self, article: Article, url: str) -> None:
        if article.telegraph_url is None:
            article.telegraph_url = url
