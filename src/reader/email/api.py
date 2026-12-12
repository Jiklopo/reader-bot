import asyncio
import hmac
import logging
from email.utils import parseaddr

from aiogram import Bot
from aiohttp import web
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reader.articles.handlers import announce
from reader.articles.ingestion import IngestionService
from reader.articles.processor import Processor
from reader.articles.repository import ArticleRepository
from reader.email.parser import ParseError, parse_email
from reader.email.service import EmailService
from reader.users.repository import UserRepository

logger = logging.getLogger(__name__)

ROUTE = "/hooks/email"
AUTH_HEADER = "X-Worker-Secret"
TO_HEADER = "X-Envelope-To"
FROM_HEADER = "X-Envelope-From"


def envelope_address(value: str) -> str:
    return parseaddr(value)[1].lower()


def authorized(header: str, secret: SecretStr) -> bool:
    expected = secret.get_secret_value()
    return bool(expected) and hmac.compare_digest(header.encode(errors="surrogateescape"), expected.encode())


class EmailEndpoint:
    def __init__(
        self, secret: SecretStr, sessions: async_sessionmaker[AsyncSession], bot: Bot, processor: Processor
    ) -> None:
        self.secret = secret
        self.sessions = sessions
        self.bot = bot
        self.processor = processor

    async def handle(self, request: web.Request) -> web.Response:
        if not authorized(request.headers.get(AUTH_HEADER, ""), self.secret):
            return web.Response(status=403)
        raw = await request.read()
        try:
            parsed = await asyncio.to_thread(parse_email, raw)
        except ParseError as error:
            logger.info("email dropped: %s", error)
            return web.Response(status=204)
        recipient = envelope_address(request.headers.get(TO_HEADER, ""))
        sender = envelope_address(request.headers.get(FROM_HEADER, ""))
        async with self.sessions.begin() as session:
            service = EmailService(UserRepository(session), IngestionService(ArticleRepository(session)))
            saved = await service.save(recipient, sender, parsed)
        if saved is None:
            logger.info("email dropped: unknown recipient or sender")
        else:
            await announce(self.bot, self.processor, saved.telegram_id, saved.result)
        return web.Response(status=204)
