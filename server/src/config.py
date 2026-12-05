"""Server configuration, read once from the environment.

Every limit that depends on the model provider's tier lives here, so moving to a
bigger plan is an .env change rather than a code change. Defaults are sized for
Groq's free tier on openai/gpt-oss-20b (8,000 tokens/minute), see
docs/ai-model-capability-review.md.
"""

import os
from dataclasses import dataclass, field

from .redis.config import build_redis_url


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


def _list(name: str, default: str) -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    app_env: str = "development"
    redis_url: str = "redis://localhost:6379"
    cors_origins: list[str] = field(default_factory=lambda: ["http://localhost:5173"])
    log_level: str = "INFO"

    # Request limits
    max_message_chars: int = 8000
    max_custom_instructions_chars: int = 1000

    # Model budget. Groq charges the tokens actually used against the
    # per-minute limit (measured; max_completion_tokens is not reserved), and
    # every turn re-sends its history, so the input budget decides how many
    # turns per minute a long conversation can sustain.
    context_token_budget: int = 4000
    max_completion_tokens: int = 3000

    # Generation lifecycle (seconds)
    generation_deadline_s: int = 180
    worker_pickup_timeout_s: int = 20
    stall_timeout_s: int = 60

    # Retention and abuse limits
    retention_days: int = 90
    generations_per_minute: int = 12
    generations_per_day: int = 500
    # Messages per day across ALL users (0 = off). A public deployment shares
    # one provider quota; this turns "quota used up" into a clear message
    # instead of provider errors, and bounds what fake workspaces can spend.
    generations_per_day_global: int = 0
    sessions_per_hour_per_ip: int = 20

    @property
    def retention_s(self) -> int:
        return self.retention_days * 86400

    @property
    def lock_ttl_s(self) -> int:
        # Outlives the deadline so the supervisor can always finish, but a
        # crashed process can't block a conversation for long.
        return self.generation_deadline_s + 30


def load_settings() -> Settings:
    return Settings(
        app_env=os.environ.get("APP_ENV", "development"),
        redis_url=build_redis_url(),  # also accepts host:port + REDIS_USER/REDIS_PASSWORD
        cors_origins=_list("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"),
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        max_message_chars=_int("MAX_MESSAGE_CHARS", 8000),
        context_token_budget=_int("CONTEXT_TOKEN_BUDGET", 4000),
        max_completion_tokens=_int("MAX_COMPLETION_TOKENS", 3000),
        generation_deadline_s=_int("GENERATION_DEADLINE_S", 180),
        worker_pickup_timeout_s=_int("WORKER_PICKUP_TIMEOUT_S", 20),
        stall_timeout_s=_int("STALL_TIMEOUT_S", 60),
        retention_days=_int("RETENTION_DAYS", 90),
        generations_per_minute=_int("RATE_LIMIT_PER_MINUTE", 12),
        generations_per_day=_int("RATE_LIMIT_PER_DAY", 500),
        generations_per_day_global=_int("RATE_LIMIT_GLOBAL_PER_DAY", 0),
        sessions_per_hour_per_ip=_int("RATE_LIMIT_SESSIONS_PER_HOUR", 20),
    )
