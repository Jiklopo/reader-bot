import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reader.articles.callbacks import CardAction, ListPage, OpenArticle, RetrySave, from_qt
from reader.articles.card import View, card, list_view
from reader.articles.helpers import first_http_url
from reader.articles.ingestion import Candidate, IngestionService, link_candidate, post_candidate
from reader.articles.models import Article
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


def position(data: CardAction | OpenArticle | ListPage) -> Cursor:
    return Cursor(from_qt(data.qt), data.id)


async def following(queue: QueueService, user: UserCtx, data: CardAction) -> View:
    if data.m == "r":
        return card(await queue.random(user, exclude=data.id), "r")
    return card(await queue.next_after(user, position(data)), "q")


class ArticleHandlers:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], processor: Processor, telegraph: Telegraph) -> None:
        self.sessions = sessions
        self.processor = processor
        self.telegraph = telegraph

    async def save(self, message: Message, user: UserCtx) -> None:
        candidate = candidate_of(message)
        if candidate is None:
            _ = await message.answer(HINT_TEXT)
            return
        async with self.sessions.begin() as session:
            result = await IngestionService(ArticleRepository(session)).ingest(user, candidate)
        if result.outcome != "saved":
            _ = await message.answer(DUPLICATE_TEXT[result.outcome])
            return
        status = await message.answer(SAVING_TEXT)
        await self.processor.attach_status(result.article_id, status.chat.id, status.message_id)
        _ = self.processor.schedule(result.article_id)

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
        await show(bot, query, View(SAVING_TEXT))
        _ = self.processor.schedule(callback_data.id)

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
        retried = False
        async with self.sessions.begin() as session:
            queue = QueueService(ArticleRepository(session))
            article = await queue.current(user, callback_data.id, from_qt(callback_data.qt))
            if article is not None and callback_data.a == "r":
                queue.mark_read(article)
            elif article is not None and callback_data.a == "d":
                queue.soft_delete(article)
            elif article is not None and callback_data.a == "y":
                retried = queue.retry(article)
            if article is not None and callback_data.a in {"y", "t"}:
                view = card(article, callback_data.m)
            else:
                view = await following(queue, user, callback_data)
        await show(bot, query, view, None if article else STALE_TEXT)
        if retried:
            _ = self.processor.schedule(callback_data.id)

    async def read(self, query: CallbackQuery, callback_data: CardAction, user: UserCtx, bot: Bot) -> None:
        article = await self._current(user, callback_data)
        if article is None or article.url is not None or article.telegraph_url is not None:
            await self.card_action(query, callback_data, user, bot)
            return
        try:
            url = await self.telegraph.create_page(article.title, article.content)
        except TelegraphError as error:
            logger.warning("telegraph page for article %s failed: %s", article.id, error)
            _ = await query.answer(TELEGRAPH_ERROR_TEXT)
            return
        async with self.sessions.begin() as session:
            queue = QueueService(ArticleRepository(session))
            article = await queue.current(user, callback_data.id, from_qt(callback_data.qt))
            if article is not None:
                queue.ensure_telegraph(article, url)
        await self.card_action(query, callback_data, user, bot)

    async def _current(self, user: UserCtx, data: CardAction) -> Article | None:
        async with self.sessions.begin() as session:
            return await QueueService(ArticleRepository(session)).current(user, data.id, from_qt(data.qt))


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
