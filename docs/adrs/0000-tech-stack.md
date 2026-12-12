# 0000. Tech stack and infrastructure

**Status:** Accepted
**Date:** 2026-12-12

## Context

A personal "read later" Telegram bot. The owner forwards a link, a Telegram post or (later) an email; the bot stores the article with a short LLM summary, and the owner reads the queue later. One user, tiny load, zero budget beyond the LLM bill. The code is mostly AI-written, so it must be strictly typed and guarded by deterministic checks, mirroring the landing-generator conventions.

## Decision

### Hosting and network

- Oracle Cloud free tier VM (likely ARM, so images must build for `arm64`).
- Domain on Cloudflare Registrar, DNS on Cloudflare. The bot lives on a subdomain such as `reader.<domain>`.
- Caddy runs on the **host** and is shared with other projects. It reverse proxies to the bot container, whose port is bound to `127.0.0.1` only.
- Everything else (bot, migrations, CLI) runs in Docker Compose.
- **Webhook mode from day one**, protected by Telegram `secret_token` and a secret URL path. `BOT_MODE=polling|webhook`; local development uses polling with a separate dev bot from BotFather.
- Secrets live in `.env` (bot token, Anthropic API key, webhook secrets, Telegraph token) and never in the repo.
- **No database backups.** Losing the reading queue is acceptable.

### Backend

| Concern | Choice |
|---|---|
| Language | Python 3.14 (fallback 3.13 if a dependency is incompatible) |
| Packaging | uv |
| Lint / format | ruff, same broad ruleset as landing-generator |
| Type checker | basedpyright, strict mode |
| Bot framework | aiogram 3 |
| ORM / migrations | SQLAlchemy 2 async + aiosqlite, Alembic |
| HTTP client | httpx |
| Article extraction | trafilatura |
| Summaries | Anthropic SDK, a Haiku model |
| Reading view | Telegraph API (Instant View) |
| CLI | Typer: root app plus per-feature sub-apps, invoked via `make cli args="..."` |

- Package layout is feature × layers, as in landing-generator: `core/` holds shared infrastructure (config, db, bot runner, CLI root); feature packages hold `service`, `repository`, `models`, `cli` as needed.
- Background work is plain `asyncio.create_task`; on startup the bot resumes every article still `pending`. No task library.
- SQLite in a Docker volume is the only datastore.

### Tooling and quality gates

- pre-commit: ruff, ruff format, basedpyright, comment-check hook. pre-push: `make test`.
- Makefile targets: `help`, `up`, `down`, `logs`, `migrate`, `migration`, `test`, `check`, `fix`, `cli`, `mutation`.
- mutmut mutation testing with a **≥90% score** as the deterministic gate for agent-written work.

### Testing: honeycomb, not pyramid

- **Integration through the highest seam (~75%).** Feed aiogram `Update`s into `dispatcher.feed_update` with a `Bot` whose session is a `FakeSession` that records outgoing Bot API calls and returns plausible responses. Assert on recorded calls and database state. Real SQLite in a temp file, migrated with Alembic, per test.
- **Fakes only at network boundaries**, injected through constructors, no mock libraries: page fetching via `httpx.MockTransport` with recorded HTML fixtures, `FakeSummarizer`, `FakeTelegraph`. CLI through Typer `CliRunner`.
- **Unit tests (~20%)**, table-driven, only for pure logic with many edge cases. No unit tests of services or repositories with mocks.
- **Live tests (2–3)** marked `live` hit the real Anthropic, Telegraph and a real article site; excluded from `make test`.
- A good test asserts external behaviour (what the user sees, what is in the database), never internal calls.

### Security

- Whitelist: a Telegram user may use the bot only if a row exists in `users`. Users are managed only through the CLI.
- Telegram webhook: `secret_token` header plus secret path.
- Email (epic 0002): unguessable recipient address, sender check against `users.email`, shared secret between the Cloudflare Worker and the bot. Anything that does not match is dropped silently.

## Alternatives considered

| Area | Alternative | Why not |
|---|---|---|
| Datastore / jobs | Postgres + Procrastinate (landing-generator stack) | Overkill for a single user; another container to run on a free VM. |
| Task queue | huey, arq | Extra dependency (and Redis for arq) for work that `asyncio.create_task` plus resume-on-startup covers. |
| Update delivery | Long polling in production | Webhook is cheaper, needs no always-open connection, and the host already runs Caddy with TLS. Polling stays for local dev. |
| Feedback | Reactions on messages as the UI | A handful of emoji is an ambiguous vocabulary for read, delete, next and retry; inline buttons on a single live card are explicit. |
| Testing | Classic test pyramid (mostly mocked unit tests) | Mocked service tests assert wiring, not behaviour, and break on refactors. The honeycomb tests the bot as the user sees it. |

## Consequences

- One process, one SQLite file: simple to run, but no horizontal scaling and no recovery after disk loss.
- An article in flight during a crash is retried on the next start because its status is still `pending`.
- Images must build for ARM; dependencies with native wheels must support it.
- Strict typing, mutation gate and behaviour-level tests let agents change code with a deterministic signal.

## Open questions

- Python 3.14 compatibility of aiogram, trafilatura and the Anthropic SDK; fall back to 3.13 if needed.
- Exact Haiku model id, picked at implementation time.
- Whether article sites (Habr first) serve pages to Oracle Cloud IPs without a captcha; verify from the server.
