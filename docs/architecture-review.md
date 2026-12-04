# Architecture review

## Current architecture (verified)

```
React (Vite)  ──WebSocket──▶  FastAPI  ──XADD message_channel──▶  Redis  ◀──XREADGROUP──  Worker ──HTTP──▶ Groq
      ▲                          │  ◀──XREAD response_channel:<token>──┘                    │
      └──────── one JSON message ┘                     RedisJSON session doc ◀──────────────┘
```

| Layer | Implementation |
|---|---|
| Client | React 19, Vite 7, plain JS, one CSS file, WebSocket hook with reconnect |
| API | FastAPI: `POST /token`, `GET /refresh_token`, `WS /chat?token=` |
| Store | Redis 8 (RedisJSON document per session, 1 h TTL) |
| Queue | Redis Stream `message_channel`, consumer group `chat_workers` |
| Worker | asyncio loop, one message at a time, non-streaming httpx call to Groq |
| Auth | None. The session token in the URL is the only credential |
| Tests / CI / lint | None |

### Strengths to keep

- The **worker queue** decouples slow model calls from the API process, survives worker
  restarts (pending entries are re-read), and lets workers scale on their own.
- **Redis** is already deployed and provides JSON documents, streams and TTLs, which covers
  everything the product needs at this scale.
- Per-session reply streams already prevent cross-session leaks.

### Problems

1. **Streaming is impossible as wired**: the server waits for a single reply message.
2. **No identity or ownership**: a session token is both the Redis key and the credential,
   travels in a URL query string (where it lands in access logs), and is tied to one
   conversation.
3. **Persistence is split**: the worker writes both the user and assistant messages, so a
   message is not saved until a worker picks it up, and a late reply after a timeout is
   saved even though the user was told it failed.
4. **Duplicated code** between `server/` and `worker/` (Redis config, schemas, channels).
5. **No cancellation, no duplicate-submit protection, no rate limiting, no request tracing.**

## Target architecture (implemented in Phases 3–5)

```
                 HTTP + SSE (Authorization: Bearer)
React (TS) ─────────────────────────────────▶ FastAPI API ──────────────┐
   ▲  POST /api/conversations/{id}/messages    │ auth · ownership ·      │ XADD jobs
   │  ◀── text/event-stream (start/phase/      │ rate limit · context    ▼
   │       delta/done/error)                   │ builder · supervisor   Redis ◀── XREADGROUP ── Worker(s)
   │  POST /api/generations/{id}/cancel        │                         ▲   gen:<id> stream ◀─ XADD deltas ─┘
   │  GET  /api/generations/{id}/events        └── XREAD gen:<id> ───────┘                      │ streaming httpx
   └──────────────────────────────────────────────────────────────────────────────────────── Groq ◀┘
```

### Decisions

| Decision | Why |
|---|---|
| **Keep Redis and the worker queue** | Both work, and they suit the product. A SQL database would add an operational dependency without a requirement that Redis can't meet at this scale. AOF persistence and a volume are added in `docker-compose.yml` so data survives restarts. |
| **Replace the WebSocket with HTTP POST + Server-Sent Events** | Each generation becomes one request, which gives proper status codes (401/404/409/429) before streaming starts, `Authorization` headers (browsers can't set them on WebSockets), per-request tracing and rate limiting, and simple tests. Redis stream ids double as SSE event ids, so a client can **resume** a stream after a reload with `?after=`. Cancellation is an explicit `POST`, so a dropped connection doesn't silently kill a generation. |
| **The API owns persistence; the worker is stateless** | The API validates, checks ownership, saves the user message and an assistant placeholder (`status: "streaming"`) in one transaction, builds the prompt, and enqueues a job. The worker only runs the model and writes events to `gen:<id>`. A per-generation **supervisor** task in the API process reads that stream, enforces timeouts (no worker / stalled stream), and writes the final message state: `complete`, `cancelled`, `error` or `interrupted`. The two sides share no data model, only a small job/event contract documented in `server/src/jobs.py` and `worker/src/jobs.py`. |
| **Self-healing on read** | If an API process dies mid-generation, the placeholder stays `streaming`. Reading the conversation reconciles it from the `gen:<id>` stream (rebuilding the text if the worker finished) or marks it `interrupted` after the deadline. No message is left inconsistent indefinitely. |
| **Guest identity with a bearer access key** | Users get a random 256-bit access key, stored server-side only as a SHA-256 hash. Every conversation carries `user_id`, and any id that belongs to someone else returns 404. Password accounts, email verification and OAuth are left out on purpose. The key can be copied to open the same workspace on another device. |
| **One conversation lock** (`SET NX` holding the generation id) | Prevents concurrent generations in one conversation, which blocks duplicate submits and edit/regenerate races. It has a TTL, so a crashed process can't wedge a conversation. `client_message_id` makes retried POSTs idempotent. |
| **Context built on the server** | The system prompt, user custom instructions and history are selected against a token budget in `server/src/context.py`, so the worker never sees raw conversation storage. |
| **No RAG, vector DB, web search, agents or LLM-generated titles** | None has a product requirement yet. Each would spend the 1K requests/day budget or add infrastructure. They're listed in the roadmap with the conditions for adding them. |

### Redis key model

| Key | Type | Contents | TTL |
|---|---|---|---|
| `auth:<sha256(key)>` | string | user id | refreshed on use (90 days) |
| `user:<uid>` | JSON | name, preferences, created_at | 90 days, refreshed |
| `user:<uid>:convs` | ZSET | conversation ids by `updated_at` | 90 days, refreshed |
| `conv:<cid>` | JSON | owner, title, messages[] | 90 days, refreshed |
| `conv:<cid>:lock` | string | active generation id | generation deadline |
| `jobs` | stream | pending model jobs (consumer group `chat_workers`) | trimmed |
| `gen:<gid>` | stream | `started` / `phase` / `delta` / `done` / `error` events | 1 h |
| `gen:<gid>:cancel` | string | cancel flag | 10 min |
| `worker:<name>` | string | heartbeat | 15 s |
| `model:info` | JSON | model metadata fetched from the provider by the worker | 1 day |
| `rl:*` | string | fixed-window rate-limit counters | window |
