"""T25: HubSpot sync on Approval and CRM Exclusions. Seam: the REST API with a fake CrmConnector
(approve, list and retry syncs, run a Search); the HubSpot HTTP adapter is checked against a mock
transport at the bottom."""

from datetime import UTC, datetime

from scout.crm import CrmError
from test_auth import signup
from test_draft_approval import approve_url
from test_draft_versions import first_draft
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
