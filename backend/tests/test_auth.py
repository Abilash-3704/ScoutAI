import uuid
from datetime import timedelta

import httpx
from asgi_lifespan import LifespanManager
from sqlalchemy import create_engine, text

from scout.app import create_app
from scout.config import Settings

PASSWORD = "correct horse battery"


def email() -> str:
    return f"user-{uuid.uuid4().hex[:10]}@example.com"


async def signup(client, address=None, remember_me=False, password=PASSWORD):
    return await client.post(
        "/api/v1/auth/signup",
        json={"email": address or email(), "password": password, "remember_me": remember_me},
    )


async def test_signup_logs_the_user_in(client):
    address = email()
    response = await signup(client, address)

    assert response.status_code == 201
    assert response.json()["email"] == address
    me = await client.get("/api/v1/auth/session")
    assert me.status_code == 200
    assert me.json()["email"] == address


async def test_protected_endpoint_without_login_is_401(client):
    assert (await client.get("/api/v1/auth/session")).status_code == 401


async def test_login_with_right_password_and_logout(client):
    address = email()
    await signup(client, address)
    await client.post("/api/v1/auth/logout")
    assert (await client.get("/api/v1/auth/session")).status_code == 401

    bad = await client.post(
        "/api/v1/auth/login", json={"email": address, "password": "wrong pass!!"}
    )
    assert bad.status_code == 401
    unknown = await client.post(
        "/api/v1/auth/login", json={"email": email(), "password": PASSWORD}
    )
    assert unknown.status_code == 401
    assert unknown.json() == bad.json()

    ok = await client.post(
        "/api/v1/auth/login", json={"email": address.upper(), "password": PASSWORD}
    )
    assert ok.status_code == 200
    assert (await client.get("/api/v1/auth/session")).status_code == 200


async def test_duplicate_signup_is_rejected(client):
    address = email()
    await signup(client, address)
    again = await signup(client, address.upper())
    assert again.status_code == 409


async def test_short_password_is_rejected(client):
    assert (await signup(client, password="short")).status_code == 422


async def test_logout_deletes_the_session_server_side(client):
    await signup(client)
    token = client.cookies["scout_session"]
    await client.post("/api/v1/auth/logout")

    # Replaying the old cookie must fail: the session is gone, not just the cookie.
    client.cookies.clear()
    client.cookies.set("scout_session", token)
    assert (await client.get("/api/v1/auth/session")).status_code == 401


async def test_remember_me_gives_a_30_day_persistent_cookie(client):
    response = await signup(client, remember_me=True)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert f"max-age={30 * 24 * 3600}" in cookie


async def test_without_remember_me_the_cookie_is_a_browser_session_cookie(client):
    response = await signup(client, remember_me=False)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "max-age" not in cookie
    assert "expires" not in cookie


async def test_remembered_session_lasts_30_days_then_expires(client, fakes):
    await signup(client, remember_me=True)
    start = fakes.clock.now()

    fakes.clock.set(start + timedelta(days=29))
    assert (await client.get("/api/v1/auth/session")).status_code == 200
    fakes.clock.set(start + timedelta(days=31))
    assert (await client.get("/api/v1/auth/session")).status_code == 401


async def test_non_remembered_session_does_not_last_30_days(client, fakes):
    await signup(client, remember_me=False)
    fakes.clock.set(fakes.clock.now() + timedelta(days=2))
    assert (await client.get("/api/v1/auth/session")).status_code == 401


async def test_session_survives_an_app_restart(client, fakes):
    """A brand-new app instance (as after a server/Docker restart) accepts the old cookie."""
    await signup(client, remember_me=True)
    token = client.cookies["scout_session"]

    restarted = create_app(Settings(), fakes)
    async with LifespanManager(restarted):
        transport = httpx.ASGITransport(app=restarted)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c2:
            c2.cookies.set("scout_session", token)
            response = await c2.get("/api/v1/auth/session")
    assert response.status_code == 200


async def test_plaintext_password_is_never_stored(client):
    address = email()
    await signup(client, address)
    engine = create_engine(Settings().database_url)
    with engine.connect() as conn:
        stored = conn.execute(
            text("select password_hash from users where email = :e"), {"e": address}
        ).scalar_one()
    engine.dispose()
    assert PASSWORD not in stored
    assert stored.startswith("$argon2")


async def test_two_users_each_only_see_themselves(client):
    a, b = email(), email()
    await signup(client, a)
    token_a = client.cookies["scout_session"]
    client.cookies.clear()
    await signup(client, b)
    assert (await client.get("/api/v1/auth/session")).json()["email"] == b
    client.cookies.clear()
    client.cookies.set("scout_session", token_a)
    assert (await client.get("/api/v1/auth/session")).json()["email"] == a
