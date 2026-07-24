"""Тесты rate limiter работают против настоящего redis_test.

Тестовое окно короткое (2 секунды), поэтому ни одно ожидание не превышает
3 секунд и весь файл отрабатывает за секунды.
"""

import asyncio
import time
from collections.abc import Callable

from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis

from app.api.dependencies import REGISTER_RATE_LIMIT_NAMESPACE, get_redis
from app.core.config import Settings

PASSWORD = "StrongPassword123!"


def _payload(marker: object) -> dict[str, str]:
    return {"email": f"rl-{marker}@example.com", "password": PASSWORD}


async def _wait_for_fresh_window(window_seconds: int) -> None:
    """Начинает проверку ровно в начале окна, чтобы серия запросов его не пересекла.

    Ждём всегда, а не только когда до границы осталось меньше секунды: иначе
    тест мог бы стартовать за миллисекунды до смены окна и упасть на медленной
    машине. Ожидание ограничено длиной тестового окна — это 2 секунды.
    """
    remaining = window_seconds - (time.time() % window_seconds)
    await asyncio.sleep(remaining + 0.05)


async def test_requests_within_limit_are_allowed(client: AsyncClient, settings: Settings) -> None:
    await _wait_for_fresh_window(settings.register_rate_limit_window_seconds)

    for index in range(settings.register_rate_limit_requests):
        response = await client.post("/register", json=_payload(index))
        assert response.status_code == 201


async def test_exceeding_limit_returns_429_with_retry_after(
    client: AsyncClient, settings: Settings
) -> None:
    await _wait_for_fresh_window(settings.register_rate_limit_window_seconds)
    for index in range(settings.register_rate_limit_requests):
        await client.post("/register", json=_payload(index))

    response = await client.post("/register", json=_payload("over-limit"))

    assert response.status_code == 429
    assert response.json() == {"detail": "Too many requests"}
    retry_after = int(response.headers["retry-after"])
    assert 1 <= retry_after <= settings.register_rate_limit_window_seconds


async def test_counter_key_has_namespace_and_ttl(
    client: AsyncClient, redis_client: Redis, settings: Settings
) -> None:
    await _wait_for_fresh_window(settings.register_rate_limit_window_seconds)

    await client.post("/register", json=_payload("ttl"))

    keys = [key async for key in redis_client.scan_iter(match=f"{REGISTER_RATE_LIMIT_NAMESPACE}:*")]
    assert len(keys) == 1
    ttl = await redis_client.ttl(keys[0])
    assert 0 < ttl <= settings.register_rate_limit_window_seconds


async def test_limits_are_independent_per_ip(
    client_factory: Callable[[str], AsyncClient], settings: Settings
) -> None:
    await _wait_for_fresh_window(settings.register_rate_limit_window_seconds)
    limit = settings.register_rate_limit_requests

    async with client_factory("203.0.113.1") as first, client_factory("203.0.113.2") as second:
        for index in range(limit):
            assert (await first.post("/register", json=_payload(f"a{index}"))).status_code == 201
        assert (await first.post("/register", json=_payload("a-over"))).status_code == 429

        # Второй IP не затронут лимитом первого.
        assert (await second.post("/register", json=_payload("b0"))).status_code == 201


async def test_forged_forwarded_for_does_not_bypass_the_limit(
    client: AsyncClient, settings: Settings
) -> None:
    """Подделанный X-Forwarded-For не даёт клиенту новый счётчик."""
    await _wait_for_fresh_window(settings.register_rate_limit_window_seconds)
    limit = settings.register_rate_limit_requests

    for index in range(limit):
        response = await client.post(
            "/register",
            json=_payload(f"xff-{index}"),
            headers={"X-Forwarded-For": f"198.51.100.{index}"},
        )
        assert response.status_code == 201

    blocked = await client.post(
        "/register",
        json=_payload("xff-over"),
        headers={"X-Forwarded-For": "198.51.100.200"},
    )
    assert blocked.status_code == 429


async def test_limit_is_restored_in_the_next_window(
    client: AsyncClient, settings: Settings
) -> None:
    await _wait_for_fresh_window(settings.register_rate_limit_window_seconds)
    for index in range(settings.register_rate_limit_requests):
        await client.post("/register", json=_payload(f"window-{index}"))

    blocked = await client.post("/register", json=_payload("window-blocked"))
    assert blocked.status_code == 429

    retry_after = int(blocked.headers["retry-after"])
    assert retry_after <= 3
    await asyncio.sleep(min(retry_after, 3) + 0.1)

    allowed = await client.post("/register", json=_payload("next-window"))
    assert allowed.status_code == 201


async def test_concurrent_burst_is_counted_atomically(
    client: AsyncClient, settings: Settings
) -> None:
    """Неатомарный GET/SET/EXPIRE пропустил бы больше запросов, чем лимит."""
    await _wait_for_fresh_window(settings.register_rate_limit_window_seconds)
    limit = settings.register_rate_limit_requests
    burst = limit * 4

    responses = await asyncio.gather(
        *(client.post("/register", json=_payload(f"burst-{index}")) for index in range(burst))
    )

    assert sum(response.status_code == 201 for response in responses) == limit
    assert sum(response.status_code == 429 for response in responses) == burst - limit


async def test_returns_503_when_redis_is_unavailable(app: FastAPI, client: AsyncClient) -> None:
    """Fail-closed: без Redis регистрация не выполняется молча без лимита."""
    unreachable_redis = Redis.from_url(
        "redis://127.0.0.1:1/0", socket_connect_timeout=0.3, socket_timeout=0.3
    )
    app.dependency_overrides[get_redis] = lambda: unreachable_redis
    try:
        response = await client.post("/register", json=_payload("no-redis"))
    finally:
        app.dependency_overrides.pop(get_redis)
        await unreachable_redis.aclose()

    assert response.status_code == 503
    assert response.json() == {"detail": "Rate limiting is temporarily unavailable"}
