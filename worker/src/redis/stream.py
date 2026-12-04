from redis.asyncio import Redis
from redis.exceptions import ResponseError


class StreamConsumer:
    """Reads a stream through a consumer group, so several workers share the
    queue without two of them taking the same job."""

    def __init__(self, redis_client: Redis, group: str, consumer_name: str):
        self.redis_client = redis_client
        self.group = group
        self.consumer_name = consumer_name

    async def ensure_group(self, stream: str) -> None:
        try:
            await self.redis_client.xgroup_create(stream, self.group, id="0", mkstream=True)
        except ResponseError as e:
            if "BUSYGROUP" not in str(e):  # group already exists
                raise

    async def read(self, stream: str, count: int, block_ms: int):
        try:
            return await self.redis_client.xreadgroup(
                self.group, self.consumer_name, streams={stream: ">"}, count=count, block=block_ms)
        except ResponseError as e:
            # The stream or group vanished (Redis restarted without persistence,
            # or was flushed). Recreate it and carry on instead of crashing.
            if "NOGROUP" not in str(e):
                raise
            await self.ensure_group(stream)
            return None

    async def read_pending(self, stream: str, count: int = 100):
        """Entries this consumer took but never acknowledged (it crashed)."""
        return await self.redis_client.xreadgroup(
            self.group, self.consumer_name, streams={stream: "0"}, count=count)

    async def acknowledge(self, stream: str, entry_id: str) -> None:
        async with self.redis_client.pipeline(transaction=False) as pipe:
            pipe.xack(stream, self.group, entry_id)
            pipe.xdel(stream, entry_id)
            await pipe.execute()
