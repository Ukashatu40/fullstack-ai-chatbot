# Implementation roadmap

Status key: ✅ done in this pass · 🟡 partial · ⏭ deferred (with reason).
This file is kept current; the final report (`docs/final-report.md`) summarises results.

## Phase 1: Audit and architecture ✅
- Product, architecture and model-capability audits (`docs/`).
- Provider facts verified against Groq's API using the project's key.

## Phase 2: Product design and interface ✅
- New identity ("Tessel"), dark-first design tokens with a light theme, system theme option.
- Sidebar: new chat, search, date-grouped history, rename, delete with confirmation,
  collapsible on desktop, drawer on mobile.
- Welcome state with capability-accurate suggested prompts and the verified model name.
- Message list: Markdown (GFM tables and lists), syntax-highlighted code with copy, safe
  links, copy / regenerate / edit actions, an honest status line ("Waiting for a worker…",
  "Reasoning…", streaming caret), a context-boundary marker, and scroll management with
  "Jump to latest".
- Composer: auto-resize, Enter / Shift+Enter, character limit, stop button, disabled and
  error states.
- Settings: profile name, theme, response depth (reasoning effort), custom instructions,
  model details, access key, delete all data.

## Phase 3: Model integration and response quality ✅
- Streaming provider client with typed errors, a timeout, pre-first-token retry and
  cancellation (closing the upstream request).
- Concise system prompt (`server/src/prompts.py`) checked against a baseline with the eval suite
  (`docs/ai-evaluation-strategy.md`). A stronger recency instruction was measured, did not help,
  and was reverted.
- Token-budgeted history selection, with the boundary recorded on every reply.
- Usage and timing (TTFT, total) recorded from the provider's own numbers.
- Response-quality round 2: 31 new cases from the app's real tasks, six variants compared
  (shorter prompt, targeted rules, a worked example, medium reasoning effort, a note when
  context is dropped). Two rules were adopted on evidence (answer from supplied text, own
  mistakes without caving). The rest were rejected or left unproven. **Open:** re-run the
  35 round 1 cases with the new rules once the daily token quota allows.

## Phase 4: Backend reliability, persistence and security ✅
- Bearer access keys (hashed at rest), ownership checks returning 404, per-user and per-IP
  rate limits, request ids, structured JSON logs without message content, normalised
  errors, a conversation lock plus idempotency keys, the supervisor and reconciliation,
  and Redis AOF with a volume.
- Deployment: Dockerfiles for the API, worker and client (nginx with a strict CSP and an SSE-safe
  `/api` proxy), and `docker compose --profile app`. Verified end to end with the mock provider.

## Phase 5: Conversation features 🟡
- ✅ History, search (title and content), rename, delete, Markdown export, regenerate,
  edit-and-resend, custom instructions.
- ⏭ **File upload / document Q&A**: the model takes text only, and doing this properly
  needs parsing, size limits and prompt-injection handling. It would also take most of an
  8K TPM budget. Revisit on a higher tier.
- ⏭ **Web search / tools / RAG**: no retrieval backend, and every tool round-trip costs
  another request. Revisit with a concrete use case and a paid tier.
- ⏭ **Model-written summaries of old history**: an extra request per long conversation.
  Add only if the evals show context loss hurting answers.
- ⏭ **Password / OAuth accounts**: guest keys meet the isolation requirement. Real accounts
  need email verification and recovery flows.

## Phase 6: Testing, performance, production readiness ✅
- Backend (44 tests): pytest against real Redis (db 15) with a fake worker that follows the
  job contract: auth, isolation, validation, streaming, persistence, cancellation, provider
  errors, idempotency, reconciliation.
- Worker (19 tests): provider parsing and error mapping, retry rules, cancellation, event
  batching, the job contract shared with the server.
- Client (28 tests): Vitest + Testing Library: Markdown safety, composer, SSE parser, chat
  reducer, date grouping, export.
- E2E (7 tests): Playwright against the full stack with `LLM_PROVIDER=mock`, desktop and
  mobile viewports.
- Performance: deltas batched every 30 ms in the worker and once per animation frame in the
  client; vendor code split into cacheable chunks (app code 18 kB gzip).
- Eval suite (`evals/`) against the real model, comparing the baseline and new prompts.
- Remaining production tasks are listed in `docs/final-report.md`.
