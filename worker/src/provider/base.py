from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass
class StreamEvent:
    kind: Literal["reasoning", "text", "finish"]
    text: str = ""
    finish_reason: str | None = None
    usage: dict | None = None


class ProviderError(Exception):
    """A failure the user can be told about. `message` is written for people;
    `detail` is for logs only (and never contains prompt text)."""

    def __init__(self, code: str, message: str, *, retryable: bool = False,
                 retry_after: float | None = None, status: int | None = None, detail: str = ""):
        super().__init__(f"{code}: {detail or message}")
        self.code = code
        self.message = message
        self.retryable = retryable
        self.retry_after = retry_after
        self.status = status
        self.detail = detail


class Provider(Protocol):
    model: str

    def stream(self, messages: list[dict], *, max_completion_tokens: int,
               reasoning_effort: str) -> AsyncIterator[StreamEvent]: ...

    async def model_info(self) -> dict: ...

    async def close(self) -> None: ...
