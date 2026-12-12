# Foundation

**Status:** Planned
**Depends on:** —

## Goal

A working skeleton everything else plugs into: a strictly typed Python service running an aiogram bot in polling or webhook mode, a migrated SQLite database, a users CLI that controls the whitelist, and a documented deploy to the Oracle VM behind the host Caddy. Decisions are in [ADR 0000](../../adrs/0000-tech-stack.md).

## Scope

### In
- Repository layout (feature × layers, `core/` for shared infrastructure), uv project, Dockerfile (ARM-compatible) and Docker Compose.
- Tooling: ruff, basedpyright strict, pre-commit (including the comment-check hook), pre-push `make test`, mutmut.
- Makefile: `help`, `up`, `down`, `logs`, `migrate`, `migration`, `test`, `check`, `fix`, `cli`, `mutation`.
- Settings from `.env` and `.env.example` with every secret listed but empty.
- SQLAlchemy 2 async + aiosqlite, Alembic, the `users` table.
- Typer CLI root and the `user` sub-app.
- Bot runner: `BOT_MODE=polling|webhook`, whitelist middleware, webhook secret token and secret path.
- Caddy snippet for the host and deploy notes.

### Out
- The `articles` table and all reading features ([0001-links](../0001-links/README.md)).
- The email webhook ([0002-email](../0002-email/README.md)).
- CI and database backups.

## Subtasks

- [ ] Repository layout, uv project, Python 3.14 (fallback 3.13), ruff and basedpyright strict config
- [ ] pre-commit (ruff, ruff format, basedpyright, comment check) and pre-push `make test`
- [ ] Dockerfile and Docker Compose with the bot port bound to `127.0.0.1` and a volume for the SQLite file
- [ ] Makefile with `make help` and all targets listed above
- [ ] Settings: bot token, `BOT_MODE`, webhook secret token and path, public base URL, database path; `.env.example`
- [ ] SQLAlchemy async engine and session factory, Alembic setup, `make migrate` and `make migration name=<slug>`
- [ ] `users` table: `id`, `telegram_id` (unique), `email`, `secret_address` (unique), `created_at`, `updated_at`
- [ ] Typer CLI root with per-feature sub-apps, invoked via `make cli args="..."`
- [ ] `user add --telegram-id --email` (generates and prints `secret_address` as `save-<random>@<domain>`), `user list`, `user remove`
- [ ] Bot runner: polling for local dev, webhook (aiohttp) for production, `/start` reply for whitelisted users
- [ ] Whitelist middleware: updates from unknown Telegram users are dropped silently
- [ ] Webhook rejects requests without the correct `secret_token` header or path
- [ ] Test harness: per-test temp SQLite migrated with Alembic, `FakeSession` recording Bot API calls, update builders, `live` marker excluded by default
- [ ] mutmut config and `make mutation`
- [ ] Host Caddy snippet for `reader.<domain>` and deploy notes (VM, DNS on Cloudflare, `.env`, `setWebhook`)

## Testing

- [ ] Whitelist: a known user gets a reply to `/start`, an unknown user gets no Bot API call
- [ ] Webhook: wrong or missing secret token is rejected, correct one is fed to the dispatcher
- [ ] CLI via `CliRunner`: add prints the secret address and writes the row, duplicate add fails cleanly, list and remove
- [ ] Mutation score ≥90% on foundation code

## Open questions

- Python 3.14 compatibility of the dependencies (see [ADR 0000](../../adrs/0000-tech-stack.md)).

## Folder contents

| File | Description |
|---|---|
| README.md | This file |
