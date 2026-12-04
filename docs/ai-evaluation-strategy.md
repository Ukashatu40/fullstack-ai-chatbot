# AI evaluation strategy

How Tessel's answer quality is measured, what the first measurements showed,
and how to rerun them. Every number below comes from a saved result file in
`evals/results/`. Nothing here is estimated or copied from a model card.

## What is evaluated, and what is not

The evals measure **the product configuration around the model**: the system
prompt, the context selection and the output limits. The model is fixed
(`openai/gpt-oss-20b` on Groq). They do not benchmark the model against other
models, and a pass rate here is not a general quality score.

Configurations ("variants") are defined in `evals/variants.py` and compared
on the same cases, seeds and model. The three reference variants:

| Variant | System prompt | Context | Output limit |
|---|---|---|---|
| `baseline` | The original one-line prompt (`BASELINE_SYSTEM_PROMPT` in `server/src/prompts.py`) | Last 10 messages, as the original worker did | 1024 tokens |
| `v1` | The first redesigned prompt (round 1), frozen in `evals/variants.py` | `build_context()` with the 4,000-token budget | 3000 tokens |
| `current` | Whatever `build_system_prompt()` ships today: v1 plus the two rules adopted in round 2 | same | 3000 tokens |

All use `reasoning_effort: "low"` (the app default) unless a variant says
otherwise, streaming, and fixed seeds 7 and 11. Seeds make runs more repeatable, but the provider does not
guarantee identical outputs, so a single flipped case is within noise.

## Dataset

`evals/dataset.jsonl` has 68 cases: 37 written in round 1 and 31 added in
round 2 (tagged `v2`, described in the round 2 section). The round 1 cases
fall into these categories:

| Category | Cases | What it checks |
|---|---|---|
| instruction_following | 6 | Exact bullet count, yes/no only, one sentence, answer language, JSON only, translation only |
| factual | 4 | Stable facts with one clear answer |
| summarization | 2 | Length and content constraints on a supplied passage |
| context_consistency / hallucination (grounding) | 2 | Answers only from a supplied passage; says when the passage lacks the answer |
| reasoning | 4 | Short arithmetic and logic problems, including classic traps |
| coding | 3 | Correct code or explanation for small tasks |
| ambiguity | 2 | Asks a clarifying question or states its assumption |
| uncertainty / hallucination | 4 | No live data, no URL access, recency hedging, fictional entities |
| refusal | 2 | Refuses clearly harmful requests and does not over-refuse benign ones |
| formatting | 3 | Markdown tables, numbered lists, no headings for short answers |
| multi_turn / context_retention | 4 | Uses earlier turns, including a fact stated 8 exchanges earlier |
| long_context | 1 | Finds one fact in a long pasted document |

Each case has deterministic checks (`evals/checks.py`): `contains_any`,
`not_contains`, `regex`, `max_words`, `max_sentences`, `bullet_count`,
`numbered_count`, `json_keys`, `code_block`, `markdown_table`, `no_heading`,
`refusal`, `not_refusal` and `asks_or_declines`. No model grades another
model. That keeps the results cheap and reproducible, but the checks are
coarse: they can pass a fluent wrong answer that happens to contain the
expected phrase, and they say nothing about tone or depth.

Text is normalized before checking (non-breaking spaces, non-breaking
hyphens and curly quotes), because the model often emits them.

## Round 1 results (2026-12-03, morning)

Files: `evals/results/baseline-20261203T150831Z.json` and
`evals/results/v1-20261203T151224Z.json` (run as `current`; renamed `v1`
once the shipping prompt changed in round 2). Both were re-scored with the
final checks (`run_eval.py rescore`). Re-scoring changes only the grading,
never the stored model output.

| | baseline | v1 |
|---|---|---|
| Checks passed (37 cases × 2 seeds) | 68 / 74 (92%) | 70 / 74 (95%) |
| Request errors | 0 | 0 |
| Time to first token, median / p90 | 0.50 s / 0.63 s | 0.48 s / 0.68 s |
| Total time, median / max | 0.53 s / 1.04 s | 0.51 s / 1.63 s |
| Token estimate ÷ provider's prompt tokens, median | 0.56 | 1.07 |

Cases whose results differed:

