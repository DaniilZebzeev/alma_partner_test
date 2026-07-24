"""Гонка при регистрации одного и того же email.

Все запросы уходят одновременно и с разных IP, поэтому rate limiter их не
отсекает и проверяется именно защита на уровне PostgreSQL.
"""

import asyncio
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import EmailAlreadyRegisteredError
from app.models.user import User
from app.repositories.users import UserRepository

PASSWORD = "StrongPassword123!"
CONCURRENT_REQUESTS = 5


async def _register_concurrently(
    client_factory: Callable[[str], AsyncClient], email: str
) -> list[Response]:
    clients = [client_factory(f"10.0.0.{index}") for index in range(1, CONCURRENT_REQUESTS + 1)]
    try:
        return list(
            await asyncio.gather(
                *(
                    http_client.post("/register", json={"email": email, "password": PASSWORD})
                    for http_client in clients
                )
            )
        )
    finally:
        await asyncio.gather(*(http_client.aclose() for http_client in clients))


async def test_only_one_concurrent_registration_succeeds(
    client_factory: Callable[[str], AsyncClient],
    db_session: AsyncSession,
) -> None:
    email = "race@example.com"

    responses = await _register_concurrently(client_factory, email)

    statuses = [response.status_code for response in responses]
    assert statuses.count(201) == 1
    assert statuses.count(409) == CONCURRENT_REQUESTS - 1

    stored = await db_session.scalar(
        select(func.count()).select_from(User).where(User.email == email)
    )
    assert stored == 1


async def test_application_keeps_working_after_conflicts(
    client_factory: Callable[[str], AsyncClient],
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """После IntegrityError и rollback сессии остаются пригодными к работе."""
    await _register_concurrently(client_factory, "race-recovery@example.com")

    response = await client.post(
        "/register", json={"email": "after-race@example.com", "password": PASSWORD}
    )
    assert response.status_code == 201

    total = await db_session.scalar(select(func.count()).select_from(User))
    assert total == 2


async def test_repository_maps_unique_violation_to_conflict(app: FastAPI) -> None:
    """Детерминированная проверка ветки IntegrityError.

    Репозиторий вызывается напрямую, минуя предварительный SELECT в сервисе,
    поэтому второй INSERT гарантированно упирается в уникальное ограничение.
    """
    email = "direct-insert@example.com"
    async with app.state.session_factory() as session:
        repository = UserRepository(session)
        await repository.create(email, "argon2-hash-placeholder")

        with pytest.raises(EmailAlreadyRegisteredError):
            await repository.create(email, "another-argon2-hash")

        # После rollback сессия не осталась в состоянии failed transaction.
        assert await repository.get_by_email(email) is not None
