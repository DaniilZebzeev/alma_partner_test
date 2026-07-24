import logging
from functools import lru_cache

import anyio
import anyio.to_thread

from app.core.config import Settings
from app.core.exceptions import EmailAlreadyRegisteredError, InvalidCredentialsError
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.repositories.users import UserRepository

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    """Хеш заведомо недостижимого пароля для несуществующих пользователей.

    Считается лениво при первом логине, а не на импорте модуля: Argon2 стоит
    десятки миллисекунд, и платить их при старте контейнера незачем.

    Вызывается только из :func:`_verify_password_or_burn_time`, то есть всегда
    внутри рабочего потока: сам расчёт — это полноценное Argon2-хеширование,
    и в event loop ему делать нечего.
    """
    return hash_password("dummy-password-for-constant-time-login")


def _verify_password_or_burn_time(password: str, stored_hash: str | None) -> bool:
    """Проверяет пароль; для несуществующего пользователя тратит столько же времени.

    Целиком выполняется в отдельном потоке под общим ``CapacityLimiter`` —
    включая ленивый расчёт фиктивного хеша.
    """
    if stored_hash is None:
        verify_password(password, _dummy_password_hash())
        return False
    return verify_password(password, stored_hash)


class AuthService:
    """Регистрация и вход.

    Argon2 намеренно медленный и блокирует поток, поэтому считается в отдельном
    потоке. Ограничитель (``hashing_limiter``) нужен по второй причине: одно
    хеширование занимает десятки мегабайт, и без явного предела всплеск запросов
    упирается в память, а не в CPU.
    """

    def __init__(
        self,
        repository: UserRepository,
        settings: Settings,
        hashing_limiter: anyio.CapacityLimiter,
    ) -> None:
        self._repository = repository
        self._settings = settings
        self._hashing_limiter = hashing_limiter

    async def register(self, email: str, password: str) -> User:
        """Регистрирует пользователя.

        Предварительный SELECT нужен только для понятного обычного сценария.
        Настоящая защита от гонки — уникальное ограничение PostgreSQL внутри
        ``UserRepository.create``.
        """
        if await self._repository.get_by_email(email) is not None:
            raise EmailAlreadyRegisteredError

        password_hash = await anyio.to_thread.run_sync(
            hash_password, password, limiter=self._hashing_limiter
        )
        user = await self._repository.create(email, password_hash)
        logger.info("User registered", extra={"user_id": user.id})
        return user

    async def login(self, email: str, password: str) -> str:
        """Проверяет учётные данные и возвращает JWT access token.

        Ответ одинаков и для несуществующего email, и для неверного пароля.
        """
        user = await self._repository.get_by_email(email)
        password_matches = await anyio.to_thread.run_sync(
            _verify_password_or_burn_time,
            password,
            user.password_hash if user is not None else None,
            limiter=self._hashing_limiter,
        )

        if user is None or not password_matches:
            raise InvalidCredentialsError

        return create_access_token(user.id, self._settings)
