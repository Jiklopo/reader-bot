# Foundation

**Status:** Done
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

- [x] Repository layout, uv project, Python 3.14 (fallback 3.13), ruff and basedpyright strict config
- [x] pre-commit (ruff, ruff format, basedpyright, comment check) and pre-push `make test`
- [x] Dockerfile and Docker Compose with the bot port bound to `127.0.0.1` and a volume for the SQLite file
- [x] Makefile with `make help` and all targets listed above
- [x] Settings: bot token, `BOT_MODE`, webhook secret token and path, public base URL, database path; `.env.example`
- [x] SQLAlchemy async engine and session factory, Alembic setup, `make migrate` and `make migration name=<slug>`
- [x] `users` table: `id`, `telegram_id` (unique), `email`, `secret_address` (unique), `created_at`, `updated_at`
- [x] Typer CLI root with per-feature sub-apps, invoked via `make cli args="..."`
- [x] `user add --telegram-id --email` (generates and prints `secret_address` as `save-<random>@<domain>`), `user list`, `user remove`
- [x] Bot runner: polling for local dev, webhook (aiohttp) for production, `/start` reply for whitelisted users
- [x] Whitelist middleware: updates from unknown Telegram users are dropped silently
- [x] Webhook rejects requests without the correct `secret_token` header or path
- [x] Test harness: per-test temp SQLite migrated with Alembic, `FakeSession` recording Bot API calls, update builders, `live` marker excluded by default
- [x] mutmut config and `make mutation`
- [x] Host Caddy snippet for `reader.<domain>` and deploy notes (VM, DNS on Cloudflare, `.env`, `setWebhook`)

## Testing

- [x] Whitelist: a known user gets a reply to `/start`, an unknown user gets no Bot API call
- [x] Webhook: wrong or missing secret token is rejected, correct one is fed to the dispatcher
- [x] CLI via `CliRunner`: add prints the secret address and writes the row, duplicate add fails cleanly, list and remove
- [x] Mutation score ≥90% on foundation code

## Open questions

- Python 3.14: every foundation dependency ships 3.14 wheels (amd64 and arm64); runs on CPython 3.14.
- arm64 image build and smoke are unverified until `make image` runs on the VM ([ADR 0001](../../adrs/0001-runtime-image-and-compose.md)).

## Folder contents

| File | Description |
|---|---|
| README.md | This file |
| [../../deploy.md](../../deploy.md) | Deploy notes: VM, Cloudflare DNS, Caddy, `.env`, webhook, `/data` ownership |
