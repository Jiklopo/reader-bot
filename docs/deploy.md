# Deploy

Production runs on an Oracle Cloud free-tier VM (likely arm64) behind the host Caddy, which is shared with other projects.
Decisions: [ADR 0000](adrs/0000-tech-stack.md), [ADR 0001](adrs/0001-runtime-image-and-compose.md).

## 1. VM

- Install Docker Engine with the Compose plugin and `make`; clone this repository.
- Caddy already runs on the host with TLS. The bot container listens on `127.0.0.1:${HOST_PORT}` only.
- Build and smoke-test the runtime image on the VM itself (this also verifies arm64):

```sh
make image
```

## 2. DNS on Cloudflare

- Add an `A` (and `AAAA` if any) record `reader.<domain>` pointing to the VM public IP.
- Proxy status: either works; with the orange cloud on, set SSL/TLS mode to **Full (strict)**.

## 3. Caddy

Copy [`infra/caddy/reader.caddy`](../infra/caddy/reader.caddy) into the host Caddyfile (or `import` it), replace the
domain, keep the port equal to `HOST_PORT`, then `caddy reload`. Only `/tg/*` (Telegram) and `/hooks/email` (epic 0002)
reach the bot; every other path answers 404.

## 4. `.env`

```sh
cp .env.example .env
```

| Key | Value |
|---|---|
| `COMPOSE_FILE` | `compose.yaml:compose.prod.yaml` |
| `BOT_TOKEN` | production bot token from BotFather |
| `WEBHOOK_SECRET` | `openssl rand -hex 32` (Telegram allows `A-Z a-z 0-9 _ -`, 16-256 chars) |
| `WEBHOOK_PATH` | `openssl rand -hex 16` (secret path segment, at least 16 chars) |
| `PUBLIC_BASE_URL` | `https://reader.<domain>` |
| `HOST_PORT` | free local port for Caddy, default `8090` |
| `EMAIL_DOMAIN` | domain used for `save-…@<domain>` addresses |
| `ANTHROPIC_API_KEY` | Anthropic API key for summaries; `ANTHROPIC_MODEL` defaults to `claude-haiku-5-5` |
| `TELEGRAPH_TOKEN` | from `make cli args="telegraph create-account"` (step 5); `TELEGRAPH_AUTHOR` defaults to `Reader` |
| `WORKER_SECRET` | `openssl rand -hex 32`; shared with the Email Worker, see [deploy-email.md](deploy-email.md) |

`BOT_MODE=webhook` is set by `compose.prod.yaml`. The bot refuses to start in webhook mode with missing or weak values.
Keep `HTTP_PORT=8080` and `DATABASE_PATH` under `/data`: the port mapping, health check and volume assume them.

## 5. Start

```sh
make migrate
make cli args="user add --telegram-id <your id> --email <your gmail>"
make cli args="telegraph create-account"
make up
```

- Run `make migrate` before the first `make cli`: the CLI needs the `users` table (`make cli` also runs `migrate` first).
- `user add` prints the secret address `save-<random>@<EMAIL_DOMAIN>`; email setup: [deploy-email.md](deploy-email.md).
- `telegraph create-account` runs once and prints `TELEGRAPH_TOKEN=<token>`: paste that line into `.env`.
- `make up` waits for the health check. On every start the bot calls `setWebhook` with
  `PUBLIC_BASE_URL/tg/WEBHOOK_PATH` and the secret token, so there is no manual webhook step. If that call fails the
  bot exits and restarts, `make up` reports it unhealthy and `make logs s=bot` shows e.g. `TelegramUnauthorizedError`
  (wrong `BOT_TOKEN`).
- `make logs s=bot`, `make ps`, `make down` (the `data` volume with the SQLite file survives).

## 6. Users

```sh
make cli args="user list"
make cli args="user remove --telegram-id <id>"
```

Updates from Telegram accounts that are not in `users` are dropped without any reply.

## `/data` ownership

The runtime image runs as uid 65532 and owns `/data` in a fresh volume. A volume created earlier by a root container
is not writable, and `reader run` exits with `DATABASE_PATH directory not writable: /data, see docs/deploy.md`. Fix:

```sh
docker volume rm <project>_data
docker run --rm -v <project>_data:/data debian:bookworm-slim chown -R 65532:65532 /data
```

Use the first command when the data is disposable (there are no backups), the second to keep it.

## Local development

`.env.example` defaults to `compose.yaml:compose.local.yaml`: polling mode with a separate dev bot from BotFather,
source bind-mounted. `make up`, then talk to the dev bot.
