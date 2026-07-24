# syntax=docker/dockerfile:1

# ---------- base: общий слой для всех стадий ----------
FROM python:3.12.8-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH="/opt/venv/bin:${PATH}"
WORKDIR /app

# ---------- deps: venv с runtime-зависимостями, здесь живут компиляторы ----------
# Стадия намеренно не видит исходников: её слой не инвалидируется правкой в app/,
# и от него могут независимо наследоваться и production-образ, и тестовый.
FROM base AS deps
RUN apt-get update \
    && apt-get install --no-install-recommends -y build-essential \
    && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/venv

# Пакет ставится с пустой заглушкой вместо app/ и тут же удаляется — остаются
# только его зависимости. Иначе пересборка тянула бы заново fastapi, sqlalchemy
# и остальное: BuildKit на этом проекте местами недоступен (см. README про
# кириллицу в пути), поэтому полагаться на cache mounts нельзя.
COPY pyproject.toml README.md ./
RUN mkdir app \
    && touch app/__init__.py \
    && pip install . \
    && pip uninstall --yes users-api

# ---------- builder: тот же venv плюс сам пакет ----------
FROM deps AS builder
COPY app ./app
RUN pip install --no-deps .

# ---------- runtime: production-образ, только runtime-зависимости ----------
FROM base AS runtime
ENV APP_HOST=0.0.0.0 \
    APP_PORT=8000
COPY --from=builder /opt/venv /opt/venv
COPY alembic.ini ./
COPY migrations ./migrations
RUN useradd --create-home --uid 1000 appuser && chown -R appuser:appuser /app
USER appuser
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host \"$APP_HOST\" --port \"$APP_PORT\""]

# ---------- test: зависимости + pytest, Ruff, mypy и исходники тестов ----------
# Наследуемся от deps, а не от runtime. В runtime внутри venv лежит установленный
# пакет, поэтому правка одной строки в app/ инвалидирует venv — а с ним и слой
# dev-инструментов. Это самый часто пересобираемый образ (make test, make lint,
# make typecheck), и pip-кэш здесь выключен, так что цена была бы заметной.
# Компиляторы из deps в образ не тянем: venv копируется в чистый base.
FROM base AS test
COPY --from=deps /opt/venv /opt/venv
COPY pyproject.toml README.md ./
RUN mkdir -p app \
    && touch app/__init__.py \
    && pip install ".[dev]" \
    && pip uninstall --yes users-api

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY tests ./tests
# Editable-установка: в образе ровно один экземпляр исходников, поэтому pytest,
# Ruff и mypy работают с теми же файлами, что и приложение, без второй копии в
# site-packages, которая могла бы разойтись с ними.
RUN pip install --no-deps -e . \
    && useradd --create-home --uid 1000 appuser \
    && chown -R appuser:appuser /app
USER appuser
CMD ["pytest"]
