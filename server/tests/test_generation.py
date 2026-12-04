"""Streaming, persistence, regenerate, edit, cancel, failures and recovery."""

import asyncio
import json

from src.jobs import gen_stream
from src.store import conv_lock_key

from .conftest import auth, make_settings, new_conversation, new_user, parse_sse, send


async def get_conv(client, user, cid) -> dict:
    response = await client.get(f"/api/conversations/{cid}", headers=auth(user))
    assert response.status_code == 200
    return response.json()


async def wait_for(predicate, limit_s=5.0):
    deadline = asyncio.get_running_loop().time() + limit_s
    while asyncio.get_running_loop().time() < deadline:
        if await predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


async def test_send_streams_then_persists(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    status, events, response = await send(client, user, cid, "Hello **world**")
    assert status == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    kinds = [k for k, _ in events]
    assert kinds[0] == "start" and kinds[1] == "started" and kinds[-2:] == ["done", "final"]
    assert "phase" in kinds
    streamed = "".join(d["text"] for k, d in events if k == "delta")
    assert streamed == "Echo: Hello **world**"

    start = events[0][1]
    assert start["conversation_title"] == "Hello **world**"
    assert start["assistant_message"]["status"] == "streaming"

    final = events[-1][1]["message"]
    assert final["status"] == "complete" and final["content"] == streamed
    assert final["usage"]["completion_tokens"] == 5 and final["timing"]["ttft_ms"] == 2

    # Returning to the conversation restores exactly what was streamed.
    conv = await get_conv(client, user, cid)
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    assert conv["messages"][1] == final
    assert not await client._transport.app.state.store.r.exists(conv_lock_key(cid))  # type: ignore[attr-defined]


async def test_history_is_sent_as_context(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    await send(client, user, cid, "My name is Ada.")
    await send(client, user, cid, "What is my name?")
    messages = worker.jobs[-1]["payload"]["messages"]
    assert messages[0]["role"] == "system" and "Tessel" in messages[0]["content"]
    assert [m["content"] for m in messages[1:]] == ["My name is Ada.", "Echo: My name is Ada.", "What is my name?"]


async def test_conversations_are_kept_separate(client, worker):
    user = await new_user(client)
    a, b = await new_conversation(client, user), await new_conversation(client, user)
    await send(client, user, a, "Remember the code word: pelican")
    await send(client, user, b, "What was the code word?")
    contents = " ".join(m["content"] for m in worker.jobs[-1]["payload"]["messages"])
    assert "pelican" not in contents


async def test_custom_instructions_reach_the_system_prompt(client, worker):
    user = await new_user(client)
    await client.patch("/api/me", headers=auth(user), json={
        "preferences": {"custom_instructions": "Answer in French.", "reasoning_effort": "medium"}})
    cid = await new_conversation(client, user)
    await send(client, user, cid, "hi")
    job = worker.jobs[-1]["payload"]
    assert "<user_preferences>\nAnswer in French.\n</user_preferences>" in job["messages"][0]["content"]
    assert job["reasoning_effort"] == "medium"


async def test_message_validation(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    status, _, response = await send(client, user, cid, "   ")
    assert status == 422 and response.json()["error"]["code"] == "invalid_request"
    status, _, response = await send(client, user, cid, "x" * 8001)
    assert status == 422 and response.json()["error"]["code"] == "message_too_long"
    assert (await get_conv(client, user, cid))["messages"] == []


async def test_regenerate_replaces_last_reply(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    _, first, _ = await send(client, user, cid, "Tell me a fact")
    old_reply = first[-1][1]["message"]["id"]

    response = await client.post(f"/api/conversations/{cid}/regenerate", headers=auth(user))
    events = parse_sse(response.text)
    assert events[-1][1]["message"]["status"] == "complete"

    conv = await get_conv(client, user, cid)
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    assert conv["messages"][1]["id"] != old_reply
    # The model saw only the question, not the reply being replaced.
    assert [m["role"] for m in worker.jobs[-1]["payload"]["messages"]] == ["system", "user"]


async def test_regenerate_on_empty_conversation(client):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    response = await client.post(f"/api/conversations/{cid}/regenerate", headers=auth(user))
    assert response.status_code == 409 and response.json()["error"]["code"] == "nothing_to_regenerate"


async def test_edit_truncates_and_resends(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    _, first, _ = await send(client, user, cid, "First question")
    await send(client, user, cid, "Second question")
    first_id = first[0][1]["user_message"]["id"]

    response = await client.post(f"/api/conversations/{cid}/messages/{first_id}/edit", headers=auth(user),
                                 json={"content": "Better first question"})
    assert response.status_code == 200
    conv = await get_conv(client, user, cid)
    assert [m["content"] for m in conv["messages"]] == ["Better first question", "Echo: Better first question"]
    assert conv["messages"][0]["edited"] is True
    assert conv["title"] == "Better first question"


async def test_stop_keeps_partial_reply(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    request = asyncio.create_task(send(client, user, cid, "[slow] write a lot"))

    async def has_text():
        return len(worker.jobs) == 1 and await client._transport.app.state.store.r.xlen(  # type: ignore[attr-defined]
            gen_stream(worker.jobs[0]["generation_id"])) > 5

    await wait_for(has_text)
    gid = worker.jobs[0]["generation_id"]
    assert (await client.post(f"/api/generations/{gid}/cancel", headers=auth(user))).status_code == 202

    _status, events, _ = await request
    final = events[-1][1]["message"]
    assert final["status"] == "cancelled"
    assert final["content"].startswith("w0 w1 ") and len(final["content"].split()) < 300
    # The conversation is free again.
    assert (await send(client, user, cid, "next"))[0] == 200


async def test_stop_before_a_worker_picks_it_up(client):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    request = asyncio.create_task(send(client, user, cid, "hello"))
    await wait_for(lambda: _has_streaming(client, user, cid))
    conv = await get_conv(client, user, cid)
    gid = conv["messages"][1]["generation_id"]
    await client.post(f"/api/generations/{gid}/cancel", headers=auth(user))
    _, events, _ = await request
    assert events[-1][1]["message"]["status"] == "cancelled"


async def _has_streaming(client, user, cid) -> bool:
    conv = await get_conv(client, user, cid)
    return len(conv["messages"]) == 2


async def test_no_worker_reports_unavailable(client):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    status, events, _ = await send(client, user, cid, "hello")
    assert status == 200
    error = next(d for k, d in events if k == "error")
    assert error["code"] == "worker_unavailable"
    final = events[-1][1]["message"]
    assert final["status"] == "error" and final["error"]["code"] == "worker_unavailable"


async def test_provider_error_is_persisted_and_excluded_from_context(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    _, events, _ = await send(client, user, cid, "[fail] please")
    final = events[-1][1]["message"]
    assert final["status"] == "error" and final["error"]["code"] == "provider_unavailable"

    await client.post(f"/api/conversations/{cid}/regenerate", headers=auth(user))
    roles = [m["role"] for m in worker.jobs[-1]["payload"]["messages"]]
    assert roles == ["system", "user"]


async def test_one_generation_at_a_time_per_conversation(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    request = asyncio.create_task(send(client, user, cid, "[slow] long"))
    await wait_for(lambda: _has_streaming(client, user, cid))
    status, _, response = await send(client, user, cid, "impatient")
    assert status == 409 and response.json()["error"]["code"] == "generation_in_progress"
    gid = (await get_conv(client, user, cid))["messages"][1]["generation_id"]
    await client.post(f"/api/generations/{gid}/cancel", headers=auth(user))
    await request


async def test_retried_send_is_idempotent(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    client_id = "c0ffee00-1111-2222-3333-444455556666"
    _, first, _ = await send(client, user, cid, "once", client_message_id=client_id)
    status, again, _ = await send(client, user, cid, "once", client_message_id=client_id)
    assert status == 200
    assert again[0][1]["resumed"] is True
    assert again[0][1]["generation_id"] == first[0][1]["generation_id"]
    assert again[-1][0] == "final"
    assert len((await get_conv(client, user, cid))["messages"]) == 2
    assert len(worker.jobs) == 1


async def test_resume_stream_after_reload(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    _, events, _ = await send(client, user, cid, "hello")
    gid = events[0][1]["generation_id"]
    response = await client.get(f"/api/generations/{gid}/events", headers=auth(user))
    replay = parse_sse(response.text)
    assert [k for k, _ in replay][-1] == "final"
    assert "".join(d["text"] for k, d in replay if k == "delta") == "Echo: hello"


async def test_reconcile_finishes_orphaned_generation(client, redis, worker):
    """If the API process that supervised a generation dies, the next read
    rebuilds the reply from the event stream."""
    user = await new_user(client)
    cid = await new_conversation(client, user)
    _, _events, _ = await send(client, user, cid, "hello")
    store = client._transport.app.state.store  # type: ignore[attr-defined]

    def orphan(conv):
        conv.messages[1].status = "streaming"
        conv.messages[1].content = ""

    await store.update_conversation(user["_user"]["id"], cid, orphan)
    conv = await get_conv(client, user, cid)
    assert conv["messages"][1]["status"] == "complete"
    assert conv["messages"][1]["content"] == "Echo: hello"


async def test_reconcile_marks_stale_generation_interrupted(client, redis):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    store = client._transport.app.state.store  # type: ignore[attr-defined]
    from src.schema import Message

    def add(conv):
        conv.messages += [Message(role="user", content="hi"),
                          Message(role="assistant", status="streaming", generation_id="dead-gen",
                                  created_at="2020-01-01T00:00:00.000Z")]

    await store.update_conversation(user["_user"]["id"], cid, add)
    conv = await get_conv(client, user, cid)
    assert conv["messages"][1]["status"] == "interrupted"


async def test_deleting_conversation_mid_stream_is_safe(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    request = asyncio.create_task(send(client, user, cid, "[slow] go"))
    await wait_for(lambda: _has_streaming(client, user, cid))
    assert (await client.delete(f"/api/conversations/{cid}", headers=auth(user))).status_code == 204
    gid = worker.jobs[0]["generation_id"]
    await client.post(f"/api/generations/{gid}/cancel", headers=auth(user))
    status, events, _ = await request
    assert status == 200 and events[-1][0] != "final"  # nothing left to persist


async def test_generation_rate_limit(redis, worker):
    import httpx
    from main import create_app

    app = create_app(make_settings(generations_per_minute=2), redis=redis)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            user = await new_user(c)
            cid = await new_conversation(c, user)
            assert (await send(c, user, cid, "1"))[0] == 200
            assert (await send(c, user, cid, "2"))[0] == 200
            status, _, response = await send(c, user, cid, "3")
    assert status == 429
    body = response.json()["error"]
    assert body["code"] == "rate_limited" and body["retryable"] is True


async def test_events_are_valid_json_with_ids(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    response = await client.post(f"/api/conversations/{cid}/messages", headers=auth(user), json={"content": "x"})
    blocks = [b for b in response.text.split("\n\n") if b.strip()]
    for block in blocks[1:]:  # every relayed event carries a resumable id
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        assert lines["id"] and json.loads(lines["data"]) is not None
