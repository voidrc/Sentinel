.PHONY: help setup install test lint typecheck migrate up down reset logs create-admin backup restore

COMPOSE_FILE ?= deploy/compose.yml

help:
	@echo "Sentinel build targets:"
	@echo "  make setup        - create venv and install Python deps"
	@echo "  make install      - install/refresh the sentinel package"
	@echo "  make test         - run Python tests, lint, and type checks"
	@echo "  make lint         - run ruff"
	@echo "  make typecheck    - run mypy"
	@echo "  make migrate      - apply Alembic migrations"
	@echo "  make up           - start the stack (postgres, core, admin-ui, caddy)"
	@echo "  make down         - stop the stack"
	@echo "  make reset        - stop and remove volumes (destructive)"
	@echo "  make logs         - tail stack logs"
	@echo "  make create-admin - bootstrap the first admin user"

setup:
	python3.11 -m venv .venv
	$(MAKE) install

install:
	.venv/bin/pip install --upgrade pip
	.venv/bin/pip install -e ".[dev]"

test: lint typecheck
	.venv/bin/pytest

lint:
	.venv/bin/ruff check services/core/src services/core/tests

typecheck:
	.venv/bin/mypy services/core/src

migrate:
	.venv/bin/python -m sentinel.cli.main migrate

up:
	docker compose --env-file .env -f $(COMPOSE_FILE) up --build -d

down:
	docker compose --env-file .env -f $(COMPOSE_FILE) down

reset:
	@echo "This will delete all Sentinel data."
	@read -p "Continue? [y/N] " ans && [ "$$ans" = "y" ] || exit 1
	docker compose --env-file .env -f $(COMPOSE_FILE) down -v

logs:
	docker compose --env-file .env -f $(COMPOSE_FILE) logs -f

create-admin:
	deploy/scripts/bootstrap-admin.sh

backup:
	deploy/scripts/backup.sh

restore:
	deploy/scripts/restore.sh $(ARCHIVE)

docker-build:
	docker build -t sentinel .
