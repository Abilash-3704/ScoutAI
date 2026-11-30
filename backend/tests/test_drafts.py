"""First-email Drafts built only from verified Facts and the seller profile, with a claim
checker. Seam: the REST API with a fake LlmClient (generate, extract claims, rewrite)."""

from test_auth import signup
from test_companies import HOME_TEXT, fact, llm_answer, new_domain

GENERATE = "Write a first outreach email"
EXTRACT = "Extract every factual claim"
REWRITE = "Rewrite this email"

PROFILE = {
    "what_you_sell": "PayrollPal automation",
    "who_it_helps": "HR teams",
    "key_benefits": "saves ten hours a week",
    "proof_points": "trusted by 500 teams",
}


def drafts_url(company_id):
    return f"/api/v1/accounts/{company_id}/drafts"


def email(body, subject="Hello"):
    return {"subject": subject, "body": body}


def claims(*items):
    """Each item: (text, fact_id) or (text, 'profile')."""
    out = []
    for text, ref in items:
        if ref == "profile":
            out.append({"text": text, "source": "profile", "fact_id": None})
        else:
            out.append({"text": text, "source": "fact", "fact_id": ref})
    return {"claims": out}


async def company_with_facts(client, fakes):
    """A Company with two verified Facts; a third Fact is rejected (its quote is not on the page)."""
    domain = new_domain()
    home = f"https://{domain}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    fakes.llm.when(
        domain,
        llm_answer(
            facts=[
                fact("description", "payroll software", home, "Acme builds payroll software"),
                fact("founding_year", "2015", home, "Founded in 2015 in Berlin"),
                fact("location", "Mars colony", home, "never appears on the page"),
            ],
            name="Acme",
        ),
    )
    created = (await client.post("/api/v1/companies", json={"domain": domain})).json()
    by_kind = {f["kind"]: f["id"] for f in created["facts"]}
    assert "location" not in by_kind  # rejected, not displayed
    return created["id"], by_kind


async def start(client, fakes):
    await signup(client)
    await client.put("/api/v1/profile", json=PROFILE)
    return await company_with_facts(client, fakes)


async def test_the_llm_receives_only_verified_facts_plus_the_seller_profile(client, fakes):
    company_id, ids = await start(client, fakes)
    fakes.llm.when(EXTRACT, claims())
    fakes.llm.when(GENERATE, email("Hi, we help HR teams."))

    response = await client.post(drafts_url(company_id), json={"contact_role": "CFO"})

    assert response.status_code == 201, response.text
    prompt = next(p for p in fakes.llm.prompts if GENERATE in p)
    assert "payroll software" in prompt and "2015" in prompt
    assert "Mars colony" not in prompt  # rejected Fact
    assert "PayrollPal automation" in prompt and "trusted by 500 teams" in prompt
    assert "CFO" in prompt


async def test_a_draft_stores_the_fact_ids_used_and_the_claim_check_result(client, fakes):
    company_id, ids = await start(client, fakes)
    body = "Acme builds payroll software and was founded in 2015. PayrollPal saves ten hours a week."
    fakes.llm.when(GENERATE, email(body, "Payroll"))
    fakes.llm.when(
        EXTRACT,
        claims(
            ("builds payroll software", ids["description"]),
            ("founded in 2015", ids["founding_year"]),
            ("saves ten hours a week", "profile"),
        ),
    )

    draft = (await client.post(drafts_url(company_id), json={"contact_role": "CFO"})).json()

    assert draft["subject"] == "Payroll" and draft["body"] == body
    assert draft["contact_role"] == "CFO" and draft["kind"] == "first_email"
    assert draft["fact_ids"] == sorted([ids["description"], ids["founding_year"]])
    check = draft["claim_check"]
    assert check["status"] == "passed" and check["rewritten"] is False
    assert [c["mapped"] for c in check["claims"]] == [True, True, True]
    # facts and sources for the editor's hover
    shown = {f["id"]: f for f in draft["facts"]}
    assert shown[ids["founding_year"]]["evidence"] == "Founded in 2015 in Berlin"
    assert shown[ids["founding_year"]]["source_url"].startswith("https://")
    # persisted
    listed = (await client.get(drafts_url(company_id))).json()
    assert listed == [draft]


