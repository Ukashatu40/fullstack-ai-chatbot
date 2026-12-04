"""A deterministic provider for tests and offline end-to-end runs (LLM_PROVIDER=mock).

It never pretends to be the real model: model_info() reports id "mock". The
reply depends only on the input, and markers in the last user message trigger
failure modes:

    [mock:error]       provider unavailable (retryable, fails both attempts)
    [mock:ratelimit]   429 with a 30 s retry-after (not retried)
    [mock:slow]        long reply, 40 ms per word (for Stop tests)
    [mock:empty]       finishes without any answer text
    [mock:midstream]   some text, then the stream breaks
    [mock:showcase]    a long Markdown reply (headings, table, code, lists,
                       quote) after a short reasoning pause, for UI review
"""

import asyncio
from collections.abc import AsyncIterator

from .base import ProviderError, StreamEvent

SHOWCASE = """Short answer: use a **dictionary** when you look things up by key, and a **list** when order and position matter.

## How they differ

| | List | Dictionary |
|---|---|---|
| Lookup by | Position (`items[2]`) | Key (`ages["ada"]`) |
| Average lookup time | O(n) to search | O(1) |
| Keeps insertion order | Yes | Yes (Python 3.7+) |
| Duplicates | Allowed | Keys are unique |

## Example

Counting words is the classic case for a dictionary:

```python
from collections import Counter

def top_words(text: str, n: int = 3) -> list[tuple[str, int]]:
    \"\"\"Return the n most common words, ignoring case.\"\"\"
    words = text.lower().split()
    return Counter(words).most_common(n)

print(top_words("the cat and the hat and the bat"))
# [('the', 3), ('and', 2), ('cat', 1)]
```

## When to choose which

1. **Reach for a list** when:
   - you iterate in order, or
   - you need the *n*-th item.
2. **Reach for a dictionary** when you ask "what belongs to `x`?"
3. Need both? Keep a list of keys and a dict of values.

> A dictionary trades a little memory for fast lookups. For a few dozen items, either is fine; pick whichever makes the code clearer.

See the [Python tutorial on data structures](https://docs.python.org/3/tutorial/datastructures.html) for more."""


class MockProvider:
    model = "mock"

    def __init__(self, word_delay: float = 0.004):
        self.word_delay = word_delay
        self.calls: list[dict] = []

    async def stream(self, messages: list[dict], *, max_completion_tokens: int,
                     reasoning_effort: str) -> AsyncIterator[StreamEvent]:
        self.calls.append({"messages": messages, "max_completion_tokens": max_completion_tokens,
                           "reasoning_effort": reasoning_effort})
        last = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        prior = sum(1 for m in messages[:-1] if m["role"] != "system")

        if "[mock:error]" in last:
            raise ProviderError("provider_unavailable", "The AI provider is temporarily unavailable. "
                                "Please try again.", retryable=True, retry_after=0, status=503)
        if "[mock:ratelimit]" in last:
            raise ProviderError("rate_limited", "The AI provider's rate limit was reached. Try again in "
                                "30 seconds.", retryable=True, retry_after=30, status=429)

        yield StreamEvent("reasoning", "thinking")
        if "[mock:showcase]" in last:
            await asyncio.sleep(1.2)
        if "[mock:empty]" in last:
            yield StreamEvent("finish", finish_reason="length", usage=self._usage(messages, ""))
            return

        if "[mock:slow]" in last:
            words, delay = [f"word{i}" for i in range(400)], 0.04
        elif "[mock:showcase]" in last:
            words, delay = SHOWCASE.split(" "), 0.012
        else:
            reply = (f"You said: {last.strip()}\n\nI can see {prior} earlier messages.\n\n"
                     "- First point\n- Second point\n\n```python\nprint('hello')\n```")
            words, delay = reply.split(" "), self.word_delay

        sent = []
        for i, word in enumerate(words):
            if "[mock:midstream]" in last and i == 5:
                raise ProviderError("stream_interrupted", "The model's response was interrupted.",
                                    retryable=True)
            await asyncio.sleep(delay)
            piece = word if i == 0 else " " + word
            sent.append(piece)
            yield StreamEvent("text", piece)
        yield StreamEvent("finish", finish_reason="stop", usage=self._usage(messages, "".join(sent)))

    @staticmethod
    def _usage(messages: list[dict], text: str) -> dict:
        prompt = sum(len(m["content"]) for m in messages) // 4
        return {"prompt_tokens": prompt, "completion_tokens": len(text) // 4 + 1, "reasoning_tokens": 1}

    async def model_info(self) -> dict:
        return {"id": "mock", "provider": "mock", "name": "Mock model (testing only)"}

    async def close(self) -> None:
        pass
