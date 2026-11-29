import uuid

import httpx
from asgi_lifespan import LifespanManager

from scout.app import create_app
from scout.config import Settings


async def signup(client):
    return await client.post(
        "/api/v1/auth/signup",
        json={"email": f"u-{uuid.uuid4().hex[:10]}@example.com", "password": "correct horse battery"},
    )


FULL = {
    "what_you_sell": "Payroll software",
    "who_it_helps": "Remote-first startups",
    "key_benefits": "Pay in 40 countries",
    "proof_points": "Used by 200 teams",
}


async def test_profile_requires_login(client):
    assert (await client.get("/api/v1/profile")).status_code == 401
    assert (await client.put("/api/v1/profile", json=FULL)).status_code == 401


async def test_new_user_has_empty_profile(client):
    await signup(client)
    response = await client.get("/api/v1/profile")
    assert response.status_code == 200
    assert response.json() == {k: "" for k in FULL}


async def test_saved_profile_is_returned_on_next_read(client):
    await signup(client)
    saved = await client.put("/api/v1/profile", json=FULL)
    assert saved.status_code == 200
    assert saved.json() == FULL
    assert (await client.get("/api/v1/profile")).json() == FULL


async def test_updating_replaces_values(client):
    await signup(client)
    await client.put("/api/v1/profile", json=FULL)
    edited = {**FULL, "what_you_sell": "Payroll and benefits"}
    await client.put("/api/v1/profile", json=edited)
    assert (await client.get("/api/v1/profile")).json() == edited


async def test_profile_survives_logout_and_login(client):
    creds = {"email": f"u-{uuid.uuid4().hex[:10]}@example.com", "password": "correct horse battery"}
    await client.post("/api/v1/auth/signup", json=creds)
    await client.put("/api/v1/profile", json=FULL)
    await client.post("/api/v1/auth/logout")
    await client.post("/api/v1/auth/login", json=creds)
    assert (await client.get("/api/v1/profile")).json() == FULL


async def test_users_cannot_see_each_others_profile(client, fakes):
    await signup(client)
    await client.put("/api/v1/profile", json=FULL)

    app = create_app(Settings(), fakes)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as other:
            await signup(other)
            assert (await other.get("/api/v1/profile")).json() == {k: "" for k in FULL}
            theirs = {k: "other " + v for k, v in FULL.items()}
            await other.put("/api/v1/profile", json=theirs)
            assert (await other.get("/api/v1/profile")).json() == theirs

    assert (await client.get("/api/v1/profile")).json() == FULL
