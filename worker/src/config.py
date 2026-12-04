import os
import socket
from dataclasses import dataclass


@dataclass(frozen=True)
class WorkerSettings:
    provider: str            # "openai_compat" (Groq by default) or "mock" (tests/e2e only)
    api_key: str
    model: str
    chat_url: str
    models_url: str
    worker_name: str
    max_concurrency: int = 8
    # Jobs older than this were already failed by the API's supervisor.
    max_job_age_s: int = 20
    generation_deadline_s: int = 170
    connect_timeout_s: float = 10
    read_timeout_s: float = 60    # longest silence tolerated between chunks
    log_level: str = "INFO"


def load_settings() -> WorkerSettings:
    provider = os.environ.get("LLM_PROVIDER", "openai_compat").strip().lower()
    chat_url = os.environ.get("GROQ_MODEL_URL", "https://api.groq.com/openai/v1/chat/completions")
    api_key = os.environ.get("GROQ_API_KEY", "")
    if provider != "mock" and not api_key:
        raise RuntimeError("GROQ_API_KEY is not set (see worker/.env.example), "
                           "or set LLM_PROVIDER=mock for offline testing.")
    return WorkerSettings(
        provider=provider,
        api_key=api_key,
        model=os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b"),
        chat_url=chat_url,
        models_url=os.environ.get("GROQ_MODELS_URL", chat_url.rsplit("/chat/completions", 1)[0] + "/models"),
        worker_name=os.environ.get("WORKER_NAME") or f"{socket.gethostname()}-{os.getpid()}",
        max_concurrency=int(os.environ.get("WORKER_CONCURRENCY", 8)),
        max_job_age_s=int(os.environ.get("WORKER_PICKUP_TIMEOUT_S", 20)),
        generation_deadline_s=int(os.environ.get("GENERATION_DEADLINE_S", 180)) - 10,
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    )
