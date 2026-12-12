import re
import secrets
from collections.abc import Sequence
from email.utils import parseaddr

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from reader.core.middleware import UserCtx
from reader.users.models import User
from reader.users.repository import UserRepository

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+")


class UserError(Exception):
    pass


class UserExistsError(UserError):
    pass


class UserNotFoundError(UserError):
    pass


class InvalidEmailError(UserError):
    pass


def normalize_email(raw: str) -> str:
    _, address = parseaddr(raw)
    if not EMAIL_RE.fullmatch(address):
        raise InvalidEmailError(f"invalid email: {raw!r}")
    return address.lower()


def make_secret_address(domain: str) -> str:
    return f"save-{secrets.token_hex(10)}@{domain}"


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self.users = UserRepository(session)

    async def add(self, telegram_id: int, email: str, email_domain: str) -> User:
        if not email_domain:
            raise UserError("EMAIL_DOMAIN is not set")
        user = User(
            telegram_id=telegram_id, email=normalize_email(email), secret_address=make_secret_address(email_domain)
        )
        try:
            await self.users.add(user)
        except IntegrityError as error:
            raise UserExistsError(f"user {telegram_id} already exists") from error
        return user

    async def all(self) -> Sequence[User]:
        return await self.users.all()

    async def remove(self, telegram_id: int) -> None:
        if not await self.users.delete_by_telegram_id(telegram_id):
            raise UserNotFoundError(f"user {telegram_id} not found")

    async def whitelisted(self, telegram_id: int) -> UserCtx | None:
        user = await self.users.by_telegram_id(telegram_id)
        return None if user is None else UserCtx(id=user.id, telegram_id=user.telegram_id, email=user.email)
