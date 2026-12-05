import os
from urllib.parse import quote

import redis.asyncio as redis_async
from redis.exceptions import ResponseError


def build_redis_url() -> str:
    """Build a Redis connection URL from the environment.

    REDIS_URL may be a full URL (redis://user:pass@host:port/db or rediss://...)
    or a bare host:port, in which case REDIS_USER / REDIS_PASSWORD are added.
    """
    url = os.environ.get("REDIS_URL", "redis://localhost:6379")
    if url.startswith(("redis://", "rediss://")):
        return url

    user = os.environ.get("REDIS_USER") or ""
    password = os.environ.get("REDIS_PASSWORD") or ""
    if user or password:
        return f"redis://{quote(user, safe='')}:{quote(password, safe='')}@{url}"
    return f"redis://{url}"


def create_redis(url: str | None = None) -> redis_async.Redis:
    """REDIS_MAX_CONNECTIONS caps this process's connections (hosted free tiers
    allow ~30 per database). Past the cap, a command waits up to 20 s for a free
    connection instead of failing at once. Unset: no cap."""
    # socket_timeout=None: stream reads block for several seconds by design.
    options = dict(decode_responses=True, socket_timeout=None, socket_connect_timeout=10, health_check_interval=30)
    max_connections = int(os.environ.get("REDIS_MAX_CONNECTIONS", "0") or 0)
    if max_connections > 0:
        pool = redis_async.BlockingConnectionPool.from_url(
            url or build_redis_url(), max_connections=max_connections, timeout=20, **options)
        return redis_async.Redis(connection_pool=pool)
    return redis_async.from_url(url or build_redis_url(), **options)


async def ensure_json_support(client) -> None:
    """Conversations are JSON documents: fail at startup, with a clear reason,
    on a Redis without the JSON type (Redis < 8 without the RedisJSON module)."""
    try:
        await client.execute_command("JSON.TYPE", "tessel:startup-probe")
    except ResponseError as e:
        if "unknown command" in str(e).lower():
            raise RuntimeError("This Redis has no JSON support. Use Redis 8+, Redis Stack, "
                               "or a hosted database with JSON enabled.") from e
        raise
