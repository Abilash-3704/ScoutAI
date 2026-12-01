"""T25: HubSpot sync on Approval and CRM Exclusions. Seam: the REST API with a fake CrmConnector
(approve, list and retry syncs, run a Search); the HubSpot HTTP adapter is checked against a mock
transport at the bottom."""

import json
from datetime import UTC, datetime
from urllib.parse import parse_qs

import httpx
import pytest
from test_hubspot_connect import hubspot

from scout.crm import CrmError
from test_auth import signup
from test_draft_approval import approve_url
from test_draft_versions import first_draft
from test_companies import new_domain
from test_searches import hit, prepare_company, start as start_search
from test_hubspot_connect import complete, crm_client, start as start_connect  # noqa: F401


async def connect(client):
    await complete(client, await start_connect(client))


async def test_approving_with_hubspot_connected_adds_the_company_and_a_note(crm_client, fakes):
    company_id, ids, draft = await first_draft(crm_client, fakes)  # signs a user up
    await connect(crm_client)

    response = await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})

    assert response.status_code == 200, response.text
    [(domain, crm_id)] = fakes.crm.companies.items()
    [note] = fakes.crm.notes
    assert note["company_id"] == crm_id
    assert "Payroll" in note["text"] and "Acme builds payroll software." in note["text"]
    assert "CFO" in note["text"]  # the suggested contact role
    assert f"https://{domain}/" in note["text"]  # a source of a Fact the Draft used


async def syncs(client, status=None):
    params = {"status": status} if status else {}
    return (await client.get("/api/v1/integrations/hubspot/syncs", params=params)).json()


async def test_a_failed_sync_is_visible_and_retryable_and_never_blocks_the_approval(crm_client, fakes):
    company_id, ids, draft = await first_draft(crm_client, fakes)
    await connect(crm_client)
    fakes.crm.fail = True

    response = await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})

    assert response.status_code == 200 and response.json()["status"] == "approved"
    assert (await crm_client.get(f"/api/v1/accounts/{company_id}")).json()["status"] == "approved"
    [failed] = await syncs(crm_client, "failed")
    assert failed["error"] == "HubSpot is unavailable right now."
    assert failed["company_id"] == company_id

    fakes.crm.fail = False
    retried = await crm_client.post(f"/api/v1/integrations/hubspot/syncs/{failed['id']}/retry")

    assert retried.status_code == 200 and retried.json()["status"] == "synced"
    assert await syncs(crm_client, "failed") == []
    assert len(fakes.crm.companies) == 1 and len(fakes.crm.notes) == 1


async def test_retrying_a_synced_approval_adds_nothing_twice(crm_client, fakes):
    company_id, ids, draft = await first_draft(crm_client, fakes)
    await connect(crm_client)
    await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    [done] = await syncs(crm_client)

    again = await crm_client.post(f"/api/v1/integrations/hubspot/syncs/{done['id']}/retry")
    reapproved = await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})

    assert again.json()["status"] == "synced"
    assert reapproved.status_code == 409  # already approved: nothing new is recorded or sent
    assert len(await syncs(crm_client)) == 1
    assert len(fakes.crm.companies) == 1 and len(fakes.crm.notes) == 1


async def test_a_retry_after_the_company_was_created_does_not_create_it_again(crm_client, fakes):
    company_id, ids, draft = await first_draft(crm_client, fakes)
    await connect(crm_client)
    original = fakes.crm.add_note

    async def note_fails(*args):
        raise CrmError("note refused")

    fakes.crm.add_note = note_fails
    await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    [failed] = await syncs(crm_client, "failed")
    created = dict(fakes.crm.companies)
    fakes.crm.add_note = original
    fakes.crm.companies.clear()  # a duplicate create would now show up as a new entry

    await crm_client.post(f"/api/v1/integrations/hubspot/syncs/{failed['id']}/retry")

    assert created and fakes.crm.companies == {}
    assert len(fakes.crm.notes) == 1


async def test_one_user_cannot_see_or_retry_another_users_syncs(crm_client, fakes):
    company_id, ids, draft = await first_draft(crm_client, fakes)
    await connect(crm_client)
    await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    [mine] = await syncs(crm_client)
    await crm_client.post("/api/v1/auth/logout")
    await signup(crm_client)

    assert await syncs(crm_client) == []
    url = f"/api/v1/integrations/hubspot/syncs/{mine['id']}/retry"
    assert (await crm_client.post(url)).status_code == 404


async def test_a_user_without_hubspot_is_not_synced_at_all(crm_client, fakes):
    company_id, ids, draft = await first_draft(crm_client, fakes)

    response = await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})

    assert response.status_code == 200
    assert await syncs(crm_client) == []
    assert fakes.crm.calls_with == [] and fakes.crm.notes == []


async def test_after_disconnecting_a_retry_says_to_reconnect(crm_client, fakes):
    company_id, ids, draft = await first_draft(crm_client, fakes)
    await connect(crm_client)
    fakes.crm.fail = True
    await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    [failed] = await syncs(crm_client, "failed")
    await crm_client.delete("/api/v1/integrations/hubspot")

    retried = await crm_client.post(f"/api/v1/integrations/hubspot/syncs/{failed['id']}/retry")

    assert retried.json()["status"] == "failed" and "not connected" in retried.json()["error"]


