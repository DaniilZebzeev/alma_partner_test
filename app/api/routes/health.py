import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.dependencies import get_app_settings, get_engine, get_redis
from app.core.config import Settings
from app.schemas.health import DependencyStatus, HealthResponse, ReadinessResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
async def health() -> HealthResponse:
    """Liveness: отвечает, пока жив процесс приложения.

    Намеренно не трогает ни PostgreSQL, ни Redis — иначе временная недоступность
    зависимости приводила бы к перезапуску живого контейнера.
    """
    return HealthResponse()


async def _check_postgres(engine: AsyncEngine, timeout: float) -> DependencyStatus:
    try:
        async with asyncio.timeout(timeout), engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:
        logger.warning("Readiness check failed for postgres", exc_info=False)
        return "unavailable"
    return "ok"


async def _check_redis(redis: Redis, timeout: float) -> DependencyStatus:
    try:
        async with asyncio.timeout(timeout):
            await redis.ping()
    except Exception:
        logger.warning("Readiness check failed for redis", exc_info=False)
        return "unavailable"
    return "ok"


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Зависимость недоступна"}},
)
async def ready(
    response: Response,
    engine: Annotated[AsyncEngine, Depends(get_engine)],
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ReadinessResponse:
    """Readiness: короткие лёгкие проверки обязательных зависимостей."""
    timeout = settings.readiness_timeout_seconds
    postgres_status, redis_status = await asyncio.gather(
        _check_postgres(engine, timeout),
        _check_redis(redis, timeout),
    )
    is_ready = postgres_status == "ok" and redis_status == "ok"
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(
        status="ready" if is_ready else "not ready",
        postgres=postgres_status,
        redis=redis_status,
    )
