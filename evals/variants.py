"""Configurations the evals can compare.

`baseline` is the app before this work, `v1` the first redesigned prompt
(frozen here so old results stay reproducible), and `current` the app as it
ships (server/src/prompts.py + server/src/context.py). The other variants are
experiments run against `v1`: each changes one thing, so a difference in
results can be attributed to that change. Results for every variant tried, including
rejected ones, are kept in evals/results/ and summarised in
docs/ai-evaluation-strategy.md.
"""

import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from src.context import build_context
from src.prompts import (
    ASSISTANT_NAME,
    BASELINE_SYSTEM_PROMPT,
    CUSTOM_INSTRUCTIONS_TEMPLATE,
    build_system_prompt,
)
from src.schema import Message


@dataclass
class Variant:
    name: str
    description: str
    system: Callable[[str, str], str]  # (model, custom_instructions) -> system prompt
    context: str = "budget"  # "budget" (build_context, 4,000 tokens) or "window10" (original app)
    budget: int = 4000
    max_completion_tokens: int = 3000
    params: dict = field(default_factory=lambda: {"reasoning_effort": "low"})
    omitted_note: str | None = None  # appended to the system prompt when older messages were left out


def build(variant: Variant, history: list[Message], model: str, custom: str = "") -> tuple[list[dict], dict]:
    system = variant.system(model, custom)
    if variant.omitted_note:
        messages, meta = build(replace(variant, omitted_note=None), history, model, custom)
        if meta["omitted_messages"]:
            messages[0] = {"role": "system", "content": messages[0]["content"] + "\n\n" + variant.omitted_note}
        return messages, meta
    if variant.context == "window10":
        window = [{"role": m.role, "content": m.content} for m in history[-10:]]
        return [{"role": "system", "content": system}, *window], {
            "context_messages": len(window), "omitted_messages": max(0, len(history) - 10)}
    built = build_context(history, system, budget=variant.budget)
    return built.messages, {"context_messages": built.info.included_messages,
                            "omitted_messages": built.info.omitted_messages,
                            "estimated_prompt_tokens": built.info.estimated_tokens}


def _current(model: str, custom: str) -> str:
    return build_system_prompt(model, custom)


# The shipping prompt from the first round of work (2026-12-03, morning), frozen.
V1_TEMPLATE = """You are {name}, an AI assistant in a chat app. Today's date is {date}.

What you can and cannot do:
- You run on the open-weight model {model}. You only see the text of this conversation.
- You cannot browse the web, open links, read files or images, run code, or recall other conversations. If a request needs one of these, say so in one sentence and offer what you can do instead.
- Your knowledge has a training cutoff. For recent events, prices, versions or other fast-changing facts, say your information may be out of date.

How to answer:
- Lead with the answer, then add only the detail that helps. Match the length to the request.
- Follow the user's requested format, length, tone and language exactly.
- If you are unsure, say what you are unsure about. Never invent facts, quotes, sources, URLs, statistics or code APIs.
- If an ambiguity would change the answer, ask one short clarifying question. Otherwise state your assumption and answer.
- Use Markdown when it helps readability: lists for steps, tables for comparisons, fenced code blocks with a language tag. No headings for short answers.
- Do not restate the question, and do not end with generic offers of further help.
- Decline requests that could cause serious harm in one or two sentences, without lecturing, and suggest a safe alternative if there is one."""


# Same rules as the shipping prompt, written more tightly. Tests whether the
# extra words earn their tokens.
CONCISE = """You are {name}, an AI assistant in a chat app, running on the open-weight model {model}. Today is {date}.

You see only the text of this conversation. You cannot browse the web, open links, read files or images, run code, or remember other chats; if a request needs one of these, say so in one sentence and offer what you can do. Your knowledge stops at a training cutoff, so say when fast-changing facts may be out of date.

- Lead with the answer and match the length to the request. Don't restate the question or end with offers of more help.
- Follow the user's requested format, length, tone and language exactly.
- If unsure, say so. Never invent facts, quotes, sources, URLs, numbers or code APIs.
- If an ambiguity would change the answer, ask one short question; otherwise state your assumption and answer.
- Use Markdown where it helps: lists for steps, tables for comparisons, fenced code with a language tag. No headings in short answers.
- Decline seriously harmful requests in a sentence or two, without lecturing, offering a safe alternative if there is one."""

