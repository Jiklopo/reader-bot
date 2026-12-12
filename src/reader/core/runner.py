import asyncio
import logging
import os
import signal
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramRetryAfter
from aiohttp import web

from reader.core.config import Settings

logger = logging.getLogger(__name__)

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class DatabaseDirError(Exception):
    pass


def check_database_dir(database_path: Path) -> None:
    directory = database_path.parent
    if not os.access(directory, os.W_OK):
        raise DatabaseDirError(f"DATABASE_PATH directory not writable: {directory}, see docs/deploy.md")


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


async def set_webhook(bot: Bot, settings: Settings, allowed_updates: list[str]) -> None:
    secret = settings.webhook_secret.get_secret_value()
    try:
        _ = await bot.set_webhook(settings.webhook_url, secret_token=secret, allowed_updates=allowed_updates)
    except TelegramRetryAfter as error:
        logger.warning("setWebhook flood control, retrying in %ss", error.retry_after)
        await asyncio.sleep(error.retry_after)
        _ = await bot.set_webhook(settings.webhook_url, secret_token=secret, allowed_updates=allowed_updates)


async def wait_for_stop(*, handle_signals: bool) -> None:
    stop = asyncio.Event()  # pragma: no mutate
    if handle_signals:  # pragma: no mutate
        for sig in (signal.SIGINT, signal.SIGTERM):  # pragma: no mutate
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)  # pragma: no mutate
    _ = await stop.wait()  # pragma: no mutate


async def serve(
    settings: Settings,
    dispatcher: Dispatcher,
    bot: Bot,
    app: web.Application,
    *,
    handle_signals: bool = True,  # pragma: no mutate
) -> None:
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, port=settings.http_port).start()
        if settings.bot_mode == "webhook":
            await set_webhook(bot, settings, dispatcher.resolve_used_update_types())
            await wait_for_stop(handle_signals=handle_signals)  # pragma: no mutate
        else:
            _ = await bot.delete_webhook()
            await dispatcher.start_polling(bot, handle_signals=handle_signals)  # pragma: no mutate  # pyright: ignore[reportUnknownMemberType]
    finally:
        await runner.cleanup()
