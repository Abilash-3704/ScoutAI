"""Connect and disconnect HubSpot (Settings -> Integrations). Seam: the REST API with a fake
CrmConnector; the HubSpot HTTP adapter is checked separately against a mock transport."""

import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from cryptography.fernet import Fernet
from sqlalchemy import text
from test_auth import signup

from scout.app import create_app
from scout.config import Settings
from scout.crm import CrmError, CrmNotConfigured
from scout.hubspot import HttpHubSpot

KEY = Fernet.generate_key().decode()


@pytest_asyncio.fixture(loop_scope="session")
async def crm_client(fakes):
    app = create_app(Settings(secret_key=KEY), fakes)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            c.app = app
            yield c


async def start(client) -> str:
    response = await client.post("/api/v1/integrations/hubspot")
    assert response.status_code == 200, response.text
    return parse_qs(urlparse(response.json()["authorize_url"]).query)["state"][0]


async def complete(client, state, code="good-code"):
    return await client.get(
        "/api/v1/integrations/hubspot/callback",
        params={"code": code, "state": state},
        follow_redirects=False,
    )


async def stored_tokens(client, email: str) -> list[str]:
    async with client.app.state.db() as db:
        rows = await db.execute(
            text(
                "select i.encrypted_tokens from integrations i join users u on u.id = i.user_id "
                "where u.email = :email"
            ),
            {"email": email},
        )
        return list(rows.scalars())


async def test_connecting_stores_the_tokens_encrypted_and_shows_the_account(crm_client):
    address = (await signup(crm_client)).json()["email"]
    assert (await crm_client.get("/api/v1/integrations/hubspot")).json() == {"connected": False}

    response = await complete(crm_client, await start(crm_client))
    assert response.status_code == 303
    assert "hubspot=connected" in response.headers["location"]

    status = (await crm_client.get("/api/v1/integrations/hubspot")).json()
    assert status["connected"] is True
    assert status["account"] == "acme-portal.example"
    assert status["connected_at"]
    assert "token" not in json.dumps(status)

    [stored] = await stored_tokens(crm_client, address)
    assert "access-" not in stored and "refresh-" not in stored
    assert json.loads(Fernet(KEY).decrypt(stored))["refresh_token"] == "refresh-good-code"


async def test_a_failed_authorisation_connects_nothing(crm_client):
    await signup(crm_client)
    response = await complete(crm_client, await start(crm_client), code="denied")
    assert response.status_code == 303
    assert "hubspot=failed" in response.headers["location"]
    assert (await crm_client.get("/api/v1/integrations/hubspot")).json() == {"connected": False}


async def test_a_callback_needs_the_state_this_user_was_given(crm_client):
    await signup(crm_client)
    forged = await complete(crm_client, "not-a-real-state")
    assert "hubspot=failed" in forged.headers["location"]

    state = await start(crm_client)
    await crm_client.post("/api/v1/auth/logout")
    await signup(crm_client)  # a different user presents the first user's state
    stolen = await complete(crm_client, state)
    assert "hubspot=failed" in stolen.headers["location"]
    assert (await crm_client.get("/api/v1/integrations/hubspot")).json() == {"connected": False}


async def test_reconnecting_replaces_the_tokens_and_each_user_has_their_own(crm_client):
    address = (await signup(crm_client)).json()["email"]
    await complete(crm_client, await start(crm_client), code="one")
    await complete(crm_client, await start(crm_client), code="two")
    [stored] = await stored_tokens(crm_client, address)
    assert json.loads(Fernet(KEY).decrypt(stored))["refresh_token"] == "refresh-two"

    await crm_client.post("/api/v1/auth/logout")
    await signup(crm_client)
    assert (await crm_client.get("/api/v1/integrations/hubspot")).json() == {"connected": False}


