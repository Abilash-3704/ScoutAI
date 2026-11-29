"""Regression tests for the M3 code-review findings. Seam: the REST API with a fake LlmClient."""

import asyncio
import csv
import io

from test_auth import signup
from test_companies import new_domain
from test_draft_approval import (
    account_status,
    approve_url,
    make_variants,
    reject_url,
)
from test_draft_versions import draft_url, first_draft
from test_drafts import EXTRACT, GENERATE, PROFILE, claims, drafts_url, email
from test_searches import hit, prepare_company, start as start_search
from test_sequences import FOLLOW_UP, NOTE, make_sequence, prepare, sequences_url


async def edit(client, fakes, company_id, draft, body="Edited text.", subject="Edited"):
    fakes.llm.when(EXTRACT, claims())
    return await client.put(
        draft_url(company_id, draft["id"]), json={"subject": subject, "body": body}
    )


# 2: Variants on a Sequence step must not break approving the Sequence
async def test_a_sequence_with_variants_on_a_step_can_still_be_approved(client, fakes):
    company_id, ids, response = await make_sequence(client, fakes)
    seq = response.json()
    follow = seq["drafts"][1]
    made = await client.post(
        draft_url(company_id, follow["id"], "/variants"), json={"count": 2}
    )
    assert made.status_code == 201, made.text

    current = (await client.get(sequences_url(company_id))).json()[0]
    assert [d["step_day"] for d in current["drafts"]] == [1, 4, 10]
    versions = {str(d["id"]): d["version"] for d in current["drafts"]}
    done = await client.post(
        sequences_url(company_id, f"/{seq['id']}/approve"), json={"versions": versions}
    )

    assert done.status_code == 200, done.text
    assert all(d["status"] == "approved" for d in done.json()["drafts"])


