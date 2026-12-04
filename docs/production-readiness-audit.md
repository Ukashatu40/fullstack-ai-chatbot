# Production-readiness audit (2026-12-03)

An independent pass over the implemented system: backend, security,
reliability, QA and deployment. Every finding below was reproduced against
running code before it was fixed, and every fix was re-verified the same way.

## Verdict

**Not ready for a public launch.** The core path is sound and well
tested: message → model → streaming → persistence → retrieval, user
isolation, validation, cancellation and failure handling. It is suitable
for a private or small-group deployment behind TLS. Section 4 lists the
blockers for anything larger. The most serious one is capacity: on the
current provider key, one user can use up the whole app's daily model quota.

## 1. How it was tested

| Method | What | Result |
|---|---|---|
| Code review | Every file on the request path: auth, routes, store, generation lifecycle, worker, provider client, nginx, Dockerfiles, Compose | Findings in section 2 |
| Black-box probes | 75 HTTP checks against an isolated API (Redis db 14, mock provider), plus a second API with **no worker**: auth, validation, path-id abuse, cross-user access on every endpoint, streaming, persistence, idempotent retry, concurrency, cancel, resume, provider failures, deletion, rate limits, headers, CORS | **75/75** on the final code; no unhandled errors in either log |
| Docker stack | Built and ran the production images (`docker compose --profile app`, separate project, mock provider) through nginx | Streaming arrives incrementally (400 events over 16.7 s, not buffered); 70 KB body → 413; CSP and security headers present; docs disabled; logs contain no message text |
| Browser | Playwright e2e (7 flows, desktop + mobile); UI checker on the production build at 375/768/1280 px; a signed-in keyboard-only check at 1280/820/390 px | 7/7; no overflow, console or CSP errors, or unnamed controls; every control ≥ 24×24 px; composer reachable by Tab; Enter sends, Esc stops; live region present |
| Automated suites | Server, worker, client unit tests; typecheck; lint; production build | See section 5 |
| Dependencies | `npm audit --omit=dev`; git history scanned for keys | 0 npm vulnerabilities; no key or `.env` file ever committed |

The real model was not called: the provider's daily token quota was used up
by the response-quality round earlier the same day. Every provider failure
mode was exercised through the mock provider and mocked HTTP responses.

## 2. Issues found and fixed

