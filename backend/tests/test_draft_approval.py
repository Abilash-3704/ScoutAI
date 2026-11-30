"""T18: approval, drafts queue, mark contacted, audit log and CSV export. Seam: the REST API with
a fake LlmClient (same as test_drafts.py)."""

import csv
import io

from test_auth import email as new_email
from test_auth import signup
from test_draft_versions import draft_url, first_draft
from test_drafts import EXTRACT, GENERATE, PROFILE, claims, drafts_url, email
from test_searches import hit, prepare_company, start
from test_companies import new_domain


def approve_url(company_id, draft_id):
    return draft_url(company_id, draft_id, "/approve")


def reject_url(company_id, draft_id):
    return draft_url(company_id, draft_id, "/reject")


async def account_status(client, company_id):
    return (await client.get(f"/api/v1/accounts/{company_id}")).json()["status"]


async def audit(client):
    return (await client.get("/api/v1/audit-log")).json()


async def make_variants(client, fakes, company_id, draft):
    fakes.llm.when(GENERATE, email("Variant text.", "Alt"))
    fakes.llm.when(EXTRACT, claims())
    return (
        await client.post(draft_url(company_id, draft["id"], "/variants"), json={"count": 2})
    ).json()


async def test_approving_a_specific_version_sets_the_account_to_approved(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)

    response = await client.post(approve_url(company_id, draft["id"]), json={"version": 1})

    assert response.status_code == 200, response.text
    approved = response.json()
    assert approved["id"] == draft["id"] and approved["version"] == 1
    assert approved["status"] == "approved" and approved["approved_version"] == 1
    assert await account_status(client, company_id) == "approved"
    listed = (await client.get(drafts_url(company_id))).json()
    assert listed[0]["status"] == "approved"


