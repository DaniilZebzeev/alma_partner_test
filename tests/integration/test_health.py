from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.api.dependencies import get_engine, get_redis

# Порт 1 гарантированно закрыт: клиент настоящий, а соединение не устанавливается.
_UNREACHABLE_POSTGRES_URL = "postgresql+asyncpg://nobody:nobody@127.0.0.1:1/nothing"
_UNREACHABLE_REDIS_URL = "redis://127.0.0.1:1/0"


@pytest.fixture
async def unreachable_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(_UNREACHABLE_POSTGRES_URL, connect_args={"timeout": 0.3})
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def unreachable_redis() -> AsyncIterator[Redis]:
    redis = Redis.from_url(
        _UNREACHABLE_REDIS_URL, socket_connect_timeout=0.3, socket_timeout=0.3
    )
    try:
        yield redis
    finally:
        await redis.aclose()


async def test_health_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_ready_returns_ok_when_dependencies_are_up(client: AsyncClient) -> None:
    response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "postgres": "ok", "redis": "ok"}


async def test_health_stays_up_while_dependencies_are_down(
    app: FastAPI,
    client: AsyncClient,
    unreachable_engine: AsyncEngine,
    unreachable_redis: Redis,
) -> None:
    """Liveness не зависит ни от PostgreSQL, ни от Redis, readiness — зависит."""
    app.dependency_overrides[get_engine] = lambda: unreachable_engine
    app.dependency_overrides[get_redis] = lambda: unreachable_redis
    try:
        health = await client.get("/health")
        ready = await client.get("/ready")
    finally:
        app.dependency_overrides.pop(get_engine)
        app.dependency_overrides.pop(get_redis)

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert ready.status_code == 503


async def test_ready_returns_503_when_postgres_is_down(
    app: FastAPI, client: AsyncClient, unreachable_engine: AsyncEngine
) -> None:
    app.dependency_overrides[get_engine] = lambda: unreachable_engine
    try:
        response = await client.get("/ready")
    finally:
        app.dependency_overrides.pop(get_engine)

    assert response.status_code == 503
    assert response.json() == {"status": "not ready", "postgres": "unavailable", "redis": "ok"}


async def test_ready_returns_503_when_redis_is_down(
    app: FastAPI, client: AsyncClient, unreachable_redis: Redis
) -> None:
    app.dependency_overrides[get_redis] = lambda: unreachable_redis
    try:
        response = await client.get("/ready")
    finally:
        app.dependency_overrides.pop(get_redis)

    assert response.status_code == 503
    assert response.json() == {"status": "not ready", "postgres": "ok", "redis": "unavailable"}
