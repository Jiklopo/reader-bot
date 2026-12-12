# Links: design

Problem, solution and user stories: [spec.md](spec.md). Stack decisions: [ADR 0000](../../adrs/0000-tech-stack.md).

## Implementation Decisions

### Modules
- **Ingestion service**: accepts a link or a forwarded post for a user, computes the dedup key, creates or restores the article, and schedules processing. It returns an outcome the bot handler renders: saved, already queued, restored.
- **Processor**: runs one article from `pending` to `done` or `failed`: fetch page, extract text and title, summarize, store. Runs as an `asyncio.create_task`; on startup the bot schedules every `pending` row. When done it edits the original "⏳ Сохраняю…" message, found through `status_chat_id` and `status_message_id`, so resumed rows edit it too. A fetch, extraction or Anthropic failure ends in `failed` with no summary and the same "⚠️ <url> сохранён без саммари" edit with "🔄 Повторить".
- **Page fetcher**: wraps an injected `httpx.AsyncClient`; returns HTML or a typed fetch error.
- **Extractor**: trafilatura over the HTML; returns title and plain text, or an extraction error.
- **Summarizer** interface: `summarize(text) -> str`. Production implementation calls Anthropic with a Haiku model; tests use `FakeSummarizer`.
- **Telegraph client** interface: `create_page(title, content) -> url`. Production uses the account token from `.env` and a neutral author name; tests use `FakeTelegraph`.
- **Queue service**: next by cursor, random, list page by cursor, mark read, soft delete, retry, ensure Telegraph page.
- **Article repository**: the only place that builds SQL for articles.
- **Bot handlers**: message handler for links and forwards; commands `/next`, `/random`, `/list`; callback handlers for card and list buttons. Handlers only parse input, call a service and render.
- **Pure helpers**: URL normalization, dedup key building, post link building, head/tail truncation, title from first line, short-post check.

### Schema: `articles`
`id`, `user_id` → `users`, `source` (`http` | `email` | `telegram`), `dedup_key`, `url` (nullable), `title`, `content` (full text, always stored), `summary` (nullable), `processing_status` (`pending` | `done` | `failed`), `status` (`unread` | `read` | `deleted`), `queued_at`, `created_at`, `read_at`, `deleted_at`, `telegraph_url` (nullable), `status_chat_id` and `status_message_id` (the "⏳ Сохраняю…" message; nullable). `UNIQUE(user_id, dedup_key)`; an index on `(user_id, status, queued_at)` serves the queue.

### Contracts
- **One message, one article, main source only.** A forward is saved as the post; links inside its text are ignored. A plain message is saved by its first http(s) URL; other links and surrounding text are ignored. A plain message without a URL gets "Пришли ссылку или перешли пост" and nothing is saved.
- **Dedup key** is `<source>:<per-source key>`. `http`: normalized URL (drop `utm_*` parameters and the `#fragment`). `telegram`: `<chat_id>/<msg_id>` when a post link can be built, otherwise a hash of the text. `email`: defined in [0002](../0002-email/README.md).
- **Duplicates**: an `unread` match answers "↩️ Уже в очереди"; a `read` or `deleted` match is set back to `unread` with a new `queued_at` and answers "↩️ Возвращено в очередь".
- **Post links** come from `forward_origin` of type channel: public channel `t.me/<username>/<id>`, private channel `t.me/c/<chat_id without -100>/<msg_id>`. Forwards from users, hidden users and groups have no link.
- **Posts**: content is the message text (the caption for photo and video posts; media is not stored), title is its first line, posts under ~80 words get no summary and the card shows the text.
- **Summary input**: text over 2000 words becomes the first 1300 words, `[…]`, the last 700 words; otherwise the full text. No overlap.
- **Summary prompt**: article language, 1–3 sentences, terse, no intro phrases such as "В статье рассказывается".
- **Card**: one live message; every action edits it. Shows title, summary (or post text) and link. Buttons: "Следующая" (or "🎲 Ещё случайная" in random mode), "Прочитано", "Удалить", "📖 Читать" for articles without a web link (emails, posts without link); failed articles add "🔄 Повторить". `pending` articles are not skipped and show "⏳ саммари готовится" in place of the summary. Empty queue: "🎉 Всё прочитано".
- **Stale cards**: actions are idempotent; a button for an article that is no longer where the card expects re-renders the card to the current next article and answers the callback with "Уже обновлено".
- **Cursor pagination** by `queued_at` (ties broken by `id`) for "Следующая" and `/list`. Callback data carries the mode, the article id and the cursor, within Telegram's 64-byte limit.
- **`/list`**: 10 unread per page, titles truncated to ~40 characters, "◀️" and "▶️". A card opened from the list continues "Следующая" from that article.
- **Telegraph** pages are created lazily on the first "📖 Читать" and stored in `telegraph_url`. A Telegraph error answers the callback with "Не удалось создать страницу, попробуй позже" and leaves the card unchanged.

## Testing Decisions

- Behaviour through the highest seam: build aiogram `Update`s, call `dispatcher.feed_update` with a `Bot` on `FakeSession`, then assert on recorded `sendMessage`, `editMessageText` and `answerCallbackQuery` calls and on `articles` rows.
- Background processing is awaited in tests through the processor's task handle, never through sleeps.
- Each test gets a fresh temp SQLite migrated with Alembic.
- Boundaries only: `httpx.MockTransport` serving recorded Habr HTML fixtures (plus 404, timeout and non-article responses), `FakeSummarizer` recording its input, `FakeTelegraph` recording created pages. Injected through constructors; no mock libraries.
- Table-driven unit tests for URL normalization, dedup keys, post link building, head/tail truncation and the short-post threshold.
- Live tests marked `live`: one real Habr article end to end with real Anthropic, one Telegraph page creation.
- Prior art: landing-generator tests (FakeX classes, `MockTransport` recorder, `live` marker, conftest fixtures).
- mutmut score ≥90% on this feature's code.

## Out of Scope

Email ingestion ([0002](../0002-email/README.md)), tags and search, re-summarization UI, a "Позже" button, reactions as feedback, limits and monetization, onboarding beyond the CLI, backups.

## Further Notes

- Habr is the reference site for fixtures and the live test; whether it serves Oracle Cloud IPs without a captcha is still to be verified.
- telegra.ph and Instant View were verified to open for the reader.
