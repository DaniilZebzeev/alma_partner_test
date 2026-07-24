COMPOSE := docker compose
TEST_PROJECT := senior-users-test
TEST_COMPOSE := $(COMPOSE) -p $(TEST_PROJECT) --profile test

.DEFAULT_GOAL := help
.PHONY: help up down build migrate test lint typecheck check logs clean-test

help:
	@echo "up          - поднять dev-контур (app, postgres, redis, миграции)"
	@echo "down        - остановить dev-контур"
	@echo "build       - собрать образы"
	@echo "migrate     - применить миграции к dev-базе"
	@echo "test        - прогнать pytest в изолированном тестовом контуре"
	@echo "lint        - Ruff в dev/test образе"
	@echo "typecheck   - mypy в dev/test образе"
	@echo "check       - lint + typecheck + test"
	@echo "logs        - логи dev-контура"
	@echo "clean-test  - удалить тестовые контейнеры и volumes"

up:
	$(COMPOSE) up -d --build app

down:
	$(COMPOSE) down

build:
	$(COMPOSE) build

migrate:
	$(COMPOSE) run --rm migrate

# Тестовый контур живёт в отдельном Compose project, поэтому его контейнеры и
# volumes удаляются, не затрагивая dev-контур и данные users_db.
# Exit code pytest сохраняется до очистки и возвращается наружу.
test:
	@$(TEST_COMPOSE) up --build --abort-on-container-exit --exit-code-from tests tests; \
	status=$$?; \
	$(TEST_COMPOSE) down -v --remove-orphans; \
	exit $$status

lint:
	$(TEST_COMPOSE) run --rm --no-deps --build tests ruff check app tests migrations

typecheck:
	$(TEST_COMPOSE) run --rm --no-deps --build tests mypy app tests

check:
	$(MAKE) lint
	$(MAKE) typecheck
	$(MAKE) test

logs:
	$(COMPOSE) logs -f --tail=100

clean-test:
	$(TEST_COMPOSE) down -v --remove-orphans
