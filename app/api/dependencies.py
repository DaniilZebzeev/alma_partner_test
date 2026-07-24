import ipaddress
import logging
from collections.abc import AsyncIterator
from typing import Annotated

import anyio
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.exceptions import NotAuthenticatedError
from app.core.security import decode_access_token
from app.repositories.users import UserRepository
from app.services.auth import AuthService
from app.services.rate_limit import FixedWindowRateLimiter
from app.services.users import UserService

logger = logging.getLogger(__name__)

REGISTER_RATE_LIMIT_NAMESPACE = "rate-limit:register"

bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token из POST /login")


def get_app_settings() -> Settings:
    return get_settings()


def get_engine(request: Request) -> AsyncEngine:
    engine: AsyncEngine = request.app.state.engine
    return engine


def get_redis(request: Request) -> Redis:
    redis: Redis = request.app.state.redis
    return redis


def get_password_hashing_limiter(request: Request) -> anyio.CapacityLimiter:
    """Общий на всё приложение предел одновременных Argon2-хеширований."""
    limiter: anyio.CapacityLimiter = request.app.state.password_hashing_limiter
    return limiter


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Сессия на время одного запроса. Транзакцией управляет репозиторий."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as session:
        yield session


def get_client_ip(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> str:
    """Определяет IP клиента.

    По умолчанию используется адрес непосредственного соединения: заголовку
    ``X-Forwarded-For`` доверять нельзя, его подделывает любой клиент.
    Заголовок учитывается, только если запрос пришёл с адреса из
    ``TRUSTED_PROXY_IPS``; в этом случае берётся правая запись — её добавил
    именно наш прокси (схема рассчитана на один доверенный hop).

    Значение из заголовка проверяется как настоящий IP-адрес: оно уходит в ключ
    Redis, и без проверки прокси, пробрасывающий клиентский заголовок как есть,
    позволил бы клиенту задавать и длину ключа, и их количество.
    """
    peer_ip = request.client.host if request.client is not None else "unknown"
    if peer_ip not in settings.trusted_proxy_ips:
        return peer_ip

    forwarded_for = request.headers.get("x-forwarded-for")
    if not forwarded_for:
        return peer_ip

    candidate = forwarded_for.rsplit(",", maxsplit=1)[-1].strip()
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        # Сам заголовок в лог не пишем — это вход, контролируемый снаружи.
        logger.warning("Ignoring malformed X-Forwarded-For entry", extra={"proxy_ip": peer_ip})
        return peer_ip
    return candidate


def get_user_repository(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserRepository:
    return UserRepository(session)


def get_auth_service(
    repository: Annotated[UserRepository, Depends(get_user_repository)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    hashing_limiter: Annotated[anyio.CapacityLimiter, Depends(get_password_hashing_limiter)],
) -> AuthService:
    return AuthService(repository, settings, hashing_limiter)


def get_user_service(
    repository: Annotated[UserRepository, Depends(get_user_repository)],
) -> UserService:
    return UserService(repository)


def get_register_rate_limiter(
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> FixedWindowRateLimiter:
    return FixedWindowRateLimiter(
        redis=redis,
        namespace=REGISTER_RATE_LIMIT_NAMESPACE,
        limit=settings.register_rate_limit_requests,
        window_seconds=settings.register_rate_limit_window_seconds,
    )


async def enforce_register_rate_limit(
    client_ip: Annotated[str, Depends(get_client_ip)],
    limiter: Annotated[FixedWindowRateLimiter, Depends(get_register_rate_limiter)],
) -> None:
    await limiter.check(client_ip)


async def get_current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> int:
    """Проверяет Bearer-токен и возвращает ID пользователя из ``sub``."""
    if credentials is None:
        raise NotAuthenticatedError
    try:
        return decode_access_token(credentials.credentials, settings)
    except (PyJWTError, ValueError):
        # Повреждённый, просроченный или подписанный чужим алгоритмом токен —
        # всегда 401, а не 500.
        raise NotAuthenticatedError("Invalid authentication credentials") from None
