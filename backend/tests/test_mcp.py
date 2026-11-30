"""The MCP endpoint (Streamable HTTP, bearer token) and its tools (read tools and three guarded writes).
Seam: HTTP JSON-RPC to /api/v1/mcp, in-process, with fakes at the ports."""

import json

import httpx
from test_api_tokens import make_token
from test_auth import signup
from test_companies import HOME_TEXT, fact, llm_answer, new_domain, research
from test_searches import PLAN_MARKER, hit, start
from test_signals import NEWS_TEXT, funding

MCP = "/api/v1/mcp"
HEADERS = {"Accept": "application/json, text/event-stream"}


async def rpc(client, token, method, params=None, id_=1):
    headers = dict(HEADERS)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return await client.post(
        MCP,
        headers=headers,
        json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}},
    )


async def call(client, token, tool, **arguments):
    """Call a tool; returns (is_error, parsed JSON result or error text)."""
    response = await rpc(client, token, "tools/call", {"name": tool, "arguments": arguments})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    text = result["content"][0]["text"]
    return result.get("isError", False), (text if result.get("isError") else json.loads(text))


async def a_user_with_a_token(client):
    await signup(client)
    return (await make_token(client))["token"]


async def a_researched_company(client, fakes, with_search=True):
    """A Company with a verified funding Signal, found by one of the logged-in user's Searches."""
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.fetcher.pages[f"https://{d}/blog"] = NEWS_TEXT
    fakes.llm.responses.append(
        {
            **llm_answer(
                facts=[fact("description", "payroll software", f"https://{d}/", "payroll software")],
                name=d,
            ),
            "signals": [funding()(d)],
        }
    )
    company_id = (await research(client, d)).json()["id"]
    if with_search:
        response = await start(client, fakes, ["q"], {"q": [hit(d)]})
        assert response.status_code == 201
    return company_id, d


async def test_the_endpoint_needs_a_valid_bearer_token(client):
    await signup(client)  # a login cookie alone is not enough
    assert (await rpc(client, None, "tools/list")).status_code == 401
    assert (await rpc(client, "scout_nope", "tools/list")).status_code == 401


async def test_exactly_the_six_tools_with_agent_friendly_descriptions(client):
    token = await a_user_with_a_token(client)
    response = await rpc(client, token, "tools/list")
    tools = {t["name"]: t for t in response.json()["result"]["tools"]}

    assert set(tools) == {
        "search_accounts",
        "get_account",
        "list_signals",
        "draft_email",
        "add_to_watchlist",
        "export_accounts",
    }
    for tool in tools.values():
        assert len(tool["description"]) > 80
        assert all("description" in p for p in tool["inputSchema"]["properties"].values())


async def test_search_accounts_lists_the_users_accounts_with_their_scores(client, fakes):
    token = await a_user_with_a_token(client)
    company_id, domain = await a_researched_company(client, fakes)

    is_error, accounts = await call(client, token, "search_accounts")

    assert not is_error
    [account] = accounts
    assert account["company_id"] == company_id
    assert account["domain"] == domain
    assert account["status"] == "new"
    assert account["score"] is not None


async def test_search_accounts_filters_by_text_and_status(client, fakes):
    token = await a_user_with_a_token(client)
    _, domain = await a_researched_company(client, fakes)

    assert (await call(client, token, "search_accounts", query=domain[:6]))[1] != []
    assert (await call(client, token, "search_accounts", query="no-such-thing"))[1] == []
    assert (await call(client, token, "search_accounts", status="dismissed"))[1] == []
    is_error, message = await call(client, token, "search_accounts", status="bogus")
    assert is_error and "new" in message and "dismissed" in message


async def test_search_accounts_only_shows_the_token_owners_accounts(client, fakes):
    await a_user_with_a_token(client)
    await a_researched_company(client, fakes)
    await client.post("/api/v1/auth/logout")
    other = await a_user_with_a_token(client)

    assert (await call(client, other, "search_accounts"))[1] == []


async def test_search_accounts_can_list_one_searchs_matches_and_an_unknown_search_lists_recent_ones(
    client, fakes
):
    token = await a_user_with_a_token(client)
    company_id, _ = await a_researched_company(client, fakes)
    search_id = (await client.get("/api/v1/searches")).json()[0]["id"]

    _, accounts = await call(client, token, "search_accounts", search_id=search_id)
    assert [a["company_id"] for a in accounts] == [company_id]

    is_error, message = await call(client, token, "search_accounts", search_id=987654)
    assert is_error
    assert "987654" in message
    assert f"#{search_id}" in message and PLAN_MARKER in message


