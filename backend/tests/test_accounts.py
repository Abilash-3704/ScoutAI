"""Accounts (one user's relationship with a Company), dismissal and Exclusions.
Seam: the REST API with fakes at the ports."""

from test_auth import PASSWORD, email, signup
from test_companies import HOME_TEXT, fact, llm_answer, new_domain
from test_searches import PLAN_MARKER, hit, prepare_company, start


async def make_company(client, fakes, domain=None, facts=None):
    domain = domain or new_domain()
    fakes.fetcher.pages[f"https://{domain}/"] = HOME_TEXT
    fakes.llm.when(
        domain,
        llm_answer(
            facts=facts
            or [fact("description", "payroll software", f"https://{domain}/", "payroll software")],
            name=domain,
        ),
    )
    response = await client.post("/api/v1/companies", json={"domain": domain})
    assert response.status_code in (200, 201), response.text
    return response.json()["id"], domain


def account_url(company_id):
    return f"/api/v1/accounts/{company_id}"


async def switch_to_new_user(client):
    await client.post("/api/v1/auth/logout")
    await signup(client)


async def found_domains(client, fakes, domains, query=PLAN_MARKER):
    body = (
        await start(client, fakes, ["q"], {"q": [hit(d) for d in domains]}, query=query)
    ).json()
    return [m["domain"] for m in body["matches"]]


async def test_an_account_starts_new_and_status_changes_are_recorded_in_its_activity(client, fakes):
    await signup(client)
    company_id, _ = await make_company(client, fakes)

    fresh = (await client.get(account_url(company_id))).json()
    assert fresh["status"] == "new"
    assert fresh["notes"] == ""
    assert fresh["activity"] == []

    response = await client.patch(account_url(company_id), json={"status": "reviewing"})
    assert response.status_code == 200
    await client.patch(account_url(company_id), json={"notes": "Talked to Jane"})
    body = (await client.get(account_url(company_id))).json()

    assert body["status"] == "reviewing"
    assert body["notes"] == "Talked to Jane"
    kinds = [(a["kind"], a["from_status"], a["to_status"]) for a in body["activity"]]
    assert kinds == [("status_change", "new", "reviewing"), ("note_updated", None, None)]


async def test_an_unknown_status_or_company_is_rejected(client, fakes):
    await signup(client)
    company_id, _ = await make_company(client, fakes)

    assert (await client.patch(account_url(company_id), json={"status": "won"})).status_code == 422
    assert (await client.get(account_url(99999999))).status_code == 404


async def test_two_users_see_independent_account_state_for_the_same_company(client, fakes):
    await signup(client)
    company_id, _ = await make_company(client, fakes)
    await client.patch(account_url(company_id), json={"status": "contacted", "notes": "mine"})
    await switch_to_new_user(client)

    other = (await client.get(account_url(company_id))).json()

    assert other["status"] == "new"
    assert other["notes"] == ""
    assert other["activity"] == []


