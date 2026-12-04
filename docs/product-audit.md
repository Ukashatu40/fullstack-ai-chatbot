# Product audit (Phase 1)

Audited on 2026-12-03 against branch `feature-branch` (HEAD `95ed2f5` plus uncommitted
work). Every statement below was verified by reading the source or by running a command,
unless it is marked **Proposed** or **Unknown**.

## What the product is today

A single-conversation chat demo:

1. The start screen asks for a name. `POST /token?name=…` creates a Redis JSON document
   keyed by a random UUID ("token") that expires after one hour without activity.
2. The client opens `ws://…/chat?token=…` and sends plain text.
3. The server pushes the text onto the Redis stream `message_channel`. A worker reads it
   through a consumer group, appends the user message to the session, sends the last 10
   messages to Groq (`openai/gpt-oss-20b`) **without streaming**, saves the reply, and
   writes it to `response_channel:<token>`.
4. The server waits up to 60 s for the reply and sends it over the socket as one message.

## Verified user-facing capabilities

| Capability | Status | Evidence |
|---|---|---|
| Start a chat with a name | Works | `client/src/StartScreen.jsx`, `server/src/routes/chat.py` |
| Send a message, get a reply | Works, whole reply at once | `worker/main.py`, `worker/src/model/llm.py` |
| Restore chat after reload | Works for 1 hour | `GET /refresh_token`, `client/src/App.jsx` |
| Reconnect on socket drop | Works, exponential backoff | `client/src/useChatSocket.js` |
| Several conversations / history list | **Missing** | one token = one conversation |
| Streaming | **Missing** | worker calls the API with no `stream` flag |
| Stop generation | **Missing** | |
| Regenerate / edit / copy | **Missing** | |
| Markdown, code highlighting | **Missing**: replies render as `white-space: pre-wrap` text; the system prompt even asks for "plain text" | `client/src/ChatScreen.jsx`, `worker/src/model/llm.py` |
| Rename / delete / search conversations | **Missing** | |
| Settings / theme toggle | **Missing**: theme follows the OS only | `client/src/styles.css` |
| Accounts / authentication | **Missing**: whoever holds the token can read and write the session | |
| Durable history | **Missing**: sessions expire after 1 h; Redis runs without a volume | `docker-compose.yml` |

## UX findings

- **Good foundations worth keeping**: labelled inputs, `role="status"`/`role="alert"` usage,
  visible focus rings, `prefers-reduced-motion`, 44 px targets, mobile breakpoint, honest
  connection status ("Connecting… / Online / Reconnecting…").
- The "Bot is typing…" indicator is shown while the request is queued, while the worker is
  idle, and while the model reasons. It does not describe what is actually happening.
- A timed-out request shows "the bot took too long", but the worker still saves its late
  answer to history, so the history and what the user saw disagree after a reload.
- Replies are capped by `MAX_TOKENS=1024`, and gpt-oss spends part of that budget on
  reasoning. A long answer can be cut off with no indication.
- The product has no identity ("Chatbot", a ✦ glyph) and no first-run guidance about
  what the assistant can and cannot do.
- There is no way to recover from an error other than retyping the message.

## Engineering findings

- **No tests, no lint or type-check configuration, no CI.** (`git ls-files` lists 8 tracked
  files; most of the app is untracked work in progress.)
- **Duplicated modules**: `server/src/redis/*` and `worker/src/redis/*` are copies, as are
  the two `schema/chat.py` files. Contract drift between them is likely.
- **Worker is sequential**: one slow model call blocks every other user's message on that
  worker.
- **Server holds a coroutine per request for up to 60 s** polling Redis, and timestamps use
  naive local time (`datetime.now()`).
- **Secrets**: `.env` files are git-ignored and were never committed (`git log --all -- '*.env'`
  is empty). The Groq key lives only in `worker/.env`. ✓
- **Redis**: version 8.12.0 with RDB snapshots on (`save 3600 1 300 100 60 10000`),
  `appendonly no`, and no Docker volume, so data is lost when the container is recreated.

## Conclusion

The repository is a sound tutorial skeleton (FastAPI, Redis Streams, a worker queue, React 19
with Vite 7). It is not yet a product. The core loop works, but streaming, multiple
conversations, durable history, ownership checks, response formatting and tests are all
missing. The plan in `implementation-roadmap.md` keeps the existing stack and adds those
capabilities, in that order.
