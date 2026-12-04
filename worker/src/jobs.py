"""The contract between the API and the worker. Keep in sync with server/src/jobs.py,
which documents the event types in full."""

import json
from dataclasses import dataclass

JOBS_STREAM = "jobs"
JOBS_GROUP = "chat_workers"
GEN_STREAM_TTL_S = 3600
MODEL_INFO_KEY = "model:info"
MODEL_INFO_TTL_S = 86400
WORKERS_ALIVE_KEY = "workers:alive"  # sorted set: worker name -> last heartbeat (ms)
HEARTBEAT_TTL_S = 15


def gen_stream(generation_id: str) -> str:
    return f"gen:{generation_id}"


def cancel_key(generation_id: str) -> str:
    return f"gen:{generation_id}:cancel"


@dataclass
class Job:
    generation_id: str
    request_id: str
    created_ms: int
    messages: list[dict]
    max_completion_tokens: int
    reasoning_effort: str

    @classmethod
    def from_fields(cls, fields: dict) -> "Job":
        payload = json.loads(fields["payload"])
        return cls(
            generation_id=fields["generation_id"],
            request_id=fields.get("request_id", ""),
            created_ms=int(fields.get("created_ms") or 0),
            messages=payload["messages"],
            max_completion_tokens=int(payload.get("max_completion_tokens") or 2048),
            reasoning_effort=payload.get("reasoning_effort") or "low",
        )
