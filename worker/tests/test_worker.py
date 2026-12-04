"""Worker tests. The provider client is tested against canned HTTP responses
(httpx.MockTransport); the runner against real Redis (db 13) with the mock
provider. No test calls a real model."""

import ast
import asyncio
import json
import os
import re
import time
from pathlib import Path

import httpx
import pytest
import redis.asyncio as redis_async
from src import jobs
from src.jobs import Job, cancel_key, gen_stream
from src.provider.base import ProviderError, StreamEvent
from src.provider.mock import MockProvider
from src.provider.openai_compat import OpenAICompatProvider
from src.redis.stream import StreamConsumer
from src.runner import run_job

TEST_REDIS_URL = os.environ.get("TEST_WORKER_REDIS_URL", "redis://localhost:6379/13")


@pytest.fixture
async def redis():
    client = redis_async.from_url(TEST_REDIS_URL, decode_responses=True)
    await client.flushdb()
    yield client
    await client.flushdb()
    await client.aclose()


def job(text: str, **overrides) -> Job:
    base = dict(generation_id=f"g-{time.time_ns()}", request_id="r", created_ms=int(time.time() * 1000),
                messages=[{"role": "system", "content": "s"}, {"role": "user", "content": text}],
                max_completion_tokens=100, reasoning_effort="low")
    base.update(overrides)
    return Job(**base)


async def events(redis, gid):
    return [(f["type"], json.loads(f["data"])) for _id, f in await redis.xrange(gen_stream(gid))]


# ---- Provider client ---------------------------------------------------------

def sse_body(*chunks: dict) -> bytes:
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


def provider_with(handler) -> OpenAICompatProvider:
    return OpenAICompatProvider(api_key="k", model="openai/gpt-oss-20b", chat_url="https://x/v1/chat/completions",
                                models_url="https://x/v1/models", transport=httpx.MockTransport(handler))


async def collect(provider) -> list[StreamEvent]:
    return [e async for e in provider.stream([{"role": "user", "content": "hi"}],
                                             max_completion_tokens=50, reasoning_effort="low")]


async def test_parses_reasoning_text_and_usage():
    seen = {}

    def handler(request: httpx.Request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, content=sse_body(
            {"choices": [{"delta": {"role": "assistant", "content": ""}}]},
            {"choices": [{"delta": {"reasoning": "think", "channel": "analysis"}}]},
            {"choices": [{"delta": {"content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo"}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}],
             "x_groq": {"usage": {"prompt_tokens": 78, "completion_tokens": 23,
                                  "completion_tokens_details": {"reasoning_tokens": 7}}}},
        ))

    out = await collect(provider_with(handler))
    assert [(e.kind, e.text) for e in out[:3]] == [("reasoning", "think"), ("text", "Hel"), ("text", "lo")]
    assert out[-1].finish_reason == "stop"
    assert out[-1].usage == {"prompt_tokens": 78, "completion_tokens": 23, "reasoning_tokens": 7}
    assert seen["stream"] is True and seen["reasoning_effort"] == "low" and seen["max_completion_tokens"] == 50


@pytest.mark.parametrize("status,body,headers,code,retryable", [
    (401, {"error": {"code": "invalid_api_key"}}, {}, "provider_auth", False),
    (413, {"error": {"code": "rate_limit_exceeded"}}, {}, "request_too_large", False),
    (429, {"error": {"code": "rate_limit_exceeded"}}, {"retry-after": "7"}, "rate_limited", True),
    (400, {"error": {"code": "tool_use_failed"}}, {}, "provider_error", True),
    (400, {"error": {"code": "invalid_request"}}, {}, "provider_error", False),
    (503, {}, {}, "provider_unavailable", True),
])
async def test_maps_http_errors(status, body, headers, code, retryable):
    provider = provider_with(lambda r: httpx.Response(status, json=body, headers=headers))
    with pytest.raises(ProviderError) as caught:
        await collect(provider)
    assert caught.value.code == code and caught.value.retryable is retryable
    if status == 429:
        assert caught.value.retry_after == 7 and "7 seconds" in caught.value.message


async def test_maps_network_failures():
    def handler(request):
        raise httpx.ConnectError("boom")

    with pytest.raises(ProviderError) as caught:
        await collect(provider_with(handler))
    assert caught.value.code == "provider_unreachable" and caught.value.retryable


async def test_model_info_reads_provider_metadata():
    def handler(request):
        assert request.url.path == "/v1/models/openai/gpt-oss-20b"
        return httpx.Response(200, json={"id": "openai/gpt-oss-20b", "context_window": 131072,
                                         "max_completion_tokens": 65536, "secret_field": "x"})

    info = await provider_with(handler).model_info()
    assert info["context_window"] == 131072 and "secret_field" not in info


# ---- Runner ------------------------------------------------------------------

async def run(redis, provider, j, **kw):
    return await run_job(redis, provider, j, worker_name="w", deadline_s=kw.get("deadline_s", 30),
                         max_job_age_s=kw.get("max_job_age_s", 20))


