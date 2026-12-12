import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reader.articles.callbacks import RetrySave
from reader.articles.extractor import Extracted, ExtractError, extract
from reader.articles.fetcher import Fetcher, FetchError
from reader.articles.helpers import head_tail, is_short_post
from reader.articles.ingestion import IngestResult
from reader.articles.models import Article, ProcessingStatus, Source
from reader.articles.repository import ArticleRepository
from reader.articles.summarizer import SummarizeError, Summarizer

logger = logging.getLogger(__name__)

CONCURRENCY = 3
MAX_MESSAGE_CHARS = 4096
RETRY_TEXT = "🔄 Повторить"
SAVING_TEXT = "⏳ Сохраняю…"
DUPLICATE_TEXT = {"already_queued": "↩️ Уже в очереди", "restored": "↩️ Возвращено в очередь"}


@dataclass(frozen=True)
class Job:
    source: Source
    url: str | None
    content: str


class Processor:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        bot: Bot,
        fetcher: Fetcher,
        summarizer: Summarizer,
        extractor: Callable[[bytes, str], Extracted] = extract,
    ) -> None:
        self.sessions = sessions
        self.bot = bot
        self.fetcher = fetcher
        self.summarizer = summarizer
        self.extractor = extractor
        self._limit = asyncio.Semaphore(CONCURRENCY)
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._rerun: set[int] = set()

    def schedule(self, article_id: int) -> asyncio.Task[None]:
        task = self._tasks.get(article_id)
        if task is None or task.done():
            task = asyncio.create_task(self._run(article_id))
            self._tasks[article_id] = task
            task.add_done_callback(self._forget)
        else:
            self._rerun.add(article_id)
        return task

    def _forget(self, task: asyncio.Task[None]) -> None:
        self._tasks = {key: value for key, value in self._tasks.items() if value is not task}

    async def announce(self, chat_id: int, result: IngestResult) -> None:
        if result.outcome != "saved":
            _ = await self.bot.send_message(chat_id, DUPLICATE_TEXT[result.outcome])
            return
        _ = self.schedule(result.article_id)
        status = await self.bot.send_message(chat_id, SAVING_TEXT)
        await self.attach_status(result.article_id, status.chat.id, status.message_id)

    async def attach_status(self, article_id: int, chat_id: int, message_id: int) -> None:
        async with self.sessions.begin() as session:
            article = await ArticleRepository(session).get(article_id)
            if article is None:
                return
            article.status_chat_id = chat_id
            article.status_message_id = message_id
        if article.processing_status != "pending":
            await self._report(article)

    async def drain(self) -> None:
        while self._tasks:
            _ = await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    async def resume_pending(self) -> None:
        async with self.sessions.begin() as session:
            ids = await ArticleRepository(session).pending_ids()
        for article_id in ids:
            _ = self.schedule(article_id)

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            _ = task.cancel()
        _ = await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, article_id: int) -> None:
        while True:
            self._rerun.discard(article_id)
            try:
                await self._process(article_id)
            except Exception:
                logger.exception("processing article %s crashed", article_id)
            if article_id not in self._rerun:
                return

    async def _process(self, article_id: int) -> None:
        async with self.sessions.begin() as session:
            article = await ArticleRepository(session).get(article_id)
            if article is None or article.processing_status != "pending":
                return
            job = Job(source=article.source, url=article.url, content=article.content)
        status: ProcessingStatus = "failed"
        summary: str | None = None
        try:
            async with self._limit:
                summary = await self._summarize(article_id, job)
            status = "done"
        except (FetchError, ExtractError, SummarizeError) as error:
            logger.warning("article %s failed: %s", article_id, error)
        except Exception:
            logger.exception("article %s failed unexpectedly", article_id)
        async with self.sessions.begin() as session:
            article = await ArticleRepository(session).get(article_id)
            if article is None:
                return
            article.summary = summary
            article.processing_status = status
        await self._report(article)

    async def _summarize(self, article_id: int, job: Job) -> str | None:
        content = job.content
        if job.source == "http" and job.url:
            page = await self.fetcher.fetch(job.url)
            extracted = await asyncio.to_thread(self.extractor, page.html, page.url)
            content = extracted.text
            async with self.sessions.begin() as session:
                article = await ArticleRepository(session).get(article_id)
                if article is not None:
                    article.title = extracted.title or job.url
                    article.content = content
        if job.source == "telegram" and is_short_post(content):
            return None
        return await self.summarizer.summarize(head_tail(content))

    async def _report(self, article: Article) -> None:
        if article.status_chat_id is None or article.status_message_id is None:
            return
        markup = None
        if article.processing_status == "done":
            text = f"✅ {article.title}"
        else:
            text = f"⚠️ {article.url or article.title} сохранён без саммари"
            markup = InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text=RETRY_TEXT, callback_data=RetrySave(id=article.id).pack())]]
            )
        try:
            _ = await self.bot.edit_message_text(
                text=text[:MAX_MESSAGE_CHARS],
                chat_id=article.status_chat_id,
                message_id=article.status_message_id,
                reply_markup=markup,
            )
        except TelegramBadRequest as error:
            logger.warning("cannot edit status of article %s: %s", article.id, error)
