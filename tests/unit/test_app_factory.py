"""create_app: публикация схемы API зависит от окружения.

Настройки кешируются ``lru_cache``, поэтому тесты подменяют окружение и
сбрасывают кеш до и после — иначе изменение утекло бы в остальной прогон.
"""

from collections.abc import Iterator

import pytest

from app.core.config import get_settings
from app.main import create_app

PRODUCTION_ENV = {
    "APP_ENV": "production",
    "JWT_SECRET_KEY": "a" * 64,
    "POSTGRES_PASSWORD": "a-real-database-password",
}


@pytest.fixture
def production_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for key, value in PRODUCTION_ENV.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        yield
    finally:
        # monkeypatch вернёт тестовые переменные, кеш должен перечитать их.
        monkeypatch.undo()
        get_settings.cache_clear()


def test_openapi_is_published_in_local_environments() -> None:
    app = create_app()

    assert app.docs_url == "/docs"
    assert app.openapi_url == "/openapi.json"


@pytest.mark.usefixtures("production_env")
def test_openapi_is_not_published_outside_local_environments() -> None:
    """Схема API — подробная карта поверхности атаки, в проде её не отдаём."""
    app = create_app()

    assert app.docs_url is None
    assert app.redoc_url is None
    assert app.openapi_url is None


def test_settings_cache_is_restored_for_the_rest_of_the_suite() -> None:
    assert get_settings().app_env == "test"
