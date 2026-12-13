# Deploy checklist

Tick-box pass over a production deploy on the Oracle Cloud VM. Details live in [deploy.md](deploy.md),
[deploy-email.md](deploy-email.md) and [smoke-test.md](smoke-test.md); decisions in [ADR 0000](adrs/0000-tech-stack.md).

## 1. VM prep

- [ ] Docker Engine with the `docker-compose-plugin` and `docker-buildx-plugin`, plus `git` and `make`; your user is in
      the `docker` group; `sudo systemctl enable --now docker` so the stack comes back after a reboot.
- [ ] `git clone <repo> && cd telegram-reader`.
- [ ] `make image` passes: builds the runtime image natively (arm64 on Ampere) and smoke-tests it.
- [ ] Oracle security list (VCN subnet) ingress: TCP 80 and 443 from `0.0.0.0/0`, besides SSH. Nothing else.
- [ ] Host firewall: Oracle Ubuntu images reject everything but 22 in iptables. Insert 80/443 before the `REJECT` rule
      (`sudo iptables -L INPUT --line-numbers`), e.g. `sudo iptables -I INPUT <n> -p tcp -m multiport --dports 80,443
      -j ACCEPT`, then `sudo netfilter-persistent save`.
- [ ] The bot itself is never exposed: `compose.prod.yaml` binds `127.0.0.1:${HOST_PORT:-8090}` only.

## 2. DNS on Cloudflare

- [ ] `A` record `reader.<domain>` → VM public IP (`AAAA` only if the VM has IPv6).
- [ ] Start with **DNS only** (grey cloud) so the host Caddy can issue its certificate.
- [ ] Orange cloud is optional afterwards: set SSL/TLS to **Full (strict)** and make sure WAF / Bot Fight Mode do not
      challenge `POST /tg/*` and `/hooks/email` (Telegram and the worker cannot solve challenges).

## 3. `.env` for prod

- [ ] `cp .env.example .env`, then fill every key ([deploy.md §4](deploy.md#4-env)). All except `TELEGRAPH_TOKEN` must
      be valid before step 4: `make cli` validates webhook settings too.
- [ ] `COMPOSE_FILE=compose.yaml:compose.prod.yaml` (it sets `BOT_MODE=webhook`) and `ENV=prod`.
- [ ] `BOT_TOKEN`: a **separate production bot** from BotFather. Never reuse it for the dev bot: polling mode calls
      `deleteWebhook` on start and would silently unhook production.
- [ ] `WEBHOOK_SECRET=$(openssl rand -hex 32)`, `WEBHOOK_PATH=$(openssl rand -hex 16)`.
- [ ] `PUBLIC_BASE_URL=https://reader.<domain>` (https, no path).
- [ ] `ANTHROPIC_API_KEY` set (required in webhook mode); `ANTHROPIC_MODEL` default `claude-haiku-5-5`.
- [ ] `EMAIL_DOMAIN=<domain>`, `WORKER_SECRET=$(openssl rand -hex 32)` (keep it for step 7).
- [ ] Keep `HTTP_PORT=8080` and `DATABASE_PATH=/data/reader.db`; `HOST_PORT` free on the host (default `8090`).
- [ ] `chmod 600 .env`.

## 4. Build, migrate, users, Telegraph

- [ ] `make migrate`
- [ ] `make cli args="user add --telegram-id <your id> --email <your gmail>"`: note the printed `save-…@<EMAIL_DOMAIN>`.
- [ ] `make cli args="telegraph create-account"`: paste the printed `TELEGRAPH_TOKEN=…` line into `.env`
      (`reader run` refuses to start in webhook mode without it).
- [ ] `make up`: builds the runtime target, runs migrations, waits for the health check.
- [ ] `curl -s http://127.0.0.1:<HOST_PORT>/healthz` on the VM → `ok`.

## 5. Host Caddy

- [ ] Add [`infra/caddy/reader.caddy`](../infra/caddy/reader.caddy) to the host Caddyfile (paste or `import`).
- [ ] Replace `reader.example.com` with `reader.<domain>`; port in `reverse_proxy 127.0.0.1:8090` equals `HOST_PORT`.
- [ ] `caddy validate --config /etc/caddy/Caddyfile`, then `sudo systemctl reload caddy` (or `caddy reload`).
- [ ] `curl -sI https://reader.<domain>/` → 404 with a valid certificate (only `/tg/*` and `/hooks/email` pass).

## 6. Webhook

- [ ] No manual `setWebhook`: on every start the bot registers `PUBLIC_BASE_URL/tg/WEBHOOK_PATH` with the secret token.
- [ ] `set -a; . ./.env; set +a; curl -s "https://api.telegram.org/bot$BOT_TOKEN/getWebhookInfo"` shows
      `"url":"https://reader.<domain>/tg/<WEBHOOK_PATH>"`, `pending_update_count` 0 and no `last_error_message`.
- [ ] `curl -s -o /dev/null -w '%{http_code}' -X POST https://reader.<domain>/tg/<WEBHOOK_PATH>` → `401`: the
      `X-Telegram-Bot-Api-Secret-Token` header is enforced.
- [ ] `/start` to the prod bot gets the greeting. If not: `make logs s=bot` (`TelegramUnauthorizedError` = wrong token).

## 7. Email (Cloudflare Email Routing + Worker)

- [ ] In [`infra/cloudflare/email-worker/wrangler.toml`](../infra/cloudflare/email-worker/wrangler.toml) set
      `BOT_URL=https://reader.<domain>` (no trailing slash) and `EMAIL_DOMAIN` equal to the bot's.
- [ ] From that directory: `npx wrangler login`, `npx wrangler deploy`, `npx wrangler secret put WORKER_SECRET`
      (same value as `.env`).
- [ ] Email Routing enabled on the zone (accept its MX/SPF records); custom address `save-…` → **Send to a Worker**
      `reader-email` ([deploy-email.md §3](deploy-email.md#3-email-routing)).
- [ ] `curl -s -o /dev/null -w '%{http_code}' -X POST https://reader.<domain>/hooks/email` → `403` (no secret).
- [ ] Forward a newsletter from the registered Gmail; follow [deploy-email.md §5](deploy-email.md#5-live-check-manual-runbook)
      with `npx wrangler tail` and `make logs s=bot`.

## 8. Post-deploy verification

- [ ] A few items of the [smoke-test checklist](smoke-test.md#4-checklist) against the prod bot: link save, forwarded
      post, `/next`, "📖 Читать".
- [ ] Habr from the VM: send a Habr article link; it must end as "✅ <title>", not a captcha page title.
- [ ] `make logs s=bot` is free of tracebacks; `make ps` shows `bot` healthy.
- [ ] Restart survival: `sudo reboot`, then `make ps` → healthy (`restart: unless-stopped`), `getWebhookInfo` still set.

## 9. Operations

- Update: `git pull && make up` (rebuilds, migrates, re-registers the webhook).
- Logs: `make logs s=bot`; status: `make ps`; stop: `make down` (the `data` volume survives).
- Rollback: `git checkout <previous sha> && make up`. If the bad release added a migration, first run
  `docker compose run --rm migrate /opt/venv/bin/alembic downgrade <revision>` on the newer checkout.
- Users: `make cli args="user list"`, `make cli args="user remove --telegram-id <id>"`.
- Backups: none. Losing the SQLite queue is accepted ([ADR 0000](adrs/0000-tech-stack.md)); `docker volume rm` is final.
- `/data` not writable after an old root-created volume: [deploy.md](deploy.md#data-ownership).
