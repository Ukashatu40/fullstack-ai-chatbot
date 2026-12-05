import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv

if os.environ.get("SKIP_DOTENV") != "1":  # tests and e2e runs configure the environment themselves
    load_dotenv(override=True)  # .env wins over stale exported shell variables

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis
from src.config import Settings, load_settings
from src.errors import install_error_handlers
from src.generation import Generations
from src.logging_setup import configure_logging, request_id_var
from src.redis.config import create_redis, ensure_json_support
from src.routes import conversations, generations, meta, session
from src.store import Store

log = logging.getLogger("api")
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def create_app(settings: Settings | None = None, redis: Redis | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        client = redis or create_redis(settings.redis_url)
        if redis is None:
            await ensure_json_support(client)
        app.state.settings = settings
        app.state.store = Store(client, settings)
        app.state.generations = Generations(client, app.state.store, settings)
        yield
        await app.state.generations.shutdown()
        if redis is None:
            await client.aclose()

    app = FastAPI(title="Tessel API", lifespan=lifespan,
                  docs_url="/api/docs" if settings.app_env == "development" else None,
                  openapi_url="/api/openapi.json" if settings.app_env == "development" else None)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        route = request.scope.get("route")
        log.info("request", extra={"fields": {
            "request_id": request_id, "method": request.method,
            # The route template, not the raw path: no ids or query strings in logs.
            "route": getattr(route, "path", "unmatched"), "status": response.status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            "user_id": getattr(request.state, "user_id", None)}})
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    install_error_handlers(app)
    for module in (session, conversations, generations, meta):
        app.include_router(module.router)
    return app


configure_logging(os.environ.get("LOG_LEVEL", "INFO").upper())
api = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 3500))
    if os.environ.get("APP_ENV", "development") == "development":
        uvicorn.run("main:api", host="127.0.0.1", port=port, reload=True)
    else:
        uvicorn.run("main:api", host="0.0.0.0", port=port, proxy_headers=True,
                    workers=int(os.environ.get("WEB_CONCURRENCY", 2)))
