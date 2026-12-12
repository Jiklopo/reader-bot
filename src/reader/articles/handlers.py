import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reader.articles.callbacks import CardAction, ListPage, OpenArticle, RetrySave, from_qt
from reader.articles.card import View, card, list_view
from reader.articles.helpers import first_http_url
from reader.articles.ingestion import Candidate, IngestionService, IngestResult, link_candidate, post_candidate
from reader.articles.processor import Processor
from reader.articles.queue import QueueService
from reader.articles.repository import ArticleRepository, Cursor
from reader.articles.telegraph import Telegraph, TelegraphError
from reader.core.middleware import UserCtx

logger = logging.getLogger(__name__)

HINT_TEXT = "Пришли ссылку или перешли пост"
SAVING_TEXT = "⏳ Сохраняю…"
DUPLICATE_TEXT = {"already_queued": "↩️ Уже в очереди", "restored": "↩️ Возвращено в очередь"}
STALE_TEXT = "Уже обновлено"
TELEGRAPH_ERROR_TEXT = "Не удалось создать страницу, попробуй позже"  # noqa: RUF001
NOT_MODIFIED = "message is not modified"


def candidate_of(message: Message) -> Candidate | None:
    text = message.text or message.caption or ""
    if message.forward_origin is not None:
        return post_candidate(text, message.forward_origin) if text.strip() else None
    url = first_http_url(text, message.entities or message.caption_entities)
    return link_candidate(url) if url else None


async def edit(bot: Bot, query: CallbackQuery, view: View) -> None:
    if query.message is None:
        return
    try:
        _ = await bot.edit_message_text(
            text=view.text,
            chat_id=query.message.chat.id,
            message_id=query.message.message_id,
            reply_markup=view.markup,
        )
    except TelegramBadRequest as error:
        if NOT_MODIFIED not in error.message:
            raise


async def show(bot: Bot, query: CallbackQuery, view: View, toast: str | None = None) -> None:
    _ = await query.answer(toast)
    await edit(bot, query, view)


async def announce(bot: Bot, processor: Processor, chat_id: int, result: IngestResult) -> None:
    if result.outcome != "saved":
        _ = await bot.send_message(chat_id, DUPLICATE_TEXT[result.outcome])
        return
    _ = processor.schedule(result.article_id)
    status = await bot.send_message(chat_id, SAVING_TEXT)
    await processor.attach_status(result.article_id, status.chat.id, status.message_id)


def position(data: CardAction | OpenArticle | ListPage) -> Cursor:
    return Cursor(from_qt(data.qt), data.id)


class ArticleHandlers:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], processor: Processor, telegraph: Telegraph) -> None:
        self.sessions = sessions
        self.processor = processor
        self.telegraph = telegraph

    async def save(self, message: Message, user: UserCtx, bot: Bot) -> None:
        candidate = candidate_of(message)
        if candidate is None:
            _ = await message.answer(HINT_TEXT)
            return
        async with self.sessions.begin() as session:
            result = await IngestionService(ArticleRepository(session)).ingest(user, candidate)
        await announce(bot, self.processor, message.chat.id, result)

    async def next_command(self, message: Message, user: UserCtx) -> None:
        async with self.sessions.begin() as session:
            view = card(await QueueService(ArticleRepository(session)).next_after(user, None), "q")
        _ = await message.answer(view.text, reply_markup=view.markup)

    async def random_command(self, message: Message, user: UserCtx) -> None:
        async with self.sessions.begin() as session:
            view = card(await QueueService(ArticleRepository(session)).random(user), "r")
        _ = await message.answer(view.text, reply_markup=view.markup)

    async def list_command(self, message: Message, user: UserCtx) -> None:
        async with self.sessions.begin() as session:
            view = list_view(await QueueService(ArticleRepository(session)).page(user, None))
        _ = await message.answer(view.text, reply_markup=view.markup)

    async def retry_save(self, query: CallbackQuery, callback_data: RetrySave, user: UserCtx, bot: Bot) -> None:
        async with self.sessions.begin() as session:
            retried = await QueueService(ArticleRepository(session)).retry_owned(user, callback_data.id)
        if not retried:
            _ = await query.answer()
            return
        _ = self.processor.schedule(callback_data.id)
        await show(bot, query, View(SAVING_TEXT))

    async def list_page(self, query: CallbackQuery, callback_data: ListPage, user: UserCtx, bot: Bot) -> None:
        async with self.sessions.begin() as session:
            queue = QueueService(ArticleRepository(session))
            page = await queue.page(user, position(callback_data), backward=callback_data.dir == "b")
        await show(bot, query, list_view(page))

    async def open_article(self, query: CallbackQuery, callback_data: OpenArticle, user: UserCtx, bot: Bot) -> None:
        cursor = position(callback_data)
        async with self.sessions.begin() as session:
            queue = QueueService(ArticleRepository(session))
            article = await queue.current(user, cursor.id, cursor.queued_at)
            view = card(article or await queue.next_after(user, cursor), "q")
        await show(bot, query, view, None if article else STALE_TEXT)

    async def card_action(self, query: CallbackQuery, callback_data: CardAction, user: UserCtx, bot: Bot) -> None:
        await self._apply(query, callback_data, user, bot)

    async def read(self, query: CallbackQuery, callback_data: CardAction, user: UserCtx, bot: Bot) -> None:
        async with self.sessions.begin() as session:
            article = await QueueService(ArticleRepository(session)).needs_page(user, position(callback_data))
        url = None
        if article is not None:
            try:
                url = await self.telegraph.create_page(article.title, article.content)
            except TelegraphError as error:
                logger.warning("telegraph page for article %s failed: %s", article.id, error)
                _ = await query.answer(TELEGRAPH_ERROR_TEXT)
                return
        await self._apply(query, callback_data, user, bot, url)

    async def _apply(
        self, query: CallbackQuery, data: CardAction, user: UserCtx, bot: Bot, page_url: str | None = None
    ) -> None:
        async with self.sessions.begin() as session:
            queue = QueueService(ArticleRepository(session))
            outcome = await queue.apply(user, data.a, data.m, position(data), page_url)
            view = card(outcome.shown, data.m)
        if outcome.retried:
            _ = self.processor.schedule(data.id)
        await show(bot, query, view, STALE_TEXT if outcome.stale else None)


async def unknown_callback(query: CallbackQuery) -> None:
    _ = await query.answer()


def make_router(handlers: ArticleHandlers) -> Router:
    router = Router()
    _ = router.message.register(handlers.next_command, Command("next"))
    _ = router.message.register(handlers.random_command, Command("random"))
    _ = router.message.register(handlers.list_command, Command("list"))
    _ = router.message.register(handlers.save)
    _ = router.callback_query.register(handlers.retry_save, RetrySave.filter())
    _ = router.callback_query.register(handlers.list_page, ListPage.filter())
    _ = router.callback_query.register(handlers.open_article, OpenArticle.filter())
    _ = router.callback_query.register(handlers.read, CardAction.filter(F.a == "t"))
    _ = router.callback_query.register(handlers.card_action, CardAction.filter())
    return router


def make_fallback_router() -> Router:
    router = Router()
    _ = router.callback_query.register(unknown_callback)
    return router
