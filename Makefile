-include .env
export

export HOST_UID := $(shell id -u)
export HOST_GID := $(shell id -g)

.DEFAULT_GOAL := help

COMPOSE := docker compose
DEV_RUN := docker compose -f compose.yaml -f compose.local.yaml run --rm -T --build
DEV := $(DEV_RUN) dev
LIVE_ENV := $(if $(findstring live,$(args)),-e ANTHROPIC_API_KEY -e TELEGRAPH_TOKEN)
CHECK_FILES := find src tests migrations scripts infra -name "*.py" -o -name "*.js"
IMAGE := telegram-reader:local
SMOKE := import ssl, sqlite3, aiogram, aiohttp, lxml.etree, trafilatura, anthropic, httpx2; assert ssl.get_default_verify_paths().cafile; print(sqlite3.sqlite_version)

.PHONY: help setup up down logs ps migrate migration test check fix cli mutation mutation-show image image-multiarch

help: ## Show this list of commands
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z_-]+:.*## / {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

setup: ## Install the local uv env and git hooks (editor support only; checks run in Docker)
	uv sync --frozen
	uv run pre-commit install

up: ## Build and start the stack from COMPOSE_FILE, wait until healthy
	$(COMPOSE) up -d --build --wait --renew-anon-volumes

down: ## Stop the stack (the data volume is kept)
	$(COMPOSE) down

logs: ## Follow logs, optionally of one service: make logs s=bot
	$(COMPOSE) logs -f $(s)

ps: ## Show service status
	$(COMPOSE) ps -a

migrate: ## Apply Alembic migrations to the database volume
	$(COMPOSE) run --rm --build migrate

migration: ## Autogenerate a migration against head: make migration name=<slug>
	@test -n "$(name)" || { echo "usage: make migration name=<slug>"; exit 1; }
	$(DEV) sh -c 'DATABASE_PATH=/tmp/m.db alembic upgrade head && DATABASE_PATH=/tmp/m.db alembic revision --autogenerate -m "$(name)"'

test: ## Run pytest in Docker: make test [args="-k whitelist"]
	$(DEV_RUN) $(LIVE_ENV) dev env ENV=test pytest $(args)

check: ## ruff, ruff format --check, basedpyright strict, comment check (in Docker)
	$(DEV) sh -c 'ruff check . && ruff format --check . && basedpyright && python infra/hooks/check_comments.py $$($(CHECK_FILES))'

fix: ## Auto-fix lint and formatting (in Docker)
	$(DEV) sh -c 'ruff format . && ruff check --fix .'

cli: ## Run a reader command in the bot container: make cli args="user list"
	@test -n "$(args)" || { echo 'usage: make cli args="user list"'; exit 1; }
	$(COMPOSE) run --rm --build bot /opt/venv/bin/reader $(args)

mutation: ## Mutation-test paths, gate on score: make mutation paths="src/reader/core" [min=90]
	@test -n "$(paths)" || { echo 'usage: make mutation paths="src/reader/<feature> ..." [min=90]'; exit 1; }
	$(DEV) env ENV=test python scripts/mutation.py --min $(or $(min),90) $(paths)

mutation-show: ## Show one mutant from the last run: make mutation-show name=<mutant>
	@test -n "$(name)" || { echo "usage: make mutation-show name=<mutant>"; exit 1; }
	$(DEV) mutmut show '$(name)'

image: ## Build the runtime image for this machine's arch and smoke-test it
	docker buildx build --target runtime --load -t $(IMAGE) .
	docker run --rm $(IMAGE) /opt/venv/bin/python -c "$(SMOKE)"
	docker run --rm $(IMAGE) /opt/venv/bin/reader --help

image-multiarch: ## Build amd64 + arm64 runtime images (needs qemu-aarch64 binfmt, never installs it)
	@test -e /proc/sys/fs/binfmt_misc/qemu-aarch64 || { echo "qemu-aarch64 binfmt is not registered: arm64 cannot be built here, run 'make image' on the arm64 VM"; exit 1; }
	docker buildx build --platform linux/amd64,linux/arm64 --target runtime --output type=cacheonly .