async def test_an_unmapped_claim_is_rewritten_once_and_passes_when_the_rewrite_is_grounded(
    client, fakes
):
    company_id, ids = await start(client, fakes)
    fakes.llm.when(GENERATE, email("Acme has 900 employees and builds payroll software."))
    fakes.llm.when(REWRITE, email("Acme builds payroll software."))
    # the first body has an unmapped claim; the rewritten body is clean
    fakes.llm.when("has 900 employees and", claims(("has 900 employees", None)))
    fakes.llm.when(
        "Acme builds payroll software.", claims(("builds payroll software", ids["description"]))
    )

    draft = (await client.post(drafts_url(company_id), json={"contact_role": "CFO"})).json()

    rewrite = next(p for p in fakes.llm.prompts if REWRITE in p)
    assert "has 900 employees" in rewrite
    assert draft["body"] == "Acme builds payroll software."
    assert draft["claim_check"]["status"] == "passed"
    assert draft["claim_check"]["rewritten"] is True
    assert sum(REWRITE in p for p in fakes.llm.prompts) == 1


async def test_claims_still_unmapped_after_one_rewrite_are_flagged(client, fakes):
    company_id, ids = await start(client, fakes)
    body = "Acme has 900 employees and builds payroll software."
    fakes.llm.when(GENERATE, email(body))
    fakes.llm.when(REWRITE, email(body))
    fakes.llm.when(
        EXTRACT,
        claims(("has 900 employees", None), ("builds payroll software", ids["description"])),
    )

    draft = (await client.post(drafts_url(company_id), json={"contact_role": "CFO"})).json()

    assert sum(REWRITE in p for p in fakes.llm.prompts) == 1  # one rewrite only
    check = draft["claim_check"]
    assert check["status"] == "flagged" and check["rewritten"] is True
    flagged = [c for c in check["claims"] if not c["mapped"]]
    assert [c["text"] for c in flagged] == ["has 900 employees"]
    assert draft["fact_ids"] == [ids["description"]]


async def test_a_claim_mapped_to_a_fact_that_is_not_verified_or_not_in_the_body_does_not_count(
    client, fakes
):
    company_id, ids = await start(client, fakes)
    body = "Acme builds payroll software on Mars."
    fakes.llm.when(GENERATE, email(body))
    fakes.llm.when(REWRITE, email(body))
    fakes.llm.when(
        EXTRACT,
        claims(
            ("on Mars", 999999),  # not a verified Fact of this Company
            ("a sentence the email never said", ids["description"]),  # not in the body
        ),
    )

    draft = (await client.post(drafts_url(company_id), json={"contact_role": "CFO"})).json()

    check = draft["claim_check"]
    assert [(c["text"], c["mapped"]) for c in check["claims"]] == [("on Mars", False)]
    assert check["status"] == "flagged"
    assert draft["fact_ids"] == []


async def test_no_verified_facts_means_no_draft_and_drafts_are_private_to_the_user(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = "nothing"
    fakes.llm.when(d, llm_answer(facts=[], name="Empty"))
    cid = (await client.post("/api/v1/companies", json={"domain": d})).json()["id"]

    response = await client.post(drafts_url(cid), json={"contact_role": "CFO"})
    assert response.status_code == 422
    assert not any(GENERATE in p for p in fakes.llm.prompts)

    other_company, _ = await company_with_facts(client, fakes)
    fakes.llm.when(GENERATE, email("Hi."))
    fakes.llm.when(EXTRACT, claims())
    posted = await client.post(drafts_url(other_company), json={"contact_role": "CFO"})
    assert posted.status_code == 201
    await client.post("/api/v1/auth/logout")
    await signup(client)
    assert (await client.get(drafts_url(other_company))).json() == []


async def test_drafts_require_login_and_a_contact_role(client, fakes):
    assert (await client.get(drafts_url(1))).status_code == 401
    company_id, _ = await start(client, fakes)
    response = await client.post(drafts_url(company_id), json={"contact_role": " "})
    assert response.status_code == 422
