"""The Accounts list behind the dashboard: every Company the user has an Account for, with status,
notes, latest Match and Signals. Seam: the REST API with fakes at the ports."""

from test_accounts import account_url, found_domains, make_company, switch_to_new_user
from test_auth import signup
from test_companies import new_domain, research
from test_searches import prepare_company
from test_signals import NEWS_TEXT, funding, with_signals

LIST = "/api/v1/accounts"


async def touch(client, company_id, **patch):
    """Change an Account (researching a Company already created it)."""
    assert (await client.patch(account_url(company_id), json=patch)).status_code == 200


async def test_it_lists_only_the_users_accounts_with_status_and_notes(client, fakes):
    await signup(client)
    mine, mine_domain = await make_company(client, fakes)
    await touch(client, mine, status="reviewing", notes="Talked to Jane")

    [row] = (await client.get(LIST)).json()

    assert row["company_id"] == mine
    assert row["domain"] == mine_domain
    assert row["status"] == "reviewing"
    assert row["notes"] == "Talked to Jane"
    assert row["signal_count"] == 0
    assert row["hottest_signal"] is None
    assert row["latest_match"] is None
    assert row["updated_at"]

    await switch_to_new_user(client)
    assert (await client.get(LIST)).json() == []


async def test_it_needs_login(client):
    assert (await client.get(LIST)).status_code == 401


async def test_it_counts_verified_signals_and_names_the_most_recent_one(client, fakes):
    await signup(client)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/blog"] = NEWS_TEXT
    fakes.llm.responses.append(with_signals([funding()(d)]))
    company_id = (await research(client, d)).json()["id"]

    [row] = (await client.get(LIST)).json()

    assert row["signal_count"] == 1
    assert row["hottest_signal"]["type"] == "funding"
    assert row["hottest_signal"]["summary"] == "Series A of $10M"
    assert row["hottest_signal"]["occurred_on"] == "2025-12-15"


async def test_it_shows_the_latest_match_scores_from_a_search(client, fakes):
    await signup(client)
    d = new_domain()
    prepare_company(fakes, d)
    await found_domains(client, fakes, [d])
    company_id = (await client.post("/api/v1/companies", json={"domain": d})).json()["id"]

    [row] = (await client.get(LIST)).json()

    assert row["domain"] == d
    assert row["latest_match"]["score"] is not None
    assert row["latest_match"]["fit_score"] is not None
    assert "timing_score" in row["latest_match"]


async def test_it_filters_by_status_and_searches_name_domain_and_notes(client, fakes):
    await signup(client)
    a, a_domain = await make_company(client, fakes)
    b, _ = await make_company(client, fakes)
    c, _ = await make_company(client, fakes)
    await touch(client, a, status="reviewing")
    await touch(client, b, notes="Met at the Lisbon summit")

    by_status = (await client.get(LIST, params={"status": "reviewing"})).json()
    assert [r["company_id"] for r in by_status] == [a]

    by_notes = (await client.get(LIST, params={"q": "LISBON"})).json()
    assert [r["company_id"] for r in by_notes] == [b]

    by_domain = (await client.get(LIST, params={"q": a_domain})).json()
    assert [r["company_id"] for r in by_domain] == [a]

    assert (await client.get(LIST, params={"status": "won"})).status_code == 422


async def test_it_sorts_by_recency_or_name(client, fakes):
    await signup(client)
    first, _ = await make_company(client, fakes)
    second, _ = await make_company(client, fakes)

    recent = [r["company_id"] for r in (await client.get(LIST)).json()]
    assert recent == [second, first]  # the most recently added Account first

    by_name = (await client.get(LIST, params={"sort": "name"})).json()
    assert [r["name"] for r in by_name] == sorted(r["name"] for r in by_name)
    assert (await client.get(LIST, params={"sort": "luck"})).status_code == 422
