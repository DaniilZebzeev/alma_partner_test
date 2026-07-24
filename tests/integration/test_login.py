from datetime import UTC, datetime, timedelta

import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.user import User

EMAIL = "login@example.com"
PASSWORD = "StrongPassword123!"


@pytest.fixture
async def registered_user(client: AsyncClient) -> None:
    response = await client.post("/register", json={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 201


async def test_login_returns_access_token(client: AsyncClient, registered_user: None) -> None:
    response = await client.post("/login", json={"email": EMAIL, "password": PASSWORD})

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]


async def test_login_normalizes_email_like_registration(
    client: AsyncClient, registered_user: None
) -> None:
    response = await client.post(
        "/login", json={"email": f"  {EMAIL.upper()}  ", "password": PASSWORD}
    )

    assert response.status_code == 200


async def test_wrong_password_and_unknown_email_are_indistinguishable(
    client: AsyncClient, registered_user: None
) -> None:
    wrong_password = await client.post("/login", json={"email": EMAIL, "password": "NotThePass1!"})
    unknown_email = await client.post(
        "/login", json={"email": "nobody@example.com", "password": PASSWORD}
    )

    assert wrong_password.status_code == 401
    assert unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json() == {"detail": "Invalid email or password"}
    assert wrong_password.headers["www-authenticate"] == "Bearer"
    assert unknown_email.headers["www-authenticate"] == "Bearer"


async def test_unreadable_stored_hash_returns_401_not_500(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Повреждённая запись в password_hash — это отказ в доступе, а не сбой.

    pwdlib кидает UnknownHashError на строке, которую не опознал ни один
    хешер; без обработки логин отдал бы 500 и утёк бы в лог traceback'ом.
    """
    await db_session.execute(
        insert(User).values(email="corrupt@example.com", password_hash="not-an-argon2-hash")
    )
    await db_session.commit()

    response = await client.post(
        "/login", json={"email": "corrupt@example.com", "password": PASSWORD}
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}


async def test_token_contains_string_sub_and_expiration(
    client: AsyncClient, registered_user: None, settings: Settings
) -> None:
    response = await client.post("/login", json={"email": EMAIL, "password": PASSWORD})
    token = response.json()["access_token"]

    payload = jwt.decode(
        token,
        settings.jwt_secret_key.get_secret_value(),
        algorithms=[settings.jwt_algorithm],
    )

    assert isinstance(payload["sub"], str)
    assert int(payload["sub"]) > 0
    assert payload["exp"] > payload["iat"]
    expires_in = payload["exp"] - payload["iat"]
    assert expires_in == settings.jwt_access_token_expire_minutes * 60


async def test_expired_token_is_rejected(client: AsyncClient, settings: Settings) -> None:
    expired_at = datetime.now(UTC) - timedelta(minutes=1)
    token = jwt.encode(
        {"sub": "1", "iat": int((expired_at - timedelta(minutes=5)).timestamp()),
         "exp": int(expired_at.timestamp())},
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )

    response = await client.get("/users", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


async def test_malformed_token_is_rejected(client: AsyncClient) -> None:
    response = await client.get("/users", headers={"Authorization": "Bearer not.a.jwt"})

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


async def test_token_signed_with_unsupported_algorithm_is_rejected(
    client: AsyncClient, settings: Settings
) -> None:
    token = jwt.encode(
        {"sub": "1", "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp())},
        settings.jwt_secret_key.get_secret_value(),
        algorithm="HS512",
    )

    response = await client.get("/users", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


async def test_unsigned_token_is_rejected(client: AsyncClient) -> None:
    """alg=none не должен приниматься ни при каких условиях."""
    token = jwt.encode(
        {"sub": "1", "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp())},
        key="",
        algorithm="none",
    )

    response = await client.get("/users", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
