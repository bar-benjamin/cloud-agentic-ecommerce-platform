from datetime import UTC, datetime
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from shop_common.errors import DependencyUnavailable, TooManyRequests

_TWO_DAYS = 2 * 24 * 3600


class TokenBudget:
    """Limits what one shopper can cost us in a day.

    When Redis is down we can't count, so the assistant refuses. The rest of the shop goes on.
    """

    def __init__(self, redis: Redis, daily_tokens: int) -> None:
        self._redis = redis
        self._daily_tokens = daily_tokens

    async def check(self, user_id: UUID) -> None:
        try:
            spent = int(await self._redis.get(_key(user_id)) or 0)
        except RedisError as error:
            raise DependencyUnavailable("The assistant is not available right now") from error
        if spent >= self._daily_tokens:
            raise TooManyRequests("You have used the assistant a lot today. It is back tomorrow.")

    async def spend(self, user_id: UUID, tokens: int) -> None:
        try:
            async with self._redis.pipeline() as pipeline:
                pipeline.incrby(_key(user_id), tokens)
                pipeline.expire(_key(user_id), _TWO_DAYS)
                await pipeline.execute()
        except RedisError as error:
            raise DependencyUnavailable("The assistant is not available right now") from error


def _key(user_id: UUID) -> str:
    return f"assistant:tokens:{user_id}:{datetime.now(UTC).date()}"
