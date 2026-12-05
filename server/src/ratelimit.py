"""Fixed-window rate limiting on Redis counters.

Fixed windows allow a short burst at a window boundary; that is acceptable for
abuse protection here, and it costs one round trip per check.
"""

from redis.asyncio import Redis

from .errors import AppError


async def enforce(redis: Redis, key: str, limit: int, window_s: int, what: str,
                  message: str | None = None) -> None:
    """Count one use of `key`; raise 429 past `limit` per window. `message`, if
    given, replaces the default text and may use {wait}."""
    if limit <= 0:
        return
    redis_key = f"rl:{key}:{window_s}"
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(redis_key)
        pipe.expire(redis_key, window_s, nx=True)
        pipe.ttl(redis_key)
        count, _, ttl = await pipe.execute()
    if count > limit:
        retry_after = max(int(ttl), 1)
        wait = _human(retry_after)
        raise AppError(429, "rate_limited",
                       message.format(wait=wait) if message
                       else f"You've reached the limit of {limit} {what}. Try again in {wait}.",
                       retryable=True, headers={"Retry-After": str(retry_after)})


def _human(seconds: int) -> str:
    if seconds < 90:
        return f"{seconds} seconds"
    if seconds < 5400:
        return f"{round(seconds / 60)} minutes"
    return f"{round(seconds / 3600)} hours"
