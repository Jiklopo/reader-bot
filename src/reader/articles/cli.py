import asyncio

import httpx
import typer

from reader.articles.telegraph import TelegraphError, create_account
from reader.users.cli import settings_of

app = typer.Typer(no_args_is_help=True)


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient()


async def new_token(author: str) -> str:
    async with make_client() as client:
        return await create_account(client, author)


@app.command("create-account")
def create_account_command(ctx: typer.Context) -> None:
    """Create the Telegraph account once and print the token line for .env."""
    try:
        token = asyncio.run(new_token(settings_of(ctx).telegraph_author))
    except TelegraphError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from error
    typer.echo(f"TELEGRAPH_TOKEN={token}")
