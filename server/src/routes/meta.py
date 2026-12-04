import time

from fastapi import APIRouter, Depends, Response

from ..config import Settings
from ..deps import get_generations, get_settings, get_store
from ..generation import Generations
from ..jobs import HEARTBEAT_TTL_S, WORKERS_ALIVE_KEY
from ..store import Store

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/health")
async def health(response: Response, store: Store = Depends(get_store)):
    """Liveness plus Redis reachability, for load balancers."""
    try:
        await store.r.ping()
    except Exception:
        response.status_code = 503
        return {"status": "unavailable", "redis": "down"}
    return {"status": "ok", "redis": "up"}


@router.get("/meta")
async def meta(store: Store = Depends(get_store), settings: Settings = Depends(get_settings),
               generations: Generations = Depends(get_generations)):
    """What the client may show about the model and limits. Everything here
    is read from configuration or from what the worker learned from the
    provider; nothing is hard-coded marketing."""
    since_ms = int(time.time() * 1000) - HEARTBEAT_TTL_S * 1000
    workers = await store.r.zcount(WORKERS_ALIVE_KEY, since_ms, "+inf")
    return {
        "model": await generations.model_info() or None,
        "workers_online": workers,
        "limits": {
            "max_message_chars": settings.max_message_chars,
            "context_token_budget": settings.context_token_budget,
            "max_completion_tokens": settings.max_completion_tokens,
            "max_custom_instructions_chars": settings.max_custom_instructions_chars,
            "retention_days": settings.retention_days,
        },
        "reasoning_efforts": ["low", "medium", "high"],
    }
