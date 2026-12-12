# Smoke test

A manual end-to-end pass with a separate dev bot on your machine (polling mode), then pointers for production.
Everything runs in Docker; you need Docker with the Compose plugin and `make`.

## 1. Dev bot

1. In Telegram open [@BotFather](https://t.me/BotFather), send `/newbot`, pick a name and a username ending in `bot`.
2. Copy the token it prints (`123456789:AA…`). Keep the production bot separate: one token cannot poll and use a
   webhook at the same time.
3. Find your numeric Telegram id, for example by messaging [@userinfobot](https://t.me/userinfobot).

## 2. `.env`

```sh
cp .env.example .env
```

| Key | What | Where to get it |
|---|---|---|
| `COMPOSE_FILE` | compose files to use | keep `compose.yaml:compose.local.yaml` (polling, source mounted) |
| `BOT_TOKEN` | dev bot token | BotFather, step 1 |
| `BOT_MODE` | `polling` locally | keep the default |
| `WEBHOOK_SECRET`, `WEBHOOK_PATH`, `PUBLIC_BASE_URL` | webhook settings | leave empty locally, see [deploy.md](deploy.md) |
| `HTTP_PORT`, `HOST_PORT`, `DATABASE_PATH` | ports and SQLite path | keep the defaults |
| `EMAIL_DOMAIN` | domain of `save-…@` addresses | any domain you own; `example.com` is fine locally |
| `ANTHROPIC_API_KEY` | key for Haiku summaries | [console.anthropic.com](https://console.anthropic.com) → API keys |
| `ANTHROPIC_MODEL` | summary model | keep `claude-haiku-5-5` |
| `TELEGRAPH_TOKEN` | Telegraph account for "📖 Читать" | command below |
| `TELEGRAPH_AUTHOR` | author shown on Telegraph pages | default `Reader` |
| `WORKER_SECRET` | shared secret with the Email Worker | `openssl rand -hex 32`; only needed for email |

Create the Telegraph account once and paste the printed `TELEGRAPH_TOKEN=…` line into `.env`:

```sh
make cli args="telegraph create-account"
```

Without `ANTHROPIC_API_KEY` every long article ends as "⚠️ … сохранён без саммари". Without `TELEGRAPH_TOKEN`,
"📖 Читать" answers "Не удалось создать страницу, попробуй позже". Run `make up` again after editing `.env`.

## 3. Start and whitelist yourself

```sh
make up
make cli args="user add --telegram-id <your id> --email <your gmail>"
make logs s=bot
```

`make up` runs migrations and waits for the health check. `user add` prints your `save-…@<EMAIL_DOMAIN>` address.
Messages from accounts not added with `user add` get no reply at all.

## 4. Checklist

- [ ] `/start` → "Пришли ссылку или перешли пост. Команды: /next /random /list".
- [ ] Plain text without a link → "Пришли ссылку или перешли пост".
- [ ] Send an article link (e.g. a Habr post) → "⏳ Сохраняю…", edited within seconds to "✅ <title>".
- [ ] Text with a link inside, and a link with `utm_*` parameters → saved once, the card shows the clean URL.
- [ ] Forward a long post from a public channel → "✅ <title>"; the card links to `t.me/<channel>/<id>`.
- [ ] Forward from a private channel, from a person and a photo with a caption → each is saved.
- [ ] Forward a short post (under 80 words) → saved, the card shows the post text instead of a summary.
- [ ] Forward media without any text → the hint.
- [ ] Send the same link again → "↩️ Уже в очереди".
- [ ] Mark an article read (or delete it), then send its link again → "↩️ Возвращено в очередь".
- [ ] `/next` → card with title, summary, link and buttons "Следующая", "Прочитано", "Удалить".
- [ ] "Следующая" walks the queue in save order; at the end → "🎉 Всё прочитано".
- [ ] "Прочитано" and "Удалить" remove the article from the queue and show the next one.
- [ ] `/random` → a random card with "🎲 Ещё случайная".
- [ ] `/list` → "📚 Очередь" with up to 10 titles, ◀️/▶️ with more than 10; tap a title → its card.
- [ ] Tap a button on an older card after the queue changed → toast "Уже обновлено", the card shows the current one.
- [ ] A card with no web link (a post forwarded from a person) → "📖 Читать" opens a Telegraph page with the full text; tapping it again reuses it.
- [ ] Retry: blank `ANTHROPIC_API_KEY`, `make up`, send a new link → "⚠️ … сохранён без саммари" with "🔄 Повторить".
      Restore the key, `make up`, tap "🔄 Повторить" → "⏳ Сохраняю…" → "✅ <title>". The failed card has the same button.
- [ ] `make down`, `make up`: the queue survives; articles left pending are processed after the restart.

## 5. Production

- VM, Cloudflare DNS, host Caddy snippet (`infra/caddy/reader.caddy`), `.env` and `make up`: [deploy.md](deploy.md).
  There is no manual `setWebhook`: the bot calls it on every start. A wrong token shows `TelegramUnauthorizedError` in
  `make logs s=bot` and `make up` reports the container unhealthy.
- Email: Cloudflare Email Routing, the Email Worker and the ByteByteGo live check: [deploy-email.md](deploy-email.md).
- Run `make image` on the VM first: it is the only check of the arm64 image.
- From the VM, send a Habr link: it confirms Habr serves Oracle Cloud IPs without a captcha.

## 6. Live tests

With `ANTHROPIC_API_KEY` and `TELEGRAPH_TOKEN` in `.env`:

```sh
make test args="-m live"
```

They summarize one Russian and one English Habr article with the real Anthropic API and create one Telegraph page.
Without the keys they are skipped. When they pass, tick the live items in the [0001 README](features/0001-links/README.md).
