from aiogram import Bot
from aiogram.client.session.base import BaseSession

from reader.core.config import Settings


def make_bot(settings: Settings, session: BaseSession | None = None) -> Bot:
    return Bot(settings.bot_token.get_secret_value(), session=session)
