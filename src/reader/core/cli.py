import asyncio

import typer

from reader import app as composition
from reader.articles import cli as articles_cli
from reader.core.config import get_settings
from reader.core.runner import DatabaseDirError, check_database_dir, configure_logging
from reader.users import cli as users_cli

app = typer.Typer(no_args_is_help=True)
app.add_typer(users_cli.app, name="user", help="Manage the whitelist.")
app.add_typer(articles_cli.app, name="telegraph", help="Manage the Telegraph account.")


@app.callback()
def root(ctx: typer.Context) -> None:
    if ctx.obj is None:  # pyright: ignore[reportAny]
        ctx.obj = get_settings()


@app.command()
def run(ctx: typer.Context) -> None:
    """Run the bot (polling or webhook, from BOT_MODE)."""
    settings = users_cli.settings_of(ctx)
    try:
        check_database_dir(settings.database_path)
    except DatabaseDirError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    if settings.bot_mode == "webhook" and not settings.telegraph_token.get_secret_value():
        typer.echo("TELEGRAPH_TOKEN is required in webhook mode, see docs/deploy.md", err=True)
        raise typer.Exit(1)
    configure_logging()
    asyncio.run(composition.run(settings))  # pragma: no mutate


def main() -> None:
    app()
