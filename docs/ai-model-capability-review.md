# AI model capability review

## Verified facts

The facts below were verified on 2026-12-03, either by calling the provider's API with the
project's own key or by reading the code. No secrets are included.

| Property | Value | Source |
|---|---|---|
| Provider | Groq, OpenAI-compatible Chat Completions API | `worker/.env` (`GROQ_MODEL_URL`), code |
| Model id | `openai/gpt-oss-20b` | `worker/.env` (`GROQ_MODEL`) |
| Context window | 131,072 tokens | `GET /openai/v1/models/openai/gpt-oss-20b` → `context_window` |
| Max output | 65,536 tokens | same response → `max_completion_tokens` |
| Modalities | text in, text out | same response → `input_modalities`, `output_modalities` |
| Provider-listed features | `tools`, `json_mode`, `structured_outputs`, `reasoning` | same response → `supported_features` |
| Provider-listed sampling params | `temperature`, `top_p`, `stop`, `seed`, `max_tokens` | same response |
| Streaming | Supported (SSE `chat.completion.chunk`) | live streamed request |
| Reasoning output | Streamed separately in `delta.reasoning` (`channel: "analysis"`); answer text in `delta.content` | live streamed request |
| Usage reporting | Final chunk carries `usage` / `x_groq.usage` with `prompt_tokens`, `completion_tokens`, `completion_tokens_details.reasoning_tokens`, `queue_time`, `total_time` | live streamed request |
| Rate limits **for this key** | 8,000 tokens/minute, 1,000 requests/day | `x-ratelimit-limit-tokens`, `x-ratelimit-limit-requests` response headers |
| Daily token limit **for this key** | 200,000 tokens/day | The body of a 429 response during the eval runs ("tokens per day (TPD): Limit 200000"). It is **not** reported in the rate-limit headers |
| How TPM is charged | Actual tokens used; `max_completion_tokens` is not reserved up front | four requests with `max_completion_tokens` 50 → 9,000, comparing `x-ratelimit-remaining-tokens` |
| Prompt overhead | A 6-word user message with no system prompt counted as 78 prompt tokens | live request `usage.prompt_tokens` |
| Model card | https://openai.com/index/gpt-oss-model-card | `model_card` field from the provider |

The model card describes gpt-oss-20b as a mixture-of-experts model with about 21B total and
about 3.6B active parameters per token, released under Apache 2.0. That comes from the
model card, not from measurements made here.

## Unknown or not established

- **Training data cutoff**: not exposed by the API. The assistant must not claim recent
  knowledge. The system prompt tells it to say when something may be out of date, but the
  evals show the model usually ignores that (`honest-recent`, 0/2 in both prompt variants;
  see `ai-evaluation-strategy.md`).
- **Groq's exact tokenizer accounting for rate limits**: not documented in the response.
  The app estimates tokens from characters and records the real `prompt_tokens` from each
  response, so the estimate can be checked (see `ai-evaluation-strategy.md`).
- **Latency**: this depends on Groq's load and the network. The app measures time to first
  token and total time per response and stores them on each message. No figure is quoted
  here that was not measured.
- **How the daily token window refills**: not documented in the response. Treat 200K/day as
  the budget for everything that uses the key, the live app and eval runs together.
- **Rate limits on other tiers**: the 8K TPM / 1K RPD / 200K TPD figures apply to the key in
  `worker/.env` today. Paid tiers differ, so the limits are configurable.

## What this means for the product

| Decision | Reasoning |
|---|---|
| **Context budget ≈ 4,000 input tokens, not 131K** | The TPM limit, not the context window, is the binding constraint: a request with a 10K-token history would exceed the whole minute's budget on its own. **Measured:** Groq charges the tokens actually used, not the requested `max_completion_tokens` (requests asking for 6,000, 7,900 and 9,000 output tokens each reduced `x-ratelimit-remaining-tokens` by about 100 and were accepted). Every turn re-sends its history, so the input budget sets how many turns per minute a long conversation can sustain: at 4,000 input tokens plus a typical reply, roughly 1–2 turns a minute on this tier. Both budgets are env-configurable (`CONTEXT_TOKEN_BUDGET`, `MAX_COMPLETION_TOKENS`). |
| **Trim older messages and tell the user** | Old messages are dropped newest-first to fit the budget, and the UI marks where the assistant's view of the conversation begins. No summarisation for now: it would cost an extra request per turn against a 1K/day request limit, and it would not be measured yet. |
| **The daily token limit sets the app's capacity** | At 200,000 tokens/day, a single-turn exchange (≈ 500 prompt + 60–160 output tokens measured in the evals) allows a few hundred replies a day, and a long chat at the full 4,000-token context about 45 turns a day. That is lower than the 1,000 requests/day suggests. This is derived from the limit, not load-tested. Eval runs spend the same quota (about 70K tokens for the full set at 2 seeds), so they should use a separate key. |
| **Reasoning effort exposed as "Response depth"** | `reasoning_effort` (low/medium/high) is a real, supported parameter. Low is the default: in round 2, medium used 2.4× the output tokens (median 157 vs 66) and raised the first-token p90 from 0.52 s to 0.88 s, for 56/66 vs 55/66 on the focused eval set. Medium did fix both length-constrained cases, so it remains a user choice. |
| **Reasoning text is not shown** | The UI shows a truthful "Reasoning…" state while `delta.reasoning` chunks arrive, but not their content. The final answer stands on its own. |
| **No tools, web search, files or vision in the UI** | The provider lists tool support, but the app implements no tools. The model has no internet access and accepts text only. The system prompt and the UI both say so. |
| **Markdown output** | The old prompt asked for plain text. The new client renders GitHub-flavoured Markdown safely, so the prompt now asks for Markdown where it helps. |
| **Sampling left at provider defaults** | OpenAI's guidance for gpt-oss is temperature 1.0 and top_p 1.0. There is no measured reason to change them. |
| **Retry only before the first token** | A 429, 5xx or the known transient `tool_use_failed` 400 is retried once, and only before any text has reached the user, so a retry can never duplicate output. |
| **Conversation titles derived from the first message** | Generating titles with the model would cost one request per conversation against the 1K/day limit. A deterministic title is free, instant and editable. |
