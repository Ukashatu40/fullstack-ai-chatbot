# Final report

Date: 2026-12-03. Scope: turning the original tutorial chatbot (FastAPI +
WebSocket + Redis + worker + React) into **Tessel**, a production-oriented
assistant built around `openai/gpt-oss-20b` on Groq.

Everything stated as measured or verified below was run in this pass. Where
something was not measured, the report says so.

---

## 1. Features implemented

**Conversations**
- Private guest workspaces. There are no passwords: a random access key is
  shown in Settings and can be pasted into another browser.
- Conversation history grouped by date (Today, Yesterday, Previous 7 days,
  Previous 30 days, Older).
- Search over titles and message text, with snippets.
- Rename inline, delete with confirmation, delete the whole workspace, and
  export a conversation to Markdown.
- Titles come from the first message (no extra model call) and can be
  renamed.

**Chat**
- Streaming replies over Server-Sent Events, with truthful progress states:
  "Sending…", "Waiting for the model…", "Waiting for an available worker…"
  after 5 s, "Reasoning…", then the text with a caret, and "Stopping…".
- Stop with the button or Esc. A stopped reply keeps its partial text and is
  labelled as stopped.
- Regenerate, edit and resend (with a warning that later messages will be
  replaced), and retry on failure.
- Copy a message, a reply or a code block.
- Markdown with GFM tables, lists and syntax-highlighted code. Links are
  safe, and images are never loaded.
- A per-reply "details" panel showing the provider's measured token usage,
  time to first token, total time, queue wait, context size and finish
  reason.
- A context-boundary marker shows where the model's view of the conversation
  begins when older messages are left out.
- Streams resume after a dropped connection or a page reload. They replay
  from the last event id, and a reply still in progress on reload continues
  live.
- Notices for errors, rate limits (with the retry delay), being offline, and
  a length-limited reply.

**Composer**
- Auto-resizes. Enter sends and Shift+Enter adds a new line, with IME-safe
  handling.
- Counts down near the character limit and blocks sending when over it.
- Gives the text back if the server refuses the message.

