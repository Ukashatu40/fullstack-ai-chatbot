"""Persistence for users, access keys and conversations (RedisJSON).

Ownership is enforced here: every conversation read or write takes the caller's
user id and treats someone else's conversation exactly like a missing one.
Conversation documents are updated with optimistic transactions (WATCH/MULTI),
so concurrent writers can't lose each other's changes.
"""

import hashlib
import json
import secrets
import time
from collections.abc import Callable
from typing import TypeVar

from redis.asyncio import Redis
from redis.exceptions import WatchError

from .config import Settings
from .errors import AppError, not_found
from .jobs import CANCEL_TTL_S, cancel_key, gen_meta, gen_stream
from .schema import Conversation, ConversationSummary, User, now_iso

T = TypeVar("T")

ACCESS_KEY_PREFIX = "tsl_"


def hash_access_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _user_key(uid: str) -> str:
    return f"user:{uid}"


def _user_access_keys(uid: str) -> str:
    return f"user:{uid}:keys"


def _user_convs(uid: str) -> str:
    return f"user:{uid}:convs"


def _conv_key(cid: str) -> str:
    return f"conv:{cid}"


def conv_lock_key(cid: str) -> str:
    return f"conv:{cid}:lock"


def _auth_key(key_hash: str) -> str:
    return f"auth:{key_hash}"


def _now_ms() -> int:
    return int(time.time() * 1000)


