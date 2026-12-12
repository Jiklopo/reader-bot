import logging

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.types import ErrorEvent

from reader.core.config import Settings

logger = logging.getLogger(__name__)


def make_bot(settings: Settings, session: BaseSession | None = None) -> Bot:
    return Bot(settings.bot_token.get_secret_value(), session=session)


async def log_error(event: ErrorEvent) -> None:
    logger.error("update %s failed", event.update.update_id, exc_info=event.exception)
