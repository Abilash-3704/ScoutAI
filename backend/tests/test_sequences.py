"""T19: Sequences, the LinkedIn note and bulk approve. Seam: the REST API with a fake LlmClient
(same as test_drafts.py)."""

from test_draft_approval import account_status, approve_url, audit
from test_draft_versions import draft_url, first_draft
from test_drafts import EXTRACT, GENERATE, claims, drafts_url, email, start

FOLLOW_UP = "Write a follow-up email"
NOTE = "Write a LinkedIn connection note"


def sequences_url(company_id, tail=""):
    return f"/api/v1/accounts/{company_id}/sequences{tail}"


async def prepare(client, fakes):
    company_id, ids = await start(client, fakes)
    fakes.llm.when(GENERATE, email("Acme builds payroll software.", "Payroll"))
    fakes.llm.when(FOLLOW_UP, email("Following up on payroll.", "Re: Payroll"))
    fakes.llm.when(NOTE, {"body": "Hi, I saw Acme builds payroll software."})
    fakes.llm.when(EXTRACT, claims(("builds payroll software", ids["description"])))
    return company_id, ids


async def make_sequence(client, fakes, **extra):
    company_id, ids = await prepare(client, fakes)
    response = await client.post(sequences_url(company_id), json={"contact_role": "CFO", **extra})
    return company_id, ids, response


async def test_generating_a_sequence_writes_a_first_email_and_follow_ups(client, fakes):
    company_id, ids, response = await make_sequence(client, fakes)

    assert response.status_code == 201, response.text
    seq = response.json()
    assert [d["step_day"] for d in seq["drafts"]] == [1, 4, 10]
    assert [d["kind"] for d in seq["drafts"]] == ["first_email", "follow_up_d4", "follow_up_d10"]
    assert all(d["sequence_id"] == seq["id"] and d["contact_role"] == "CFO" for d in seq["drafts"])
    assert len({d["id"] for d in seq["drafts"]}) == 3
    assert all(d["claim_check"]["status"] == "passed" for d in seq["drafts"])
    follow_prompt = next(p for p in fakes.llm.prompts if FOLLOW_UP in p)
    assert "Acme builds payroll software." in follow_prompt  # follows up on the first email
    listed = (await client.get(sequences_url(company_id))).json()
    assert [s["id"] for s in listed] == [seq["id"]]
    assert [d["step_day"] for d in listed[0]["drafts"]] == [1, 4, 10]


async def test_sequence_days_can_be_chosen_and_are_validated(client, fakes):
    company_id, ids = await prepare(client, fakes)
    url = sequences_url(company_id)

    assert (await client.post(url, json={"contact_role": "CFO", "days": [1]})).status_code == 422
    assert (await client.post(url, json={"contact_role": "CFO", "days": [5, 5]})).status_code == 422
    ok = await client.post(url, json={"contact_role": "CFO", "days": [3, 7, 14]})
    assert [d["step_day"] for d in ok.json()["drafts"]] == [1, 3, 7, 14]


async def test_approving_a_sequence_approves_every_draft_at_its_current_version(client, fakes):
    company_id, ids, response = await make_sequence(client, fakes)
    seq = response.json()
    follow = seq["drafts"][1]
    fakes.llm.rules.clear()
    fakes.llm.when(EXTRACT, claims())
    edited = await client.put(
        draft_url(company_id, follow["id"]), json={"subject": "S2", "body": "Second try."}
    )
    assert edited.json()["version"] == 2
    versions = {str(d["id"]): d["version"] for d in seq["drafts"]}
    url = sequences_url(company_id, f"/{seq['id']}/approve")

    stale = await client.post(url, json={"versions": versions})
    assert stale.status_code == 409  # the user has not seen version 2 of the follow-up
    assert await account_status(client, company_id) == "new"
    assert await audit(client) == []

    versions[str(follow["id"])] = 2
    done = await client.post(url, json={"versions": versions})

    assert done.status_code == 200, done.text
    drafts = done.json()["drafts"]
    assert all(d["status"] == "approved" for d in drafts)
    assert {d["id"]: d["approved_version"] for d in drafts}[follow["id"]] == 2
    assert await account_status(client, company_id) == "approved"
    entries = await audit(client)
    assert [e["action"] for e in entries] == ["approve"] * 3
    assert {(e["draft_id"], e["version"]) for e in entries} == {
        (d["id"], 2 if d["id"] == follow["id"] else 1) for d in seq["drafts"]
    }


async def test_a_sequence_must_list_all_its_drafts_and_is_all_or_nothing(client, fakes):
    company_id, ids, response = await make_sequence(client, fakes)
    seq = response.json()
    first = seq["drafts"][0]
    url = sequences_url(company_id, f"/{seq['id']}/approve")
    partial = await client.post(url, json={"versions": {str(first["id"]): 1}})
    assert partial.status_code == 422

    await client.post(approve_url(company_id, first["id"]), json={"version": 1})
    full = await client.post(url, json={"versions": {str(d["id"]): 1 for d in seq["drafts"]}})

    assert full.status_code == 409  # one Draft is already approved
    listed = (await client.get(sequences_url(company_id))).json()[0]["drafts"]
    assert [d["status"] for d in listed] == ["approved", "pending", "pending"]
    assert len(await audit(client)) == 1


