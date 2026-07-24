from functools import lru_cache

from pydantic import Field, PostgresDsn, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Значения-заглушки из .env.example и docker-compose.yml. Для локальной разработки
# и тестов они удобны, но приложение не должно стартовать с ними в проде.
PLACEHOLDER_SECRETS = frozenset(
    {
        "change-this-secret-in-production",
        "dev-insecure-jwt-secret-change-me",
        "test-only-secret-key",
        "users_app_password",
        "users_test_password",
    }
)
MIN_JWT_SECRET_LENGTH = 32
# Окружения, в которых заглушки допустимы.
LOCAL_APP_ENVS = frozenset({"development", "test"})


class Settings(BaseSettings):
    """Конфигурация приложения. Все значения приходят из переменных окружения."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: str = "development"

    postgres_db: str = "users_db"
    postgres_user: str = "users_app"
    # Без значения по умолчанию: секрет приходит только из окружения.
    # SecretStr — чтобы пароль не попал в repr модели, а оттуда в traceback и логи.
    postgres_password: SecretStr
    postgres_host: str = "postgres"
    postgres_port: int = 5432

    redis_host: str = "redis"
    redis_port: int = 6379
    redis_db: int = 0

    # Тоже без умолчания: захардкоженный fallback означал бы, что забытая
    # переменная окружения тихо включает публично известный секрет.
    jwt_secret_key: SecretStr
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = Field(default=30, ge=1)

    register_rate_limit_requests: int = Field(default=5, ge=1)
    register_rate_limit_window_seconds: int = Field(default=60, ge=1)

    # Доверять X-Forwarded-For можно только тогда, когда приложение реально стоит
    # за обратным прокси, чей IP перечислен здесь. По умолчанию — никому.
    trusted_proxy_ips: tuple[str, ...] = ()

    # Одно Argon2-хеширование занимает ~64 MiB и 4 потока. Дефолтный пул anyio
    # (40 потоков) дал бы на пике ~2.5 GiB, поэтому конкурентность ограничена явно.
    password_hashing_concurrency: int = Field(default=4, ge=1)

    # Таймаут сетевых операций с Redis.
    redis_timeout_seconds: float = Field(default=2.0, gt=0)
    # Таймаут проверок зависимостей в GET /ready.
    readiness_timeout_seconds: float = Field(default=2.0, gt=0)

    # Защита от разрушающей очистки БД из тестов (см. tests/conftest.py).
    allow_test_database_reset: bool = False

    @property
    def database_url(self) -> str:
        return str(
            PostgresDsn.build(
                scheme="postgresql+asyncpg",
                username=self.postgres_user,
                password=self.postgres_password.get_secret_value(),
                host=self.postgres_host,
                port=self.postgres_port,
                path=self.postgres_db,
            )
        )

    @property
    def redis_url(self) -> str:
        return str(
            RedisDsn.build(
                scheme="redis",
                host=self.redis_host,
                port=self.redis_port,
                path=str(self.redis_db),
            )
        )


class InsecureConfigurationError(RuntimeError):
    """Конфигурация не годится для окружения, в котором её запускают."""


def validate_secrets(settings: Settings) -> None:
    """Не даёт запустить не-локальное окружение с секретами из репозитория.

    Проверка живёт отдельно от модели намеренно. Если сделать её
    ``model_validator``, pydantic положит в ``ValidationError`` сырой словарь
    настроек — и секрет утечёт в traceback вместе с текстом ошибки. Здесь в
    сообщение попадают только имена переменных.

    :raises InsecureConfigurationError: секрет — заглушка или слишком короткий.
    """
    if settings.app_env in LOCAL_APP_ENVS:
        return

    jwt_secret = settings.jwt_secret_key.get_secret_value()
    problems: list[str] = []
    if jwt_secret in PLACEHOLDER_SECRETS:
        problems.append("JWT_SECRET_KEY равен значению-заглушке из репозитория")
    elif len(jwt_secret) < MIN_JWT_SECRET_LENGTH:
        problems.append(f"JWT_SECRET_KEY короче {MIN_JWT_SECRET_LENGTH} символов")
    if settings.postgres_password.get_secret_value() in PLACEHOLDER_SECRETS:
        problems.append("POSTGRES_PASSWORD равен значению-заглушке из репозитория")

    if problems:
        raise InsecureConfigurationError(
            f"APP_ENV={settings.app_env!r}: " + "; ".join(problems)
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    validate_secrets(settings)
    return settings
