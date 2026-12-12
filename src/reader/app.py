from dataclasses import dataclass

import httpx
from aiogram import Bot, Dispatcher
from aiohttp import web
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from reader.core.bot import log_error, make_bot
from reader.core.config import Settings
from reader.core.db import make_engine, make_sessionmaker
from reader.core.middleware import UserCtx, WhitelistMiddleware
from reader.core.runner import serve
from reader.core.web import make_web_app
from reader.users import handlers as user_handlers
from reader.users.repository import UserRepository
from reader.users.service import UserService


@dataclass(frozen=True)
class App:
    settings: Settings
    bot: Bot
    dispatcher: Dispatcher
    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    http_client: httpx.AsyncClient
    web: web.Application

    async def load_user(self, telegram_id: int) -> UserCtx | None:
        async with self.sessions.begin() as session:
            return await UserService(UserRepository(session)).whitelisted(telegram_id)

    async def close(self) -> None:
        await self.http_client.aclose()
        await self.engine.dispose()


def build_app(settings: Settings, *, bot: Bot, http_client: httpx.AsyncClient) -> App:
    engine = make_engine(settings.database_path)
    dispatcher = Dispatcher()
    app = App(
        settings=settings,
        bot=bot,
        dispatcher=dispatcher,
        engine=engine,
        sessions=make_sessionmaker(engine),
        http_client=http_client,
        web=make_web_app(settings, dispatcher, bot),
    )
    _ = dispatcher.errors.register(log_error)
    _ = dispatcher.update.outer_middleware(WhitelistMiddleware(app.load_user))
    _ = dispatcher.include_router(user_handlers.make_router())
    dispatcher.shutdown.register(app.close)
    return app


async def run(settings: Settings) -> None:
    app = build_app(settings, bot=make_bot(settings), http_client=httpx.AsyncClient())  # pragma: no mutate
    await serve(settings, app.dispatcher, app.bot, app.web)  # pragma: no mutate
