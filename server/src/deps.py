"""FastAPI dependencies: services from app state and the authenticated user."""

from fastapi import Depends, Request

from .config import Settings
from .errors import AppError
from .generation import Generations
from .schema import User
from .store import Store


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_store(request: Request) -> Store:
    return request.app.state.store


def get_generations(request: Request) -> Generations:
    return request.app.state.generations


async def current_user(request: Request, store: Store = Depends(get_store)) -> User:
    """Bearer-token auth. Browsers never attach this header on their own, so
    cross-site requests can't act as the user (no CSRF exposure)."""
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise AppError(401, "unauthenticated", "Sign in to continue.")
    user = await store.user_for_access_key(token.strip())
    if user is None:
        raise AppError(401, "unauthenticated", "This access key is not valid. It may have been deleted.")
    request.state.user_id = user.id
    return user


def client_ip(request: Request) -> str:
    # Behind a proxy, run uvicorn with --proxy-headers --forwarded-allow-ips so
    # request.client reflects the real client.
    return request.client.host if request.client else "unknown"