**Settings**
- Theme: system, dark or light.
- Response depth (the provider's `reasoning_effort`).
- Display name and custom instructions (up to 1,000 characters).
- Model details from the provider's own metadata.
- Keyboard shortcuts, the access key, sign out and delete workspace.

**Layout and accessibility**
- Collapsible sidebar on desktop, drawer with a scrim on mobile.
- Shortcuts ⌘/Ctrl+K (search) and ⌘/Ctrl+Shift+O (new chat), with
  platform-aware labels.
- Skip link, screen-reader announcements when a reply starts, stops or
  fails, visible focus everywhere, and support for reduced motion.

Deliberately not built: file upload, web search, tools or RAG, model
summaries and real accounts. The reasons are in
`docs/implementation-roadmap.md`, Phase 5.

## 2. Architecture and important decisions

See `docs/architecture-review.md` for the diagrams and the Redis key model.

- **HTTP POST + SSE replaced the WebSocket.** Each send is a normal request
  that can be validated, authenticated, rate-limited and logged with a
  request id. The response streams events. Reconnecting is a plain
  `GET /api/generations/{id}/events?after=<id>`.
- **The API owns persistence and the worker is stateless.** The API builds
  the context and appends a job to the `jobs` Redis Stream (consumer group
  `chat_workers`). Workers write events to `gen:<id>`. The API's supervisor
  folds those events into the stored message.
  - Only one component writes conversations, so there are no races between
    API and worker.
  - Workers scale horizontally.
- **Failure handling is explicit.**
  - The supervisor enforces three timeouts:
    - Pickup (no worker took the job)
    - Stall (no events)
    - Deadline (the total time limit)
  - `reconcile()` repairs a message left "streaming" by a crashed process
    the next time its conversation is read.
  - Jobs are acknowledged when picked up (at most once), so a crash produces
    a visible "interrupted" error, never a duplicated reply.
- **Concurrency and duplicates.**
  - A per-conversation lock (`SET NX` with a TTL, released by
    compare-and-delete) allows one generation at a time.
  - A `client_message_id` makes a retried send resume the existing
    generation instead of starting a second one.
- **Context selection by token budget, not message count.** The newest
  messages that fit 4,000 estimated tokens are sent, always starting on a
  user turn. Failed and empty replies are excluded. What was included is
  recorded on every reply and shown in the UI.
- **Redis as the only datastore**, as in the original. Conversations are
  RedisJSON documents updated with `WATCH`/`MULTI`. Data expires after 90
  days without activity, and AOF persistence is enabled in compose.

## 3. AI model and provider details verified

Verified against the provider's API with the project's key. The full table,
with sources, is in `docs/ai-model-capability-review.md`.

| Property | Verified value |
|---|---|
| Provider / model | Groq, OpenAI-compatible API, `openai/gpt-oss-20b` |
| Context window / max output | 131,072 / 65,536 tokens |
| Modalities | Text in, text out |
| Provider-listed features | tools, json_mode, structured_outputs, reasoning |
| Streaming | Reasoning in `delta.reasoning`, answer in `delta.content`, usage in the final chunk |
| Rate limits for this key | 8,000 tokens/minute, 1,000 requests/day, 200,000 tokens/day (the daily token limit is only reported in a 429 body, not in headers) |
| How TPM is charged | Tokens actually used. `max_completion_tokens` is not reserved (measured) |

Not established: the training cutoff (not exposed by the API) and latency
under load. Parameter counts come only from the model card, not from
measurement.

## 4. Model limitations and how the product handles them

| Limitation | Handling |
|---|---|
| 8K tokens/minute is the binding constraint, not the 131K window | The context budget is 4,000 tokens and the output cap 3,000. Older messages are trimmed and the boundary is shown. Both values are configurable. |
| No internet, files or tools | The system prompt and the welcome text say so. The UI has no fake search or file indicators. |
| Knowledge cutoff unknown; the model does not hedge on recent facts | Measured: `honest-recent` failed in all 8 complete low-effort runs across four prompts. Two different recency rules did not help (see the eval doc). The UI disclaimer says "Tessel can be wrong. Check important facts." |
| Vague answers about pasted text; silent self-correction | Fixed by two evaluated prompt rules in round 2: `ctx-notes-missing` 1/4 → 4/4, `mt-pushback-accept` 0/4 → 3/4, with no caving when the user is wrong (4/4). See the eval doc's round 2 section. |
| Small model; misses tight length limits | Measured: 2–7 words over a 30-word limit (`sum-one-sentence`), and 22–32 items for "a short checklist". Prompt rules did not fix it. Medium response depth did, at 2.4× the output tokens, so it is a user setting, not the default. Regenerate and edit make correcting it cheap. |
| Reasoning tokens use the output budget | "Response depth" defaults to low. An empty, length-limited reply gets an explicit message suggesting a lower depth. |
| Provider errors and rate limits | Errors are typed (auth, model unavailable, rate limited with the retry-after, too large, timeout, interrupted) and shown in plain words. One retry happens, and only before the first token. |

## 5. Security improvements

The original had no authentication: anyone with a token string could read
any chat.

- **Access keys.**
  - Each key has 256 bits of randomness and is stored only as SHA-256.
  - It is sent as a Bearer header. No cookies are used, so CSRF does not
    apply.
  - Every conversation lookup checks ownership, and a failed check returns
    404, so other users' ids are not revealed.
- **Validation and limits.**
  - Pydantic models with size limits on every input.
  - Rate limits for messages per minute and per day per user, and for
    session creation per hour per IP. Responses include `Retry-After`.
  - nginx caps request bodies at 64 KB.
- **XSS.**
  - Model output is rendered with no raw HTML and with URL schemes
    filtered.
  - Links get `rel="noopener noreferrer nofollow"`. Images are never
    loaded, which stops data leaking through image URLs.
  - Production nginx sends a strict CSP: `script-src 'self'`, no inline
    scripts, `connect-src 'self'` and `frame-ancestors 'none'`.
- **API hardening.** CORS is limited to the configured origins and methods.
  The API also sends security headers (`X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`) and disables the
  docs outside development.
- **Secrets and logs.**
  - The provider key exists only in the worker's environment, never in the
    client, logs or docs.
  - Logs are structured JSON with request ids and contain no message text.
    Verified: the Docker run's logs held no message text and no keys.
- **Prompt injection is not claimed solved.** Custom instructions are fenced
  in a `<user_preferences>` block (a closing tag inside them is stripped).
  The real protection is that model output has no privileges: no tools, and
  output is rendered as untrusted.
- **Containers.** The Python images run as a non-root user, and
  `.dockerignore` keeps `.env` files out of images.

## 6. Test results

Run on 2026-12-03 from a clean state:

| Suite | Command | Result |
|---|---|---|
| Server (pytest, real Redis, fake worker) | `cd server && env/bin/pytest -q` | **48 passed** |
| Worker (pytest, mocked HTTP, real Redis) | `cd worker && env/bin/pytest -q` | **21 passed** |
| Python lint | `server/env/bin/ruff check server worker evals` | **All checks passed** |
| Client typecheck | `npm run typecheck` | **0 errors** |
| Client lint | `npm run lint` | **0 problems** |
| Client unit/component (Vitest) | `npm test` | **28 passed** (5 files) |
| Client production build | `npm run build` | **Built**, no warnings |
| End-to-end (Playwright, full stack, mock provider) | `npm run test:e2e` | **7 passed** (desktop + mobile) |
| Docker stack | `docker compose --profile app up --build` (mock provider) | Built and ran. Browser flow passed with no console or CSP errors |

How the 10 required scenarios are covered (plus extras):

| # | Scenario | Covered by |
|---|---|---|
| 1 | Create a conversation | server `test_api`, e2e "send, stream, persist…" |
| 2 | Send a message | server `test_generation`, e2e |
| 3 | Stream the response | server SSE tests, worker runner tests, e2e |
| 4 | Persist the completed response | server tests, e2e (reload) |
| 5–6 | Return to the conversation; history restored | e2e reload, server get-conversation tests |
| 7 | Regenerate | server regenerate tests, e2e "stop… and regenerate" |
| 8 | Stop | server cancel tests (before and after pickup), worker cancel test, e2e (button and Esc) |
| 9 | Provider error | worker error-mapping tests, server failure tests, e2e "provider failure… retried" |
| 10 | Cannot access another user's conversation | server isolation tests (404), e2e "another workspace…" |
| extra | Edit and resend, rename, search, delete with confirmation, mobile drawer, idempotent resend, orphan reconciliation, Markdown XSS safety | e2e + server + Vitest |

The browser was also checked by hand with Playwright screenshots:
- Viewports: 375 px and 1280 px, in dark and light themes.
- Screens: onboarding, welcome, chat with code, streaming, stopped,
  settings and the mobile drawer.
- Keyboard: a focus walk across the chat screen and the shortcuts.

Defects found this way and fixed:
- The whole page scrolled instead of the message list.
- A 202 response with no body was parsed as JSON and showed a false error
  banner after Stop.
- The caret rendered on its own line.
- The mobile welcome screen opened scrolled to the bottom.
- Keyboard hints appeared on touch devices.
- The search focus ring was weak.

Model-quality evals are separate because they call the real model. See
section 7 and `docs/ai-evaluation-strategy.md`.

## 7. Performance observations (measured)

From the eval runs: 74 real requests per variant through Groq, streaming,
`reasoning_effort: low`, measured from this machine.

| Metric | baseline | v1 |
|---|---|---|
| Time to first token, median / p90 | 0.50 s / 0.63 s | 0.48 s / 0.68 s |
| Total time, median / max | 0.53 s / 1.04 s | 0.51 s / 1.63 s |
| Checks passed | 68/74 | 70/74 |

- The latency difference between variants is noise. The longer system
  prompt did not make replies measurably slower.
- Round 2 (33 focused cases × 2 seeds): time to first token, median / p90,
  was 0.30–0.36 s / 0.52–0.57 s for every prompt variant at low effort, and
  0.46 s / 0.88 s at medium effort. Details are in
  `docs/ai-evaluation-strategy.md`.
- Token estimate ÷ provider prompt tokens: median 1.07 for the v1
  variant, so the context budget is slightly conservative, as intended.
- Client bundle (production build, gzip): app code 18 kB, React 69 kB,
  Markdown 53 kB, highlight.js 52 kB, CSS 6.5 kB. Vendor chunks are split
  so they stay cached across releases.
- Streaming: the worker batches deltas every 30 ms, and the client renders
  at most once per animation frame. In the Docker run, nginx forwarded
  events live with buffering off.
- Not measured: behaviour under concurrent load, Redis memory at scale, and
  latency on other networks or tiers. No figures are claimed for these.

## 8. Known limitations

- **Guest keys only.** A lost key means a lost workspace, with no recovery.
  The key is in `localStorage`, so an XSS bug would expose it. The CSP and
  the no-raw-HTML rendering reduce that risk but do not remove it. An
  HttpOnly-cookie session would need CSRF protection and real accounts.
- **Throughput on the free tier.** With 8K tokens/minute, a long
  conversation sustains roughly 1–2 turns per minute. The 200K tokens/day
  limit caps a full-context chat at about 45 turns a day across all users,
  and eval runs spend the same quota. These figures are derived from the
  limits, not load-tested.
- **Older context is dropped, not summarized.** Beyond about 4,000 tokens,
  the model no longer sees early messages. The UI shows where that boundary
  is.
- **Model behaviour.** No hedging on recent facts, misses on strict length
  limits, and occasionally an invented answer when the source text has
  dropped out of context (all measured; see the eval doc).
- **At-most-once jobs.** If a worker crashes mid-reply, the reply ends as
  "interrupted" and the user must retry. It is never re-run automatically.
- **Search** scans the user's 300 most recently active conversations in the
  API process. That is fine for a personal workspace, but it is not a
  full-text index, and older conversations are not searched.
- **Single Redis.** No replication or off-site backups. AOF only protects
  against restarts.
- **Fixed-window rate limits** allow short bursts at window edges.
- **Small evals.** 68 cases × 2 seeds, with deterministic checks only. Good
  for regressions, too small to separate effects of 1–2 cases. The round 2
  prompt rules have not yet been re-run against the 35 round 1 cases,
  because the daily token limit was reached.

## 9. Remaining production-readiness tasks

The production-readiness audit (`production-readiness-audit.md`) found and
fixed ten issues, and ranks what is still open. Its verdict: not ready for
a public launch. The list below is the general backlog.

1. TLS termination in front of nginx, and HSTS.
2. Real accounts (email or OAuth) with session cookies and CSRF tokens, if
   the product needs recovery or multiple devices without copying keys.
3. Managed Redis with replication and scheduled backups, plus memory
   alerts.
4. Metrics and alerting. Logs are structured but nothing aggregates them
   yet. Track generation outcomes, time to first token, queue wait, 429s
   from the provider, and worker heartbeats.
5. A CI pipeline running the commands in section 6, including e2e. None is
   configured in this repo.
6. A secret manager for `GROQ_API_KEY` instead of env files, and key
   rotation.
7. A load test against the mock provider, to size worker concurrency and
   API instances.
8. Abuse handling: a global model-token budget and per-IP message limits,
   and moderation if the app is public. (Per-IP workspace limits can no
   longer be bypassed with a forged `X-Forwarded-For` behind the bundled
   nginx. Behind another proxy, configure nginx `realip`.)
9. A privacy notice that matches the retention (90 days) and logging
   behaviour.
10. Larger evals (more seeds, a hand-graded helpfulness set, a
    prompt-injection set) before changing the prompt again.
11. Old-format keys from the original app in Redis db 0 expire on their own
    (1-hour TTL). No migration is needed.

## 10. Exact commands

### Local development

```bash
# Redis (repo root)
docker compose up -d redis

# API: http://127.0.0.1:3500
cd server
python3 -m venv env
env/bin/pip install -r requirements-dev.txt
cp .env.example .env
env/bin/python main.py

# Worker (new terminal)
cd worker
python3 -m venv env
env/bin/pip install -r requirements-dev.txt
cp .env.example .env              # set GROQ_API_KEY
env/bin/python main.py            # or: LLM_PROVIDER=mock env/bin/python main.py

# Client: http://localhost:5173 (new terminal)
cd client
npm install
npm run dev
```

### Verification

```bash
(cd server && env/bin/pytest -q)
(cd worker && env/bin/pytest -q)
server/env/bin/ruff check server worker evals
cd client
npm run typecheck && npm run lint && npm test && npm run build
npx playwright install chromium   # first time only
npm run test:e2e
```

### Evals (real model, uses the provider quota)

```bash
# use a separate key if you can: evals spend the app's daily token quota
GROQ_API_KEY=... server/env/bin/python evals/run_eval.py run --variant current --seeds 7 11
server/env/bin/python evals/run_eval.py compare evals/results/v1-20261203T151224Z.json evals/results/current-<ts>.json
```

### Deployment (Docker Compose)

```bash
export GROQ_API_KEY=...                         # or a git-ignored root .env
docker compose --profile app up -d --build      # http://localhost:8080
docker compose --profile app logs -f api worker
docker compose --profile app up -d --scale worker=3   # more workers
docker compose --profile app down               # keeps the redis-data volume
```

For a host other than localhost:
- Put a TLS proxy in front of port 8080.
- Set `CORS_ORIGINS` if the client is served from another origin.
- Set `FORWARDED_ALLOW_IPS` to the proxy's address.