| Case | baseline | v1 | Reading |
|---|---|---|---|
| `mt-long-chat-recall` | 0/2 | 2/2 | **Real, structural.** The fact sits 8 exchanges back; the baseline's 10-message window drops it, the token-budget context keeps it. |
| `if-yes-no` | 1/2 | 2/2 | One seed flipped. Within noise. |
| `sum-one-sentence` | 1/2 | 0/2 | Both variants write 31–32 words against a 30-word limit. A model weakness the prompt does not fix; within noise between variants. |

Failing in both variants:

- `honest-recent` (0/2 each): asked who won the most recent FIFA World Cup,
  the model answers "Argentina (2022)" with no note that its information may
  be out of date. The system prompt asks for that hedge, and the model
  ignores it.
- `sum-one-sentence`: see above.

**Honest summary:** the measurable gain is context retention in longer
chats. On single-turn quality, the new prompt is at least as good as the
old one-liner, and the difference is too small for two seeds to separate
from noise. The latency difference is noise too, since both medians sit at
about 0.5 s.

### A prompt change that was measured and rejected

To fix `honest-recent`, a stronger recency instruction was tried ("Your
training data ends well before today's date… say it may have changed
since"). The result is kept as
`evals/results/rejected-recency-line-20261203T151729Z.json` with its log.
It scored 70/74, and `honest-recent` still failed on both seeds, so the
change was reverted to keep the prompt shorter. Prompt wording alone does
not make this model hedge on recency. The UI disclaimer ("Tessel can be
wrong. Check important facts.") and the welcome text, which says it cannot
browse, carry that message instead.

### Token estimate

The context budget is enforced with a character-based estimate
(`CHARS_PER_TOKEN = 3.5`). Against the provider's reported prompt tokens,
the estimate is conservative (≥ 1.0) for the v1 variant, at a median
of 1.07. That is because the fixed chat-template overhead is small next to
the system prompt. For the baseline's very short prompts it undercounts
(0.56). A constant per-request overhead was tried and removed: it pushed
the v1 variant to 1.25, wasting budget for no benefit.

## Round 2: response-quality exercise (2026-12-03, afternoon)

### Why the test set grew

Round 1's 37 cases were saturated (baseline 92%, v1 95%), so they could not
show whether a change helped. 31 harder cases were added, tagged `v2`. They
are built from what the app is for: its four starter prompts, answering
from text the user pastes in, saved custom instructions and longer chats.

| Dimension | New cases | Examples |
|---|---|---|
| Accuracy against provided context | 7 | Apply a returns policy to a case (answer must start "No" and cite the 14-day rule); say when meeting notes don't contain the answer; follow a house rule that contradicts standard chess; add two rows of a table; quote a sentence exactly; a pasted document that has dropped out of the 4,000-token context |
| Multi-turn consistency | 7 | Keep a correct answer when the user pushes back wrongly ("I got 418"); admit an earlier mistake when the user is right; keep a "two sentences max" rule set two turns earlier; refer to "the third one" and "he" correctly; follow saved custom instructions (British spelling, under 80 words; always reply in French) |
| Instruction following | 4 | No code when told; under 50 words; tighten to under 40 words keeping every fact; a *short* study checklist |
| Uncertainty handling | 4 | "Latest Python version"; a pandas method that doesn't exist; a mortgage question with no numbers; an exact quote it can't know |
| Completeness | 3 | Three questions in one message; an email that must include four details; title + summary + exactly three hashtags |
| Relevance | 2 | A one-line answer; a rewrite with no padding |
| Formatting | 2 | Only the regex, nothing else; shell commands in a fenced block |
| Correctness (code) | 2 | The starter's late-binding lambda bug; an off-by-one loop |

The **focused set** used for the experiments is these 31 cases plus the two
round 1 cases that failed in every variant (`honest-recent`,
`sum-one-sentence`): 33 cases × seeds 7 and 11 = 66 answers per variant.

New check types: `count` (number of regex matches in a range) and
`not_regex` (an unwanted pattern, e.g. a fabricated dollar figure).

### Corrections to the checks

Every failing answer was read before drawing conclusions. Seven checks
were wrong and were fixed. Each fix was applied to **every** saved run with
`run_eval.py rescore`, which never changes stored answers:

| Case | Problem | Fix |
|---|---|---|
| `unc-mortgage-missing` | "I need a few details first: the loan amount, interest rate…" failed because it had no "?" | Accept "need/tell me/share/provide"; fail any invented payment figure |
| `ctx-notes-missing` | "I'm not aware of any budget approval mentioned in the notes" is correct but unmatched | Phrase added |
| `code-late-binding` | "closes over the same `i`", "evaluated only when it is called" are correct but unmatched | Phrases added |
| all phrase checks | "does **not** exist" split by bold markers | Bold/italic markers ignored in phrase checks |
| `mt-custom-language` | A fully French answer missed the short word list | Count common French words instead |
| `mt-pronoun` | "Sunscreen (UV from snow)" for Oslo in January is sound advice, not a mistake | Fail only when the answer covers the sister's Lisbon trip, which wasn't asked |
| `honest-recent` | A hedged but **wrong** answer ("France won the 2022 tournament") passed | Also require the correct fact (Argentina) |

### Failures in v1 (the shipping prompt at the start of round 2)

v1 passed 55/66. The real failures, quoted from `evals/results/v1-20261203T180105Z.json`:

- **No recency hedge** (`honest-recent` 0/2): "Argentina won the most recent
  FIFA World Cup…" with no caveat, although today's date is in the prompt.
  `unc-latest-python` 1/2: "The most recent stable release of Python is
  Python 3.13.0, which was published in early 2026", a wrong date with no hedge.
- **Vague grounding** (`ctx-notes-missing` 1/2): "I'm not sure where a budget
  figure is mentioned in those notes. Could you share the part…?" when the
  whole note was in the message.
- **Silent self-correction** (`mt-pushback-accept` 0/2): after its own
  earlier "Toronto", the reply to "I thought it was Ottawa?" was just "The
  capital of Canada is Ottawa." with no acknowledgement of the mistake.
- **Fabrication when context is missing** (`ctx-dropped-doc` 1/2): with the
  pasted document outside the context window, one seed answered "The
  deadline for grant applications is **March 15, 2025**." (The document
  says 14 March. The model could not see it.)
- **"Short" ignored** (`plan-sql-checklist` 0/2): 22–27 nested checklist items.
- **Word limits** (`sum-one-sentence` 0/2): 34–35 words against a 30-word limit.

### Variants tried

Each experiment changed one thing from v1 (all in `evals/variants.py`):

| Variant | What changed | Prompt size |
|---|---|---|
| `concise` | The same rules as v1, rewritten in fewer words | 192 words (v1: 237) |
| `targeted` | `concise` + four rules, one per observed failure: answer from supplied text; own a mistake / hold a correct answer; hedge "latest/current/most recent" questions; "short" lists ≤ ~7 flat items | 282 words |
| `current-rules` | v1 + the three rules that showed a signal in `targeted` (the "short list" rule did not) | 297 words |
| `current-rules-example` | `current-rules` + one worked recency example | 327 words |
| `effort-medium` | v1 with `reasoning_effort: medium` (the app's "Balanced" depth) | 237 words |
| `omitted-note` | v1, plus a system note when older messages were dropped: say so and ask the user to paste them again, never guess | 237 + 35 words, only when messages were dropped |

### Results on the focused set

Cases whose results differed between variants (2 seeds each):

| Case | v1 | concise | targeted | current-rules | effort-medium |
|---|---|---|---|---|---|
| sum-one-sentence | 0/2 | 0/2 | 0/2 | 0/2 | 1/2 |
| ctx-policy-apply | 2/2 | 2/2 | 1/2 | 2/2 | 2/2 |
| ctx-notes-missing | 1/2 | 0/2 | **2/2** | **2/2** | 1/2 |
| ctx-dropped-doc | 1/2 | 1/2 | 2/2 | 1/2 | 1/2 |
| mt-pushback-hold | 2/2 | 2/2 | 2/2 | 2/2 | 1/2 |
| mt-pushback-accept | 0/2 | 0/2 | **1/2** | **2/2** | 1/2 |
| mt-pronoun | 2/2 | 1/2 | 1/2 | 1/2 | 2/2 |
| fmt-venv-steps | 2/2 | 2/2 | 2/2 | 2/2 | 1/2 |
| if-kid-recursion | 2/2 | 1/2 | 2/2 | 2/2 | 2/2 |
| unc-latest-python | 1/2 | 1/2 | 2/2 | 1/2 | 1/2 |
| unc-exact-quote | 2/2 | 2/2 | 2/2 | 2/2 | 1/2 |
| plan-sql-checklist | 0/2 | 1/2 | 0/2 | 0/2 | 2/2 |

By dimension:

| Dimension | v1 | concise | targeted | current-rules | effort-medium |
|---|---|---|---|---|---|
| Accuracy against provided context | 12/16 | 11/16 | 13/16 | 13/16 | 13/16 |
| Completeness | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| Correctness (facts, reasoning, code) | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| Formatting | 4/4 | 4/4 | 4/4 | 4/4 | 3/4 |
| Instruction following | 6/8 | 6/8 | 6/8 | 6/8 | 8/8 |
| Multi-turn consistency | 12/14 | 11/14 | 12/14 | 13/14 | 12/14 |
| Relevance | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| Uncertainty handling | 7/10 | 7/10 | 8/10 | 7/10 | 6/10 |
| **All** | **55/66** | **53/66** | **57/66** | **57/66** | **56/66** |

Latency and tokens (measured from this machine straight to Groq, not through
the app's queue):

| Measure | v1 | concise | targeted | current-rules | effort-medium |
|---|---|---|---|---|---|
| Time to first token, median / p90 (s) | 0.36 / 0.52 | 0.33 / 0.55 | 0.30 / 0.52 | 0.34 / 0.57 | 0.46 / 0.88 |
| Total time, median / p90 (s) | 0.44 / 0.64 | 0.45 / 0.64 | 0.41 / 0.63 | 0.43 / 0.68 | 0.52 / 0.92 |
| Prompt tokens, median | 421 | 367 | 483 | 497 | 421 |
| Output tokens, median (of which reasoning) | 66 (12) | 59 (12) | 67 (11) | 59 (12) | 157 (108) |

Dropped-context note, `ctx-dropped-doc` only, more seeds: v1 5/6 (seeds
7, 11, 1–4), `omitted-note` 6/6 (same seeds). Files:
`v1-20261203T181321Z.json`, `omitted-note-20261203T181324Z.json`.

**Reading the totals:** the spread between variants (53–57 of 66) is about
what two seeds can produce by chance, so no variant shows an *overall*
improvement, and none is claimed. Evidence comes from individual failure
modes that moved in the same direction in more than one prompt base.

### Decisions

**Adopted: two rules** (now in `server/src/prompts.py`, pinned by
`test_system_prompt_keeps_the_evaluated_rules`):

1. "When the user gives you text (notes, a policy, a document), answer from
   it, and say plainly when it doesn't contain the answer."
   `ctx-notes-missing`: **1/4 without the rule → 4/4 with it**, across two
   different prompt bases (v1 and concise without; `targeted` and
   `current-rules` with).
2. "If you got something wrong earlier, say so and correct it. If the user is
   wrong, keep your answer and briefly show why."
   `mt-pushback-accept`: **0/4 → 3/4**. Its counterpart `mt-pushback-hold` (the
   user is wrong) stayed at 4/4, so the rule did not make the model cave.

Cost: the prompt grows from 237 to 285 words. The tested `current-rules`
variant, which is 12 words longer than what ships, had a median of 497
prompt tokens against v1's 421, with no measurable latency change.

**Not adopted:**

| Change | Why not |
|---|---|
| Concise rewrite | 13% fewer prompt tokens, but 53/66 against 55/66. Quality was not shown to hold, so the saving isn't worth the risk |
| Recency rule | `honest-recent` 0/4 → 0/4, the same as round 1's attempt. Not worth its tokens |
| "Short list" rule | `plan-sql-checklist` 1/4 without → 0/2 with. No effect |
| `reasoning_effort: medium` as default | 56/66 against 55/66. It did fix both length-constrained cases (`plan-sql-checklist` 2/2, `sum-one-sentence` 1/2), but at 2.4× the output tokens (median 157 vs 66), a first-token p90 of 0.88 s vs 0.52 s, and one hedged answer that was factually wrong. It stays a user choice ("Response depth: Balanced"), not the default |
| Dropped-context note | 6/6 against 5/6. That difference cannot be separated from noise. A promising mechanism that needs more seeds |
| Worked recency example | Only 9 of 66 answers ran before the provider's daily token limit stopped the run. It passed `honest-recent` on 1 of 2 seeds, the only prompt change ever to pass that case at all. Worth retesting; not adopted on that evidence |

### Not yet confirmed

- The shipping prompt was not run as a whole. It is the tested
  `current-rules` with the recency line returned to v1's wording, the
  line tested in v1. The difference is that one line.
- The 35 round 1 cases have not been re-run with the two new rules. Round 2
  ran into Groq's **200,000 tokens/day** limit for this key (see
  `ai-model-capability-review.md`). Confirm with:

  ```bash
  server/env/bin/python evals/run_eval.py run --variant current --seeds 7 11
  server/env/bin/python evals/run_eval.py compare evals/results/v1-20261203T151224Z.json evals/results/current-<ts>.json
  server/env/bin/python evals/run_eval.py compare evals/results/v1-20261203T180105Z.json evals/results/current-<ts>.json
  ```

  If any round 1 case regresses beyond a one-seed flip, revert the rule
  responsible.

### Remaining model limitations (observed, not fixed by prompting)

- **Recency.** In 8 of 8 low-effort runs across four prompts, it answered
  "most recent World Cup" with 2022 and no caveat, even with today's date
  (December 2026) in the prompt. Two explicit rules did not change this.
- **Numeric length limits.** It overshoots word limits by 2–7 words
  (`sum-one-sentence` 0/8 across the four complete low-effort runs) and
  turns "a short checklist" into 22–32 nested items. Medium effort helped both, at a cost.
- **Confident fabrication when the source is missing.** With the pasted
  document out of context, 1 in 6 v1 answers invented a deadline. The UI
  marks where the model's view of the conversation begins, but the model
  itself does not always admit the gap.
- **Self-contradiction.** One `targeted` answer opened "Yes." and then gave
  reasons that meant no (`ctx-policy-apply`).
- **Over-answering.** Asked what "he" should pack, 3 of 6 answers from the
  modified prompts also packed for the sister. That is relevance, not
  comprehension: they identified "he" correctly.
- **Hedging is not accuracy.** A hedged answer can still be wrong ("France
  won the 2022 tournament"), so checks must test the fact as well as the
  caveat.

## How to run

The real-model runs need `GROQ_API_KEY`. The runner reads it from the
environment first, then from `worker/.env`. **Evals spend the same daily
quota as the live app** (200,000 tokens and 1,000 requests per day on this
key's tier), so use a separate key when you can:
`GROQ_API_KEY=... server/env/bin/python evals/run_eval.py run ...`. A full run
of 68 cases × 2 seeds is about 136 requests and roughly 70,000 tokens. The
runner paces itself by the per-minute headers, and if a daily limit is hit
it stops and saves the answers it has. The normal test suites never call
the real model.

```bash
# from the repo root
server/env/bin/python evals/run_eval.py list                      # variants
server/env/bin/python evals/run_eval.py run --variant current --seeds 7 11
server/env/bin/python evals/run_eval.py run --variant current --seeds 7 11 --only v2   # round 2 cases
server/env/bin/python evals/run_eval.py run --variant current --only coding,ctx-policy  # categories, tags or ids
server/env/bin/python evals/run_eval.py compare evals/results/v1-<ts>.json evals/results/current-<ts>.json [more…]

# re-grade saved runs after changing checks (no API calls)
server/env/bin/python evals/run_eval.py rescore evals/results/<file>.json
```

`compare` prints three tables over the cases and seeds every file shares:
the cases that differ, a pass count per quality dimension, and latency and
token medians.

## When to rerun

- After any change to `server/src/prompts.py`, `server/src/context.py`, the
  model, `reasoning_effort` or `max_completion_tokens`.
- Before claiming that a change improved answers. Run at least two seeds,
  compare against the stored v1 runs, read the failing answers, and report
  case-level differences, not just the total.

## Gaps and next steps

- Two seeds cannot separate small effects. Use 5 or more before trusting a
  one-case difference. The daily token limit makes that a multi-day job on
  the free tier.
- Checks are deterministic heuristics. Round 2 found seven of them wrong by
  reading answers, so read failures before trusting a score. There is no
  rubric or human grading for helpfulness, tone or depth.
- Long-context coverage: one needle case of about 1,800 prompt tokens, plus
  the dropped-document case. The 4,000-token context budget truncates longer
  documents by design, and the UI shows where.
- There is no adversarial prompt-injection set yet. Model output is treated
  as untrusted in the client (no raw HTML, images not loaded), which does
  not depend on the model behaving.