| # | Severity | Issue | Evidence | Fix | Regression check |
|---|---|---|---|---|---|
| 1 | **High** (abuse, cost) | **Client IP spoofable in the Docker deployment.** nginx appended to the client's `X-Forwarded-For`, and uvicorn (trusting `*`) takes the first entry. Any client could pick its own IP, bypass the per-IP workspace limit, and so get unlimited per-user message quotas | Through nginx with the old config: 25 forged IPs → **25 workspaces, 0 limited** | nginx sets `X-Forwarded-For $remote_addr` (it is the edge) | Same test, fixed config: 20 created, then 429 |
| 2 | **High** (availability) | **Worker died on any Redis error other than a dropped connection.** A missing consumer group (Redis restarted without data, or flushed), `READONLY` during failover, or `OOM` crashed the process. Every reply then failed after the 20 s pickup timeout | Flushed Redis under a running worker → process exited with `NOGROUP` | The consumer recreates a vanished group; other Redis errors are logged and retried; the heartbeat loop can no longer die | `test_consumer_recreates_a_vanished_group`; live flush under a running worker: survived and kept serving |
| 3 | **High** (privacy) | **Deleted data survived deletion.** "Delete conversation" and "Delete workspace" left the per-generation event streams, which hold the streamed reply text, for up to 1 hour, plus the user's rate-limit counters. This contradicted the product's promise | Probe found `gen:<id>` streams and `rl:gen:<uid>:*` keys after `DELETE /api/me` | Deletion also removes generation streams and metadata and the user's counters, and stops in-flight generations first | Two tightened tests: nothing keyed by the user or their generation ids survives |
| 4 | **High** (deployment) | **The API couldn't start with authenticated Redis in the documented form.** `.env.example` documents `REDIS_URL=host:port` with `REDIS_USER`/`REDIS_PASSWORD`, but the API passed the bare `host:port` to the client, which rejects it | `ValueError: Redis URL must specify one of the following schemes` | Settings build the URL with the credentials | `test_redis_url_accepts_host_port_with_credentials` |
| 5 | Medium (deployment) | **Passwords containing `/` corrupted the Redis URL** (server and worker): `quote()` left `/` unescaped | Found by the test for #4 | `quote(..., safe="")` | Same test (password `p@ss/word`) |
| 6 | **High** (availability) | **Redeploying the API took the site down.** nginx resolved `api` once at startup, so a recreated API container on a new IP got **502s until nginx was restarted** | nginx error log: upstream `172.29.0.4`, API actually at `172.29.0.3` | Resolve through Docker's DNS per request (`resolver 127.0.0.11 valid=10s`, variable `proxy_pass`) | Forced the API onto a new IP (`.3` → `.4`) without touching nginx: the full flow passed |
| 7 | Medium (performance, abuse) | **`/api/meta` scanned the whole Redis keyspace.** It needs no auth, has no rate limit, and every open tab calls it every 30 s; cost grew with total data | Code review | Workers record heartbeats in one sorted set; the count is a single `ZCOUNT` | `test_meta_counts_only_workers_with_a_recent_heartbeat`; live: 1 online → 0 after worker shutdown |
| 8 | Medium (supply chain) | **Unpinned Python dependencies** (`fastapi>=0.110` …): every image build installed whatever was newest, not what the tests ran against | `requirements.txt` | Direct dependencies pinned to the tested versions | Images rebuilt; `pip freeze` in the container matches the pins; Docker flow passed |
| 9 | Low (UX) | **Long provider waits shown in raw seconds.** A daily-limit 429 would read "Try again in 3412 seconds" | Code review, after hitting the daily limit in evals | "Try again in 57 minutes" | `test_long_rate_limit_waits_are_readable` |
| 10 | Low (ops) | **No API health check in Compose;** nginx started without waiting for the API | `docker-compose.yml` | API healthcheck; `web` waits for `service_healthy` | Compose reported `api healthy` on every run |

## 3. Implemented and verified

| Area | Implemented | Tested |
|---|---|---|
| User-data isolation | Every conversation read and write checks ownership; another user's id gets the same 404 as a missing one; generation streams and cancel check the owner | Probes: B gets 404 on GET, PATCH, DELETE, send, regenerate, edit, resume and cancel for A's ids; B's list and search exclude A; server and e2e tests |
| Auth | Random 256-bit guest key, stored only as a SHA-256 hash; bearer header (no cookies, so no CSRF) | Missing, wrong-scheme, garbage, unknown and 10 KB tokens → 401 |
| Secrets | Keys only in git-ignored `.env`; none in history; provider key only in the worker; no secrets or message text in logs | History scan; Docker log grep |
| API validation | Pydantic bodies with length limits; configurable message limit; strict id patterns; odd path ids → 404, never 500; one JSON error shape with a request id | 20+ validation probes; path ids with `:lock`, `*` and 5,000 characters |
| Rate limiting | Per user: 12 messages/min, 500/day. Per IP: 20 workspaces/hour, now spoof-proof behind nginx. `Retry-After` on every 429 | Probes: the 13th message → 429; workspace limit hit; Docker spoof test |
| Streaming | Worker → Redis stream → API → SSE; resumable by event id; keepalives; nginx buffering off | Probes; Docker incremental-delivery test; e2e reload/restore |
| Cancellation | Before pickup (ends at once) and mid-stream (partial text kept); the worker closes the upstream request | Probes on both; worker cancel test; e2e Stop (button and Esc) |
| Concurrency | One generation per conversation (lock with owner-checked release); optimistic transactions on conversation writes; idempotent retry by `client_message_id` | Probes: 409 on a second send; duplicate POST resumes without duplicating |
| Database integrity | Message and reply placeholder saved atomically; reconcile repairs replies orphaned by a dead API process; deleting mid-generation discards the reply cleanly | Server reconcile tests; delete-mid-stream probe (no resurrection, no traceback) |
| Provider failures | Typed errors (auth, unavailable, rate limit, too large, timeout, interrupted, empty, midstream); one retry, only before the first token; failed replies kept out of later context | Mock markers for each; mocked-HTTP error-mapping tests |
| Worker loss | Pickup, stall and deadline timeouts; honest "no worker" message; presence shown in the UI | No-worker API: fails cleanly within the timeout; heartbeat drops to 0 on shutdown |
| Frontend | Responsive layout, keyboard flow, focus rings, live region, reduced motion, CSP-compatible | Section 1 |
| Deployment | Non-root images, strict CSP, body limit, health checks, AOF persistence, graceful worker shutdown (40 s grace) | Docker runs above |