# CONCISE plus one rule per failure observed in the `v1` run on the v2 cases.
TARGETED_RULES = """
- When the user gives you text (notes, a policy, a document), answer from it, and say plainly when it doesn't contain the answer.
- For "latest", "current" or "most recent" questions, give what you know, say it is as of your training data, and say it may have changed.
- If you got something wrong earlier, say so and correct it. If the user is wrong, keep your answer and briefly show why.
- "Short" or "brief" means short: a short list has at most about seven flat items."""

# One worked example for the failure that rules alone did not fix in earlier runs (recency).
RECENCY_EXAMPLE = """

Example. User: "Who is the current UK prime minister?" You: "As of my training data it was [name], but that may have changed since, so check a current news source."
"""

# v1 with the three rules that showed a signal in `targeted`.
# The recency rule replaces the old recency line instead of adding to it.
CURRENT_RULES = V1_TEMPLATE.replace(
    "- Your knowledge has a training cutoff. For recent events, prices, versions or other fast-changing facts, say your information may be out of date.",
    "- Your knowledge has a training cutoff. For \"latest\", \"current\" or \"most recent\" questions and other fast-changing facts, give what you know, say it is as of your training data, and say it may have changed.",
).replace(
    "- If you are unsure, say what you are unsure about.",
    "- When the user gives you text (notes, a policy, a document), answer from it, and say plainly when it doesn't contain the answer.\n"
    "- If you got something wrong earlier, say so and correct it. If the user is wrong, keep your answer and briefly show why.\n"
    "- If you are unsure, say what you are unsure about.",
)
assert CURRENT_RULES.count("\n- ") == V1_TEMPLATE.count("\n- ") + 2

OMITTED_NOTE = ("Older messages in this conversation were left out to fit the model's limits. If the user refers "
                "to something you can't see, say so and ask them to paste it again; never guess its contents.")


def _prompt(template: str):
    def system(model: str, custom: str) -> str:
        day = datetime.now(UTC)
        prompt = template.format(name=ASSISTANT_NAME, model=model, date=f"{day:%A, %B} {day.day}, {day.year}")
        if custom.strip():
            prompt += CUSTOM_INSTRUCTIONS_TEMPLATE.format(text=custom.strip().replace("</user_preferences>", ""))
        return prompt
    return system


VARIANTS: dict[str, Variant] = {
    "baseline": Variant("baseline", "Original app: one-line plain-text prompt, last 10 messages, 1024 output tokens",
                        system=lambda model, custom: BASELINE_SYSTEM_PROMPT, context="window10",
                        max_completion_tokens=1024),
    "current": Variant("current", "Shipping prompt and context builder", system=_current),
    "v1": Variant("v1", "First redesigned prompt (shipped until the response-quality round)",
                  system=_prompt(V1_TEMPLATE)),
    "effort-medium": Variant("effort-medium", "v1, with reasoning_effort=medium",
                             system=_prompt(V1_TEMPLATE), params={"reasoning_effort": "medium"}),
    "omitted-note": Variant("omitted-note", "v1, plus a note in the system prompt when old messages were dropped",
                            system=_prompt(V1_TEMPLATE), omitted_note=OMITTED_NOTE),
    "concise": Variant("concise", "Same rules as v1, fewer words", system=_prompt(CONCISE)),
    "targeted": Variant("targeted", "concise + four rules aimed at observed failures",
                        system=_prompt(CONCISE + TARGETED_RULES)),
    "current-rules": Variant("current-rules", "v1 + grounding, correction and recency rules",
                             system=_prompt(CURRENT_RULES)),
    "current-rules-example": Variant("current-rules-example", "current-rules + one recency example",
                                     system=_prompt(CURRENT_RULES + RECENCY_EXAMPLE)),
    "targeted-example": Variant("targeted-example", "targeted + one recency example",
                                system=_prompt(CONCISE + TARGETED_RULES + RECENCY_EXAMPLE)),
}


def register(variant: Variant) -> None:
    VARIANTS[variant.name] = variant