async def test_dismissing_needs_a_reason_from_the_fixed_list_and_keeps_the_optional_note(
    client, fakes
):
    await signup(client)
    company_id, _ = await make_company(client, fakes)
    url = account_url(company_id) + "/dismiss"

    assert (await client.post(url, json={"reason": "meh"})).status_code == 422
    assert (await client.post(url, json={})).status_code == 422
    response = await client.post(url, json={"reason": "too_small", "note": "5 people"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "dismissed"
    assert body["dismissal_reason"] == "too_small"
    assert body["dismissal_note"] == "5 people"
    last = body["activity"][-1]
    assert (last["kind"], last["to_status"], last["detail"]) == (
        "dismissed",
        "dismissed",
        "too_small: 5 people",
    )


async def test_dismissed_contacted_and_approved_companies_never_appear_in_a_search(client, fakes):
    await signup(client)
    keep, dismissed, contacted, approved = (new_domain() for _ in range(4))
    ids = {}
    for d in (keep, dismissed, contacted, approved):
        prepare_company(fakes, d)
        ids[d] = (await client.post("/api/v1/companies", json={"domain": d})).json()["id"]
    await client.post(account_url(ids[dismissed]) + "/dismiss", json={"reason": "bad_timing"})
    await client.patch(account_url(ids[contacted]), json={"status": "contacted"})
    await client.patch(account_url(ids[approved]), json={"status": "contacted"})

    found = await found_domains(client, fakes, [dismissed, keep, contacted, approved])

    assert found == [keep]


async def test_another_users_dismissal_does_not_hide_a_company_from_my_search(client, fakes):
    await signup(client)
    domain = new_domain()
    prepare_company(fakes, domain)
    company_id = (await client.post("/api/v1/companies", json={"domain": domain})).json()["id"]
    await client.post(account_url(company_id) + "/dismiss", json={"reason": "bad_timing"})
    await switch_to_new_user(client)

    assert await found_domains(client, fakes, [domain], query="payroll buyers b") == [domain]


async def test_exclusion_lists_hold_companies_domains_and_industries_per_user(client, fakes):
    await signup(client)
    r = await client.post(
        "/api/v1/exclusions", json={"kind": "domain", "value": " https://www.Rival.com/x "}
    )
    assert r.status_code == 201
    assert r.json()["value"] == "rival.com"
    await client.post("/api/v1/exclusions", json={"kind": "industry", "value": "Gambling"})
    again = await client.post("/api/v1/exclusions", json={"kind": "domain", "value": "rival.com"})
    assert again.status_code == 200  # no duplicate entries

    bad_domain = await client.post("/api/v1/exclusions", json={"kind": "domain", "value": "no dom"})
    bad_kind = await client.post("/api/v1/exclusions", json={"kind": "colour", "value": "red"})
    assert bad_domain.status_code == 422
    assert bad_kind.status_code == 422

    entries = (await client.get("/api/v1/exclusions")).json()
    assert sorted((e["kind"], e["value"]) for e in entries) == [
        ("domain", "rival.com"),
        ("industry", "Gambling"),
    ]
    await switch_to_new_user(client)
    assert (await client.get("/api/v1/exclusions")).json() == []


async def test_a_user_can_remove_only_their_own_exclusion(client, fakes):
    owner = email()
    await signup(client, owner)
    entry = (
        await client.post("/api/v1/exclusions", json={"kind": "company", "value": "acme.example"})
    ).json()
    await switch_to_new_user(client)

    assert (await client.delete(f"/api/v1/exclusions/{entry['id']}")).status_code == 404
    await client.post("/api/v1/auth/logout")
    await client.post("/api/v1/auth/login", json={"email": owner, "password": PASSWORD})

    assert (await client.delete(f"/api/v1/exclusions/{entry['id']}")).status_code == 204
    assert (await client.get("/api/v1/exclusions")).json() == []


async def test_excluded_companies_domains_and_industries_never_appear_in_a_search(client, fakes):
    await signup(client)
    keep, company_ex, sub, gambling = (new_domain() for _ in range(4))
    for d in (keep, company_ex, sub):
        prepare_company(fakes, d)
    await make_company(
        client,
        fakes,
        gambling,
        [fact("description", "online gambling platform", f"https://{gambling}/", "payroll software")],
    )
    await client.post("/api/v1/exclusions", json={"kind": "company", "value": company_ex})
    await client.post("/api/v1/exclusions", json={"kind": "domain", "value": sub})
    await client.post("/api/v1/exclusions", json={"kind": "industry", "value": "Gambling"})
    prepare_company(fakes, f"eu.{sub}")

    found = await found_domains(client, fakes, [company_ex, gambling, keep, f"eu.{sub}"])

    assert found == [keep]


async def test_dismissing_as_competitor_or_existing_customer_excludes_the_domain(client, fakes):
    await signup(client)
    comp_id, comp = await make_company(client, fakes)
    cust_id, cust = await make_company(client, fakes)
    small_id, _ = await make_company(client, fakes)

    await client.post(account_url(comp_id) + "/dismiss", json={"reason": "competitor"})
    await client.post(account_url(cust_id) + "/dismiss", json={"reason": "existing_customer"})
    await client.post(account_url(small_id) + "/dismiss", json={"reason": "too_small"})

    entries = (await client.get("/api/v1/exclusions")).json()
    assert sorted((e["kind"], e["value"]) for e in entries) == sorted(
        [("domain", comp), ("domain", cust)]
    )


async def test_undoing_a_competitor_dismissal_removes_the_exclusion_it_added(client, fakes):
    await signup(client)
    comp_id, comp = await make_company(client, fakes)
    await client.post(account_url(comp_id) + "/dismiss", json={"reason": "competitor"})
    assert [e["value"] for e in (await client.get("/api/v1/exclusions")).json()] == [comp]

    await client.patch(account_url(comp_id), json={"status": "reviewing"})

    assert (await client.get("/api/v1/exclusions")).json() == []


async def test_undoing_a_dismissal_keeps_an_exclusion_the_user_had_added_themselves(client, fakes):
    await signup(client)
    comp_id, comp = await make_company(client, fakes)
    await client.post("/api/v1/exclusions", json={"kind": "domain", "value": comp})
    await client.post(account_url(comp_id) + "/dismiss", json={"reason": "competitor"})

    await client.patch(account_url(comp_id), json={"status": "reviewing"})

    assert [e["value"] for e in (await client.get("/api/v1/exclusions")).json()] == [comp]


async def test_approved_cannot_be_set_directly_but_contacted_can(client, fakes):
    await signup(client)
    company_id, _ = await make_company(client, fakes)

    refused = await client.patch(account_url(company_id), json={"status": "approved"})
    contacted = await client.patch(account_url(company_id), json={"status": "contacted"})

    assert refused.status_code == 422
    assert contacted.status_code == 200
    assert contacted.json()["status"] == "contacted"
