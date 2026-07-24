"""Фикстуры интеграционных тестов: настоящее приложение, PostgreSQL и Redis."""

from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import REGISTER_RATE_LIMIT_NAMESPACE
from app.main import create_app
from app.models.user import User

DEFAULT_CLIENT_IP = "127.0.0.1"
SEEDED_PASSWORD_HASH = "seeded-hash-not-a-real-argon2-hash"

SeedUsers = Callable[[int], Awaitable[None]]


@pytest.fixture(scope="session")
async def app() -> AsyncIterator[FastAPI]:
    """Настоящее приложение с отработавшим lifespan (engine + Redis client)."""
    application = create_app()
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def db_session(app: FastAPI) -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


@pytest.fixture
def redis_client(app: FastAPI) -> Redis:
    redis: Redis = app.state.redis
    return redis


@pytest.fixture(autouse=True)
async def reset_state(app: FastAPI) -> AsyncIterator[None]:
    """Каждый тест начинается с пустой таблицы users и без счётчиков лимита.

    TRUNCATE, а не внешняя транзакция с rollback: конкурентные запросы идут по
    разным соединениям и не увидели бы незакоммиченные данные.
    Redis чистится только в своём namespace — никакого FLUSHALL.
    """
    async with app.state.engine.begin() as connection:
        await connection.execute(text("TRUNCATE TABLE users RESTART IDENTITY CASCADE"))

    redis: Redis = app.state.redis
    keys = [key async for key in redis.scan_iter(match=f"{REGISTER_RATE_LIMIT_NAMESPACE}:*")]
    if keys:
        await redis.delete(*keys)
    yield


def _build_client(app: FastAPI, ip: str) -> AsyncClient:
    # ASGITransport(client=...) заполняет scope["client"], поэтому dependency
    # определения IP работает так же, как за настоящим сервером.
    transport = ASGITransport(app=app, client=(ip, 50000))
    return AsyncClient(transport=transport, base_url="http://testserver")


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with _build_client(app, DEFAULT_CLIENT_IP) as http_client:
        yield http_client


@pytest.fixture
def client_factory(app: FastAPI) -> Callable[[str], AsyncClient]:
    """Фабрика клиентов с произвольным IP — для тестов независимых лимитов."""

    def factory(ip: str) -> AsyncClient:
        return _build_client(app, ip)

    return factory


@pytest.fixture
def seed_users(db_session: AsyncSession) -> SeedUsers:
    """Массовый посев пользователей напрямую в БД, минуя API и Argon2."""

    async def _seed(count: int) -> None:
        rows = [
            {"email": f"seed-{index:06d}@example.com", "password_hash": SEEDED_PASSWORD_HASH}
            for index in range(1, count + 1)
        ]
        await db_session.execute(insert(User), rows)
        await db_session.commit()

    return _seed