async def test_disconnecting_removes_the_tokens_and_leaves_scout_working(crm_client):
    address = (await signup(crm_client)).json()["email"]
    await complete(crm_client, await start(crm_client))
    assert (await crm_client.delete("/api/v1/integrations/hubspot")).status_code == 204

    assert (await crm_client.get("/api/v1/integrations/hubspot")).json() == {"connected": False}
    assert await stored_tokens(crm_client, address) == []
    assert (await crm_client.get("/api/v1/profile")).status_code == 200
    assert (await crm_client.get("/api/v1/icps")).status_code == 200
    # disconnecting when nothing is connected is not an error
    assert (await crm_client.delete("/api/v1/integrations/hubspot")).status_code == 204


async def test_integrations_need_a_login(client):
    assert (await client.get("/api/v1/integrations/hubspot")).status_code == 401
    assert (await client.post("/api/v1/integrations/hubspot")).status_code == 401
    assert (await client.delete("/api/v1/integrations/hubspot")).status_code == 401


async def test_connecting_without_a_secret_key_says_what_to_set(client):
    await signup(client)
    response = await client.post("/api/v1/integrations/hubspot")
    assert response.status_code == 503
    assert "SCOUT_SECRET_KEY" in response.json()["detail"]


async def test_connecting_without_hubspot_credentials_says_what_to_set(fakes):
    class Unconfigured:
        def authorize_url(self, state, redirect_uri):
            raise CrmNotConfigured("Set SCOUT_HUBSPOT_CLIENT_ID and SCOUT_HUBSPOT_CLIENT_SECRET")

    fakes.crm = Unconfigured()
    app = create_app(Settings(secret_key=KEY), fakes)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            await signup(c)
            response = await c.post("/api/v1/integrations/hubspot")
    assert response.status_code == 503
    assert "SCOUT_HUBSPOT_CLIENT_ID" in response.json()["detail"]


# --- the real adapter, against a mock HubSpot ----------------------------------------------


def hubspot(handler) -> HttpHubSpot:
    return HttpHubSpot(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        client_id="cid",
        client_secret="csecret",
        now=lambda: datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_the_authorize_url_asks_for_the_scopes_scout_needs():
    url = urlparse(hubspot(lambda r: None).authorize_url("st", "https://scout.example/cb"))
    query = parse_qs(url.query)
    assert url.netloc == "app.hubspot.com"
    assert query["client_id"] == ["cid"] and query["state"] == ["st"]
    assert query["redirect_uri"] == ["https://scout.example/cb"]
    assert "crm.objects.companies.write" in query["scope"][0]


def test_an_adapter_without_credentials_refuses_to_build_a_url():
    unconfigured = HttpHubSpot(httpx.AsyncClient(), client_id=None, client_secret=None)
    with pytest.raises(CrmNotConfigured):
        unconfigured.authorize_url("st", "https://scout.example/cb")


async def test_exchanging_a_code_returns_tokens_and_the_portal():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/v1/token":
            form = parse_qs(request.content.decode())
            assert form["grant_type"] == ["authorization_code"] and form["code"] == ["c1"]
            assert form["client_secret"] == ["csecret"]
            return httpx.Response(
                200, json={"access_token": "a1", "refresh_token": "r1", "expires_in": 1800}
            )
        assert request.url.path == "/oauth/v1/access-tokens/a1"
        return httpx.Response(200, json={"hub_domain": "portal.example", "hub_id": 42})

    tokens = await hubspot(handler).exchange_code("c1", "https://scout.example/cb")
    assert (tokens.access_token, tokens.refresh_token) == ("a1", "r1")
    assert tokens.expires_at.isoformat() == "2026-01-01T00:30:00+00:00"
    assert tokens.account == "portal.example"


async def test_a_rejected_code_is_a_crm_error():
    with pytest.raises(CrmError):
        await hubspot(lambda r: httpx.Response(400, json={"status": "BAD_AUTH_CODE"})).exchange_code(
            "x", "https://scout.example/cb"
        )
