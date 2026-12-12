from aiogram import Bot, Dispatcher
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web

from reader.core.config import Settings

MAX_BODY_BYTES = 10 * 1024 * 1024


async def healthz(_request: web.Request) -> web.Response:
    return web.Response(text="ok")


def make_web_app(settings: Settings, dispatcher: Dispatcher, bot: Bot) -> web.Application:
    app = web.Application(client_max_size=MAX_BODY_BYTES)
    _ = app.router.add_get("/healthz", healthz)
    if settings.bot_mode == "webhook":
        SimpleRequestHandler(
            dispatcher=dispatcher,
            bot=bot,
            secret_token=settings.webhook_secret.get_secret_value(),
            handle_in_background=False,  # pragma: no mutate
        ).register(app, path=settings.webhook_route)
        setup_application(app, dispatcher)
    return app