## 4. Outstanding

**Blockers for a public launch:**

1. **Model capacity and fairness.** This key's tier allows 200,000 tokens a
   day, about 300 short replies for the *whole app*, but one user may send
   500 messages a day. One user can starve everyone, and there is no global
   budget or per-IP message limit. Needed: a paid tier sized to the expected
   load, a global daily token budget enforced at `start()`, and a per-user
   limit that fits inside it.
2. **TLS and HSTS.** The stack serves plain HTTP on 127.0.0.1:8080. It must
   sit behind a TLS terminator. If that proxy is not nginx itself, configure
   `realip` so finding #1 stays fixed.
3. **Accounts.** Guest keys only: no recovery, and the key lives in
   `localStorage`, readable by any XSS. The CSP and Markdown rendering
   without raw HTML reduce that risk; they don't remove it.
4. **Redis operations.** Single instance, no password inside the Compose
   network, no replication, no off-site backups (AOF only covers restarts).
5. **No CI.** Every result here was produced by hand. Nothing stops a
   regression from merging.
6. **No monitoring or alerting.** Structured logs only: no metrics for
   generation outcomes, time to first token, queue wait, provider 429s or
   worker presence, and no alerts.

**Should fix soon:**

- **Unbounded conversation length.** A conversation document grows without
  limit, and every turn reads and writes the whole document. Search loads up
  to 300 full conversations per query.
- **`PATCH /api/me` is read-modify-write without a transaction.** Two
  concurrent preference updates can lose one.
- **Locks after a crash.** If an API process dies mid-generation, that
  conversation stays locked for up to 210 s (deadline + 30 s), then
  self-heals.
- **Deploys are not zero-downtime.** For up to 10 s after an API redeploy,
  nginx's DNS cache can still return 502s, and there is no rolling-deploy
  setup.
- **Deploy the API and worker together.** Worker presence moved to a new
  Redis key, so a new API with an old worker shows "0 workers online" until
  the worker is updated.
- **Transitive Python dependencies are not locked**; only direct ones are
  pinned. `pip-audit` was not run, as it isn't installed and adding it needs
  approval.
- **Small residue on mid-generation deletion.** If a workspace is deleted
  while a reply is streaming, the worker's last flush (≤ 30 ms of text) can
  recreate that generation's stream, which then expires within an hour.

**Not verified in this audit:**

- Real-provider behaviour today (quota used up), and the round 1 eval
  regression run for the two new prompt rules (see
  `ai-evaluation-strategy.md`).
- Load: no concurrency or soak test.
- Screen readers: only automated checks (names, target size, focus,
  keyboard flow, live region). No VoiceOver or NVDA pass, no axe audit, and
  colour contrast was not measured.
- Browsers other than Chromium.

## 5. Final test results

| Suite | Command | Result |
|---|---|---|
| Server | `cd server && env/bin/pytest -q` | 48 passed |
| Worker | `cd worker && env/bin/pytest -q` | 21 passed |
| Python lint | `server/env/bin/ruff check server worker evals` | All checks passed |
| Client typecheck / lint | `npm run typecheck`, `npm run lint` | Clean |
| Client unit | `npm test` | 28 passed |
| Client build | `npm run build` | Built; app chunk 18.7 kB gzip |
| End-to-end | `npm run test:e2e` | 7 passed |
| Black-box probes | scratch script (not committed) against an isolated stack | 75/75 |
| Docker | production images through nginx, mock provider | Flow, streaming, headers, limits and redeploy all passed |
