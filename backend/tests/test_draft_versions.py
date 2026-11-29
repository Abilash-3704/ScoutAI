"""T17: Draft versions, tones, Variants and subject suggestions. Seam: the REST API with a fake
LlmClient (same as test_drafts.py)."""

from test_auth import signup
from test_drafts import (
    EXTRACT,
    GENERATE,
    REWRITE,
    claims,
    drafts_url,
    email,
    start,
)

SUBJECTS = "Suggest subject lines"


def draft_url(company_id, draft_id, tail=""):
    return f"{drafts_url(company_id)}/{draft_id}{tail}"


async def first_draft(client, fakes, body="Acme builds payroll software.", subject="Payroll"):
    company_id, ids = await start(client, fakes)
    fakes.llm.when(GENERATE, email(body, subject))
    fakes.llm.when(EXTRACT, claims(("builds payroll software", ids["description"])))
    draft = (await client.post(drafts_url(company_id), json={"contact_role": "CFO"})).json()
    return company_id, ids, draft


async def test_editing_a_draft_appends_a_version_and_claim_checks_the_edit(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    assert draft["version"] == 1
    fakes.llm.rules.clear()
    fakes.llm.when(
        EXTRACT, claims(("founded in 2015", ids["founding_year"]), ("has 900 staff", None))
    )
    before = len(fakes.llm.prompts)

    edited = await client.put(
        draft_url(company_id, draft["id"]),
        json={"subject": "Hi CFO", "body": "Acme was founded in 2015 and has 900 staff."},
    )

    assert edited.status_code == 200, edited.text
    new = edited.json()
    assert new["id"] == draft["id"] and new["version"] == 2
    assert new["subject"] == "Hi CFO"
    assert new["body"] == "Acme was founded in 2015 and has 900 staff."
    assert new["fact_ids"] == [ids["founding_year"]]
    assert new["claim_check"]["status"] == "flagged"  # the user decides; no rewrite on an edit
    new_prompts = fakes.llm.prompts[before:]
    assert len(new_prompts) == 1 and EXTRACT in new_prompts[0]


async def test_old_versions_stay_viewable_and_the_list_shows_only_the_current_version(
    client, fakes
):
    company_id, ids, draft = await first_draft(client, fakes)
    fakes.llm.rules.clear()
    fakes.llm.when(EXTRACT, claims())
    await client.put(draft_url(company_id, draft["id"]), json={"subject": "S2", "body": "Second."})
    await client.put(draft_url(company_id, draft["id"]), json={"subject": "S3", "body": "Third."})

    versions = (await client.get(draft_url(company_id, draft["id"], "/versions"))).json()
    assert [(v["version"], v["body"]) for v in versions] == [
        (3, "Third."),
        (2, "Second."),
        (1, "Acme builds payroll software."),
    ]
    assert versions[-1]["claim_check"]["claims"][0]["fact_id"] == ids["description"]
    listed = (await client.get(drafts_url(company_id))).json()
    assert [(d["id"], d["version"]) for d in listed] == [(draft["id"], 3)]


async def test_editing_needs_non_blank_text_and_your_own_draft(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    url = draft_url(company_id, draft["id"])
    assert (await client.put(url, json={"subject": "x", "body": " "})).status_code == 422
    missing = draft_url(company_id, 99999)
    assert (await client.put(missing, json={"subject": "x", "body": "y"})).status_code == 404
    await client.post("/api/v1/auth/logout")
    await signup(client)
    assert (await client.put(url, json={"subject": "x", "body": "y"})).status_code == 404
    assert (await client.get(url + "/versions")).status_code == 404


async def test_regenerating_appends_a_new_version(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    fakes.llm.rules.clear()
    fakes.llm.when(GENERATE, email("Acme builds payroll software, again.", "Again"))
    fakes.llm.when(EXTRACT, claims(("builds payroll software", ids["description"])))

    r = await client.post(draft_url(company_id, draft["id"], "/regenerate"), json={})
    new = r.json()

    assert new["id"] == draft["id"] and new["version"] == 2 and new["subject"] == "Again"
    versions = (await client.get(draft_url(company_id, draft["id"], "/versions"))).json()
    assert [v["version"] for v in versions] == [2, 1]


async def test_switching_tone_regenerates_in_that_tone_with_a_claim_check(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    fakes.llm.rules.clear()
    fakes.llm.when(GENERATE, email("Acme has 900 employees and builds payroll software.", "Formal"))
    fakes.llm.when(REWRITE, email("Acme builds payroll software.", "Formal"))
    fakes.llm.when("has 900 employees and", claims(("has 900 employees", None)))
    fakes.llm.when(
        "Acme builds payroll software.", claims(("builds payroll software", ids["description"]))
    )

    r = await client.post(draft_url(company_id, draft["id"], "/regenerate"), json={"tone": "formal"})
    new = r.json()

    prompt = [p for p in fakes.llm.prompts if GENERATE in p][-1]
    assert "formal" in prompt.lower()
    assert new["tone"] == "formal" and new["version"] == 2
    assert new["claim_check"]["rewritten"] is True and new["claim_check"]["status"] == "passed"
    assert new["body"] == "Acme builds payroll software."


async def test_the_four_tones_work_and_others_are_rejected(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    url = draft_url(company_id, draft["id"], "/regenerate")
    for tone in ("friendly", "formal", "short", "direct"):
        r = await client.post(url, json={"tone": tone})
        assert r.status_code == 200 and r.json()["tone"] == tone
    assert (await client.post(url, json={"tone": "sarcastic"})).status_code == 422


async def test_variants_are_sibling_drafts_for_the_same_slot(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    fakes.llm.rules.clear()
    fakes.llm.when(GENERATE, email("Variant body one.", "V"))
    fakes.llm.when(EXTRACT, claims())

    made = await client.post(draft_url(company_id, draft["id"], "/variants"), json={"count": 2})

    assert made.status_code == 201, made.text
    variants = made.json()
    assert len(variants) == 2
    assert all(v["id"] != draft["id"] and v["version"] == 1 for v in variants)
    assert len({v["id"] for v in variants}) == 2
    assert all(v["contact_role"] == "CFO" and v["kind"] == "first_email" for v in variants)
    assert all(v["slot"] == draft["slot"] for v in variants)
    assert sum(GENERATE in p for p in fakes.llm.prompts) == 3  # first draft plus two
    listed = (await client.get(drafts_url(company_id))).json()
    assert {d["id"] for d in listed} == {draft["id"], *(v["id"] for v in variants)}
    # each variant has its own version history
    one = variants[0]
    await client.put(draft_url(company_id, one["id"]), json={"subject": "s", "body": "edited"})
    assert len((await client.get(draft_url(company_id, one["id"], "/versions"))).json()) == 2
    assert len((await client.get(draft_url(company_id, draft["id"], "/versions"))).json()) == 1


async def test_variant_count_is_two_or_three_and_each_is_asked_for_a_different_angle(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    url = draft_url(company_id, draft["id"], "/variants")
    for bad in (0, 1, 4):
        assert (await client.post(url, json={"count": bad})).status_code == 422
    fakes.llm.rules.clear()
    fakes.llm.when(GENERATE, email("A variant.", "V"))
    fakes.llm.when(EXTRACT, claims())
    await client.post(url, json={"count": 3})
    prompts = [p for p in fakes.llm.prompts if GENERATE in p][1:]
    assert len(prompts) == 3 and len(set(prompts)) == 3


async def test_subject_line_suggestions_do_not_change_the_draft(client, fakes):
    company_id, ids, draft = await first_draft(client, fakes)
    fakes.llm.when(
        SUBJECTS, {"subjects": ["Payroll, simplified", "A question for you", "  ", "Quick idea"]}
    )

    r = await client.post(draft_url(company_id, draft["id"], "/subjects"))

    assert r.status_code == 200, r.text
    assert r.json() == {"subjects": ["Payroll, simplified", "A question for you", "Quick idea"]}
    prompt = next(p for p in fakes.llm.prompts if SUBJECTS in p)
    assert "Acme builds payroll software." in prompt
    versions = (await client.get(draft_url(company_id, draft["id"], "/versions"))).json()
    assert [v["version"] for v in versions] == [1]