async def test_a_linkedin_note_is_a_copy_only_draft(client, fakes):
    company_id, ids = await prepare(client, fakes)

    response = await client.post(
        f"/api/v1/accounts/{company_id}/linkedin-notes", json={"contact_role": "CFO"}
    )

    assert response.status_code == 201, response.text
    note = response.json()
    assert note["kind"] == "linkedin_note" and note["copy_only"] is True
    assert note["subject"] == "" and note["body"].startswith("Hi, I saw Acme")
    assert note["claim_check"]["status"] == "passed"
    listed = (await client.get(drafts_url(company_id))).json()
    assert listed[0]["id"] == note["id"] and listed[0]["copy_only"] is True
    # otherwise a normal Draft: editable (no subject) and approvable
    fakes.llm.rules.clear()
    fakes.llm.when(EXTRACT, claims())
    edited = await client.put(draft_url(company_id, note["id"]), json={"body": "Hello there."})
    assert edited.status_code == 200 and edited.json()["subject"] == ""
    approved = await client.post(approve_url(company_id, note["id"]), json={"version": 2})
    assert approved.status_code == 200


async def test_a_linkedin_note_over_300_characters_is_refused(client, fakes):
    company_id, ids = await prepare(client, fakes)
    fakes.llm.rules.insert(0, (NOTE, {"body": "x" * 301}))

    response = await client.post(
        f"/api/v1/accounts/{company_id}/linkedin-notes", json={"contact_role": "CFO"}
    )

    assert response.status_code == 502


async def test_regenerating_a_follow_up_writes_a_follow_up(client, fakes):
    company_id, ids, response = await make_sequence(client, fakes)
    follow = response.json()["drafts"][1]
    fakes.llm.prompts.clear()

    regen = await client.post(draft_url(company_id, follow["id"], "/regenerate"), json={})

    assert regen.status_code == 200, regen.text
    assert regen.json()["kind"] == "follow_up_d4" and regen.json()["version"] == 2
    assert any(FOLLOW_UP in p for p in fakes.llm.prompts)
    assert not any(GENERATE in p for p in fakes.llm.prompts)


async def test_bulk_approve_writes_an_audit_entry_per_draft(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    fakes.llm.when(NOTE, {"body": "Hi from Acme."})
    note = (
        await client.post(
            f"/api/v1/accounts/{company_id}/linkedin-notes", json={"contact_role": "CFO"}
        )
    ).json()
    items = [
        {"company_id": company_id, "draft_id": d["id"], "version": d["version"]}
        for d in (draft, note)
    ]

    response = await client.post("/api/v1/drafts/bulk-approve", json={"items": items})

    assert response.status_code == 200, response.text
    assert [r["draft_id"] for r in response.json()["approved"]] == [draft["id"], note["id"]]
    assert response.json()["skipped"] == []
    entries = await audit(client)
    assert [(e["action"], e["draft_id"], e["version"]) for e in entries] == [
        ("approve", draft["id"], 1),
        ("approve", note["id"], 1),
    ]
    assert all(e["detail"] == "bulk approve" for e in entries)
    assert await account_status(client, company_id) == "approved"
    assert (await client.get("/api/v1/drafts")).json() == []


async def test_bulk_approve_only_takes_high_confidence_drafts_and_reports_the_rest(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    fakes.llm.rules.clear()
    fakes.llm.when(EXTRACT, claims(("has 900 staff", None)))
    flagged = (
        await client.put(
            draft_url(company_id, draft["id"]), json={"subject": "S", "body": "It has 900 staff."}
        )
    ).json()
    assert flagged["claim_check"]["status"] == "flagged"

    response = await client.post(
        "/api/v1/drafts/bulk-approve",
        json={
            "items": [
                {"company_id": company_id, "draft_id": draft["id"], "version": 2},
                {"company_id": company_id, "draft_id": 99999, "version": 1},
            ]
        },
    )

    assert response.status_code == 200
    assert response.json()["approved"] == []
    reasons = {s["draft_id"]: s["reason"] for s in response.json()["skipped"]}
    assert "claim" in reasons[draft["id"]].lower() and 99999 in reasons
    assert await audit(client) == []
    assert await account_status(client, company_id) == "new"


async def test_queue_exposes_sequence_and_copy_only_fields(client, fakes):
    company_id, ids, response = await make_sequence(client, fakes)
    queue = (await client.get("/api/v1/drafts")).json()
    assert {d["sequence_id"] for d in queue} == {response.json()["id"]}
    assert sorted(d["step_day"] for d in queue) == [1, 4, 10]
    assert all(d["copy_only"] is False for d in queue)
