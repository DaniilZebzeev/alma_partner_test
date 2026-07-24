import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import EmailAlreadyRegisteredError
from app.core.security import verify_password
from app.models.user import User
from app.repositories.users import UserRepository

PASSWORD = "StrongPassword123!"


async def test_register_returns_201_and_public_fields(client: AsyncClient) -> None:
    response = await client.post(
        "/register", json={"email": "user@example.com", "password": PASSWORD}
    )

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "user@example.com"
    assert isinstance(body["id"], int)
    assert body["created_at"]
    assert set(body) == {"id", "email", "created_at"}


async def test_register_normalizes_email(client: AsyncClient, db_session: AsyncSession) -> None:
    response = await client.post(
        "/register", json={"email": "  USER@Example.COM  ", "password": PASSWORD}
    )

    assert response.status_code == 201
    assert response.json()["email"] == "user@example.com"

    stored = await db_session.scalar(select(User.email))
    assert stored == "user@example.com"


async def test_register_duplicate_email_returns_409(client: AsyncClient) -> None:
    payload = {"email": "duplicate@example.com", "password": PASSWORD}

    first = await client.post("/register", json=payload)
    second = await client.post("/register", json=payload)

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json() == {"detail": "User with this email already exists"}


async def test_register_duplicate_after_normalization_returns_409(client: AsyncClient) -> None:
    first = await client.post("/register", json={"email": "Case@Example.com", "password": PASSWORD})
    second = await client.post(
        "/register", json={"email": " case@example.com ", "password": PASSWORD}
    )

    assert first.status_code == 201
    assert second.status_code == 409


async def test_password_is_stored_only_as_argon2_hash(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await client.post(
        "/register", json={"email": "hash@example.com", "password": PASSWORD}
    )
    assert response.status_code == 201
    assert "password" not in response.json()
    assert "password_hash" not in response.text

    user = await db_session.scalar(select(User).where(User.email == "hash@example.com"))
    assert user is not None
    assert user.password_hash != PASSWORD
    assert user.password_hash.startswith("$argon2")
    assert verify_password(PASSWORD, user.password_hash)
    assert not verify_password("WrongPassword123!", user.password_hash)


@pytest.mark.parametrize("email", ["not-an-email", "", "user@", "@example.com"])
async def test_register_rejects_invalid_email(client: AsyncClient, email: str) -> None:
    response = await client.post("/register", json={"email": email, "password": PASSWORD})

    assert response.status_code == 422


async def test_register_rejects_short_password(client: AsyncClient) -> None:
    response = await client.post(
        "/register", json={"email": "short@example.com", "password": "1234"}
    )

    assert response.status_code == 422


async def test_repository_normalizes_email_on_write(app: FastAPI) -> None:
    """Инвариант «в базе лежит нормализованный email» держит слой данных.

    Репозиторий вызывается напрямую, минуя Pydantic-схему: путь мимо HTTP
    (скрипт, bulk-import, будущий эндпоинт) не должен ломать uq_users_email,
    которое сравнивает строки точно.
    """
    async with app.state.session_factory() as session:
        repository = UserRepository(session)

        user = await repository.create("  MiXeD@Example.COM  ", "argon2-hash-placeholder")

        assert user.email == "mixed@example.com"
        stored = await session.scalar(select(User.email).where(User.id == user.id))
        assert stored == "mixed@example.com"


async def test_repository_lookup_normalizes_too(app: FastAPI) -> None:
    """Иначе предварительный SELECT промахивался бы мимо уже занятого email."""
    async with app.state.session_factory() as session:
        repository = UserRepository(session)
        await repository.create("lookup@example.com", "argon2-hash-placeholder")

        assert await repository.get_by_email("  LOOKUP@Example.com ") is not None

        with pytest.raises(EmailAlreadyRegisteredError):
            await repository.create("LOOKUP@EXAMPLE.COM", "another-hash")
