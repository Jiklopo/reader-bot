from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, override

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User


@dataclass(frozen=True)
class UserCtx:
    id: int
    telegram_id: int
    email: str


type LoadUser = Callable[[int], Awaitable[UserCtx | None]]
type Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]  # pyright: ignore[reportExplicitAny]


class WhitelistMiddleware(BaseMiddleware):
    def __init__(self, load_user: LoadUser) -> None:
        self.load_user = load_user

    @override
    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:  # pyright: ignore[reportExplicitAny, reportAny]
        sender = data.get("event_from_user")
        if not isinstance(sender, User):
            return None
        user = await self.load_user(sender.id)
        if user is None:
            return None
        data["user"] = user
        return await handler(event, data)  # pyright: ignore[reportAny]