async def test_an_expired_access_token_is_refreshed_and_the_new_tokens_stored(crm_client, fakes):
    company_id, ids, draft = await first_draft(crm_client, fakes)
    await connect(crm_client)  # the fake's tokens expire at 00:30
    fakes.clock.set(datetime(2026, 1, 1, 0, 29, tzinfo=UTC))  # inside the refresh margin

    fakes.crm.fail = True  # the sync fails after refreshing, so a retry has to reuse the new tokens
    await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    assert fakes.crm.refreshed_with == ["refresh-good-code"]
    [failed] = await syncs(crm_client, "failed")

    fakes.crm.fail = False
    fakes.clock.set(datetime(2026, 1, 1, 1, 0, tzinfo=UTC))  # past the old expiry, before 12:00
    await crm_client.post(f"/api/v1/integrations/hubspot/syncs/{failed['id']}/retry")

    assert fakes.crm.refreshed_with == ["refresh-good-code"]  # no second refresh
    assert fakes.crm.calls_with[-1] == "refreshed-1"
    assert len(await syncs(crm_client, "synced")) == 1


# --- CRM Exclusions ------------------------------------------------------------------------


async def search_domains(client, fakes, *domains):
    for d in domains:
        prepare_company(fakes, d)
    response = await start_search(client, fakes, ["q"], {"q": [hit(d) for d in domains]})
    assert response.status_code == 201, response.text
    return [m["domain"] for m in response.json()["matches"]]


async def test_companies_already_in_the_crm_are_kept_out_of_discovery(crm_client, fakes):
    await signup(crm_client)
    await connect(crm_client)
    known, fresh = new_domain(), new_domain()
    fakes.crm.existing_domains = {known.upper(), "https://www." + known + "/"}

    assert await search_domains(crm_client, fakes, known, fresh) == [fresh]


async def test_crm_companies_are_not_excluded_without_a_connection(crm_client, fakes):
    await signup(crm_client)
    known = new_domain()
    fakes.crm.existing_domains = {known}

    assert await search_domains(crm_client, fakes, known) == [known]
    assert fakes.crm.calls_with == []


async def test_an_unreadable_crm_does_not_fail_discovery(crm_client, fakes):
    await signup(crm_client)
    await connect(crm_client)
    domain = new_domain()
    fakes.crm.fail = True

    assert await search_domains(crm_client, fakes, domain) == [domain]


# --- the real adapter, against a mock HubSpot ----------------------------------------------


class MockHubSpot:
    """Just enough of HubSpot's companies, notes and token endpoints to see what we send."""

    def __init__(self, companies=None):
        self.companies = companies or {}  # id -> domain
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = json.loads(request.content) if request.content and request.content[:1] == b"{" else {}
        path = request.url.path
        if path == "/oauth/v1/token":
            return httpx.Response(
                200, json={"access_token": "new-a", "refresh_token": "new-r", "expires_in": 1800}
            )
        assert request.headers["authorization"] == "Bearer tok"
        if path == "/crm/v3/objects/companies/search":
            wanted = [f for g in body["filterGroups"] for f in g["filters"]]
            rows = [
                {"id": i, "properties": {"domain": d}}
                for i, d in self.companies.items()
                if not wanted or wanted[0].get("operator") != "EQ" or wanted[0]["value"] == d
            ]
            start = int(body.get("after", 0))
            page = rows[start : start + body["limit"]]
            out: dict = {"results": page}
            if start + body["limit"] < len(rows):
                out["paging"] = {"next": {"after": str(start + body["limit"])}}
            return httpx.Response(200, json=out)
        if path == "/crm/v3/objects/companies":
            new_id = f"c{len(self.companies) + 1}"
            self.companies[new_id] = body["properties"]["domain"]
            return httpx.Response(201, json={"id": new_id})
        if path == "/crm/v3/objects/notes":
            return httpx.Response(201, json={"id": "n1"})
        return httpx.Response(404)


async def test_the_adapter_finds_an_existing_company_by_domain_before_creating():
    mock = MockHubSpot({"c9": "acme.example"})
    adapter = hubspot(mock)

    assert await adapter.find_or_create_company("tok", "acme.example") == "c9"
    assert await adapter.find_or_create_company("tok", "new.example", "New Inc") == "c2"
    assert await adapter.find_or_create_company("tok", "new.example") == "c2"
    created = [r for r in mock.requests if r.url.path == "/crm/v3/objects/companies"]
    assert [json.loads(r.content)["properties"] for r in created] == [
        {"domain": "new.example", "name": "New Inc"}
    ]


