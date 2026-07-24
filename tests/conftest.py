"""Защита тестового окружения и общие фикстуры.

Проверка конфигурации выполняется на этапе импорта conftest, то есть до
любого TRUNCATE, DROP или удаления ключей Redis.
"""

import pytest

from app.core.config import Settings, get_settings


def assert_test_environment(settings: Settings) -> None:
    """Не даёт тестам работать против рабочей базы и рабочего Redis."""
    problems: list[str] = []
    if settings.app_env != "test":
        problems.append(f"APP_ENV={settings.app_env!r}, ожидается 'test'")
    if not (settings.postgres_db.endswith("_test") or settings.postgres_db == "users_test_db"):
        problems.append(f"POSTGRES_DB={settings.postgres_db!r} не похоже на тестовую базу")
    if settings.postgres_host != "postgres_test":
        problems.append(f"POSTGRES_HOST={settings.postgres_host!r}, ожидается 'postgres_test'")
    if not settings.allow_test_database_reset:
        problems.append("ALLOW_TEST_DATABASE_RESET не установлена в true")
    if problems:
        raise RuntimeError(
            "Отказ запускать тесты: окружение не выглядит тестовым.\n- " + "\n- ".join(problems)
        )


assert_test_environment(get_settings())


@pytest.fixture(scope="session")
def settings() -> Settings:
    return get_settings()