async def test_get_account_returns_facts_signals_and_sources(client, fakes):
    token = await a_user_with_a_token(client)
    company_id, domain = await a_researched_company(client, fakes)

    is_error, account = await call(client, token, "get_account", company=str(company_id))
    assert not is_error
    assert account["domain"] == domain
    assert account["status"] == "new"
    assert account["facts"][0]["source_url"] and account["facts"][0]["evidence"]
    assert account["signals"][0]["type"] == "funding"
    assert account["latest_match"]["score"] is not None
    # reading never creates the Account or changes it
    assert (await client.get(f"/api/v1/accounts/{company_id}")).json()["activity"] == []

    _, by_domain = await call(client, token, "get_account", company=domain)
    assert by_domain["company_id"] == company_id


async def test_get_account_for_something_unknown_says_how_to_find_a_valid_one(client, fakes):
    token = await a_user_with_a_token(client)

    is_error, message = await call(client, token, "get_account", company="424242")
    assert is_error and "424242" in message and "search_accounts" in message
    is_error, message = await call(client, token, "get_account", company="nowhere.example")
    assert is_error and "nowhere.example" in message and "search_accounts" in message


async def test_get_account_does_not_reveal_companies_the_user_never_met(client, fakes):
    await a_user_with_a_token(client)
    company_id, _ = await a_researched_company(client, fakes)
    await client.post("/api/v1/auth/logout")
    other = await a_user_with_a_token(client)

    is_error, _ = await call(client, other, "get_account", company=str(company_id))
    assert is_error


async def test_list_signals_for_one_company_or_across_all_accounts(client, fakes):
    token = await a_user_with_a_token(client)
    company_id, domain = await a_researched_company(client, fakes)

    _, one = await call(client, token, "list_signals", company=domain)
    assert [s["type"] for s in one] == ["funding"]
    assert one[0]["source_url"] and one[0]["evidence"] and one[0]["occurred_on"]

    _, everything = await call(client, token, "list_signals")
    assert [(s["company_id"], s["type"]) for s in everything] == [(company_id, "funding")]
    assert (await call(client, token, "list_signals", signal_type="hiring"))[1] == []


async def test_list_signals_filters_by_several_types_and_by_date(client, fakes):
    token = await a_user_with_a_token(client)
    await a_researched_company(client, fakes)  # one funding Signal, 2025-12-15

    both = await call(client, token, "list_signals", types=["hiring", "funding"])
    assert [s["type"] for s in both[1]] == ["funding"]
    assert (await call(client, token, "list_signals", types=["hiring", "launch"]))[1] == []
    assert (await call(client, token, "list_signals", signal_type="funding"))[1] != []

    assert len((await call(client, token, "list_signals", since="2025-12-15"))[1]) == 1
    assert (await call(client, token, "list_signals", since="2025-12-16"))[1] == []
    is_error, message = await call(client, token, "list_signals", since="last week")
    assert is_error and "since" in message and "YYYY-MM-DD" in message
    is_error, message = await call(client, token, "list_signals", types=["funding", "bogus"])
    assert is_error and "bogus" in message


async def test_a_company_the_user_researched_themselves_is_theirs_to_read(client, fakes):
    token = await a_user_with_a_token(client)
    company_id, _ = await a_researched_company(client, fakes, with_search=False)

    is_error, account = await call(client, token, "get_account", company=str(company_id))

    assert not is_error and account["company_id"] == company_id


async def test_a_revoked_token_stops_working_and_use_is_recorded(client):
    token = await a_user_with_a_token(client)
    assert (await rpc(client, token, "tools/list")).status_code == 200
    listed = (await client.get("/api/v1/tokens")).json()
    assert listed[0]["last_used_at"] is not None

    await client.delete(f"/api/v1/tokens/{listed[0]['id']}")
    assert (await rpc(client, token, "tools/list")).status_code == 401


async def test_tokens_are_hashed_at_rest(client):
    from sqlalchemy import create_engine, text

    from scout.config import Settings

    token = await a_user_with_a_token(client)
    engine = create_engine(Settings().database_url)
    with engine.connect() as conn:
        stored = [r[0] for r in conn.execute(text("select token_hash from api_tokens"))]
    engine.dispose()
    assert token not in stored
    assert all(len(h) == 64 for h in stored)


async def test_a_real_mcp_client_can_connect_and_call_a_tool(client, fakes):
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    token = await a_user_with_a_token(client)
    await a_researched_company(client, fakes)

    http = httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=client._transport.app),
        headers={"Authorization": f"Bearer {token}"},
    )
    async with http:
        transport = streamable_http_client("http://test" + MCP, http_client=http)
        async with Client(transport) as mcp_client:
            tools = await mcp_client.list_tools()
            assert len(tools.tools) == 6
            result = await mcp_client.call_tool("search_accounts", {})
            assert not result.is_error
