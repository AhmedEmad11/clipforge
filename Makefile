COMPOSE_FILE := infra/docker-compose.yml
ENV_ARG := $(if $(wildcard .env),--env-file .env,)
COMPOSE := docker compose $(ENV_ARG) -f $(COMPOSE_FILE)
CLIPFORGE_HOST_DIR ?= $(HOME)/ClipForge
HAS_FRONTEND := $(wildcard frontend/package.json)

.PHONY: up build down logs migrate lint fmt test test-slow api-types backup restore

up:
	mkdir -p $(CLIPFORGE_HOST_DIR)/media $(CLIPFORGE_HOST_DIR)/output $(CLIPFORGE_HOST_DIR)/models \
		$(CLIPFORGE_HOST_DIR)/inbox/own $(CLIPFORGE_HOST_DIR)/inbox/campaign $(CLIPFORGE_HOST_DIR)/inbox/other
	$(COMPOSE) up -d --no-build

# Rebuild the images (code is baked in), then start. The frontend image installs from the host
# pnpm store, so fill it first; `pnpm fetch` only downloads what the store is missing.
# SERVICES="api worker" rebuilds only those.
build:
ifneq ($(HAS_FRONTEND),)
	pnpm -C frontend fetch
endif
	PNPM_STORE_DIR="$$(dirname "$$(pnpm -C frontend store path)")" $(COMPOSE) build $(SERVICES)
	$(MAKE) up

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f --tail=100

migrate:
	$(COMPOSE) run --rm api alembic upgrade head

fmt:
	cd backend && uv run ruff check --fix . && uv run ruff format .

lint:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy
ifneq ($(HAS_FRONTEND),)
	pnpm -C frontend lint && pnpm -C frontend typecheck
else
	@echo "frontend/package.json missing: skipping frontend lint"
endif

test:
	cd backend && uv run pytest
	$(COMPOSE) up -d --wait postgres redis
	cd backend && CLIPFORGE_TEST_DATABASE_URL=postgresql+psycopg://$${POSTGRES_USER:-clipforge}:$${POSTGRES_PASSWORD:-clipforge}@localhost:$${POSTGRES_PORT:-5432}/$${POSTGRES_DB:-clipforge} \
		CLIPFORGE_TEST_REDIS_URL=redis://localhost:$${REDIS_PORT:-6379}/0 \
		uv run pytest -m integration
ifneq ($(HAS_FRONTEND),)
	pnpm -C frontend test
else
	@echo "frontend/package.json missing: skipping frontend tests"
endif

test-slow:
	cd backend && uv run pytest -m "slow or not slow"

api-types:
	cd backend && uv run python scripts/dump_openapi.py ../frontend/openapi.json
	pnpm -C frontend gen:api

# Back up Postgres and the media folder. BACKUP_ARGS="--no-media" or "--exclude-renders" shrink it.
backup:
	./scripts/backup.sh $(BACKUP_ARGS)

# Restore: make restore DUMP=~/ClipForge/backups/clipforge-<stamp>.dump [MEDIA=...-media.tar]
restore:
	@test -n "$(DUMP)" || { echo "Usage: make restore DUMP=<file.dump> [MEDIA=<file-media.tar>]"; exit 2; }
	./scripts/restore.sh "$(DUMP)" $(if $(MEDIA),--media "$(MEDIA)")
