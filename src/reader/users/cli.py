import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated

import typer

from reader.core.config import Settings
from reader.core.db import make_engine, make_sessionmaker
from reader.users.models import User
from reader.users.repository import UserRepository
from reader.users.service import UserError, UserService

app = typer.Typer(no_args_is_help=True)

TelegramId = Annotated[int, typer.Option("--telegram-id", help="Numeric Telegram user id.")]


async def in_transaction[T](settings: Settings, work: Callable[[UserService], Awaitable[T]]) -> T:
    engine = make_engine(settings.database_path)
    try:
        async with make_sessionmaker(engine).begin() as session:
            return await work(UserService(UserRepository(session)))
    finally:
        await engine.dispose()


def settings_of(ctx: typer.Context) -> Settings:
    return ctx.find_root().obj  # pyright: ignore[reportAny]


def execute[T](ctx: typer.Context, work: Callable[[UserService], Awaitable[T]]) -> T:
    try:
        return asyncio.run(in_transaction(settings_of(ctx), work))
    except UserError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from error


@app.command()
def add(
    ctx: typer.Context,
    telegram_id: TelegramId,
    email: Annotated[str, typer.Option("--email", help="Address the reader forwards newsletters from.")],
) -> None:
    """Whitelist a Telegram user and print their secret email address."""
    domain = settings_of(ctx).email_domain
    user = execute(ctx, lambda service: service.add(telegram_id, email, domain))
    typer.echo(user.secret_address)


@app.command("list")
def list_users(ctx: typer.Context) -> None:
    """List whitelisted users."""
    users: Sequence[User] = execute(ctx, lambda service: service.all())
    for user in users:
        typer.echo(f"{user.telegram_id}\t{user.email}\t{user.secret_address}")


@app.command()
def remove(ctx: typer.Context, telegram_id: TelegramId) -> None:
    """Remove a user from the whitelist."""
    execute(ctx, lambda service: service.remove(telegram_id))
    typer.echo(f"removed {telegram_id}")
