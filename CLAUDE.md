# Telegram Reader: agent guide

A personal read-later Telegram bot. Decisions live in [docs/adrs](docs/adrs), planned work in [docs/features](docs/features); follow [docs/README.md](docs/README.md).

## Workflow

- Commit after each meaningful step with conventional, imperative English messages, e.g. `feat(links): add card`.
- Tick subtasks in the feature README as they land; record decisions in ADRs. Keep every doc within ~100 lines.
- Run `make check` and `make test` before every commit. Never `--no-verify`.
- Secrets live only in `.env` (git-ignored). `.env.example` lists every key with secrets empty.

## Commands

Everything runs in Docker; local `uv` is only for editor support and git hooks (`make setup`). `make help` lists all targets.

| Command | What it does |
|---|---|
| `make check` | ruff, ruff format, basedpyright strict, comment check |
| `make test` | pytest (`args="-k name"`; `args="-m live"` for live tests) |
| `make fix` | ruff auto-fix and format |
| `make mutation paths="src/reader/users"` | mutmut, fails below 90% |
| `make migration name=<slug>` | autogenerate an Alembic revision against head |
| `make up` / `make down` | start / stop the stack from `COMPOSE_FILE` |
| `make cli args="user list"` | run the `reader` CLI in the bot container |
| `make image` | build the runtime image for this arch and smoke-test it |

## Layout

Feature × layers under `src/reader/`. `core/` is shared infrastructure only (config, db, bot, middleware, web, runner, CLI root);
`app.py` is the composition root and the only module that wires every feature.

## How to build a feature

1. Add `src/reader/<feature>/` with only the layers you need: `models`, `repository`, `service`, `handlers`, `cli`.
2. Models subclass `reader.core.db.Base`; import them in `migrations/env.py`; run `make migration name=<slug>`.
3. Repositories are the only place that builds SQL. Services take collaborators through the constructor.
4. Callers own the unit of work: `async with sessions.begin() as session:`. Services and repositories never commit.
   Bot API, network and LLM calls happen after the block exits.
5. Handlers receive `user: UserCtx` from the whitelist middleware, always `await` Bot calls and return `None`.
   Routers are built by a `make_router()` factory and included in `app.py`.
6. CLI sub-apps are Typer apps mounted in `core/cli.py`; commands read `Settings` from `ctx.find_root().obj`.
7. Tests (honeycomb): feed updates through `dispatcher.feed_update` with a `FakeSession` Bot, assert recorded Bot API calls
   and database rows. Fakes only at network boundaries; table tests only for pure logic; no mock libraries.
   Mark tests hitting real services `live`.

## Comment policy

Enforced by `infra/hooks/check_comments.py` and ruff `ERA`:

- Prefer no comments. A comment is at most one line; no consecutive comment lines, no multi-line docstrings.
- Pragmas (`# noqa`, `# pyright:`, `# type:`, `# pragma: no mutate`) are allowed.
- `# pragma: no mutate` only on process glue tests cannot drive; list each in the stage notes.

## Typing

basedpyright strict, no implicit `Any`. Use targeted `# pyright: ignore[rule]` only where third-party types force it.