async def test_the_adapter_adds_a_note_associated_with_the_company():
    mock = MockHubSpot()

    note_id = await hubspot(mock).add_note("tok", "c9", "Hello\nSources: x")

    assert note_id == "n1"
    sent = json.loads(mock.requests[-1].content)
    assert sent["properties"]["hs_note_body"] == "Hello\nSources: x"
    assert sent["properties"]["hs_timestamp"] == "2026-01-01T00:00:00+00:00"
    assert sent["associations"][0]["to"] == {"id": "c9"}
    assert sent["associations"][0]["types"][0]["associationTypeId"] == 190  # note -> company


async def test_the_adapter_reads_every_company_domain_across_pages_normalized():
    mock = MockHubSpot({f"c{i}": f"WWW.Co{i}.example" for i in range(205)})

    domains = await hubspot(mock).company_domains("tok")

    assert len(domains) == 205 and "co204.example" in domains


async def test_the_adapter_refreshes_tokens():
    mock = MockHubSpot()

    tokens = await hubspot(mock).refresh_tokens("old-r")

    form = parse_qs(mock.requests[-1].content.decode())
    assert form["grant_type"] == ["refresh_token"] and form["refresh_token"] == ["old-r"]
    assert (tokens.access_token, tokens.refresh_token) == ("new-a", "new-r")
    assert tokens.expires_at.isoformat() == "2026-01-01T00:30:00+00:00"


async def test_the_adapter_turns_hubspot_failures_into_crm_errors():
    def handler(request):
        return httpx.Response(401, json={"message": "expired"})

    def down(request):
        raise httpx.ConnectError("no route")

    for transport in (handler, down):
        with pytest.raises(CrmError):
            await hubspot(transport).add_note("tok", "c9", "x")
        with pytest.raises(CrmError):
            await hubspot(transport).find_or_create_company("tok", "a.example")
        with pytest.raises(CrmError):
            await hubspot(transport).company_domains("tok")


async def test_a_crash_after_the_note_was_added_does_not_add_it_again_on_retry(crm_client, fakes):
    company_id, ids, draft = await first_draft(crm_client, fakes)
    await connect(crm_client)
    real_clock = crm_client.app.state.deps.clock
    original = fakes.crm.add_note

    class CrashesOnce:
        armed = False

        def now(self):
            if self.armed:
                self.armed = False
                raise RuntimeError("the worker died")
            return real_clock.now()

    clock = CrashesOnce()

    async def note_then_crash(*args):
        result = await original(*args)
        clock.armed = True
        return result

    fakes.crm.add_note = note_then_crash
    crm_client.app.state.deps.clock = clock
    await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    fakes.crm.add_note = original
    crm_client.app.state.deps.clock = real_clock
    [stuck] = await syncs(crm_client)
    assert stuck["status"] != "synced" and len(fakes.crm.notes) == 1
    real_clock.set(datetime(2026, 1, 1, 1, tzinfo=UTC))  # long enough that nobody is still working on it

    retried = await crm_client.post(f"/api/v1/integrations/hubspot/syncs/{stuck['id']}/retry")

    assert retried.json()["status"] == "synced"
    assert len(fakes.crm.notes) == 1


async def test_two_retries_at_once_add_the_note_only_once(crm_client, fakes):
    import asyncio

    company_id, ids, draft = await first_draft(crm_client, fakes)
    await connect(crm_client)
    fakes.crm.fail = True
    await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    [failed] = await syncs(crm_client, "failed")
    fakes.crm.fail = False
    original = fakes.crm.find_or_create_company

    async def slow(*args):
        await asyncio.sleep(0.2)
        return await original(*args)

    fakes.crm.find_or_create_company = slow
    url = f"/api/v1/integrations/hubspot/syncs/{failed['id']}/retry"

    first, second = await asyncio.gather(crm_client.post(url), crm_client.post(url))

    assert sorted([first.status_code, second.status_code]) == [200, 409]
    assert len(fakes.crm.notes) == 1
    assert [s["status"] for s in await syncs(crm_client)] == ["synced"]


async def test_a_retry_after_reconnecting_does_not_reuse_ids_from_the_old_connection(crm_client, fakes):
    company_id, ids, draft = await first_draft(crm_client, fakes)
    await connect(crm_client)
    original = fakes.crm.add_note

    async def note_fails(*args):
        raise CrmError("note refused")

    fakes.crm.add_note = note_fails
    await crm_client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    [failed] = await syncs(crm_client, "failed")
    fakes.crm.add_note = original
    await crm_client.delete("/api/v1/integrations/hubspot")
    await connect(crm_client)
    fakes.crm.companies.clear()  # the new portal has never heard of this Company

    retried = await crm_client.post(f"/api/v1/integrations/hubspot/syncs/{failed['id']}/retry")

    assert retried.json()["status"] == "synced"
    [(domain, crm_id)] = fakes.crm.companies.items()  # created afresh in the new portal
    assert fakes.crm.notes[-1]["company_id"] == crm_id


async def test_listing_syncs_with_an_unknown_status_is_rejected(crm_client, fakes):
    await signup(crm_client)

    response = await crm_client.get("/api/v1/integrations/hubspot/syncs", params={"status": "bogus"})

    assert response.status_code == 422
