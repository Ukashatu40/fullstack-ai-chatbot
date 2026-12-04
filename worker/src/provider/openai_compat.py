"""Streaming client for OpenAI-compatible Chat Completions APIs (Groq by default).

Verified against Groq on 2026-12-03: hidden reasoning arrives in
`delta.reasoning`, answer text in `delta.content`, and usage in the final chunk
(`usage`, mirrored in `x_groq.usage`).
"""

import json
from collections.abc import AsyncIterator

import httpx

from .base import ProviderError, StreamEvent


def _human_wait(seconds: float) -> str:
    """Daily-limit 429s can carry a retry-after of an hour or more."""
    if seconds < 90:
        return f"{max(1, round(seconds))} seconds"
    if seconds < 5400:
        return f"{round(seconds / 60)} minutes"
    return f"{round(seconds / 3600)} hours"


def _error_from_response(status: int, body: str, headers: httpx.Headers) -> ProviderError:
    try:
        error = json.loads(body).get("error", {})
    except (ValueError, AttributeError):
        error = {}
    code = str(error.get("code") or "")
    detail = f"HTTP {status} {code}".strip()
    retry_after = None
    try:
        retry_after = float(headers.get("retry-after", ""))
    except ValueError:
        pass

    if status in (401, 403):
        return ProviderError("provider_auth", "The assistant is misconfigured: the AI provider rejected its "
                             "credentials. Please tell the site operator.", status=status, detail=detail)
    if status == 404:
        return ProviderError("model_unavailable", "The configured model is not available from the provider.",
                             status=status, detail=detail)
    if status == 413 or code == "context_length_exceeded":
        return ProviderError("request_too_large", "This request is larger than the model's current limits. "
                             "Shorten your message or start a new conversation.", status=status, detail=detail)
    if status == 429:
        wait = f" Try again in {_human_wait(retry_after)}." if retry_after else " Try again shortly."
        return ProviderError("rate_limited", "The AI provider's rate limit was reached." + wait,
                             retryable=True, retry_after=retry_after, status=status, detail=detail)
    if status == 400 and code == "tool_use_failed":
        # gpt-oss occasionally emits a stray tool call; a fresh attempt usually works.
        return ProviderError("provider_error", "The model produced an invalid response. Please try again.",
                             retryable=True, status=status, detail=detail)
    if status >= 500:
        return ProviderError("provider_unavailable", "The AI provider is temporarily unavailable. "
                             "Please try again.", retryable=True, retry_after=retry_after, status=status,
                             detail=detail)
    return ProviderError("provider_error", "The AI provider could not process this request.",
                         status=status, detail=detail)


class OpenAICompatProvider:
    def __init__(self, *, api_key: str, model: str, chat_url: str, models_url: str,
                 connect_timeout: float = 10, read_timeout: float = 60,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.model = model
        self.chat_url = chat_url
        self.models_url = models_url
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=connect_timeout, read=read_timeout, write=30, pool=10),
            headers={"Authorization": f"Bearer {api_key}"},
            transport=transport,
        )

    async def stream(self, messages: list[dict], *, max_completion_tokens: int,
                     reasoning_effort: str) -> AsyncIterator[StreamEvent]:
        payload: dict = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "max_completion_tokens": max_completion_tokens,
        }
        if reasoning_effort and "gpt-oss" in self.model:
            payload["reasoning_effort"] = reasoning_effort

        try:
            async with self.client.stream("POST", self.chat_url, json=payload) as response:
                if response.status_code != 200:
                    body = (await response.aread()).decode(errors="replace")
                    raise _error_from_response(response.status_code, body, response.headers)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if "error" in chunk:
                        raise ProviderError("stream_interrupted", "The model's response was interrupted.",
                                            retryable=True, detail=str(chunk["error"])[:200])
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("reasoning"):
                            yield StreamEvent("reasoning", delta["reasoning"])
                        if delta.get("content"):
                            yield StreamEvent("text", delta["content"])
                        if choice.get("finish_reason"):
                            usage = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage")
                            yield StreamEvent("finish", finish_reason=choice["finish_reason"],
                                              usage=_usage(usage))
        except httpx.TimeoutException as e:
            raise ProviderError("timeout", "The AI provider took too long to respond.", retryable=True,
                                detail=type(e).__name__) from e
        except httpx.TransportError as e:
            raise ProviderError("provider_unreachable", "Couldn't reach the AI provider. Please try again.",
                                retryable=True, detail=type(e).__name__) from e

    async def model_info(self) -> dict:
        """Ask the provider about the model instead of hard-coding it."""
        info: dict = {"id": self.model, "provider": "groq" if "groq.com" in self.chat_url else "openai-compatible"}
        try:
            response = await self.client.get(f"{self.models_url}/{self.model}")
            if response.status_code == 200:
                data = response.json()
                for key in ("name", "context_window", "max_completion_tokens", "owned_by",
                            "model_card", "input_modalities", "output_modalities"):
                    if key in data:
                        info[key] = data[key]
        except (httpx.HTTPError, ValueError):
            pass
        return info

    async def close(self) -> None:
        await self.client.aclose()


def _usage(raw: dict | None) -> dict | None:
    if not raw:
        return None
    return {
        "prompt_tokens": raw.get("prompt_tokens"),
        "completion_tokens": raw.get("completion_tokens"),
        "reasoning_tokens": (raw.get("completion_tokens_details") or {}).get("reasoning_tokens"),
    }
