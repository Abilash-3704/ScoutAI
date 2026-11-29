"""Hiring (public job boards) and tech stack detection, seen through the Company research API.

Job boards and GitHub are faked ports; results are saved as Pages and shown as verified Facts
and Signals with their sources."""

from datetime import timedelta
from pathlib import Path

from test_auth import signup
from test_companies import HOME_TEXT, detail, llm_answer, new_domain, research

from scout.ports import GitHubOrg, GitHubRepo, JobBoardListing, OpenRole


def slug_of(domain: str) -> str:
    return domain.split(".")[0]


def acme_board(domain: str) -> JobBoardListing:
    return JobBoardListing(
        board="Greenhouse",
        url=f"https://boards.greenhouse.io/{slug_of(domain)}",
        roles=[
            OpenRole("Senior Backend Engineer", "Berlin", "https://boards.greenhouse.io/x/jobs/1"),
            OpenRole("Account Executive", "Remote", "https://boards.greenhouse.io/x/jobs/2"),
        ],
        raw=(
            '{"jobs":[{"title":"Senior Backend Engineer","location":{"name":"Berlin"},'
            '"absolute_url":"https://boards.greenhouse.io/x/jobs/1"},'
            '{"title":"Account Executive","location":{"name":"Remote"},'
            '"absolute_url":"https://boards.greenhouse.io/x/jobs/2"}]}'
        ),
    )


async def test_open_roles_from_a_job_board_are_shown_with_source_and_a_hiring_signal(
    client, fakes
):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.append(llm_answer())
    fakes.jobboards.listings[slug_of(d)] = acme_board(d)

    body = (await research(client, d)).json()

    roles = {r["title"]: r for r in body["open_roles"]}
    assert set(roles) == {"Senior Backend Engineer", "Account Executive"}
    role = roles["Senior Backend Engineer"]
    assert role["location"] == "Berlin"
    assert role["source_url"] == f"https://boards.greenhouse.io/{slug_of(d)}"
    assert "Senior Backend Engineer" in role["evidence"]
    assert role["state"] == "verified"
    [signal] = [s for s in body["signals"] if s["type"] == "hiring"]
    assert signal["state"] == "verified"
    assert signal["source_url"] == role["source_url"]
    assert "2 open roles" in signal["summary"]
    assert (await detail(client, body["id"]))["open_roles"] == body["open_roles"]


async def test_a_job_board_that_is_down_does_not_fail_research(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.append(llm_answer())
    fakes.jobboards.failing.add(slug_of(d))

    body = (await research(client, d)).json()

    assert body["open_roles"] == []
    assert [s for s in body["signals"] if s["type"] == "hiring"] == []


async def test_a_company_without_a_public_board_has_no_open_roles(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.append(llm_answer())

    body = (await research(client, d)).json()

    assert body["open_roles"] == []


SHOPFRONT_HTML = (Path(__file__).parent / "fixtures" / "shopfront_home.html").read_text()


async def test_tech_stack_is_detected_from_the_home_page_with_source_and_evidence(client, fakes):
    await signup(client)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = SHOPFRONT_HTML
    fakes.fetcher.headers[home] = {"server": "cloudflare"}
    fakes.llm.responses.append(llm_answer())

    body = (await research(client, d)).json()

    tech = {t["name"]: t for t in body["tech_stack"]}
    assert {"Stripe", "Shopify", "Next.js", "Cloudflare"} <= set(tech)
    stripe = tech["Stripe"]
    assert stripe["evidence"] == "https://js.stripe.com/v3/"
    assert stripe["source_url"].startswith(home)
    assert stripe["state"] == "verified"
    assert tech["Cloudflare"]["evidence"] == "server: cloudflare"
    assert (await detail(client, body["id"]))["tech_stack"] == body["tech_stack"]


def github_org(domain: str, homepage: str | None) -> GitHubOrg:
    return GitHubOrg(
        login=slug_of(domain),
        url=f"https://github.com/{slug_of(domain)}",
        homepage=homepage,
        raw='[{"name":"api","language":"Python"},{"name":"worker","language":"Python"},'
        '{"name":"web","language":"TypeScript"},{"name":"docs","language":null}]',
        repos=[
            GitHubRepo("api", "Python", f"https://github.com/{slug_of(domain)}/api"),
            GitHubRepo("worker", "Python", f"https://github.com/{slug_of(domain)}/worker"),
            GitHubRepo("web", "TypeScript", f"https://github.com/{slug_of(domain)}/web"),
            GitHubRepo("docs", None, f"https://github.com/{slug_of(domain)}/docs"),
        ],
    )


async def test_languages_of_the_companys_github_organization_join_the_tech_stack(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.append(llm_answer())
    fakes.github.orgs[slug_of(d)] = github_org(d, f"https://www.{d}")

    body = (await research(client, d)).json()

    tech = {t["name"]: t for t in body["tech_stack"]}
    assert set(tech) == {"Python", "TypeScript"}
    assert tech["Python"]["source_url"] == f"https://github.com/{slug_of(d)}"
    assert tech["Python"]["evidence"] == "api \u2014 Python"
    assert tech["Python"]["state"] == "verified"


async def test_a_same_named_github_organization_for_another_website_is_ignored(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.append(llm_answer())
    fakes.github.orgs[slug_of(d)] = github_org(d, "https://someone-else.example")

    body = (await research(client, d)).json()

    assert body["tech_stack"] == []


async def test_adopting_a_new_technology_between_researches_is_a_tech_change_signal(
    client, fakes
):
    await signup(client, remember_me=True)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = "<html><head><script src=\"https://js.stripe.com/v3/\"></script></head><body>Hello</body></html>"
    fakes.llm.responses.append(llm_answer())
    first = (await research(client, d)).json()
    assert [s for s in first["signals"] if s["type"] == "tech_change"] == []

    fakes.fetcher.pages[home] = "<html><head><script src=\"https://js.stripe.com/v3/\"></script><script src=\"https://widget.intercom.io/widget/abc\"></script></head><body>Hello</body></html>"
    fakes.clock.set(fakes.clock.now() + timedelta(days=8))  # past the page cache
    fakes.llm.responses.append(llm_answer())
    second = (await research(client, d)).json()

    [signal] = [s for s in second["signals"] if s["type"] == "tech_change"]
    assert signal["summary"] == "Started using Intercom"
    assert signal["state"] == "verified"
    assert signal["evidence"] == "https://widget.intercom.io/widget/abc"
    assert {t["name"] for t in second["tech_stack"]} == {"Stripe", "Intercom"}


async def test_a_role_missing_from_the_boards_raw_response_does_not_verify(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.append(llm_answer())
    listing = acme_board(d)
    listing.raw = listing.raw.replace("Account Executive", "Janitor")  # payload lacks the role
    fakes.jobboards.listings[slug_of(d)] = listing

    body = (await research(client, d)).json()

    states = {r["title"]: r["state"] for r in body["open_roles"]}
    assert states.get("Senior Backend Engineer") == "verified"
    assert states.get("Account Executive") != "verified"


async def test_a_listing_without_raw_response_cannot_verify(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = HOME_TEXT
    fakes.llm.responses.append(llm_answer())
    listing = acme_board(d)
    listing.raw = ""
    fakes.jobboards.listings[slug_of(d)] = listing

    body = (await research(client, d)).json()

    assert all(r["state"] != "verified" for r in body["open_roles"])
