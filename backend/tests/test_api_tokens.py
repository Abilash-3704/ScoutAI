"""Personal API tokens (Settings -> MCP). Seam: the REST API."""

from test_auth import signup


async def make_token(client, name="Claude Desktop"):
    response = await client.post("/api/v1/tokens", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


async def test_a_token_is_shown_once_and_then_listed_without_its_secret(client):
    await signup(client)
    created = await make_token(client)
    assert created["token"].startswith("scout_")
    assert created["name"] == "Claude Desktop"

    listed = (await client.get("/api/v1/tokens")).json()
    assert [t["name"] for t in listed] == ["Claude Desktop"]
    assert "token" not in listed[0]
    assert created["token"].startswith(listed[0]["prefix"])
    assert listed[0]["last_used_at"] is None


async def test_tokens_are_scoped_to_their_user_and_need_a_login(client):
    await signup(client)
    mine = await make_token(client)
    await client.post("/api/v1/auth/logout")
    assert (await client.get("/api/v1/tokens")).status_code == 401
    await signup(client)
    assert (await client.get("/api/v1/tokens")).json() == []
    assert (await client.delete(f"/api/v1/tokens/{mine['id']}")).status_code == 404


async def test_revoking_removes_the_token_from_the_list(client):
    await signup(client)
    created = await make_token(client)
    assert (await client.delete(f"/api/v1/tokens/{created['id']}")).status_code == 204
    assert (await client.get("/api/v1/tokens")).json() == []
    assert (await client.delete(f"/api/v1/tokens/{created['id']}")).status_code == 404
