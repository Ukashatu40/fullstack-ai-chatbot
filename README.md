# Tessel: a full-stack AI chat assistant

Tessel is a chat assistant built with FastAPI, Redis, a Python worker and React.
It uses `openai/gpt-oss-20b` on Groq by default. Any OpenAI-compatible chat
completions API works.

It is built to be honest about a small model. It shows which model is
answering and what it can and cannot do, records measured usage and timing on
every reply, and makes no claims of browsing, file reading or memory that it
does not have.

```
React client ──HTTP + SSE──▶ FastAPI API ──XADD jobs──▶ Redis ◀──XREADGROUP── Worker ──▶ LLM provider
                                  │  (owns persistence)      ▲   gen:<id> event streams   │
                                  └───────── reads events ───┘◀───────── XADD ────────────┘
```

- **API** (`server/`): sessions, conversations, validation, rate limits,
  context selection and persistence. It streams replies to the browser as
  Server-Sent Events and supervises each generation through pickup, stall
  and deadline timeouts.
- **Worker** (`worker/`): stateless. It takes jobs from a Redis Stream,
  calls the model with timeouts, retries (before the first token only) and
  cancellation, and writes events back.
- **Client** (`client/`): React 19 + TypeScript + Vite. It provides a
  date-grouped history with search, rename, delete and export; streaming
  Markdown with highlighted code; stop, regenerate, edit-and-resend and
  retry; and light/dark themes with a mobile drawer.

Design notes and decisions are in `docs/`:

| Document | Contents |
|---|---|
| `product-audit.md` | What the original app did, and its gaps |
| `architecture-review.md` | Old and new architecture, Redis key model, decisions |
| `ai-model-capability-review.md` | Verified facts about the model and the provider limits |
| `ai-evaluation-strategy.md` | Eval dataset, measured baseline-vs-current results |
| `implementation-roadmap.md` | What was built, and what was deferred and why |
| `production-readiness-audit.md` | Final audit: issues found and fixed, what is verified, what blocks a public launch |
| `final-report.md` | Summary, verification results, known limitations |

## Run locally

Requirements: Docker (for Redis), Python 3.11+, Node 20+.

```bash
# 1. Redis 8 (includes RedisJSON). Data persists in a Docker volume.
docker compose up -d redis

# 2. API on http://127.0.0.1:3500
cd server
python3 -m venv env && env/bin/pip install -r requirements-dev.txt
cp .env.example .env
env/bin/python main.py

# 3. Worker (new terminal). Put your key in worker/.env, never in code.
cd worker
python3 -m venv env && env/bin/pip install -r requirements-dev.txt
cp .env.example .env            # set GROQ_API_KEY
env/bin/python main.py

# 4. Client on http://localhost:5173 (new terminal). /api is proxied to :3500.
cd client
npm install
npm run dev
```

No API key? Start the worker with `LLM_PROVIDER=mock env/bin/python main.py`.
It returns canned test replies, and the UI labels it "Mock model (testing
only)". The mock understands markers such as `[mock:slow]`, `[mock:error]`
and `[mock:ratelimit]` for trying the stop and error states by hand.

## Tests and checks

Run each command from its own directory.

```bash
# server/ and worker/: they use real Redis (server db 15, worker db 13) and never call the model
env/bin/pytest -q

# repo root: Python lint
server/env/bin/ruff check server worker evals

# client/
npm run typecheck
npm run lint
npm test                # Vitest unit and component tests
npm run build
npx playwright install chromium   # once
npm run test:e2e        # full stack on ports 3610/5180, Redis db 12, mock provider
```

Model-quality evals call the real model and are run by hand. See
`docs/ai-evaluation-strategy.md`:

```bash
server/env/bin/python evals/run_eval.py run --variant current --seeds 7 11
```

## Deploy with Docker

```bash
export GROQ_API_KEY=...          # or put it in a root .env file (git-ignored)
docker compose --profile app up -d --build
# open http://localhost:8080
```

This runs Redis (AOF persistence on a volume), the API, the worker and nginx.
nginx serves the built client with a strict Content-Security-Policy and
proxies `/api` with buffering off, so streaming works. To scale, run more
worker replicas: jobs are shared through a consumer group.

Before exposing it to the internet, put TLS in front of port 8080, set
`CORS_ORIGINS` to your real origin if the client is hosted elsewhere, and
narrow `FORWARDED_ALLOW_IPS` to your proxy. See the production checklist in
`docs/final-report.md`.

## Deploy for free (Render + Redis Cloud)

`render.yaml` deploys the whole app as one free Render web service, with a
free Redis Cloud database. Step-by-step setup, limits and caveats:
[`docs/deploy-render.md`](docs/deploy-render.md).

## Configuration

Server (`server/.env.example`): `REDIS_URL`, `CORS_ORIGINS`, `APP_ENV`, plus
optional limits (`MAX_MESSAGE_CHARS`, `CONTEXT_TOKEN_BUDGET`,
`MAX_COMPLETION_TOKENS`, `RATE_LIMIT_*`, `RETENTION_DAYS`, …).

Worker (`worker/.env.example`): `REDIS_URL`, `GROQ_API_KEY`, `GROQ_MODEL`,
`GROQ_MODEL_URL`, `LLM_PROVIDER`, `WORKER_CONCURRENCY`.

The defaults are sized for Groq's free tier on this model, which allows
8,000 tokens per minute, 1,000 requests per day and 200,000 tokens per day.
The daily token limit is the one you will hit first, and model-quality eval
runs spend the same quota (use a separate key for them; see
`docs/ai-evaluation-strategy.md`).

## Privacy

Each browser gets a private workspace identified by a random access key.
The key is stored only as a hash on the server. Conversations expire after
90 days without activity, and "Delete workspace" in Settings removes
everything at once. Logs record request metadata only, never message text.
