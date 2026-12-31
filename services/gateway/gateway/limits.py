import logging
import time
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError

from shop_common.errors import DependencyUnavailable, TooManyRequests

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Limit:
    name: str
    requests: int
    seconds: int
    required: bool


# Password guessing is expensive for us and useful to attackers, so it gets its own limit. If
# Redis is down we refuse these requests. That is the safe side for guessing passwords.
STRICT = Limit("strict", requests=20, seconds=60, required=True)
# This one only has to stop floods, so browsing and checkout keep working without Redis.
NORMAL = Limit("normal", requests=200, seconds=2, required=False)


class RateLimiter:
    """Counts requests per IP address in Redis, so every gateway instance shares the count."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def check(self, limit: Limit, address: str) -> None:
        # A new window has a new key, and Redis deletes the old one.
        window = int(time.time()) // limit.seconds
        key = f"gateway:{limit.name}:{address}:{window}"
        try:
            async with self._redis.pipeline() as pipeline:
                pipeline.incr(key)
                pipeline.expire(key, limit.seconds)
                count, _ = await pipeline.execute()
        except RedisError as error:
            logger.warning("Rate limit check failed: %s", error)
            if limit.required:
                raise DependencyUnavailable("Logging in is not possible right now") from error
            return
        if count > limit.requests:
            raise TooManyRequests("Too many requests, try again soon")
