from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from reader.articles.models import Article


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
