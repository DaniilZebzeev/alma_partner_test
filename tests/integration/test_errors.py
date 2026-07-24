"""Контракт необработанной ошибки: 500 без внутренних подробностей.

Клиент собирается отдельно с ``raise_app_exceptions=False``: ServerErrorMiddleware
Starlette сначала отдаёт ответ обработчика, а потом всё равно пробрасывает
исключение дальше — чтобы его увидел сервер. С клиентом по умолчанию
исключение прилетело бы в сам тест вместо ответа.
"""

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import get_user_service
from app.models.user import User
from app.repositories.users import is_email_unique_violation
from tests.integration.conftest import DEFAULT_CLIENT_IP

PASSWORD = "StrongPassword123!"
LEAKY_MESSAGE = "postgresql+asyncpg://users_test:users_test_password@postgres_test/users_test_db"


@pytest.fixture
async def auth_headers(client: AsyncClient) -> dict[str, str]:
    payload = {"email": "errors@example.com", "password": PASSWORD}
    assert (await client.post("/register", json=payload)).status_code == 201
    login = await client.post("/login", json=payload)
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def test_unhandled_error_returns_generic_500_without_internals(
    app: FastAPI, auth_headers: dict[str, str]
) -> None:
    def explode() -> None:
        raise RuntimeError(LEAKY_MESSAGE)

    app.dependency_overrides[get_user_service] = explode
    transport = ASGITransport(
        app=app, client=(DEFAULT_CLIENT_IP, 50000), raise_app_exceptions=False
    )
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
            response = await http_client.get("/users", headers=auth_headers)
    finally:
        app.dependency_overrides.pop(get_user_service)

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    # Ни connection string, ни текст исключения, ни traceback наружу не уходят.
    assert LEAKY_MESSAGE not in response.text
    assert "Traceback" not in response.text
    assert "RuntimeError" not in response.text


async def test_real_not_null_violation_is_not_an_email_conflict(app: FastAPI) -> None:
    """Не любое нарушение целостности — «email занят».

    Юнит-тесты разбирают IntegrityError с самодельным драйверным исключением;
    этот тест проверяет, что настоящий asyncpg приносит ровно такую структуру
    и что NOT NULL не превращается в 409.
    """
    async with app.state.session_factory() as session:
        with pytest.raises(IntegrityError) as error:
            await session.execute(
                insert(User).values(email="not-null@example.com", password_hash=None)
            )
        await session.rollback()

    assert is_email_unique_violation(error.value) is False
