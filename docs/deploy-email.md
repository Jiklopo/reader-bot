# Deploy: email (epic 0002)

Readers forward newsletters from Gmail to their secret address `save-<random>@<EMAIL_DOMAIN>`. Cloudflare Email
Routing hands the message to an Email Worker, which POSTs the raw MIME to `PUBLIC_BASE_URL/hooks/email`.
Do the main [deploy](deploy.md) first. Feature: [0002](features/0002-email/README.md).

## 1. Bot

| Key | Value |
|---|---|
| `EMAIL_DOMAIN` | domain on Cloudflare that receives the `save-…` mail |
| `WORKER_SECRET` | `openssl rand -hex 32`; the same value goes into the worker (step 2) |

Restart with `make up`. With `WORKER_SECRET` empty the endpoint answers 403 to everything. The host Caddy snippet
already routes `/hooks/email` to the bot. `make cli args="user list"` shows each reader's secret address.

## 2. Worker

Deploy [`infra/cloudflare/email-worker`](../infra/cloudflare/email-worker/README.md) with `wrangler`: set `BOT_URL`
and `EMAIL_DOMAIN` in `wrangler.toml`, `npx wrangler deploy`, `npx wrangler secret put WORKER_SECRET`.

## 3. Email Routing

1. Cloudflare dashboard → the `EMAIL_DOMAIN` zone → **Email** → **Email Routing** → enable it and accept the MX and
   SPF records it adds.
2. **Routing rules** → **Custom addresses** → **Create address**: the reader's `save-…` address, action
   **Send to a Worker**, worker `reader-email`. One rule per reader.
3. Alternative on a domain used only by the bot: **Catch-all** → **Send to a Worker**. The worker ignores every
   recipient that is not `save-*@<EMAIL_DOMAIN>`.

## 4. Gmail

Forward chosen emails by hand (Forward → the secret address). No Gmail forwarding rule and no address verification
are needed. The envelope sender must be the address given to `user add --email`; mail from any other sender is
dropped without a reply.

## 5. Live check (manual runbook)

1. `make logs s=bot` in one terminal, `npx wrangler tail` in `infra/cloudflare/email-worker` in another.
2. In Gmail open a ByteByteGo issue → **Forward** → the secret address → **Send**.
3. Within a minute Telegram shows "⏳ Сохраняю…", then it turns into "✅ <issue title>" (or
   "⚠️ <title> сохранён без саммари" with "🔄 Повторить" when the summary fails).
4. `/next` shows the card with the issue title, summary and "📖 Читать"; tap it and check the Telegraph page has the
   full text without the forward header.
5. Forward the same email again: "↩️ Уже в очереди".
6. Nothing arrived:
   - worker log `bot answered 403`: `WORKER_SECRET` differs between the worker and `.env`;
   - worker log `posting to the bot failed`: `BOT_URL`, DNS or Caddy;
   - bot log `email dropped: unknown recipient or sender`: wrong `save-…` address or the sender is not the reader's
     registered email;
   - bot log `email dropped: …` with another reason: the message had no readable text.
7. Tick "Live check" in the [0002 README](features/0002-email/README.md).
