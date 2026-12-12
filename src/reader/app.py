from dataclasses import dataclass

import httpcore
import httpx
from aiogram import Bot, Dispatcher
from aiohttp import web
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from reader.articles import handlers as article_handlers
from reader.articles.fetcher import Fetcher, Resolver, SystemResolver, fetch_client
from reader.articles.processor import Processor
from reader.articles.summarizer import AnthropicSummarizer, Summarizer
from reader.articles.telegraph import Telegraph, TelegraphClient
from reader.core.bot import log_error, make_bot
from reader.core.config import Settings
from reader.core.db import make_engine, make_sessionmaker
from reader.core.middleware import UserCtx, WhitelistMiddleware
from reader.core.runner import serve
from reader.core.web import make_web_app
from reader.email import api as email_api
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
    summarizer: Summarizer
    processor: Processor
    web: web.Application

    async def load_user(self, telegram_id: int) -> UserCtx | None:
        async with self.sessions.begin() as session:
            return await UserService(UserRepository(session)).whitelisted(telegram_id)

    async def close(self) -> None:
        await self.processor.shutdown()
        await self.http_client.aclose()
        await self.summarizer.aclose()
        await self.engine.dispose()


def build_app(  # noqa: PLR0913
    settings: Settings,
    *,
    bot: Bot,
    http_client: httpx.AsyncClient,
    resolver: Resolver,
    summarizer: Summarizer,
    telegraph: Telegraph,
) -> App:
    engine = make_engine(settings.database_path)
    sessions = make_sessionmaker(engine)
    dispatcher = Dispatcher()
    app = App(
        settings=settings,
        bot=bot,
        dispatcher=dispatcher,
        engine=engine,
        sessions=sessions,
        http_client=http_client,
        summarizer=summarizer,
        processor=Processor(sessions, bot, Fetcher(http_client, resolver), summarizer),
        web=make_web_app(settings, dispatcher, bot),
    )
    endpoint = email_api.EmailEndpoint(settings.worker_secret, sessions, bot, app.processor)
    _ = app.web.router.add_post(email_api.ROUTE, endpoint.handle)
    _ = dispatcher.errors.register(log_error)
    _ = dispatcher.update.outer_middleware(WhitelistMiddleware(app.load_user))
    _ = dispatcher.include_router(user_handlers.make_router())
    handlers = article_handlers.ArticleHandlers(sessions, app.processor, telegraph)
    _ = dispatcher.include_router(article_handlers.make_router(handlers))
    _ = dispatcher.include_router(article_handlers.make_fallback_router())
    dispatcher.startup.register(app.processor.resume_pending)
    dispatcher.shutdown.register(app.close)
    return app


async def run(settings: Settings) -> None:
    # pragma: no mutate block
    resolver = SystemResolver()
    summarizer = AnthropicSummarizer(settings.anthropic_api_key.get_secret_value(), settings.anthropic_model)
    client = fetch_client(resolver, httpcore.AnyIOBackend())  # pyright: ignore[reportArgumentType]
    app = build_app(
        settings,
        bot=make_bot(settings),
        http_client=client,
        resolver=resolver,
        summarizer=summarizer,
        telegraph=TelegraphClient(client, settings.telegraph_token.get_secret_value(), settings.telegraph_author),
    )
    await serve(settings, app.dispatcher, app.bot, app.web)
