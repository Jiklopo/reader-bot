from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from reader.articles.models import Article


@dataclass(frozen=True)
class Cursor:
    queued_at: datetime
    id: int


class ArticleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def insert(self, article: Article) -> bool:
        try:
            async with self.session.begin_nested():
                self.session.add(article)
        except IntegrityError:
            return False
        return True

    async def by_dedup_key(self, user_id: int, dedup_key: str) -> Article | None:
        return await self.session.scalar(
            select(Article).where(Article.user_id == user_id, Article.dedup_key == dedup_key)
        )

    async def get(self, article_id: int) -> Article | None:
        return await self.session.get(Article, article_id)

    async def pending_ids(self) -> Sequence[int]:
        query = select(Article.id).where(Article.processing_status == "pending").order_by(Article.queued_at, Article.id)
        return (await self.session.scalars(query)).all()

    async def owned(self, user_id: int, article_id: int) -> Article | None:
        return await self.session.scalar(select(Article).where(Article.user_id == user_id, Article.id == article_id))

    async def unread_after(self, user_id: int, cursor: Cursor | None, limit: int) -> Sequence[Article]:
        query = select(Article).where(*_unread(user_id))
        if cursor is not None:
            query = query.where(_after(cursor))
        query = query.order_by(Article.queued_at, Article.id).limit(limit)
        return (await self.session.scalars(query)).all()

    async def unread_before(self, user_id: int, cursor: Cursor, limit: int) -> Sequence[Article]:
        query = select(Article).where(*_unread(user_id), _before(cursor))
        query = query.order_by(Article.queued_at.desc(), Article.id.desc()).limit(limit)
        return list(reversed((await self.session.scalars(query)).all()))

    async def count_unread(self, user_id: int, exclude: int | None) -> int:
        query = select(func.count()).select_from(Article).where(*_unread(user_id, exclude))
        return await self.session.scalar(query) or 0

    async def unread_at(self, user_id: int, offset: int, exclude: int | None) -> Article | None:
        query = select(Article).where(*_unread(user_id, exclude))
        return await self.session.scalar(query.order_by(Article.queued_at, Article.id).offset(offset).limit(1))


def _unread(user_id: int, exclude: int | None = None) -> list[ColumnElement[bool]]:
    conditions = [Article.user_id == user_id, Article.status == "unread"]
    if exclude is not None:
        conditions.append(Article.id != exclude)
    return conditions


def _after(cursor: Cursor) -> ColumnElement[bool]:
    return or_(
        Article.queued_at > cursor.queued_at,
        and_(Article.queued_at == cursor.queued_at, Article.id > cursor.id),
    )


def _before(cursor: Cursor) -> ColumnElement[bool]:
    return or_(
        Article.queued_at < cursor.queued_at,
        and_(Article.queued_at == cursor.queued_at, Article.id < cursor.id),
    )
