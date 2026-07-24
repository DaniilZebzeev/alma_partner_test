"""Приложение не должно стартовать в проде с секретами из репозитория."""

import traceback

import pytest

from app.core.config import (
    MIN_JWT_SECRET_LENGTH,
    InsecureConfigurationError,
    Settings,
    validate_secrets,
)

STRONG_SECRET = "x" * MIN_JWT_SECRET_LENGTH
PLACEHOLDER_JWT_SECRET = "change-this-secret-in-production"
PLACEHOLDER_DB_PASSWORD = "users_app_password"


def _settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "app_env": "production",
        "jwt_secret_key": STRONG_SECRET,
        "postgres_password": "a-real-database-password",
    }
    return Settings(**(defaults | overrides))  # type: ignore[arg-type]


def test_placeholder_jwt_secret_is_rejected() -> None:
    with pytest.raises(InsecureConfigurationError, match="JWT_SECRET_KEY"):
        validate_secrets(_settings(jwt_secret_key=PLACEHOLDER_JWT_SECRET))


def test_short_jwt_secret_is_rejected() -> None:
    with pytest.raises(InsecureConfigurationError, match="JWT_SECRET_KEY"):
        validate_secrets(_settings(jwt_secret_key="too-short"))


def test_placeholder_database_password_is_rejected() -> None:
    with pytest.raises(InsecureConfigurationError, match="POSTGRES_PASSWORD"):
        validate_secrets(_settings(postgres_password=PLACEHOLDER_DB_PASSWORD))


def test_failure_never_exposes_secret_values() -> None:
    """Ни сообщение, ни traceback не должны содержать сами секреты."""
    settings = _settings(jwt_secret_key="too-short", postgres_password=PLACEHOLDER_DB_PASSWORD)

    with pytest.raises(InsecureConfigurationError) as error:
        validate_secrets(settings)

    rendered = "".join(traceback.format_exception(error.value))
    assert "too-short" not in rendered
    assert PLACEHOLDER_DB_PASSWORD not in rendered


def test_secrets_are_masked_in_settings_repr() -> None:
    """repr модели попадает в логи и чужие traceback — секретов в нём быть не должно."""
    rendered = repr(_settings(jwt_secret_key="a-very-long-and-real-production-secret"))

    assert "a-very-long-and-real-production-secret" not in rendered
    assert "a-real-database-password" not in rendered


def test_real_secrets_are_accepted() -> None:
    validate_secrets(_settings())


@pytest.mark.parametrize("app_env", ["development", "test"])
def test_local_environments_may_use_placeholders(app_env: str) -> None:
    validate_secrets(_settings(app_env=app_env, jwt_secret_key=PLACEHOLDER_JWT_SECRET))