# 3: an approved Draft is final; no new unapproved version behind its back
async def test_an_approved_draft_cannot_be_edited_or_regenerated(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    await client.post(approve_url(company_id, draft["id"]), json={"version": 1})

    edited = await edit(client, fakes, company_id, draft)
    regen = await client.post(draft_url(company_id, draft["id"], "/regenerate"), json={})

    assert edited.status_code == 409 and regen.status_code == 409
    versions = await client.get(draft_url(company_id, draft["id"], "/versions"))
    assert [v["version"] for v in versions.json()] == [1]
    assert versions.json()[0]["status"] == "approved"


# 4: a rejected Draft can be improved and decided again
async def test_a_rejected_draft_can_be_edited_then_approved(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    await client.post(
        reject_url(company_id, draft["id"]), json={"version": 1, "reason": "Too salesy"}
    )

    v2 = (await edit(client, fakes, company_id, draft)).json()
    assert v2["version"] == 2 and v2["status"] == "pending"
    approved = await client.post(approve_url(company_id, draft["id"]), json={"version": 2})

    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved" and approved.json()["approved_version"] == 2
    assert await account_status(client, company_id) == "approved"


async def test_a_rejected_draft_can_be_rejected_again_after_an_edit(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    await client.post(reject_url(company_id, draft["id"]), json={"version": 1, "reason": "No"})
    await edit(client, fakes, company_id, draft)

    again = await client.post(
        reject_url(company_id, draft["id"]), json={"version": 2, "reason": "Still no"}
    )

    assert again.status_code == 200, again.text
    assert again.json()["reject_reason"] == "Still no"
    old = (await client.get(draft_url(company_id, draft["id"], "/versions"))).json()
    assert [(v["version"], v["status"], v["reject_reason"]) for v in old] == [
        (2, "rejected", "Still no"),
        (1, "rejected", "No"),
    ]


# 5: approving a dismissed Account undoes the dismissal's exclusion too
async def test_approving_a_draft_of_a_dismissed_account_removes_its_exclusion(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    await client.post(f"/api/v1/accounts/{company_id}/dismiss", json={"reason": "competitor"})
    assert len((await client.get("/api/v1/exclusions")).json()) == 1

    await client.post(approve_url(company_id, draft["id"]), json={"version": 1})

    assert await account_status(client, company_id) == "approved"
    assert (await client.get("/api/v1/exclusions")).json() == []


async def test_bulk_approving_a_dismissed_account_removes_its_exclusion(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    await client.post(f"/api/v1/accounts/{company_id}/dismiss", json={"reason": "competitor"})

    response = await client.post(
        "/api/v1/drafts/bulk-approve",
        json={"items": [{"company_id": company_id, "draft_id": draft["id"], "version": 1}]},
    )

    assert len(response.json()["approved"]) == 1
    assert (await client.get("/api/v1/exclusions")).json() == []


# 6: only true Variants close each other
async def test_an_earlier_approval_does_not_close_a_later_unrelated_draft(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    await client.post(approve_url(company_id, draft["id"]), json={"version": 1})
    fakes.llm.when(GENERATE, email("Another angle on payroll.", "Again"))
    fakes.llm.when(FOLLOW_UP, email("Following up.", "Re: Again"))

    later = await client.post(drafts_url(company_id), json={"contact_role": "CFO"})

    assert later.json()["status"] == "pending"
    seq = await client.post(sequences_url(company_id), json={"contact_role": "CFO"})
    assert {d["status"] for d in seq.json()["drafts"]} == {"pending"}


async def test_variants_still_close_each_other_even_after_edits(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    variants = await make_variants(client, fakes, company_id, draft)
    await edit(client, fakes, company_id, variants[1])

    await client.post(approve_url(company_id, variants[0]["id"]), json={"version": 1})

    listed = {d["id"]: d["status"] for d in (await client.get(drafts_url(company_id))).json()}
    assert listed[draft["id"]] == "closed" and listed[variants[1]["id"]] == "closed"


# 7 and 10: CSV export
async def export_rows(client, fakes, make):
    await signup(client)
    await client.put("/api/v1/profile", json=PROFILE)
    domain = new_domain()
    prepare_company(fakes, domain)
    search = (await start_search(client, fakes, ["q"], {"q": [hit(domain)]})).json()
    company_id = search["matches"][0]["company_id"]
    fakes.llm.rules.clear()
    fakes.llm.when(GENERATE, email("Hello there.", "Subj"))
    fakes.llm.when(FOLLOW_UP, email("Following up.", "Re: Subj"))
    fakes.llm.when(NOTE, {"body": "Hi, a short note."})
    fakes.llm.when(EXTRACT, claims())
    await make(company_id)
    response = await client.get(f"/api/v1/searches/{search['id']}/export.csv")
    return list(csv.DictReader(io.StringIO(response.text)))


async def test_csv_leaves_out_linkedin_notes_and_labels_each_step(client, fakes):
    async def make(company_id):
        note = (
            await client.post(
                f"/api/v1/accounts/{company_id}/linkedin-notes", json={"contact_role": "CFO"}
            )
        ).json()
        seq = (
            await client.post(sequences_url(company_id), json={"contact_role": "CFO"})
        ).json()
        versions = {str(d["id"]): d["version"] for d in seq["drafts"]}
        await client.post(
            sequences_url(company_id, f"/{seq['id']}/approve"), json={"versions": versions}
        )
        await client.post(approve_url(company_id, note["id"]), json={"version": 1})

    rows = await export_rows(client, fakes, make)

    assert [(r["kind"], r["step_day"]) for r in rows] == [
        ("first_email", "1"),
        ("follow_up_d4", "4"),
        ("follow_up_d10", "10"),
    ]
    assert "Hi, a short note." not in [r["body"] for r in rows]


def test_csv_cell_guard_covers_tab_and_carriage_return_too():
    # Draft text is trimmed on save, so this is defence in depth (e.g. a Company name); the
    # guard is a pure function with no API path that reaches a leading tab or CR.
    from scout.drafts import _cell

    assert [_cell(v) for v in ("\t=1", "\r=1", "=1", "+1", "-1", "@a", "ok", None)] == [
        "'\t=1", "'\r=1", "'=1", "'+1", "'-1", "'@a", "ok", ""
    ]


# 8: LinkedIn note rewrite and retry
async def test_an_overlong_linkedin_note_is_retried_once_before_failing(client, fakes):
    company_id, ids = await prepare(client, fakes)
    fakes.llm.rules[:] = [r for r in fakes.llm.rules if r[0] != NOTE]
    fakes.llm.responses[:] = [{"body": "x" * 301}, {"body": "Hi, short and sweet."}]

    response = await client.post(
        f"/api/v1/accounts/{company_id}/linkedin-notes", json={"contact_role": "CFO"}
    )

    assert response.status_code == 201, response.text
    assert response.json()["body"] == "Hi, short and sweet."


async def test_a_flagged_linkedin_note_is_rewritten_with_the_note_limit(client, fakes):
    company_id, ids = await prepare(client, fakes)
    fakes.llm.rules.clear()
    fakes.llm.when(NOTE, {"body": "Acme has 900 staff."})
    fakes.llm.when("Rewrite this", {"body": "Acme builds payroll software."})
    fakes.llm.when(EXTRACT, claims(("has 900 staff", None)))
    fakes.llm.prompts.clear()

    response = await client.post(
        f"/api/v1/accounts/{company_id}/linkedin-notes", json={"contact_role": "CFO"}
    )

    assert response.status_code == 201, response.text
    rewrite = next(p for p in fakes.llm.prompts if "Rewrite this" in p)
    assert "300 characters" in rewrite and "connection note" in rewrite


# 9: concurrent decisions on one Draft never 500
async def test_concurrent_approve_and_reject_give_one_winner_and_no_server_error(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)

    results = await asyncio.gather(
        client.post(approve_url(company_id, draft["id"]), json={"version": 1}),
        client.post(reject_url(company_id, draft["id"]), json={"version": 1, "reason": "No"}),
        client.post(approve_url(company_id, draft["id"]), json={"version": 1}),
    )

    codes = sorted(r.status_code for r in results)
    assert codes.count(200) == 1 and codes.count(409) == 2, codes
