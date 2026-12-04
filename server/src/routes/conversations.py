from fastapi import APIRouter, Depends, Query, Response

from ..deps import current_user, get_generations, get_store
from ..generation import Generations
from ..schema import Conversation, RenameBody, User
from ..store import Store

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


@router.get("")
async def list_conversations(q: str | None = Query(None, max_length=200),
                             limit: int = Query(100, ge=1, le=200),
                             user: User = Depends(current_user), store: Store = Depends(get_store)):
    items = await store.list_conversations(user.id, q, limit)
    return {"items": [i.model_dump() for i in items]}


@router.post("", status_code=201)
async def create_conversation(user: User = Depends(current_user), store: Store = Depends(get_store)):
    conv = await store.create_conversation(user.id)
    return conv.model_dump()


@router.get("/{cid}")
async def get_conversation(cid: str, user: User = Depends(current_user), store: Store = Depends(get_store),
                           generations: Generations = Depends(get_generations)):
    conv = await store.get_conversation(user.id, cid)
    conv = await generations.reconcile(user.id, conv)
    return conv.model_dump()


@router.patch("/{cid}")
async def rename_conversation(cid: str, body: RenameBody, user: User = Depends(current_user),
                              store: Store = Depends(get_store)):
    def rename(c: Conversation):
        c.title, c.title_source = body.title, "user"

    conv, _ = await store.update_conversation(user.id, cid, rename, touch=False)
    return {"id": conv.id, "title": conv.title}


@router.delete("/{cid}", status_code=204)
async def delete_conversation(cid: str, user: User = Depends(current_user), store: Store = Depends(get_store)):
    await store.delete_conversation(user.id, cid)
    return Response(status_code=204)
