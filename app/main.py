import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.api.routes import auth, health, users
from app.core.config import LOCAL_APP_ENVS, get_settings
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.db.session import create_engine, create_session_factory

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Создаёт и корректно закрывает долгоживущие ресурсы приложения."""
    settings = get_settings()
    engine = create_engine(settings)
    # Короткие таймауты: недоступный Redis должен быстро приводить к 503,
    # а не подвешивать запрос.
    redis = Redis.from_url(
        settings.redis_url,
        socket_connect_timeout=settings.redis_timeout_seconds,
        socket_timeout=settings.redis_timeout_seconds,
    )

    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    app.state.redis = redis
    app.state.password_hashing_limiter = anyio.CapacityLimiter(
        settings.password_hashing_concurrency
    )
    logger.info("Application started", extra={"app_env": settings.app_env})
    try:
        yield
    finally:
        await redis.aclose()
        await engine.dispose()
        logger.info("Application stopped")


async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Единый формат ошибок приложения: {"detail": "..."}."""
    assert isinstance(exc, AppError)  # обработчик зарегистрирован только для AppError
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Наружу — только общий текст, подробности остаются в логах."""
    logger.exception("Unhandled application error", extra={"path": request.url.path})
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


def create_app() -> FastAPI:
    configure_logging()
    # Заодно валидирует секреты: с заглушкой в проде процесс не поднимется
    # на импорте, а не через lifespan.
    settings = get_settings()
    # Схема API — подробная карта поверхности атаки. Наружу её публикуем только
    # в development и test.
    is_local = settings.app_env in LOCAL_APP_ENVS
    app = FastAPI(
        title="Users API",
        version="1.0.0",
        description="Backend API для управления пользователями",
        lifespan=lifespan,
        docs_url="/docs" if is_local else None,
        redoc_url="/redoc" if is_local else None,
        openapi_url="/openapi.json" if is_local else None,
    )
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    return app


app = create_app()
