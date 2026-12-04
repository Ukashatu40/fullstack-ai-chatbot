"""Worker: takes generation jobs from the `jobs` stream and runs them.

Delivery is at-most-once: a job is acknowledged as soon as it is taken, and if
this process dies mid-generation the API's supervisor reports the reply as
failed instead of a second worker replaying half of it.
"""

import asyncio
import json
import logging
import os
import signal
import time

from dotenv import load_dotenv

if os.environ.get("SKIP_DOTENV") != "1":  # tests and e2e runs configure the environment themselves
    load_dotenv(override=True)  # .env wins over stale exported shell variables

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError
from src.config import WorkerSettings, load_settings
from src.jobs import (
    HEARTBEAT_TTL_S,
    JOBS_GROUP,
    JOBS_STREAM,
    MODEL_INFO_KEY,
    MODEL_INFO_TTL_S,
    WORKERS_ALIVE_KEY,
    Job,
    gen_stream,
)
from src.logging_setup import configure_logging
from src.provider.base import Provider
from src.redis.config import create_redis
from src.redis.stream import StreamConsumer
from src.runner import run_job

log = logging.getLogger("worker")


def build_provider(settings: WorkerSettings) -> Provider:
    if settings.provider == "mock":
        from src.provider.mock import MockProvider
        log.warning("Using the MOCK provider: replies are canned test output, not a real model.")
        return MockProvider()
    from src.provider.openai_compat import OpenAICompatProvider
    return OpenAICompatProvider(api_key=settings.api_key, model=settings.model, chat_url=settings.chat_url,
                                models_url=settings.models_url, connect_timeout=settings.connect_timeout_s,
                                read_timeout=settings.read_timeout_s)


async def publish_model_info(redis, provider: Provider) -> None:
    info = await provider.model_info()
    await redis.execute_command("JSON.SET", MODEL_INFO_KEY, "$", json.dumps(info))
    await redis.expire(MODEL_INFO_KEY, MODEL_INFO_TTL_S)
    log.info("model info published", extra={"fields": {"model": info.get("id"),
                                                         "context_window": info.get("context_window")}})


async def heartbeat(redis, name: str, provider: Provider) -> None:
    beats = 0
    while True:
        try:
            now_ms = int(time.time() * 1000)
            async with redis.pipeline(transaction=False) as pipe:
                pipe.zadd(WORKERS_ALIVE_KEY, {name: now_ms})
                pipe.zremrangebyscore(WORKERS_ALIVE_KEY, "-inf", now_ms - HEARTBEAT_TTL_S * 1000 * 4)
                await pipe.execute()
            if beats % 720 == 0:  # hourly
                await publish_model_info(redis, provider)
            beats += 1
        except Exception as e:  # a failed beat must never end the heartbeat loop
            log.warning("heartbeat failed", extra={"fields": {"error": str(e)[:200]}})
        await asyncio.sleep(5)


async def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level)
    redis = create_redis()
    provider = build_provider(settings)
    consumer = StreamConsumer(redis, JOBS_GROUP, settings.worker_name)
    await consumer.ensure_group(JOBS_STREAM)

    # Jobs this worker took before a crash: report them instead of replaying.
    for _stream, entries in await consumer.read_pending(JOBS_STREAM) or []:
        for entry_id, fields in entries:
            if fields.get("generation_id"):
                await redis.xadd(gen_stream(fields["generation_id"]), {"type": "error", "data": json.dumps({
                    "code": "interrupted", "retryable": True,
                    "message": "The assistant worker restarted before this reply finished."})})
            await consumer.acknowledge(JOBS_STREAM, entry_id)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    slots = asyncio.Semaphore(settings.max_concurrency)
    running: set[asyncio.Task] = set()
    beat = asyncio.create_task(heartbeat(redis, settings.worker_name, provider))
    log.info("worker ready", extra={"fields": {"worker": settings.worker_name, "provider": settings.provider,
                                               "model": provider.model, "concurrency": settings.max_concurrency}})

    async def handle(entry_id: str, fields: dict) -> None:
        try:
            job = Job.from_fields(fields)
            outcome = await run_job(redis, provider, job, worker_name=settings.worker_name,
                                    deadline_s=settings.generation_deadline_s,
                                    max_job_age_s=settings.max_job_age_s)
            log.info("job finished", extra={"fields": {"generation_id": job.generation_id,
                                                       "request_id": job.request_id, "outcome": outcome}})
        except Exception:
            log.exception("job failed", extra={"fields": {"entry_id": entry_id}})
        finally:
            slots.release()

    try:
        while not stop.is_set():
            await slots.acquire()
            if stop.is_set():
                slots.release()
                break
            try:
                response = await consumer.read(JOBS_STREAM, count=1, block_ms=2000)
            except (RedisConnectionError, RedisTimeoutError) as e:
                slots.release()
                log.warning("redis unavailable, retrying", extra={"fields": {"error": str(e)}})
                await asyncio.sleep(3)
                continue
            except RedisError as e:  # e.g. READONLY during failover, OOM: keep the worker alive
                slots.release()
                log.error("redis error while reading jobs, retrying", extra={"fields": {"error": str(e)[:200]}})
                await asyncio.sleep(3)
                continue
            entries = [e for _s, es in response or [] for e in es]
            if not entries:
                slots.release()
                continue
            for entry_id, fields in entries:
                await consumer.acknowledge(JOBS_STREAM, entry_id)
                task = asyncio.create_task(handle(entry_id, fields))
                running.add(task)
                task.add_done_callback(running.discard)
    finally:
        log.info("shutting down", extra={"fields": {"in_flight": len(running)}})
        if running:
            _done, pending = await asyncio.wait(running, timeout=30)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        beat.cancel()
        await redis.zrem(WORKERS_ALIVE_KEY, settings.worker_name)
        await provider.close()
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
