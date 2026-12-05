"""Auth, validation, conversation CRUD, search and data isolation."""

from .conftest import auth, new_conversation, new_user, send


async def test_session_create_and_me(client):
    user = await new_user(client, "  Ada   Lovelace ")
    assert user["_user"]["name"] == "Ada Lovelace"
    me = await client.get("/api/me", headers=auth(user))
    assert me.status_code == 200
    assert me.json()["preferences"] == {"reasoning_effort": "low", "custom_instructions": ""}


async def test_access_key_is_stored_hashed(client, redis):
    response = await client.post("/api/session", json={"name": "Ada"})
    key = response.json()["access_key"]
    stored = [k async for k in redis.scan_iter("auth:*")]
    assert len(stored) == 1 and key not in stored[0]


async def test_session_rejects_blank_name(client):
    response = await client.post("/api/session", json={"name": "   "})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


async def test_requires_authentication(client):
    assert (await client.get("/api/conversations")).status_code == 401
    bad = await client.get("/api/conversations", headers={"Authorization": "Bearer tsl_nope"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "unauthenticated"


async def test_update_preferences(client):
    user = await new_user(client)
    response = await client.patch("/api/me", headers=auth(user), json={
        "name": "Grace", "preferences": {"reasoning_effort": "high", "custom_instructions": "Use metric units."}})
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Grace"
    assert body["preferences"] == {"reasoning_effort": "high", "custom_instructions": "Use metric units."}
    invalid = await client.patch("/api/me", headers=auth(user), json={"preferences": {"reasoning_effort": "max"}})
    assert invalid.status_code == 422


async def test_conversation_crud(client):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    listing = (await client.get("/api/conversations", headers=auth(user))).json()["items"]
    assert [c["id"] for c in listing] == [cid]

    renamed = await client.patch(f"/api/conversations/{cid}", headers=auth(user), json={"title": " Trip  plan "})
    assert renamed.json()["title"] == "Trip plan"

    assert (await client.delete(f"/api/conversations/{cid}", headers=auth(user))).status_code == 204
    assert (await client.get(f"/api/conversations/{cid}", headers=auth(user))).status_code == 404
    assert (await client.get("/api/conversations", headers=auth(user))).json()["items"] == []


async def test_list_orders_by_recent_activity(client, worker):
    user = await new_user(client)
    first = await new_conversation(client, user)
    second = await new_conversation(client, user)
    await send(client, user, first, "bump")
    ids = [c["id"] for c in (await client.get("/api/conversations", headers=auth(user))).json()["items"]]
    assert ids == [first, second]


async def test_search_matches_titles_and_content(client, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    await send(client, user, cid, "Explain photosynthesis to a child")
    other = await new_conversation(client, user)
    await send(client, user, other, "Plan a week of dinners")

    hits = (await client.get("/api/conversations", params={"q": "PHOTOSYN"}, headers=auth(user))).json()["items"]
    assert [h["id"] for h in hits] == [cid]

    # The fake worker echoes the message, so this matches assistant content only.
    hits = (await client.get("/api/conversations", params={"q": "Echo: Plan"}, headers=auth(user))).json()["items"]
    assert [h["id"] for h in hits] == [other]
    assert "Echo: Plan" in hits[0]["snippet"]


async def test_users_cannot_touch_each_others_conversations(client, worker):
    alice, mallory = await new_user(client, "Alice"), await new_user(client, "Mallory")
    cid = await new_conversation(client, alice)
    status, events, _ = await send(client, alice, cid, "my secret plans")
    assert status == 200
    gid = events[0][1]["generation_id"]
    mid = events[0][1]["user_message"]["id"]

    h = auth(mallory)
    assert (await client.get(f"/api/conversations/{cid}", headers=h)).status_code == 404
    assert (await client.patch(f"/api/conversations/{cid}", headers=h, json={"title": "x"})).status_code == 404
    assert (await client.delete(f"/api/conversations/{cid}", headers=h)).status_code == 404
    assert (await client.post(f"/api/conversations/{cid}/messages", headers=h,
                              json={"content": "hi"})).status_code == 404
    assert (await client.post(f"/api/conversations/{cid}/regenerate", headers=h)).status_code == 404
    assert (await client.post(f"/api/conversations/{cid}/messages/{mid}/edit", headers=h,
                              json={"content": "x"})).status_code == 404
    assert (await client.get(f"/api/generations/{gid}/events", headers=h)).status_code == 404
    assert (await client.post(f"/api/generations/{gid}/cancel", headers=h)).status_code == 404
    assert (await client.get("/api/conversations", headers=h)).json()["items"] == []
    search = await client.get("/api/conversations", params={"q": "secret"}, headers=h)
    assert search.json()["items"] == []

    # Alice's data is untouched.
    conv = (await client.get(f"/api/conversations/{cid}", headers=auth(alice))).json()
    assert conv["title"] == "my secret plans" and len(conv["messages"]) == 2


async def test_delete_account_removes_everything(client, redis, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    await send(client, user, cid, "hello")
    uid = (await client.get("/api/me", headers=auth(user))).json()["id"]
    gid = (await client.get(f"/api/conversations/{cid}", headers=auth(user))).json()["messages"][-1]["generation_id"]
    assert (await client.delete("/api/me", headers=auth(user))).status_code == 204
    assert (await client.get("/api/me", headers=auth(user))).status_code == 401
    # Nothing tied to the user may survive: not the profile or conversations, and
    # not the generation event streams (they hold the reply text) or counters.
    leftovers = [k async for k in redis.scan_iter("*")
                 if k.startswith(("user:", "conv:", "auth:")) or uid in k or gid in k]
    assert leftovers == []


async def test_delete_conversation_removes_its_generation_streams(client, redis, worker):
    user = await new_user(client)
    cid = await new_conversation(client, user)
    await send(client, user, cid, "hello")
    gid = (await client.get(f"/api/conversations/{cid}", headers=auth(user))).json()["messages"][-1]["generation_id"]
    assert await redis.exists(f"gen:{gid}")
    assert (await client.delete(f"/api/conversations/{cid}", headers=auth(user))).status_code == 204
    assert [k async for k in redis.scan_iter(f"*{gid}*")] == []


async def test_errors_carry_request_id(client):
    response = await client.get("/api/conversations", headers={"X-Request-ID": "test-request-123"})
    assert response.headers["X-Request-ID"] == "test-request-123"
    assert response.json()["error"]["request_id"] == "test-request-123"


async def test_session_creation_is_rate_limited(redis):
    import httpx
    from main import create_app

    from .conftest import make_settings

    app = create_app(make_settings(sessions_per_hour_per_ip=2), redis=redis)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            for _ in range(2):
                assert (await c.post("/api/session", json={"name": "x"})).status_code == 201
            blocked = await c.post("/api/session", json={"name": "x"})
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert int(blocked.headers["Retry-After"]) > 0


async def test_health_and_meta(client, redis):
    assert (await client.get("/api/health")).json() == {"status": "ok", "redis": "up"}
    meta = (await client.get("/api/meta")).json()
    assert meta["model"] is None and meta["workers_online"] == 0
    assert meta["limits"]["max_message_chars"] == 8000


async def test_meta_counts_only_workers_with_a_recent_heartbeat(client, redis):
    import time

    now = int(time.time() * 1000)
    await redis.zadd("workers:alive", {"fresh": now, "stale": now - 60_000})
    assert (await client.get("/api/meta")).json()["workers_online"] == 1


async def test_app_wide_daily_cap_applies_across_users(redis, worker):
    """A public deployment shares one model quota: the cap counts every user's messages."""
    import httpx
    from main import create_app

    from .conftest import make_settings

    app = create_app(make_settings(generations_per_day_global=2), redis=redis)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            ada, bob = await new_user(c, "Ada"), await new_user(c, "Bob")
            assert (await send(c, ada, await new_conversation(c, ada), "one"))[0] == 200
            assert (await send(c, bob, await new_conversation(c, bob), "two"))[0] == 200
            status, _, blocked = await send(c, ada, await new_conversation(c, ada), "three")
    assert status == 429
    error = blocked.json()["error"]
    assert error["code"] == "rate_limited" and "everyone" in error["message"]
    assert int(blocked.headers["Retry-After"]) > 0
