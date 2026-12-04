from fastapi import APIRouter, Depends, Request, Response

from ..config import Settings
from ..deps import client_ip, current_user, get_settings, get_store
from ..ratelimit import enforce
from ..schema import CreateSessionBody, UpdateMeBody, User
from ..store import Store

router = APIRouter(prefix="/api", tags=["session"])


@router.post("/session", status_code=201)
async def create_session(body: CreateSessionBody, request: Request,
                         store: Store = Depends(get_store), settings: Settings = Depends(get_settings)):
    """Create a guest workspace. The access key is returned once and never stored in plain text."""
    await enforce(store.r, f"session:{client_ip(request)}", settings.sessions_per_hour_per_ip, 3600,
                  "new workspaces per hour")
    user, access_key = await store.create_user(body.name)
    return {"user": user.model_dump(), "access_key": access_key}


@router.get("/me")
async def get_me(user: User = Depends(current_user)):
    return user.model_dump()


@router.patch("/me")
async def update_me(body: UpdateMeBody, user: User = Depends(current_user), store: Store = Depends(get_store)):
    if body.name is not None:
        user.name = body.name
    if body.preferences is not None:
        patch = body.preferences.model_dump(exclude_none=True)
        user.preferences = user.preferences.model_copy(update=patch)
    await store.save_user(user)
    return user.model_dump()


@router.delete("/me", status_code=204)
async def delete_me(user: User = Depends(current_user), store: Store = Depends(get_store)):
    """Delete the workspace: profile, access keys and every conversation."""
    await store.delete_user(user.id)
    return Response(status_code=204)
