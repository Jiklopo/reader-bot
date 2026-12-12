# Email Worker

Cloudflare Email Worker for epic [0002](../../../docs/features/0002-email/README.md). It receives mail sent to a
reader's `save-<random>@<EMAIL_DOMAIN>` address and POSTs the raw MIME message to the bot:

```
POST <BOT_URL>/hooks/email
Content-Type: message/rfc822
X-Worker-Secret: <WORKER_SECRET>
X-Envelope-To: <envelope recipient>
X-Envelope-From: <envelope sender>
```

The worker never rejects or bounces mail: messages over 10 MiB, recipients that are not `save-*@<EMAIL_DOMAIN>` and
failed POSTs are dropped, failures only reach `console.log` (`npx wrangler tail`). The bot checks the secret, the
recipient and the sender, and answers 403 (bad secret), 413 (over 10 MiB) or 204.

## Deploy

1. In `wrangler.toml` set `BOT_URL` (same as `PUBLIC_BASE_URL`, no trailing slash) and `EMAIL_DOMAIN` (same as the
   bot's `EMAIL_DOMAIN`).
2. From this directory:

```sh
npx wrangler login
npx wrangler deploy
npx wrangler secret put WORKER_SECRET
```

Paste the same value as `WORKER_SECRET` in the bot's `.env` (`openssl rand -hex 32`), then restart the bot
(`make up`). Routing the address to the worker: [docs/deploy-email.md](../../../docs/deploy-email.md).
