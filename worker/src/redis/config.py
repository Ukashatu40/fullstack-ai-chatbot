import os
from urllib.parse import quote

import redis.asyncio as redis_async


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
    # socket_timeout=None: stream reads block for several seconds by design.
    return redis_async.from_url(
        url or build_redis_url(), decode_responses=True,
        socket_timeout=None, socket_connect_timeout=10, health_check_interval=30)
