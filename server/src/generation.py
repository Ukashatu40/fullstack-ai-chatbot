"""Generation lifecycle: start, relay, supervise, cancel, reconcile.

    start()      validate -> rate limit -> lock conversation -> save user message +
                 assistant placeholder (one transaction) -> enqueue job -> supervise
    supervise()  background task in the API process: reads gen:<id>, enforces the
                 pickup / stall / deadline timeouts, writes the final message state,
                 appends a `final` event, releases the lock
    relay()      turns gen:<id> into Server-Sent Events for one client; any number
                 of clients can relay (or resume) the same generation
    reconcile()  on read, repairs placeholders whose supervisor died with its process

The worker never touches conversation data; see jobs.py for the contract.
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from redis.asyncio import Redis

from .config import Settings
from .context import build_context
from .errors import AppError, not_found
from .jobs import (
    CANCEL_TTL_S,
    GEN_STREAM_TTL_S,
    JOBS_MAXLEN,
    JOBS_STREAM,
    MODEL_INFO_KEY,
    TERMINAL_WORKER_EVENTS,
    cancel_key,
    gen_meta,
    gen_stream,
)
from .logging_setup import request_id_var
from .prompts import build_system_prompt
from .ratelimit import enforce
from .schema import Conversation, Message, MessageError, Timing, Usage, User, new_id
from .store import Store, conv_lock_key

log = logging.getLogger("api.generation")

Mode = Literal["send", "regenerate", "edit"]

# Compare-and-delete so a supervisor only releases its own lock.
RELEASE_LOCK = """
if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end
return 0
"""

INTERRUPTED = MessageError(code="interrupted", retryable=True,
                           message="This reply was interrupted before it finished.")


def derive_title(text: str, limit: int = 60) -> str:
    """A readable title from the first message, without spending a model call."""
    first_line = next((line for line in text.splitlines() if line.strip()), text)
    cleaned = " ".join(first_line.strip().lstrip("#>*-` ").replace("`", "").split())
    if len(cleaned) <= limit:
        return cleaned or "New conversation"
    cut = cleaned[:limit].rsplit(" ", 1)[0]
    return (cut if len(cut) > limit // 2 else cleaned[:limit]).rstrip(" ,.;:") + "…"


@dataclass
class Fold:
    """The state of a generation, folded from its event stream. The first
    terminal event wins; anything after it is ignored."""
    started: bool = False
    parts: list[str] = field(default_factory=list)
    terminal: str | None = None
    finish_reason: str | None = None
    model: str | None = None
    usage: Usage | None = None
    timing: Timing | None = None
    error: MessageError | None = None
    has_final: bool = False

    def apply(self, fields: dict) -> None:
        kind = fields.get("type")
        if kind == "final":
            self.has_final = True
            return
        if self.terminal:
            return
        data = json.loads(fields.get("data") or "{}")
        if kind == "started":
            self.started = True
            self.model = data.get("model") or self.model
        elif kind == "delta":
            self.parts.append(data.get("text", ""))
        elif kind == "done":
            self.terminal = "done"
            self.finish_reason = data.get("finish_reason")
            self.model = data.get("model") or self.model
            self.usage = Usage(**data["usage"]) if data.get("usage") else None
            self.timing = Timing(**data["timing"]) if data.get("timing") else None
        elif kind == "error":
            self.terminal = "error"
            self.error = MessageError(code=data.get("code", "error"),
                                      message=data.get("message", "The model failed to respond."),
                                      retryable=bool(data.get("retryable", True)))

    @property
    def content(self) -> str:
        return "".join(self.parts)


def apply_fold(message: Message, state: Fold) -> None:
    message.content = state.content
    message.model = state.model or message.model
    message.usage = state.usage
    message.timing = state.timing
    message.finish_reason = state.finish_reason
    if state.terminal == "done":
        message.status = "cancelled" if state.finish_reason == "cancelled" else "complete"
        message.error = None
    elif state.terminal == "error":
        message.status = "error"
        message.error = state.error
    else:
        message.status = "interrupted"
        message.error = INTERRUPTED


def sse(event: str, data: dict, event_id: str | None = None) -> str:
    head = f"id: {event_id}\n" if event_id else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


@dataclass
class StartResult:
    generation_id: str
    conversation: Conversation
    user_message: Message
    assistant_message: Message
    resumed: bool = False

    def start_event(self) -> str:
        return sse("start", {
            "generation_id": self.generation_id,
            "conversation_id": self.conversation.id,
            "conversation_title": self.conversation.title,
            "user_message": self.user_message.model_dump(),
            "assistant_message": self.assistant_message.model_dump(),
            "resumed": self.resumed,
        })


class Generations:
    def __init__(self, redis: Redis, store: Store, settings: Settings):
        self.r = redis
        self.store = store
        self.settings = settings
        self.active: dict[str, asyncio.Task] = {}
        self._model_cache: tuple[float, dict] | None = None

    # ---- Model metadata (published by the worker) --------------------------

    async def model_info(self) -> dict:
        if self._model_cache and time.monotonic() - self._model_cache[0] < 30:
            return self._model_cache[1]
        raw = await self.r.execute_command("JSON.GET", MODEL_INFO_KEY)
        info = json.loads(raw) if raw else {}
        self._model_cache = (time.monotonic(), info)
        return info

    # ---- Start ---------------------------------------------------------------

    def _validate_content(self, content: str | None) -> str:
        text = (content or "").strip()
        if not text:
            raise AppError(422, "invalid_request", "Type a message first.")
        if len(text) > self.settings.max_message_chars:
            raise AppError(422, "message_too_long",
                           f"Messages are limited to {self.settings.max_message_chars:,} characters "
                           f"(this one has {len(text):,}).")
        return text

    async def start(self, user: User, cid: str, mode: Mode, *, content: str | None = None,
                    message_id: str | None = None, client_message_id: str | None = None) -> StartResult:
        if mode in ("send", "edit"):
            content = self._validate_content(content)

        conv = await self.store.get_conversation(user.id, cid)  # ownership check

        # A retried POST (same client_message_id) resumes the original generation.
        if mode == "send" and client_message_id:
            for i, m in enumerate(conv.messages):
                if m.role == "user" and m.client_message_id == client_message_id:
                    reply = next((r for r in conv.messages[i + 1:] if r.role == "assistant"), None)
                    if reply and reply.generation_id:
                        return StartResult(reply.generation_id, conv, m, reply, resumed=True)
                    raise AppError(409, "duplicate_message", "This message was already sent.")

        await enforce(self.r, f"gen:{user.id}:m", self.settings.generations_per_minute, 60, "messages per minute")
        await enforce(self.r, f"gen:{user.id}:d", self.settings.generations_per_day, 86400, "messages per day")
        await enforce(self.r, "gen:all:d", self.settings.generations_per_day_global, 86400, "messages per day",
                      message="Tessel has used today's message allowance for everyone. Try again in {wait}.")

        gid = new_id()
        lock = conv_lock_key(cid)
        if not await self.r.set(lock, gid, nx=True, ex=self.settings.lock_ttl_s):
            raise AppError(409, "generation_in_progress",
                           "A reply is still being written in this conversation. Stop it or wait for it to finish.",
                           retryable=True)

        try:
            info = await self.model_info()
            model = info.get("id") or "an open-weight language model"
            system_prompt = build_system_prompt(model, user.preferences.custom_instructions)

            def mutate(c: Conversation):
                if mode == "send":
                    user_msg = Message(role="user", content=content or "", client_message_id=client_message_id)
                    c.messages.append(user_msg)
                elif mode == "regenerate":
                    while c.messages and c.messages[-1].role == "assistant":
                        c.messages.pop()
                    if not c.messages:
                        raise AppError(409, "nothing_to_regenerate", "There is no message to answer again.")
                    user_msg = c.messages[-1]
                else:
                    index = next((i for i, m in enumerate(c.messages)
                                  if m.id == message_id and m.role == "user"), None)
                    if index is None:
                        raise not_found("Message")
                    user_msg = c.messages[index]
                    user_msg.content = content or ""
                    user_msg.edited = True
                    del c.messages[index + 1:]
                    if index == 0 and c.title_source == "auto":
                        c.title_source = "none"

                if c.title_source == "none":
                    first = next(m for m in c.messages if m.role == "user")
                    c.title, c.title_source = derive_title(first.content), "auto"

                built = build_context(c.messages, system_prompt, self.settings.context_token_budget)
                assistant = Message(role="assistant", status="streaming", generation_id=gid,
                                    model=info.get("id"), context=built.info)
                c.messages.append(assistant)
                return user_msg, assistant, built

            conv, (user_msg, assistant, built) = await self.store.update_conversation(user.id, cid, mutate)

            async with self.r.pipeline(transaction=True) as pipe:
                pipe.hset(gen_meta(gid), mapping={"user_id": user.id, "conversation_id": cid,
                                                  "message_id": assistant.id})
                pipe.expire(gen_meta(gid), GEN_STREAM_TTL_S)
                pipe.xadd(JOBS_STREAM, {
                    "generation_id": gid,
                    "request_id": request_id_var.get() or "",
                    "created_ms": str(int(time.time() * 1000)),
                    "payload": json.dumps({
                        "messages": built.messages,
                        "max_completion_tokens": self.settings.max_completion_tokens,
                        "reasoning_effort": user.preferences.reasoning_effort,
                    }),
                }, maxlen=JOBS_MAXLEN, approximate=True)
                await pipe.execute()
        except Exception:
            await self.r.eval(RELEASE_LOCK, 1, lock, gid)
            raise

        log.info("generation queued", extra={"fields": {
            "generation_id": gid, "conversation_id": cid, "user_id": user.id, "mode": mode,
            "context_messages": built.info.included_messages, "context_omitted": built.info.omitted_messages,
            "context_tokens_est": built.info.estimated_tokens}})

        task = asyncio.create_task(self.supervise(user.id, cid, gid, assistant.id))
        self.active[gid] = task
        task.add_done_callback(lambda _: self.active.pop(gid, None))
        return StartResult(gid, conv, user_msg, assistant)

    # ---- Supervise -------------------------------------------------------------

    async def _append(self, gid: str, kind: str, data: dict) -> None:
        async with self.r.pipeline(transaction=False) as pipe:
            pipe.xadd(gen_stream(gid), {"type": kind, "data": json.dumps(data)})
            pipe.expire(gen_stream(gid), GEN_STREAM_TTL_S)
            await pipe.execute()

    async def _fail(self, gid: str, code: str, message: str) -> None:
        await self.r.set(cancel_key(gid), "1", ex=CANCEL_TTL_S)  # stop the worker if it's still going
        await self._append(gid, "error", {"code": code, "message": message, "retryable": True})

    async def supervise(self, uid: str, cid: str, gid: str, mid: str) -> None:
        s = self.settings
        state = Fold()
        last_id = "0-0"
        began = last_event = time.monotonic()
        failed = False
        try:
            while not state.terminal:
                now = time.monotonic()
                if not failed:
                    if not state.started and now - began > s.worker_pickup_timeout_s:
                        failed = True
                        await self._fail(gid, "worker_unavailable",
                                         "No assistant worker picked up the request. Please try again in a moment.")
                    elif state.started and now - last_event > s.stall_timeout_s:
                        failed = True
                        await self._fail(gid, "timeout", "The model stopped responding.")
                    elif now - began > s.generation_deadline_s:
                        failed = True
                        await self._fail(gid, "timeout", "The reply took too long and was stopped.")
                response = await self.r.xread({gen_stream(gid): last_id}, count=500, block=1000)
                for _stream, entries in response or []:
                    for entry_id, fields in entries:
                        last_id = entry_id
                        last_event = time.monotonic()
                        state.apply(fields)
            await self._finalize(uid, cid, gid, mid, state)
        except asyncio.CancelledError:
            raise  # shutdown: reconcile() repairs the message on next read
        except Exception:
            log.exception("supervisor failed", extra={"fields": {"generation_id": gid}})
        finally:
            await self.r.eval(RELEASE_LOCK, 1, conv_lock_key(cid), gid)

    async def _finalize(self, uid: str, cid: str, gid: str, mid: str, state: Fold) -> Message | None:
        def mutate(c: Conversation) -> Message | None:
            message = next((m for m in c.messages if m.id == mid), None)
            if message is None or message.status != "streaming":
                return message
            apply_fold(message, state)
            return message

        try:
            _, message = await self.store.update_conversation(uid, cid, mutate)
        except AppError:
            message = None  # conversation deleted mid-generation; nothing to save
        if message is not None:
            await self._append(gid, "final", {"message": message.model_dump()})
        log.info("generation finished", extra={"fields": {
            "generation_id": gid, "conversation_id": cid, "user_id": uid,
            "status": message.status if message else "discarded",
            "finish_reason": state.finish_reason, "error_code": state.error.code if state.error else None,
            "chars": len(state.content),
            "usage": state.usage.model_dump() if state.usage else None,
            "timing": state.timing.model_dump() if state.timing else None}})
        return message

    # ---- Relay -----------------------------------------------------------------

    async def owned_meta(self, uid: str, gid: str) -> dict:
        meta = await self.r.hgetall(gen_meta(gid))
        if not meta or meta.get("user_id") != uid:
            raise not_found("Generation")
        return meta

    async def relay(self, gid: str, after: str = "0-0") -> AsyncIterator[str]:
        """Yield SSE frames for gen:<id> starting after `after`, until `final`."""
        last_id = after or "0-0"
        began = time.monotonic()
        worker_done_at: float | None = None
        while True:
            response = await self.r.xread({gen_stream(gid): last_id}, count=500,
                                          block=2000 if worker_done_at else 15000)
            if not response:
                yield ": keepalive\n\n"
                now = time.monotonic()
                # The supervisor normally appends `final` within milliseconds of
                # done/error. If it doesn't, its process died; the client
                # refetches the conversation, which reconciles it.
                if worker_done_at and now - worker_done_at > 10:
                    return
                if now - began > self.settings.generation_deadline_s + 60:
                    return
                continue
            for _stream, entries in response:
                for entry_id, fields in entries:
                    last_id = entry_id
                    kind = fields.get("type", "")
                    yield sse(kind, json.loads(fields.get("data") or "{}"), entry_id)
                    if kind == "final":
                        return
                    if kind in TERMINAL_WORKER_EVENTS:
                        worker_done_at = time.monotonic()

    # ---- Cancel ----------------------------------------------------------------

    async def cancel(self, uid: str, gid: str) -> None:
        await self.owned_meta(uid, gid)
        await self.r.set(cancel_key(gid), "1", ex=CANCEL_TTL_S)
        first = await self.r.xrange(gen_stream(gid), count=1)
        if not first:
            # No worker has picked it up, so nobody else will report the
            # cancellation; finish it here so the user isn't left waiting.
            await self._append(gid, "done", {"finish_reason": "cancelled"})
        log.info("generation cancel requested", extra={"fields": {"generation_id": gid, "user_id": uid}})

    # ---- Reconcile -------------------------------------------------------------

    async def reconcile(self, uid: str, conv: Conversation) -> Conversation:
        """Repair `streaming` placeholders that no live supervisor will finish."""
        changed = False
        for message in conv.messages:
            gid = message.generation_id
            if message.status != "streaming" or not gid or gid in self.active:
                continue
            state = Fold()
            for _id, fields in await self.r.xrange(gen_stream(gid)):
                state.apply(fields)
            created = datetime.fromisoformat(message.created_at.replace("Z", "+00:00"))
            age = (datetime.now(UTC) - created).total_seconds()
            if state.terminal or age > self.settings.lock_ttl_s:
                await self._finalize(uid, conv.id, gid, message.id, state)
                await self.r.eval(RELEASE_LOCK, 1, conv_lock_key(conv.id), gid)
                changed = True
        return await self.store.get_conversation(uid, conv.id) if changed else conv

    async def shutdown(self) -> None:
        for task in list(self.active.values()):
            task.cancel()
        await asyncio.gather(*self.active.values(), return_exceptions=True)
