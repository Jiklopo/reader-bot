# Links

**Status:** In progress
**Depends on:** [0000-foundation](../0000-foundation/README.md)

## Goal

The core of the bot: the reader sends a link or forwards a Telegram post, the bot stores the full text with a short Haiku summary, and the reader works through the queue with a single live card, reading in Instant View through Telegraph where there is no web link. Full spec: [spec.md](spec.md) and [design.md](design.md).

## Scope

### In
- The `articles` table and its migration.
- Saving links: background fetch, extraction, summary, edit of the "⏳ Сохраняю…" message, retry, resume on startup.
- Saving forwarded posts: post links for public and private channels, text-hash dedup otherwise, short posts without summary.
- Deduplication and restoring read or deleted articles to the queue.
- `/next`, `/random`, `/list` and the card with its buttons.
- Lazy Telegraph pages.

### Out
- Email ingestion ([0002-email](../0002-email/README.md)).
- Tags, search, re-summarization UI, a "Позже" button, limits.

## Subtasks

- [x] `articles` model and Alembic migration
- [x] Pure helpers with table tests: URL normalization, dedup keys, post links, head/tail truncation, title and short-post check
- [x] Page fetcher (injected httpx client) and trafilatura extractor; record Habr HTML fixtures
- [x] Summarizer interface, Anthropic Haiku implementation, `FakeSummarizer`
- [x] Article repository
- [x] Ingestion service: create, duplicate, restore outcomes
- [x] Processor: background task, `pending` → `done` / `failed`, message edit, resume on startup
- [x] Message handler for links and forwarded posts
- [x] Card rendering and `/next` with "Следующая", "Прочитано", "Удалить"
- [x] `/random` with "🎲 Ещё случайная"
- [x] `/list` with cursor pagination and opening a card from the list
- [x] "🔄 Повторить" on the save message and on failed cards
- [x] Telegraph client, `FakeTelegraph`, one-time account creation, "📖 Читать"
- [ ] Live tests marked `live` for Anthropic, Telegraph and Habr
- [x] Mutation score ≥90%

## Testing

- [x] Integration via `dispatcher.feed_update` + `FakeSession` for every user story in [spec.md](spec.md)
- [ ] Summary prompt checked on a few real Russian and English articles in live runs: language, length, no intro phrases

## Open questions

- Does Habr serve pages to Oracle Cloud IPs without a captcha? Verify from the server.
- Exact Haiku model id: resolved, `claude-haiku-5-5` by default, overridable with `ANTHROPIC_MODEL`.

## Folder contents

| File | Description |
|---|---|
| README.md | This file |
| spec.md | Problem statement, solution, user stories |
| design.md | Implementation and testing decisions, out of scope, further notes |