def make_snippet(text: str, query: str, width: int = 90) -> str:
    """A short window of `text` around the first case-insensitive match."""
    index = text.lower().find(query.lower())
    if index < 0:
        return ""
    start = max(0, index - width // 3)
    end = min(len(text), start + width)
    snippet = " ".join(text[start:end].split())
    return ("…" if start > 0 else "") + snippet + ("…" if end < len(text) else "")


class Store:
    def __init__(self, redis: Redis, settings: Settings):
        self.r = redis
        self.ttl = settings.retention_s

    async def _json_get(self, key: str) -> dict | None:
        raw = await self.r.execute_command("JSON.GET", key)
        return json.loads(raw) if raw else None

    # ---- Users and access keys ---------------------------------------------

    async def create_user(self, name: str) -> tuple[User, str]:
        """Create a user and return it with its access key. Only the key's hash
        is stored, so the key itself can't be recovered from the database."""
        user = User(name=name)
        access_key = ACCESS_KEY_PREFIX + secrets.token_urlsafe(32)
        key_hash = hash_access_key(access_key)
        async with self.r.pipeline(transaction=True) as pipe:
            pipe.execute_command("JSON.SET", _user_key(user.id), "$", user.model_dump_json())
            pipe.expire(_user_key(user.id), self.ttl)
            pipe.set(_auth_key(key_hash), user.id, ex=self.ttl)
            pipe.sadd(_user_access_keys(user.id), key_hash)
            pipe.expire(_user_access_keys(user.id), self.ttl)
            await pipe.execute()
        return user, access_key

    async def user_for_access_key(self, access_key: str) -> User | None:
        if not access_key.startswith(ACCESS_KEY_PREFIX) or len(access_key) > 128:
            return None
        key_hash = hash_access_key(access_key)
        uid = await self.r.get(_auth_key(key_hash))
        if not uid:
            return None
        doc = await self._json_get(_user_key(uid))
        if doc is None:
            return None
        # Active users keep their data: slide every retention TTL forward.
        async with self.r.pipeline(transaction=False) as pipe:
            for key in (_auth_key(key_hash), _user_key(uid), _user_access_keys(uid), _user_convs(uid)):
                pipe.expire(key, self.ttl)
            await pipe.execute()
        return User.model_validate(doc)

    async def save_user(self, user: User) -> None:
        async with self.r.pipeline(transaction=True) as pipe:
            pipe.execute_command("JSON.SET", _user_key(user.id), "$", user.model_dump_json())
            pipe.expire(_user_key(user.id), self.ttl)
            await pipe.execute()

    async def delete_user(self, uid: str) -> None:
        """Delete the user, every access key, every conversation they own, the
        event streams of their generations (which hold reply text) and their
        rate-limit counters."""
        cids = await self.r.zrange(_user_convs(uid), 0, -1)
        key_hashes = await self.r.smembers(_user_access_keys(uid))
        keys = [_user_key(uid), _user_access_keys(uid), _user_convs(uid)]
        keys += [_conv_key(cid) for cid in cids]
        keys += [_auth_key(h) for h in key_hashes]
        keys += [k async for k in self.r.scan_iter(match=f"rl:gen:{uid}:*", count=100)]
        generations: list[tuple[str, bool]] = []
        for cid in cids:
            generations += self._generations(await self._json_get(_conv_key(cid)))
        await self._stop_and_delete(keys, generations)

    @staticmethod
    def _generations(doc: dict | None) -> list[tuple[str, bool]]:
        """(generation id, still streaming) for each reply in a conversation document."""
        return [(m["generation_id"], m.get("status") == "streaming")
                for m in (doc or {}).get("messages", []) if m.get("generation_id")]

    async def _stop_and_delete(self, keys: list[str], generations: list[tuple[str, bool]]) -> None:
        async with self.r.pipeline(transaction=True) as pipe:
            for gid, streaming in generations:
                if streaming:  # stop the worker, so it doesn't keep writing reply text
                    pipe.set(cancel_key(gid), "1", ex=CANCEL_TTL_S)
                keys += [gen_stream(gid), gen_meta(gid)]
            if keys:
                pipe.delete(*keys)
            await pipe.execute()

    # ---- Conversations -------------------------------------------------------

    async def create_conversation(self, uid: str) -> Conversation:
        conv = Conversation(user_id=uid)
        async with self.r.pipeline(transaction=True) as pipe:
            pipe.execute_command("JSON.SET", _conv_key(conv.id), "$", conv.model_dump_json())
            pipe.expire(_conv_key(conv.id), self.ttl)
            pipe.zadd(_user_convs(uid), {conv.id: _now_ms()})
            pipe.expire(_user_convs(uid), self.ttl)
            await pipe.execute()
        return conv

    async def get_conversation(self, uid: str, cid: str) -> Conversation:
        doc = await self._json_get(_conv_key(cid))
        if doc is None or doc.get("user_id") != uid:
            raise not_found()
        await self.r.expire(_conv_key(cid), self.ttl)
        return Conversation.model_validate(doc)

    async def update_conversation(self, uid: str, cid: str, mutate: Callable[[Conversation], T],
                                  *, touch: bool = True) -> tuple[Conversation, T]:
        """Read-modify-write one conversation atomically.

        `mutate` changes the conversation in place and may raise AppError to
        abort. It can run more than once if another writer gets in first, so it
        must not have side effects outside the conversation.
        """
        key = _conv_key(cid)
        async with self.r.pipeline(transaction=True) as pipe:
            for _ in range(20):
                try:
                    await pipe.watch(key)
                    raw = await pipe.execute_command("JSON.GET", key)
                    if not raw:
                        raise not_found()
                    conv = Conversation.model_validate_json(raw)
                    if conv.user_id != uid:
                        raise not_found()
                    result = mutate(conv)
                    if touch:
                        conv.updated_at = now_iso()
                    pipe.multi()
                    pipe.execute_command("JSON.SET", key, "$", conv.model_dump_json())
                    pipe.expire(key, self.ttl)
                    if touch:
                        pipe.zadd(_user_convs(uid), {cid: _now_ms()})
                    await pipe.execute()
                    return conv, result
                except WatchError:
                    await pipe.reset()
                    continue
        raise AppError(409, "conflict", "The conversation is busy. Please try again.", retryable=True)

    async def delete_conversation(self, uid: str, cid: str) -> None:
        doc = await self._json_get(_conv_key(cid))
        if doc is None or doc.get("user_id") != uid:
            raise not_found()
        await self.r.zrem(_user_convs(uid), cid)
        await self._stop_and_delete([_conv_key(cid)], self._generations(doc))

    async def list_conversations(self, uid: str, query: str | None = None,
                                 limit: int = 100) -> list[ConversationSummary]:
        """Most recently active first. With `query`, matches titles and message
        text (case-insensitive) across the newest 300 conversations."""
        query = (query or "").strip()
        cids = await self.r.zrevrange(_user_convs(uid), 0, (300 if query else limit) - 1)
        if not cids:
            return []

        summaries: list[ConversationSummary] = []
        expired: list[str] = []

        if not query:
            async with self.r.pipeline(transaction=False) as pipe:
                for cid in cids:
                    pipe.execute_command("JSON.GET", _conv_key(cid), "$.user_id", "$.title",
                                         "$.created_at", "$.updated_at")
                    pipe.execute_command("JSON.ARRLEN", _conv_key(cid), "$.messages")
                results = await pipe.execute(raise_on_error=False)
            for i, cid in enumerate(cids):
                raw, lengths = results[2 * i], results[2 * i + 1]
                if not raw or isinstance(raw, Exception):
                    expired.append(cid)
                    continue
                fields = {path: values[0] for path, values in json.loads(raw).items() if values}
                if fields.get("$.user_id") != uid:
                    continue
                summaries.append(ConversationSummary(
                    id=cid, title=fields["$.title"], created_at=fields["$.created_at"],
                    updated_at=fields["$.updated_at"],
                    message_count=(lengths[0] if isinstance(lengths, list) and lengths else 0) or 0))
        else:
            async with self.r.pipeline(transaction=False) as pipe:
                for cid in cids:
                    pipe.execute_command("JSON.GET", _conv_key(cid))
                results = await pipe.execute(raise_on_error=False)
            needle = query.lower()
            for cid, raw in zip(cids, results, strict=True):
                if not raw or isinstance(raw, Exception):
                    expired.append(cid)
                    continue
                conv = Conversation.model_validate_json(raw)
                if conv.user_id != uid:
                    continue
                snippet = None
                if needle not in conv.title.lower():
                    match = next((m for m in conv.messages if needle in m.content.lower()), None)
                    if match is None:
                        continue
                    snippet = make_snippet(match.content, query)
                summaries.append(ConversationSummary(
                    id=conv.id, title=conv.title, created_at=conv.created_at,
                    updated_at=conv.updated_at, message_count=len(conv.messages), snippet=snippet))
                if len(summaries) >= limit:
                    break

        if expired:
            await self.r.zrem(_user_convs(uid), *expired)
        return summaries
