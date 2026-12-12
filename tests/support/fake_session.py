import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any, cast, override

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteWebhook,
    EditMessageText,
    GetMe,
    GetUpdates,
    SendMessage,
    SetWebhook,
    TelegramMethod,
)
from aiogram.methods.base import TelegramType
from aiogram.types import Chat, Message, User

FIXED_DT = datetime(2026, 1, 1, tzinfo=UTC)
BOT_USER = User(id=42, is_bot=True, first_name="Reader", username="reader_test_bot")

type AnyMethod = TelegramMethod[Any]  # pyright: ignore[reportExplicitAny]


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[AnyMethod] = []
        self._failures: dict[type[AnyMethod], list[Exception]] = {}
        self.gates: dict[type[AnyMethod], asyncio.Event] = {}
        self._message_ids = 0
        self._recorded = asyncio.Event()
        self._long_poll = asyncio.Event()

    def fail_next(self, method_type: type[AnyMethod], error: Exception) -> None:
        self._failures.setdefault(method_type, []).append(error)

    def of[M: AnyMethod](self, method_type: type[M]) -> list[M]:
        return [call for call in self.calls if isinstance(call, method_type)]

    def last[M: AnyMethod](self, method_type: type[M]) -> M:
        return self.of(method_type)[-1]

    def clear(self) -> None:
        self.calls.clear()

    async def wait_for[M: AnyMethod](self, method_type: type[M]) -> M:
        while not self.of(method_type):
            self._recorded.clear()
            _ = await self._recorded.wait()
        return self.last(method_type)

    @override
    async def make_request(
        self, bot: Bot, method: TelegramMethod[TelegramType], timeout: int | None = None
    ) -> TelegramType:
        self.calls.append(method)
        self._recorded.set()
        gate = self.gates.get(type(method))
        if gate is not None:
            _ = await gate.wait()
        failures = self._failures.get(type(method))
        if failures:
            raise failures.pop(0)
        if isinstance(method, GetUpdates):
            _ = await self._long_poll.wait()
        return cast(TelegramType, self._result(method))

    def _message(self, method: SendMessage | EditMessageText) -> Message:
        self._message_ids += 1
        message_id = (
            method.message_id if isinstance(method, EditMessageText) and method.message_id else self._message_ids
        )
        return Message(
            message_id=message_id,
            date=FIXED_DT,
            chat=Chat(id=int(method.chat_id or 0), type="private"),
            text=method.text,
            reply_markup=method.reply_markup,  # pyright: ignore[reportArgumentType]
        )

    def _result(self, method: AnyMethod) -> object:
        match method:
            case SendMessage() | EditMessageText():
                return self._message(method)
            case AnswerCallbackQuery() | SetWebhook() | DeleteWebhook():
                return True
            case GetMe():
                return BOT_USER
            case GetUpdates():
                return []
            case _:
                raise NotImplementedError(f"FakeSession does not answer {type(method).__name__}")

    @override
    async def close(self) -> None:
        return None

    @override
    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,  # pyright: ignore[reportExplicitAny]
        timeout: int = 30,
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes]:
        raise NotImplementedError("FakeSession does not stream content")
        yield b""
