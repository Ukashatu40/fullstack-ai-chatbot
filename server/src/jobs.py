"""The contract between the API and the worker. Keep in sync with worker/src/jobs.py.

API -> worker: one entry on the `jobs` stream per generation:
    generation_id, request_id, created_ms, payload (JSON:
    {"messages": [...], "max_completion_tokens": int, "reasoning_effort": str})

Worker -> API: entries on `gen:<generation_id>`, each with `type` and `data` (JSON):
    started  {"worker": str, "model": str, "queue_ms": int}
    phase    {"phase": "reasoning"}             model is producing hidden reasoning
    delta    {"text": str}                      answer text, in order
    done     {"finish_reason": "stop"|"length"|"cancelled", "model": str,
              "usage": {...}, "timing": {...}}
    error    {"code": str, "message": str, "retryable": bool}

The API's supervisor appends one more after persisting the result:
    final    {"message": <stored Message>}

A generation is cancelled by setting `gen:<id>:cancel`.
"""

JOBS_STREAM = "jobs"
JOBS_GROUP = "chat_workers"
JOBS_MAXLEN = 10_000
GEN_STREAM_TTL_S = 3600
CANCEL_TTL_S = 600
MODEL_INFO_KEY = "model:info"
# Worker presence: a sorted set of worker name -> last heartbeat (ms). Counting
# recent members is one ZCOUNT; scanning for per-worker keys was O(keyspace).
WORKERS_ALIVE_KEY = "workers:alive"
HEARTBEAT_TTL_S = 15

TERMINAL_WORKER_EVENTS = ("done", "error")


def gen_stream(generation_id: str) -> str:
    return f"gen:{generation_id}"


def gen_meta(generation_id: str) -> str:
    return f"gen:{generation_id}:meta"


def cancel_key(generation_id: str) -> str:
    return f"gen:{generation_id}:cancel"
