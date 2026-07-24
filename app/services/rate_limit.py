import logging
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.exceptions import RateLimitExceededError, ServiceUnavailableError

logger = logging.getLogger(__name__)

# Одна атомарная операция: инкремент счётчика, установка TTL при создании ключа
# и чтение оставшегося TTL. Схема GET -> SET -> EXPIRE неатомарна и допускает
# как гонку на счётчике, так и ключи без TTL.
_FIXED_WINDOW_SCRIPT = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return {current, redis.call('TTL', KEYS[1])}
"""


class FixedWindowRateLimiter:
    """Fixed-window счётчик запросов в Redis.

    Ключ вида ``<namespace>:<identifier>:<window>`` живёт ровно одно окно,
    поэтому отдельная чистка не нужна.
    """

    def __init__(
        self,
        redis: Redis,
        namespace: str,
        limit: int,
        window_seconds: int,
    ) -> None:
        self._redis = redis
        self._namespace = namespace
        self._limit = limit
        self._window_seconds = window_seconds
        self._script = redis.register_script(_FIXED_WINDOW_SCRIPT)

    def build_key(self, identifier: str) -> str:
        window = int(time.time()) // self._window_seconds
        return f"{self._namespace}:{identifier}:{window}"

    async def check(self, identifier: str) -> None:
        """Учитывает запрос и пропускает его, если лимит не исчерпан.

        :raises RateLimitExceededError: лимит исчерпан (429 + Retry-After).
        :raises ServiceUnavailableError: Redis недоступен — fail-closed (503).
        """
        key = self.build_key(identifier)
        try:
            current, ttl = await self._script(keys=[key], args=[self._window_seconds])
        except RedisError:
            # Наружу не отдаём ни текст ошибки, ни адрес Redis.
            logger.warning("Rate limiter storage is unavailable", extra={"namespace": key})
            raise ServiceUnavailableError("Rate limiting is temporarily unavailable") from None

        if current > self._limit:
            raise RateLimitExceededError(retry_after_seconds=max(int(ttl), 1))
