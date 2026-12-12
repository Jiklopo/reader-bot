from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from reader.users.models import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, user: User) -> None:
        self.session.add(user)
        await self.session.flush()

    async def by_telegram_id(self, telegram_id: int) -> User | None:
        return await self.session.scalar(select(User).where(User.telegram_id == telegram_id))

    async def by_secret_address(self, address: str) -> User | None:
        return await self.session.scalar(select(User).where(User.secret_address == address))

    async def all(self) -> Sequence[User]:
        return (await self.session.scalars(select(User).order_by(User.telegram_id))).all()

    async def delete_by_telegram_id(self, telegram_id: int) -> bool:
        deleted = await self.session.scalars(delete(User).where(User.telegram_id == telegram_id).returning(User.id))
        return deleted.first() is not None
