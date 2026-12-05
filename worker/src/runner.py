"""Run one generation job: call the provider and publish events to gen:<id>.

- Text is batched (about 30 ms) to cut Redis writes without visible lag; the
  first chunk is sent immediately so time-to-first-token isn't inflated.
- A watcher polls the cancel flag and the deadline every 250 ms. Cancelling
  the stream task closes the upstream HTTP response, which is how the provider
  learns to stop generating.
- Transient errors are retried once, and only before any answer text has been
  published, so a retry can never duplicate or contradict what the user saw.
"""

import asyncio
import json
import logging
import os
import time
from contextlib import aclosing

from redis.asyncio import Redis

from .jobs import GEN_STREAM_TTL_S, Job, cancel_key, gen_stream
from .provider.base import Provider, ProviderError

log = logging.getLogger("worker.runner")

# How often streamed text is written to Redis. Raise it (e.g. 0.1) on a Redis
# plan that limits operations per second.
FLUSH_INTERVAL_S = float(os.environ.get("WORKER_FLUSH_INTERVAL_S", "0.03"))
WATCH_INTERVAL_S = 0.05
CANCEL_CHECK_EVERY = 5          # watcher ticks (= 250 ms)
MAX_RETRY_WAIT_S = 8


class Emitter:
    def __init__(self, redis: Redis, generation_id: str):
        self.redis = redis
        self.stream = gen_stream(generation_id)
        self.buffer: list[str] = []
        self.last_flush = 0.0
        self.sent_text = False
        self._lock = asyncio.Lock()

    async def event(self, kind: str, data: dict) -> None:
        async with self._lock:
            await self._flush_locked()
            await self._xadd(kind, data)

    async def text(self, piece: str) -> None:
        self.buffer.append(piece)
        if not self.sent_text or time.monotonic() - self.last_flush >= FLUSH_INTERVAL_S:
            await self.flush()

    async def flush(self) -> None:
        async with self._lock:
            await self._flush_locked()

    async def _flush_locked(self) -> None:
        if not self.buffer:
            return
        text, self.buffer = "".join(self.buffer), []
        self.sent_text = True
        self.last_flush = time.monotonic()
        await self._xadd("delta", {"text": text})

    async def _xadd(self, kind: str, data: dict) -> None:
        async with self.redis.pipeline(transaction=False) as pipe:
            pipe.xadd(self.stream, {"type": kind, "data": json.dumps(data)})
            pipe.expire(self.stream, GEN_STREAM_TTL_S)
            await pipe.execute()


async def run_job(redis: Redis, provider: Provider, job: Job, *, worker_name: str,
                  deadline_s: float, max_job_age_s: float) -> str:
    """Returns the outcome for logging: complete | cancelled | error | skipped."""
    gid = job.generation_id
    queue_ms = max(0, int(time.time() * 1000) - job.created_ms) if job.created_ms else None
    if await redis.exists(cancel_key(gid)):
        return "skipped"  # cancelled or already failed by the API before we got here
    if queue_ms is not None and queue_ms > max_job_age_s * 1000:
        return "skipped"  # the API's supervisor has already reported this as unpicked

    emitter = Emitter(redis, gid)
    await emitter.event("started", {"worker": worker_name, "model": provider.model, "queue_ms": queue_ms})

    began = time.monotonic()
    ttft_ms: int | None = None
    finish_reason: str | None = None
    usage: dict | None = None
    reasoning_announced = False
    stop_reason: str | None = None  # "cancelled" | "deadline"

    async def consume() -> None:
        nonlocal ttft_ms, finish_reason, usage, reasoning_announced
        for attempt in range(2):
            try:
                async with aclosing(provider.stream(
                        job.messages, max_completion_tokens=job.max_completion_tokens,
                        reasoning_effort=job.reasoning_effort)) as events:
                    async for ev in events:
                        if ev.kind == "reasoning":
                            if not reasoning_announced:
                                reasoning_announced = True
                                await emitter.event("phase", {"phase": "reasoning"})
                        elif ev.kind == "text":
                            if ttft_ms is None:
                                ttft_ms = int((time.monotonic() - began) * 1000)
                            await emitter.text(ev.text)
                        elif ev.kind == "finish":
                            finish_reason, usage = ev.finish_reason, ev.usage
                return
            except ProviderError as e:
                wait = e.retry_after if e.retry_after is not None else 1.0
                if attempt == 0 and e.retryable and not emitter.sent_text and wait <= MAX_RETRY_WAIT_S:
                    log.warning("provider error, retrying", extra={"fields": {
                        "generation_id": gid, "code": e.code, "status": e.status, "wait_s": wait}})
                    await asyncio.sleep(wait)
                    continue
                raise

    task = asyncio.create_task(consume())
    tick = 0
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=WATCH_INTERVAL_S)
            if task.done():
                break
            tick += 1
            if emitter.buffer and time.monotonic() - emitter.last_flush >= FLUSH_INTERVAL_S:
                await emitter.flush()
            if tick % CANCEL_CHECK_EVERY == 0:
                if await redis.exists(cancel_key(gid)):
                    stop_reason = "cancelled"
                elif time.monotonic() - began > deadline_s:
                    stop_reason = "deadline"
                if stop_reason:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    break
        if not stop_reason:
            task.result()  # re-raise provider errors
    except asyncio.CancelledError:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await emitter.event("error", {"code": "interrupted", "retryable": True,
                                      "message": "The assistant worker restarted before this reply finished."})
        raise
    except ProviderError as e:
        log.warning("provider error", extra={"fields": {
            "generation_id": gid, "code": e.code, "status": e.status, "detail": e.detail}})
        await emitter.event("error", {"code": e.code, "message": e.message, "retryable": e.retryable})
        return "error"
    except Exception:
        log.exception("generation failed", extra={"fields": {"generation_id": gid}})
        await emitter.event("error", {"code": "internal_error", "retryable": True,
                                      "message": "Something went wrong while writing this reply."})
        return "error"

    timing = {"queue_ms": queue_ms, "ttft_ms": ttft_ms, "total_ms": int((time.monotonic() - began) * 1000)}

    if stop_reason == "deadline":
        await emitter.event("error", {"code": "timeout", "retryable": True,
                                      "message": "The reply took too long and was stopped."})
        return "error"
    if stop_reason == "cancelled":
        await emitter.event("done", {"finish_reason": "cancelled", "model": provider.model,
                                     "usage": None, "timing": timing})
        return "cancelled"
    if not emitter.sent_text and not emitter.buffer:
        message = ("The model used its whole output budget on reasoning before answering. "
                   "Try a lower response depth or a narrower question."
                   if finish_reason == "length" else
                   "The model returned an empty reply. Try rephrasing or regenerating.")
        await emitter.event("error", {"code": "empty_response", "message": message, "retryable": True})
        return "error"

    await emitter.event("done", {"finish_reason": finish_reason or "stop", "model": provider.model,
                                 "usage": usage, "timing": timing})
    log.info("generation complete", extra={"fields": {
        "generation_id": gid, "request_id": job.request_id, "finish_reason": finish_reason,
        "usage": usage, "timing": timing}})
    return "complete"
