"""Researching one Company by domain: fetch pages, extract Facts, verify evidence."""

import uuid

import httpx
from asgi_lifespan import LifespanManager
from test_auth import signup

from scout.app import create_app
from scout.config import Settings

HOME_TEXT = (
    "Acme builds payroll software for small teams. Founded in 2015 in Berlin, "
    "we help 200 companies pay people on time."
)
TEAM_TEXT = "Our team. Jane Doe, CEO and co-founder. John Roe, head of engineering."


def new_domain() -> str:
    return f"acme-{uuid.uuid4().hex[:10]}.example"


def fact(kind, value, url, evidence):
    return {"kind": kind, "value": value, "source_url": url, "evidence": evidence}


def llm_answer(facts=(), contacts=(), name="Acme"):
    return {"name": name, "facts": list(facts), "contacts": list(contacts)}


async def research(client, domain, include_unverified=False):
    response = await client.post("/api/v1/companies", json={"domain": domain})
    assert response.status_code in (200, 201), response.text
    return response


async def detail(client, company_id, include_unverified=False):
    suffix = "?include_unverified=true" if include_unverified else ""
    return (await client.get(f"/api/v1/companies/{company_id}{suffix}")).json()


async def test_researching_a_domain_stores_verified_facts_with_source_and_evidence(client, fakes):
    await signup(client)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    fakes.llm.responses.append(
        llm_answer(
            facts=[
                fact("description", "Payroll software for small teams", home,
                     "Acme builds payroll software for small teams."),
                fact("founding_year", "2015", home, "Founded in 2015 in Berlin"),
                fact("location", "Berlin", home, "Founded in 2015 in Berlin"),
            ]
        )
    )

    body = (await research(client, d)).json()

    assert body["domain"] == d
    assert body["name"] == "Acme"
    kinds = {f["kind"]: f for f in body["facts"]}
    assert set(kinds) == {"description", "founding_year", "location"}
    assert kinds["founding_year"]["value"] == "2015"
    assert kinds["founding_year"]["source_url"] == home
    assert kinds["founding_year"]["evidence"] == "Founded in 2015 in Berlin"
    assert kinds["founding_year"]["state"] == "verified"
    assert (await detail(client, body["id"]))["facts"] == body["facts"]


