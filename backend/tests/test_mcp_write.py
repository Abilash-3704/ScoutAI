"""MCP write tools (draft_email, add_to_watchlist, export_accounts) and the guardrails that keep
Approval, contacted and CRM sync in the app. Seam: HTTP JSON-RPC to /api/v1/mcp, in-process."""

import csv
import io

from test_companies import HOME_TEXT, llm_answer, new_domain, research
from test_drafts import EXTRACT, GENERATE, PROFILE, REWRITE, claims, email
from test_mcp import a_researched_company, a_user_with_a_token, call, rpc
from test_searches import hit, start

SIX_TOOLS = {
    "search_accounts",
    "get_account",
    "list_signals",
    "draft_email",
    "add_to_watchlist",
    "export_accounts",
}
FORBIDDEN = ("approve", "reject", "contacted", "sync", "crm", "send", "dismiss", "bulk")


async def ready(client, fakes):
    token = await a_user_with_a_token(client)
    await client.put("/api/v1/profile", json=PROFILE)
    company_id, domain = await a_researched_company(client, fakes)
    return token, company_id, domain


async def export(client, token, **args):
    response = await rpc(client, token, "tools/call", {"name": "export_accounts", "arguments": args})
    result = response.json()["result"]
    return result.get("isError", False), result["content"][0]["text"]


def rows_of(text):
    return list(csv.DictReader(io.StringIO(text)))


async def test_draft_email_saves_a_claim_checked_pending_draft_in_the_app(client, fakes):
    token, company_id, domain = await ready(client, fakes)
    detail = (await client.get(f"/api/v1/companies/{company_id}")).json()
    fact_id = detail["facts"][0]["id"]
    fakes.llm.when(GENERATE, email("Acme sells payroll software.", "Payroll"))
    fakes.llm.when(EXTRACT, claims(("sells payroll software", fact_id)))

    is_error, draft = await call(
        client, token, "draft_email", company=domain, contact_role="CFO", tone="short"
    )

    assert not is_error, draft
    assert draft["status"] == "pending"
    assert draft["subject"] == "Payroll" and draft["claim_check"]["status"] == "passed"
    queue = (await client.get("/api/v1/drafts")).json()
    assert [(d["id"], d["status"]) for d in queue] == [(draft["id"], "pending")]


async def test_draft_email_flags_unsupported_claims_like_the_app_does(client, fakes):
    token, _, domain = await ready(client, fakes)
    fakes.llm.when(REWRITE, email("You raised a billion dollars."))
    fakes.llm.when(GENERATE, email("You raised a billion dollars."))
    fakes.llm.when(EXTRACT, claims(("raised a billion dollars", 999999)))

    _, draft = await call(client, token, "draft_email", company=domain, contact_role="CFO")

    assert draft["claim_check"]["status"] == "flagged"


async def test_draft_email_errors_say_how_to_recover(client, fakes):
    token, _, domain = await ready(client, fakes)

    is_error, message = await call(
        client, token, "draft_email", company="nope.example", contact_role="CFO"
    )
    assert is_error and "search_accounts" in message
    is_error, message = await call(client, token, "draft_email", company=domain, contact_role="  ")
    assert is_error and "contact_role" in message
    is_error, message = await call(
        client, token, "draft_email", company=domain, contact_role="CFO", tone="loud"
    )
    assert is_error and "friendly" in message and "direct" in message


async def test_draft_email_for_a_company_without_verified_facts_explains(client, fakes):
    token, _, _ = await ready(client, fakes)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.append(llm_answer(facts=[], name=d))
    await research(client, d)
    await start(client, fakes, ["q"], {"q": [hit(d)]})

    is_error, message = await call(client, token, "draft_email", company=d, contact_role="CFO")

    assert is_error and "verified Facts" in message


async def test_add_to_watchlist_adds_to_the_default_or_a_named_list(client, fakes):
    token, company_id, domain = await ready(client, fakes)

    is_error, result = await call(client, token, "add_to_watchlist", company=domain)
    assert not is_error and result["added"] is True
    is_error, again = await call(client, token, "add_to_watchlist", company=str(company_id))
    assert not is_error and again["added"] is False

    lists = (await client.get("/api/v1/watchlists")).json()
    assert [i["company_id"] for i in lists[0]["items"]] == [company_id]

    other = (await client.post("/api/v1/watchlists", json={"name": "Hot"})).json()
    _, named = await call(
        client, token, "add_to_watchlist", company=domain, watchlist_id=other["id"]
    )
    assert named["watchlist_id"] == other["id"] and named["added"] is True


async def test_add_to_watchlist_errors_say_how_to_recover(client, fakes):
    token, _, domain = await ready(client, fakes)
    await client.post("/api/v1/watchlists", json={"name": "Hot"})

    is_error, message = await call(client, token, "add_to_watchlist", company="nope.example")
    assert is_error and "search_accounts" in message
    is_error, message = await call(
        client, token, "add_to_watchlist", company=domain, watchlist_id=9999
    )
    assert is_error and "Hot" in message


async def test_export_accounts_returns_csv_text_with_only_the_users_accounts(client, fakes):
    token, _, domain = await ready(client, fakes)

    is_error, text = await export(client, token)

    assert not is_error
    [row] = rows_of(text)
    assert row["domain"] == domain and row["account_status"] == "new" and row["subject"] == ""

    await client.post("/api/v1/auth/logout")
    other = await a_user_with_a_token(client)
    assert rows_of((await export(client, other))[1]) == []


async def test_export_accounts_filters_and_validates(client, fakes):
    token, _, _ = await ready(client, fakes)

    assert rows_of((await export(client, token, query="zzz"))[1]) == []
    is_error, message = await export(client, token, status="bogus")
    assert is_error and "dismissed" in message
    is_error, message = await export(client, token, search_id=99999)
    assert is_error and "Searches" in message


async def test_no_tool_can_approve_mark_contacted_or_sync(client):
    from scout.mcp_server import build_mcp_server
    from scout.services import UserServices

    token = await a_user_with_a_token(client)
    listed = (await rpc(client, token, "tools/list")).json()["result"]["tools"]

    assert {t["name"] for t in listed} == SIX_TOOLS
    assert {t.name for t in await build_mcp_server().list_tools()} == SIX_TOOLS
    for tool in listed:  # nor does any tool accept an approval, contacted or CRM argument
        assert not any(w in tool["name"] for w in FORBIDDEN)
        for param in tool["inputSchema"]["properties"]:
            assert not any(w in param for w in ("approv", "contacted", "crm", "sync"))

    # The only object a tool can reach has no way to approve, mark contacted or sync.
    fields = {"db", "settings", "clock", "user", "app"}
    public = {n for n in dir(UserServices) if not n.startswith("_")} - fields
    assert public == SIX_TOOLS
