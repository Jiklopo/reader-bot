# 0001. Runtime image, Compose layout and tests in Docker

**Status:** Accepted
**Date:** 2026-12-12

## Context

ADR 0000 fixes the stack (Python 3.14, uv, Docker Compose, Oracle VM that is likely arm64) but not the image or how
local, test and production runs share one Compose setup. The image should be small, have no shell or package manager in
production, and build for both amd64 and arm64.

## Decision

### Image (one `Dockerfile`, four stages)

- `base`: `debian:bookworm-slim` with the `uv` binary copied from the pinned `ghcr.io/astral-sh/uv:<version>` image.
  `uv python install` puts a python-build-standalone CPython 3.14 in `/python`; the venv lives in `/opt/venv`.
  `UV_NO_BUILD=1`: every dependency must ship a wheel, so there is no compiler in any stage.
- `dev`: all dependency groups, project installed editable. Used by `make test`, `check`, `fix`, `mutation`,
  `migration` and the local stack.
- `build`: runtime dependencies only, project installed non-editable.
- `runtime`: `gcr.io/distroless/cc-debian12:nonroot` with `/python`, `/opt/venv`, `pyproject.toml` and `migrations/`
  copied in. Bookworm in the builder keeps the same glibc as the runtime. ENV does not cross stages, so the runtime
  stage sets `PATH`, `PYTHONUNBUFFERED` and `SSL_CERT_FILE` (python-build-standalone OpenSSL does not look in Debian's
  certificate path otherwise). There is no shell: every Compose command and health check is exec form with absolute
  paths (`/opt/venv/bin/reader`, `/opt/venv/bin/alembic`, `/opt/venv/bin/python`).
- `/data` belongs to uid 65532; `reader run` exits with a pointer to `docs/deploy.md` if it is not writable.
- `make image` builds the native arch with `--load` and smoke-tests imports, the CA bundle, SQLite and `reader --help`.
  `make image-multiarch` builds amd64 + arm64 only when `qemu-aarch64` binfmt is registered and never installs it.

### Compose

- `compose.yaml`: shared `x-app` anchor (optional `.env`, `data` volume), one-shot `migrate`
  (`alembic upgrade head`) and `bot` (waits for `migrate`, health check on `/healthz`).
- `compose.local.yaml`: `dev` target, `BOT_MODE=polling`, source bind-mounted, no bytecode written to the mount;
  plus a `dev` tools service (profile `tools`) that runs as the host uid, has no `.env` and no ports.
- `compose.prod.yaml`: `runtime` target, `BOT_MODE=webhook`, port `127.0.0.1:${HOST_PORT:-8090}:8080`,
  `restart: unless-stopped`.
- `.env` picks the pair via `COMPOSE_FILE`; the Makefile always uses the local pair for the `dev` service.

### Tests and checks in Docker

- `make test` and `make check` run in the `dev` service, so the host needs only Docker and `make`.
  The service gets no `.env`; tests build `Settings` explicitly with fake secrets and refuse to run unless `ENV=test`,
  the database is under the pytest temp dir and the bot token is the fake one.
- Live keys (`ANTHROPIC_API_KEY`, `TELEGRAPH_TOKEN`) are passed into the container only when `args` contains `live`.

### HTTP clients

- The shared `httpx.AsyncClient` serves page fetching and Telegraph (ADR 0000). The Anthropic SDK 2.x runs on httpx2 and
  gets its own client; the shared client never goes to Anthropic.

## Alternatives considered

| Area | Alternative | Why not |
|---|---|---|
| Runtime | `python:3.14-slim` | Shell, apt and a larger attack surface for no benefit at runtime. |
| Runtime | `python:3.14-alpine` + musl wheels | Kept as the fallback if a dependency or arm64 build fails on distroless. |
| Builder | `ghcr.io/astral-sh/uv:<version>-bookworm-slim` | No bookworm variants are published for uv 0.13; copying the static `uv` binary into Debian bookworm is equivalent. |
| Python | 3.13 | Fallback only; every dependency ships 3.14 wheels today. |
| Compose | One file with profiles | Production and local differ in target, mode, ports and mounts; overrides keep each small. |
| Checks | Local uv on the host | Host Python and tool versions drift; Docker gives every agent the same toolchain. |

## Consequences

- Production images have no shell: debug with `docker run --rm --entrypoint /opt/venv/bin/python <image> -c ...`.
- A dependency that ships only an sdist fails the build; it must be allowed per package (`[tool.uv] no-build-package`
  for the native ones instead of `UV_NO_BUILD`) and recorded here.
- arm64 is unverified on the x86_64 development host (no binfmt); it is verified by `make image` on the VM.

## Open questions

- arm64 build and smoke on the Oracle VM (run `make image` there).
