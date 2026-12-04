"""Streaming endpoints. Validation, ownership and rate-limit failures are plain
JSON errors with proper status codes; only an accepted request becomes a
`text/event-stream` response:

    event: start   {generation_id, conversation_id, conversation_title, user_message, assistant_message}
    event: started / phase / delta / done / error      (relayed from the worker, with ids)
    event: final   {message}                           (persisted result; stream ends)
"""

from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse

from ..deps import current_user, get_generations
from ..generation import Generations, StartResult
from ..schema import EditMessageBody, SendMessageBody, User

router = APIRouter(prefix="/api", tags=["generations"])

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",  # stop nginx from buffering the stream
}


def event_stream(generations: Generations, result: StartResult) -> StreamingResponse:
    async def body() -> AsyncIterator[str]:
        yield result.start_event()
        async for frame in generations.relay(result.generation_id):
            yield frame

    return StreamingResponse(body(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/conversations/{cid}/messages")
async def send_message(cid: str, body: SendMessageBody, user: User = Depends(current_user),
                       generations: Generations = Depends(get_generations)):
    result = await generations.start(user, cid, "send", content=body.content,
                                     client_message_id=body.client_message_id)
    return event_stream(generations, result)


@router.post("/conversations/{cid}/regenerate")
async def regenerate(cid: str, user: User = Depends(current_user),
                     generations: Generations = Depends(get_generations)):
    result = await generations.start(user, cid, "regenerate")
    return event_stream(generations, result)


@router.post("/conversations/{cid}/messages/{mid}/edit")
async def edit_message(cid: str, mid: str, body: EditMessageBody, user: User = Depends(current_user),
                       generations: Generations = Depends(get_generations)):
    result = await generations.start(user, cid, "edit", content=body.content, message_id=mid)
    return event_stream(generations, result)


@router.get("/generations/{gid}/events")
async def resume_events(gid: str, after: str = Query("0-0", pattern=r"^\d+-\d+$"),
                        user: User = Depends(current_user), generations: Generations = Depends(get_generations)):
    """Resume a generation's stream, e.g. after a page reload. `after` is the
    last SSE event id the client saw."""
    await generations.owned_meta(user.id, gid)
    return StreamingResponse(generations.relay(gid, after), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/generations/{gid}/cancel", status_code=202)
async def cancel_generation(gid: str, user: User = Depends(current_user),
                            generations: Generations = Depends(get_generations)):
    await generations.cancel(user.id, gid)
    return Response(status_code=202)
