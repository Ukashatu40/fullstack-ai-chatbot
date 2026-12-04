"""Choose which conversation history the model sees.

History is selected newest-first until the token budget is used up. The
selection is recorded on the reply (ContextInfo), and the UI marks where the
assistant's view begins, so dropping old messages is visible rather than silent.

Token counts are estimated from characters. The estimate is deliberately
conservative (about 3.5 characters per token, plus overhead per message), and
the provider's real prompt_tokens is stored on each reply so the estimate can
be audited.
"""

import math
from dataclasses import dataclass

from .schema import ContextInfo, Message

CHARS_PER_TOKEN = 3.5
PER_MESSAGE_OVERHEAD = 5


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN) + PER_MESSAGE_OVERHEAD


def is_context_eligible(message: Message) -> bool:
    """Failed or empty replies are left out, so a retry starts from clean context.
    A cancelled reply's partial text is kept because the user saw it."""
    if message.role == "user":
        return True
    return message.status in ("complete", "cancelled") and bool(message.content.strip())


@dataclass
class BuiltContext:
    messages: list[dict]
    info: ContextInfo


def build_context(history: list[Message], system_prompt: str, budget: int) -> BuiltContext:
    """`history` ends with the user message being answered. That message is
    always included; older ones are added while they fit."""
    eligible = [m for m in history if is_context_eligible(m)]
    used = estimate_tokens(system_prompt)
    chosen: list[Message] = []

    for i, message in enumerate(reversed(eligible)):
        cost = estimate_tokens(message.content)
        if i > 0 and used + cost > budget:
            break
        chosen.append(message)
        used += cost
    chosen.reverse()

    # Start on a user turn: a reply without its question is noise.
    while len(chosen) > 1 and chosen[0].role == "assistant":
        used -= estimate_tokens(chosen[0].content)
        chosen.pop(0)

    messages = [{"role": "system", "content": system_prompt}]
    messages += [{"role": m.role, "content": m.content} for m in chosen]
    return BuiltContext(
        messages=messages,
        info=ContextInfo(
            included_messages=len(chosen),
            omitted_messages=len(eligible) - len(chosen),
            estimated_tokens=used,
            first_message_id=chosen[0].id if chosen else None,
        ),
    )