async def test_domain_input_is_normalized(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.append(llm_answer())

    body = (await research(client, f"  https://www.{d.upper()}/about?x=1 ")).json()

    assert body["domain"] == d


async def test_raw_page_text_is_saved_with_url_and_fetch_time(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.fetcher.pages[f"https://{d}/about"] = "About Acme"
    fakes.llm.responses.append(llm_answer())

    body = (await research(client, d)).json()

    pages = {p["url"]: p for p in body["pages"]}
    assert set(pages) == {f"https://{d}/", f"https://{d}/about"}
    assert pages[f"https://{d}/"]["fetched_at"].startswith("2026-01-01")
    assert pages[f"https://{d}/"]["kind"] == "home"


async def test_near_miss_facts_are_unverified_hidden_by_default_and_rejected_never_shown(
    client, fakes
):
    await signup(client)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    fakes.llm.responses.append(
        llm_answer(
            facts=[
                fact("founding_year", "2015", home, "Founded in 2015 in Berlin"),
                # several words off: near miss
                fact("description", "Invoicing for teams", home,
                     "Acme builds invoicing software for large teams. Founded in 2015 in Berlin"),
                # quote that is nowhere on the page: hallucination
                fact("products", "Spaceships", home,
                     "The company launched a fleet of reusable spaceships last spring"),
            ]
        )
    )

    body = (await research(client, d)).json()

    assert [f["kind"] for f in body["facts"]] == ["founding_year"]
    assert body["unverified_count"] == 1
    shown = (await detail(client, body["id"], include_unverified=True))["facts"]
    assert {f["kind"]: f["state"] for f in shown} == {
        "founding_year": "verified",
        "description": "unverified",
    }
    assert all(f["kind"] != "products" for f in shown)


async def test_a_fact_without_source_url_or_evidence_is_never_usable_or_shown(client, fakes):
    await signup(client)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    fakes.llm.responses.append(
        llm_answer(
            facts=[
                fact("founding_year", "2015", home, ""),
                fact("location", "Berlin", "", "Founded in 2015 in Berlin"),
                {"kind": "description", "value": "Payroll"},
                fact("products", "Payroll", home, None),
                # source URL that was never fetched cannot be verified
                fact("target_customers", "Small teams", f"https://{d}/never-fetched",
                     "Acme builds payroll software for small teams."),
            ]
        )
    )

    body = (await research(client, d)).json()

    assert body["facts"] == []
    assert (await detail(client, body["id"], include_unverified=True))["facts"] == []


async def test_a_failing_page_does_not_fail_the_companys_research(client, fakes):
    await signup(client)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT  # every other page raises LookupError
    fakes.llm.responses.append(
        llm_answer(facts=[fact("founding_year", "2015", home, "Founded in 2015 in Berlin")])
    )

    body = (await research(client, d)).json()

    assert [f["kind"] for f in body["facts"]] == ["founding_year"]
    assert [p["url"] for p in body["pages"]] == [home]


async def test_when_every_page_fails_the_company_is_still_returned_as_low_data(client, fakes):
    await signup(client)
    d = new_domain()

    body = (await research(client, d)).json()

    assert body["facts"] == []
    assert body["pages"] == []
    assert body["low_data"] is True
    assert fakes.llm.prompts == []  # nothing to extract from


async def test_at_most_eight_pages_are_fetched(client, fakes):
    await signup(client)
    d = new_domain()
    for path in ["", "about", "product", "pricing", "careers", "team", "blog", "press",
                 "news", "customers", "company", "changelog"]:
        fakes.fetcher.pages[f"https://{d}/{path}"] = f"page {path}"
    fakes.llm.responses.append(llm_answer())

    body = (await research(client, d)).json()

    assert 1 < len(body["pages"]) <= 8
    assert len(fakes.fetcher.calls) <= 8


async def test_pages_are_cached_by_url_across_researches(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.extend([llm_answer(), llm_answer()])

    await research(client, d)
    await research(client, d)

    assert fakes.fetcher.calls.count(f"https://{d}/") == 1  # second time came from the cache


async def test_re_researching_replaces_facts_instead_of_duplicating(client, fakes):
    await signup(client)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    answer = llm_answer(facts=[fact("founding_year", "2015", home, "Founded in 2015 in Berlin")])
    fakes.llm.responses.extend([answer, answer])

    await research(client, d)
    body = (await research(client, d)).json()

    assert len(body["facts"]) == 1


async def test_companies_with_little_verified_data_are_labelled_low_data(client, fakes):
    await signup(client)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    fakes.llm.responses.append(
        llm_answer(facts=[fact("founding_year", "2015", home, "Founded in 2015 in Berlin")])
    )
    sparse = (await research(client, d)).json()
    assert sparse["low_data"] is True

    d2 = new_domain()
    home2 = f"https://{d2}/"
    fakes.fetcher.pages[home2] = HOME_TEXT
    fakes.llm.responses.append(
        llm_answer(
            facts=[
                fact("founding_year", "2015", home2, "Founded in 2015 in Berlin"),
                fact("location", "Berlin", home2, "Founded in 2015 in Berlin"),
                fact("description", "Payroll", home2, "Acme builds payroll software for small teams."),
            ]
        )
    )
    rich = (await research(client, d2)).json()
    assert rich["low_data"] is False


async def test_suggested_contacts_carry_names_only_when_found_on_the_companys_pages(client, fakes):
    await signup(client)
    d = new_domain()
    home, team = f"https://{d}/", f"https://{d}/team"
    fakes.fetcher.pages[home] = HOME_TEXT
    fakes.fetcher.pages[team] = TEAM_TEXT
    fakes.llm.responses.append(
        llm_answer(
            contacts=[
                {"role": "CEO", "name": "Jane Doe", "public_url": f"https://{d}/team#jane",
                 "source_url": team, "evidence": "Jane Doe, CEO and co-founder."},
                # name whose quote is not on the page: keep the role, drop the name
                {"role": "CTO", "name": "Made Up", "public_url": "https://linkedin.com/in/madeup",
                 "source_url": team, "evidence": "Made Up is our chief technology officer"},
                # role-only suggestion
                {"role": "Head of Sales", "name": None, "public_url": None,
                 "source_url": None, "evidence": None},
            ]
        )
    )

    body = (await research(client, d)).json()

    contacts = {c["role"]: c for c in body["suggested_contacts"]}
    assert contacts["CEO"]["name"] == "Jane Doe"
    assert contacts["CEO"]["public_url"] == f"https://{d}/team#jane"
    assert contacts["CEO"]["source_url"] == team
    assert contacts["CTO"]["name"] is None
    assert contacts["CTO"]["public_url"] is None
    assert contacts["Head of Sales"]["name"] is None


async def test_thresholds_are_configurable(fakes, monkeypatch):
    monkeypatch.setenv("SCOUT_EVIDENCE_VERIFIED_THRESHOLD", "0.5")
    monkeypatch.setenv("SCOUT_EVIDENCE_UNVERIFIED_THRESHOLD", "0.3")
    app = create_app(Settings(), fakes)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    fakes.llm.responses.append(
        llm_answer(
            facts=[
                fact("description", "Invoicing", home,
                     "Acme builds invoicing software for large teams. Founded in 2015 in Berlin")
            ]
        )
    )
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            await signup(c)
            body = (await research(c, d)).json()

    assert [f["state"] for f in body["facts"]] == ["verified"]


async def test_the_extraction_prompt_contains_the_saved_pages_and_records_its_version(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.append(llm_answer())

    body = (await research(client, d)).json()

    assert "Acme builds payroll software" in fakes.llm.prompts[0]
    assert f"https://{d}/" in fakes.llm.prompts[0]
    assert body["prompt_version"] == "company_extract.v3"
    assert fakes.llm.models == ["claude-sonnet-5-5"]


async def test_an_llm_failure_is_a_clear_error(fakes):
    from scout.llm import LlmError, UnconfiguredLlm

    class Broken:
        async def complete_json(self, prompt, schema, model=None):
            raise LlmError("The language model is unavailable; try again")

    for llm, status in ((Broken(), 502), (UnconfiguredLlm(), 503)):
        fakes.llm = llm
        d = new_domain()
        fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
        app = create_app(Settings(), fakes)
        async with LifespanManager(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
                await signup(c)
                response = await c.post("/api/v1/companies", json={"domain": d})
                assert response.status_code == status


async def test_invalid_domain_is_rejected(client):
    await signup(client)
    response = await client.post("/api/v1/companies", json={"domain": "not a domain"})
    assert response.status_code == 422


async def test_unknown_company_is_404_and_endpoints_require_login(client):
    assert (await client.post("/api/v1/companies", json={"domain": "a.example"})).status_code == 401
    assert (await client.get("/api/v1/companies/1")).status_code == 401
    await signup(client)
    assert (await client.get("/api/v1/companies/999999999")).status_code == 404


async def test_pages_linked_from_home_are_fetched_and_failures_tolerated(client, fakes):
    from pathlib import Path

    await signup(client)
    d = new_domain()
    html = (Path(__file__).parent / "fixtures" / "wholetruth_home.html").read_text()
    fakes.fetcher.pages[f"https://{d}/"] = html.replace("thewholetruthfoods.com", d)
    fakes.fetcher.pages[f"https://{d}/pages/our-story"] = "Our story. Jane Doe, founder."
    fakes.llm.responses.append(llm_answer())  # the other linked pages all fail to fetch

    body = (await research(client, d)).json()

    kinds = {p["url"]: p["kind"] for p in body["pages"]}
    assert kinds[f"https://{d}/pages/our-story"] == "about"
    assert f"https://{d}/careers" in fakes.fetcher.calls
    assert f"https://{d}/pages/investors" in fakes.fetcher.calls
    assert len(fakes.fetcher.calls) <= 8
    assert len(set(fakes.fetcher.calls)) == len(fakes.fetcher.calls)


# Reuse window, content-hash skip and "dig deeper".


def prompts_with_pages(fakes):
    return sum(1 for p in fakes.llm.prompts if "=== PAGE" in p)


async def test_research_inside_the_reuse_window_is_reused_and_outside_it_is_refetched(
    client, fakes
):
    from datetime import timedelta

    await signup(client, remember_me=True)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    rich = llm_answer(
        facts=[
            fact("founding_year", "2015", home, "Founded in 2015 in Berlin"),
            fact("location", "Berlin", home, "Founded in 2015 in Berlin"),
            fact("description", "Payroll", home, "Acme builds payroll software for small teams."),
        ]
    )
    fakes.llm.responses.extend([rich, rich])

    await research(client, d)
    fakes.clock.set(fakes.clock.now() + timedelta(days=6, hours=23))
    await research(client, d)
    assert fakes.fetcher.calls.count(home) == 1
    assert prompts_with_pages(fakes) == 1

    fakes.clock.set(fakes.clock.now() + timedelta(days=2))
    fakes.fetcher.pages[home] = HOME_TEXT + " We also opened a Paris office."
    await research(client, d)
    assert fakes.fetcher.calls.count(home) == 2
    assert prompts_with_pages(fakes) == 2


async def test_unchanged_page_content_skips_llm_extraction_and_keeps_facts(client, fakes):
    from datetime import timedelta

    await signup(client, remember_me=True)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    fakes.llm.responses.append(
        llm_answer(facts=[fact("founding_year", "2015", home, "Founded in 2015 in Berlin")])
    )
    first = (await research(client, d)).json()

    fakes.clock.set(fakes.clock.now() + timedelta(days=20))
    again = (await research(client, d)).json()

    assert fakes.fetcher.calls.count(home) == 2  # re-fetched ...
    assert prompts_with_pages(fakes) == 1  # ... but not re-extracted
    assert [f["value"] for f in again["facts"]] == ["2015"]
    assert again["last_researched_at"] != first["last_researched_at"]


async def test_dig_deeper_fetches_fresh_extra_pages_and_shows_new_facts(client, fakes):
    await signup(client)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    company = (await research_with(client, fakes, d, llm_answer(
        facts=[fact("founding_year", "2015", home, "Founded in 2015 in Berlin")]
    ))).json()
    # A page that did not exist at the first look.
    fakes.fetcher.pages[f"https://{d}/about"] = "Acme has 200 customers worldwide."
    fakes.llm.responses.append(
        llm_answer(
            facts=[
                fact("founding_year", "2015", home, "Founded in 2015 in Berlin"),
                fact("size_estimate", "200 customers", f"https://{d}/about",
                     "Acme has 200 customers worldwide."),
            ]
        )
    )

    response = await client.post(f"/api/v1/companies/{company['id']}/dig-deeper")

    assert response.status_code == 200
    assert fakes.fetcher.calls.count(home) == 2  # fresh, inside the reuse window
    assert {f["kind"] for f in response.json()["facts"]} == {"founding_year", "size_estimate"}


async def test_a_thin_first_research_is_not_locked_in_for_the_reuse_window(client, fakes):
    await signup(client)
    d = new_domain()
    await research(client, d)  # every page fails: nothing found, so low data
    assert fakes.fetcher.calls.count(f"https://{d}/") == 1

    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT  # the site is back
    fakes.llm.responses.append(llm_answer())
    again = (await research(client, d)).json()  # seconds later, well inside the 7 day window

    assert fakes.fetcher.calls.count(f"https://{d}/") == 2
    assert len(again["pages"]) == 1


async def test_dig_deeper_only_works_on_companies_the_user_has_met(client, fakes):
    await signup(client)
    d = new_domain()
    company = (await research(client, d)).json()  # researching it makes it the user's
    assert (await client.post(f"/api/v1/companies/{company['id']}/dig-deeper")).status_code == 200

    await client.post("/api/v1/auth/logout")
    await signup(client)
    assert (await client.post(f"/api/v1/companies/{company['id']}/dig-deeper")).status_code == 404


async def research_with(client, fakes, domain, answer):
    fakes.llm.responses.append(answer)
    return await research(client, domain)


async def test_dig_deeper_needs_login_and_a_known_company(client, fakes):
    assert (await client.post("/api/v1/companies/1/dig-deeper")).status_code == 401
    await signup(client)
    assert (await client.post("/api/v1/companies/999999/dig-deeper")).status_code == 404


async def test_dig_deeper_looks_at_more_pages_than_a_normal_research(client, fakes):
    await signup(client)
    d = new_domain()
    for path in ["", "about", "product", "pricing", "careers", "team", "blog", "press", "news", "customers"]:
        fakes.fetcher.pages[f"https://{d}/{path}"] = f"Page {path or 'home'} of Acme"
    company = (await research_with(client, fakes, d, llm_answer())).json()
    assert len(company["pages"]) == 8

    fakes.llm.responses.append(llm_answer())
    deeper = (await client.post(f"/api/v1/companies/{company['id']}/dig-deeper")).json()

    assert len(deeper["pages"]) == 10
