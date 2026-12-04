"""Test fixtures. Tests run against a real Redis (RedisJSON and streams behave
exactly as in production) on database 15, flushed before each test.
Start it with `docker compose up -d redis`; override with TEST_REDIS_URL.

No test calls a model provider. `fake_worker` speaks the job/event contract
from src/jobs.py with scripted behaviour chosen by markers in the message:
    [slow]    many deltas, 20 ms apart, honours the cancel flag
    [fail]    emits a provider error
"""

import asyncio
import json
import os
from collections.abc import AsyncIterator

os.environ["SKIP_DOTENV"] = "1"  # never read server/.env in tests

import httpx
import pytest
import redis.asyncio as redis_async
from main import create_app
from src.config import Settings
from src.jobs import JOBS_GROUP, JOBS_STREAM, cancel_key, gen_stream

TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")


@pytest.fixture
async def redis():
    client = redis_async.from_url(TEST_REDIS_URL, decode_responses=True)
    try:
        await client.ping()
    except Exception as e:  # pragma: no cover
        pytest.fail(f"Tests need Redis at {TEST_REDIS_URL} (run `docker compose up -d redis`): {e}")
    await client.flushdb()
    yield client
    await client.flushdb()
    await client.aclose()


def make_settings(**overrides) -> Settings:
    base = dict(app_env="test", worker_pickup_timeout_s=1, stall_timeout_s=3, generation_deadline_s=15,
                generations_per_minute=1000, generations_per_day=10000, sessions_per_hour_per_ip=1000)
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
async def app(redis, settings):
    application = create_app(settings, redis=redis)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=30) as c:
        yield c


class FakeWorker:
    def __init__(self, redis):
        self.redis = redis
        self.jobs: list[dict] = []
        self._task: asyncio.Task | None = None
        self._runs: set[asyncio.Task] = set()

    async def start(self):
        try:
            await self.redis.xgroup_create(JOBS_STREAM, JOBS_GROUP, id="0", mkstream=True)
        except Exception:
            pass
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _emit(self, gid: str, kind: str, data: dict):
        await self.redis.xadd(gen_stream(gid), {"type": kind, "data": json.dumps(data)})

    async def _loop(self):
        while True:
            response = await self.redis.xreadgroup(JOBS_GROUP, "fake", {JOBS_STREAM: ">"}, count=10, block=100)
            for _s, entries in response or []:
                for entry_id, fields in entries:
                    await self.redis.xack(JOBS_STREAM, JOBS_GROUP, entry_id)
                    job = {**fields, "payload": json.loads(fields["payload"])}
                    self.jobs.append(job)
                    run = asyncio.create_task(self._run(job))
                    self._runs.add(run)
                    run.add_done_callback(self._runs.discard)

    async def _run(self, job: dict):
        gid = job["generation_id"]
        if await self.redis.exists(cancel_key(gid)):
            return
        last = job["payload"]["messages"][-1]["content"]
        await self._emit(gid, "started", {"worker": "fake", "model": "fake-model", "queue_ms": 1})
        await self._emit(gid, "phase", {"phase": "reasoning"})
        if "[fail]" in last:
            await self._emit(gid, "error", {"code": "provider_unavailable", "retryable": True,
                                            "message": "The AI provider is temporarily unavailable."})
            return
        words = [f"w{i} " for i in range(300)] if "[slow]" in last else ["Echo: ", last]
        for word in words:
            if await self.redis.exists(cancel_key(gid)):
                await self._emit(gid, "done", {"finish_reason": "cancelled", "model": "fake-model"})
                return
            await self._emit(gid, "delta", {"text": word})
            await asyncio.sleep(0.02 if "[slow]" in last else 0)
        await self._emit(gid, "done", {
            "finish_reason": "stop", "model": "fake-model",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "reasoning_tokens": 1},
            "timing": {"queue_ms": 1, "ttft_ms": 2, "total_ms": 3}})


@pytest.fixture
async def worker(redis):
    w = FakeWorker(redis)
    await w.start()
    yield w
    await w.stop()


# ---- helpers -----------------------------------------------------------------

async def new_user(client: httpx.AsyncClient, name: str = "Ada") -> dict:
    response = await client.post("/api/session", json={"name": name})
    assert response.status_code == 201, response.text
    body = response.json()
    return {"Authorization": f"Bearer {body['access_key']}", "_user": body["user"]}


def auth(user: dict) -> dict:
    return {"Authorization": user["Authorization"]}


async def new_conversation(client, user) -> str:
    response = await client.post("/api/conversations", headers=auth(user))
    assert response.status_code == 201
    return response.json()["id"]


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.split("\n\n"):
        kind, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if kind:
            events.append((kind, data))
    return events


async def send(client, user, cid, content, **extra) -> tuple[int, list[tuple[str, dict]], httpx.Response]:
    response = await client.post(f"/api/conversations/{cid}/messages", headers=auth(user),
                                 json={"content": content, **extra})
    events = parse_sse(response.text) if response.status_code == 200 else []
    return response.status_code, events, response