async def test_approval_must_name_the_current_version(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    fakes.llm.rules.clear()
    fakes.llm.when(EXTRACT, claims())
    await client.put(draft_url(company_id, draft["id"]), json={"subject": "S2", "body": "Two."})
    url = approve_url(company_id, draft["id"])

    assert (await client.post(url, json={})).status_code == 422
    assert (await client.post(url, json={"version": 9})).status_code == 404
    stale = await client.post(url, json={"version": 1})
    assert stale.status_code == 409  # the user has not seen version 2
    assert await account_status(client, company_id) == "new"
    assert (await client.post(url, json={"version": 2})).status_code == 200


async def test_approving_a_variant_closes_its_siblings(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    variants = await make_variants(client, fakes, company_id, draft)

    approved = await client.post(approve_url(company_id, variants[0]["id"]), json={"version": 1})
    assert approved.status_code == 200

    listed = {d["id"]: d for d in (await client.get(drafts_url(company_id))).json()}
    assert listed[variants[0]["id"]]["status"] == "approved"
    assert listed[draft["id"]]["status"] == "closed"
    assert listed[variants[1]["id"]]["status"] == "closed"
    closed = await client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    assert closed.status_code == 409


async def test_rejecting_needs_a_reason_and_keeps_the_account_status(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    url = reject_url(company_id, draft["id"])

    assert (await client.post(url, json={"version": 1, "reason": "  "})).status_code == 422
    done = await client.post(url, json={"version": 1, "reason": "Too salesy"})

    assert done.status_code == 200, done.text
    assert done.json()["status"] == "rejected"
    assert done.json()["reject_reason"] == "Too salesy"
    assert await account_status(client, company_id) == "new"


async def test_contacted_is_only_set_by_explicit_user_action(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    await client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    assert await account_status(client, company_id) == "approved"  # not contacted automatically

    response = await client.post(f"/api/v1/accounts/{company_id}/contacted")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "contacted"
    assert await account_status(client, company_id) == "contacted"


async def test_actions_write_audit_entries_with_who_what_when_and_version(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    variants = await make_variants(client, fakes, company_id, draft)
    await client.post(reject_url(company_id, draft["id"]), json={"version": 1, "reason": "Meh"})
    await client.post(approve_url(company_id, variants[0]["id"]), json={"version": 1})
    await client.post(f"/api/v1/accounts/{company_id}/contacted")

    entries = await audit(client)

    assert [e["action"] for e in entries] == ["reject", "approve", "mark_contacted"]
    reject, approve, contacted = entries
    assert reject["draft_id"] == draft["id"] and reject["version"] == 1
    assert reject["detail"] == "Meh"
    assert approve["draft_id"] == variants[0]["id"] and approve["version"] == 1
    assert contacted["draft_id"] == variants[0]["id"]  # the approved version that was acted on
    assert all(e["user_email"] and e["created_at"] for e in entries)
    assert all(e["company_id"] == company_id for e in entries)


async def test_contacting_through_the_status_patch_is_audited_too(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    await client.patch(f"/api/v1/accounts/{company_id}", json={"status": "contacted"})

    assert [e["action"] for e in await audit(client)] == ["mark_contacted"]


async def test_the_queue_lists_pending_drafts_across_accounts(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    variants = await make_variants(client, fakes, company_id, draft)
    await client.post(reject_url(company_id, draft["id"]), json={"version": 1, "reason": "No"})

    queue = (await client.get("/api/v1/drafts")).json()

    assert {d["id"] for d in queue} == {v["id"] for v in variants}
    assert all(d["status"] == "pending" and d["company_name"] == "Acme" for d in queue)
    assert all(d["account_status"] == "new" for d in queue)
    rejected = (await client.get("/api/v1/drafts?status=rejected")).json()
    assert [d["id"] for d in rejected] == [draft["id"]]
    assert (await client.get("/api/v1/drafts?status=bogus")).status_code == 422


async def test_the_queue_and_audit_log_are_private_to_the_user(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    await client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    await client.post("/api/v1/auth/logout")
    await signup(client, new_email())

    assert (await client.get("/api/v1/drafts?status=all")).json() == []
    assert (await client.get("/api/v1/audit-log")).json() == []
    other = await client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    assert other.status_code == 404


async def test_csv_export_lists_the_searchs_accounts_with_their_approved_drafts(client, fakes):
    await signup(client)
    await client.put("/api/v1/profile", json=PROFILE)
    a, b = new_domain(), new_domain()
    for d in (a, b):
        prepare_company(fakes, d)
    search = (
        await start(client, fakes, ["q"], {"q": [hit(a), hit(b)]})
    ).json()
    first, second = search["matches"]
    fakes.llm.rules.clear()  # the research rules would also match the draft prompts
    fakes.llm.when(GENERATE, email("Hello, \"quoted\"\nsecond line.", "Subj, one"))
    fakes.llm.when(EXTRACT, claims())
    draft = (
        await client.post(drafts_url(first["company_id"]), json={"contact_role": "CFO"})
    ).json()
    await client.post(approve_url(first["company_id"], draft["id"]), json={"version": 1})

    response = await client.get(f"/api/v1/searches/{search['id']}/export.csv")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert [r["domain"] for r in rows] == [a, b]
    assert rows[0]["account_status"] == "approved"
    assert rows[0]["contact_role"] == "CFO" and rows[0]["subject"] == "Subj, one"
    assert rows[0]["body"] == "Hello, \"quoted\"\nsecond line." and rows[0]["version"] == "1"
    assert rows[1]["account_status"] == "new" and rows[1]["body"] == ""
    assert second["company_id"]


async def test_csv_export_is_private_to_the_searchs_owner(client, fakes):
    await signup(client)
    d = new_domain()
    prepare_company(fakes, d)
    search = (await start(client, fakes, ["q"], {"q": [hit(d)]})).json()
    await client.post("/api/v1/auth/logout")
    await signup(client, new_email())

    assert (await client.get(f"/api/v1/searches/{search['id']}/export.csv")).status_code == 404
