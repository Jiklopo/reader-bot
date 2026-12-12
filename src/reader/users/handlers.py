from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message

START_TEXT = "Пришли ссылку или перешли пост. Команды: /next /random /list"


async def start(message: Message) -> None:
    _ = await message.answer(START_TEXT)


def make_router() -> Router:
    router = Router()
    _ = router.message.register(start, CommandStart())
    return router