async def test_runner_streams_batched_deltas(redis):
    j = job("hello")
    assert await run(redis, MockProvider(), j) == "complete"
    evs = await events(redis, j.generation_id)
    kinds = [k for k, _ in evs]
    assert kinds[:2] == ["started", "phase"] and kinds[-1] == "done"
    text = "".join(d["text"] for k, d in evs if k == "delta")
    assert text.startswith("You said: hello")
    assert kinds.count("delta") < len(text.split(" "))  # batched, not one event per word
    done = evs[-1][1]
    assert done["usage"]["prompt_tokens"] > 0 and done["timing"]["ttft_ms"] is not None


class FlakyProvider(MockProvider):
    def __init__(self, fail_times: int, after_text: bool = False):
        super().__init__()
        self.fail_times = fail_times
        self.after_text = after_text

    async def stream(self, messages, **kw):
        if self.after_text:
            yield StreamEvent("text", "partial")
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ProviderError("provider_unavailable", "Down", retryable=True, retry_after=0)
        async for e in super().stream(messages, **kw):
            yield e


async def test_runner_retries_once_before_first_token(redis):
    provider = FlakyProvider(fail_times=1)
    j = job("hi")
    assert await run(redis, provider, j) == "complete"
    assert [k for k, _ in await events(redis, j.generation_id)].count("started") == 1


async def test_runner_gives_up_after_second_failure(redis):
    j = job("hi")
    assert await run(redis, FlakyProvider(fail_times=2), j) == "error"
    assert (await events(redis, j.generation_id))[-1] == (
        "error", {"code": "provider_unavailable", "message": "Down", "retryable": True})


async def test_runner_never_retries_after_text_was_sent(redis):
    j = job("hi")
    assert await run(redis, FlakyProvider(fail_times=1, after_text=True), j) == "error"
    evs = await events(redis, j.generation_id)
    assert [d["text"] for k, d in evs if k == "delta"] == ["partial"]


async def test_runner_does_not_retry_long_rate_limits(redis):
    j = job("[mock:ratelimit]")
    started = time.monotonic()
    assert await run(redis, MockProvider(), j) == "error"
    assert time.monotonic() - started < 2
    assert (await events(redis, j.generation_id))[-1][1]["code"] == "rate_limited"


async def test_runner_cancel_stops_the_stream(redis):
    j = job("[mock:slow]")
    task = asyncio.create_task(run(redis, MockProvider(), j))
    await asyncio.sleep(0.4)
    await redis.set(cancel_key(j.generation_id), "1")
    outcome = await asyncio.wait_for(task, timeout=2)  # 400 words at 40 ms would take 16 s
    assert outcome == "cancelled"
    evs = await events(redis, j.generation_id)
    assert evs[-1][0] == "done" and evs[-1][1]["finish_reason"] == "cancelled"
    assert 0 < len("".join(d["text"] for k, d in evs if k == "delta").split()) < 400


async def test_runner_enforces_deadline(redis):
    j = job("[mock:slow]")
    assert await run(redis, MockProvider(), j, deadline_s=0.3) == "error"
    assert (await events(redis, j.generation_id))[-1][1]["code"] == "timeout"


async def test_runner_skips_cancelled_and_stale_jobs(redis):
    j = job("hi")
    await redis.set(cancel_key(j.generation_id), "1")
    assert await run(redis, MockProvider(), j) == "skipped"
    stale = job("hi", created_ms=int(time.time() * 1000) - 60_000)
    assert await run(redis, MockProvider(), stale) == "skipped"
    assert await events(redis, j.generation_id) == [] and await events(redis, stale.generation_id) == []


async def test_runner_reports_reasoning_only_reply(redis):
    j = job("[mock:empty]")
    assert await run(redis, MockProvider(), j) == "error"
    error = (await events(redis, j.generation_id))[-1][1]
    assert error["code"] == "empty_response" and "reasoning" in error["message"]


def test_contract_matches_server():
    """The API and worker deploy separately; their shared names must agree."""
    server = (Path(__file__).parents[2] / "server" / "src" / "jobs.py").read_text()
    shared = ("JOBS_STREAM", "JOBS_GROUP", "MODEL_INFO_KEY", "WORKERS_ALIVE_KEY", "HEARTBEAT_TTL_S", "GEN_STREAM_TTL_S")
    for name in shared:
        match = re.search(rf"^{name} = (.+)$", server, re.M)
        assert match and ast.literal_eval(match.group(1)) == getattr(jobs, name), name
    assert 'f"gen:{generation_id}"' in server and 'f"gen:{generation_id}:cancel"' in server


async def test_consumer_recreates_a_vanished_group(redis):
    """Redis restarted without data, or was flushed: the worker must recover, not crash."""
    consumer = StreamConsumer(redis, jobs.JOBS_GROUP, "test-worker")
    await consumer.ensure_group(jobs.JOBS_STREAM)
    await redis.flushdb()
    assert await consumer.read(jobs.JOBS_STREAM, count=1, block_ms=10) is None
    await redis.xadd(jobs.JOBS_STREAM, {"generation_id": "g1", "payload": "{}"})
    response = await consumer.read(jobs.JOBS_STREAM, count=1, block_ms=10)
    assert response and response[0][1][0][1]["generation_id"] == "g1"


def test_long_rate_limit_waits_are_readable():
    from src.provider.openai_compat import _error_from_response
    body = '{"error": {"code": "rate_limit_exceeded"}}'
    error = _error_from_response(429, body, httpx.Headers({"retry-after": "3412"}))
    assert error.code == "rate_limited" and "Try again in 57 minutes." in error.message
