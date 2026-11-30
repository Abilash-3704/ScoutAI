"""Report wrong fact: a Fact report is recorded, does not change Fact state, and shows up in the
evaluation metrics. Seam: the REST API in-process with fake LLM and fetcher."""

from test_auth import signup
from test_companies import HOME_TEXT, detail, fact, llm_answer, new_domain, research


async def researched_fact(client, fakes):
    await signup(client)
    d = new_domain()
    home = f"https://{d}/"
    fakes.fetcher.pages[home] = HOME_TEXT
    fakes.llm.responses.append(
        llm_answer(facts=[fact("founding_year", "2015", home, "Founded in 2015 in Berlin")])
    )
    body = (await research(client, d)).json()
    return body["id"], body["facts"][0]["id"]


async def metrics(client):
    return (await client.get("/api/v1/evaluation")).json()["fact_reports"]


async def test_reporting_a_fact_records_a_report_without_changing_the_fact(client, fakes):
    company_id, fact_id = await researched_fact(client, fakes)
    before = await metrics(client)

    response = await client.post(
        f"/api/v1/facts/{fact_id}/report", json={"reason": "They were founded in 2016"}
    )

    assert response.status_code == 201, response.text
    assert response.json()["fact_id"] == fact_id
    shown = (await detail(client, company_id))["facts"]
    assert [(f["id"], f["state"]) for f in shown] == [(fact_id, "verified")]
    after = await metrics(client)
    assert after["total"] == before["total"] + 1
    assert after["facts_reported"] == before["facts_reported"] + 1


async def test_reporting_the_same_fact_twice_counts_once_per_user(client, fakes):
    _, fact_id = await researched_fact(client, fakes)
    await client.post(f"/api/v1/facts/{fact_id}/report", json={})
    before = await metrics(client)

    again = await client.post(f"/api/v1/facts/{fact_id}/report", json={"reason": "still wrong"})

    assert again.status_code == 200
    assert await metrics(client) == before


async def test_reporting_an_unknown_fact_is_a_404(client, fakes):
    await signup(client)

    response = await client.post("/api/v1/facts/999999/report", json={})

    assert response.status_code == 404


async def test_reports_require_a_login(client):
    response = await client.post("/api/v1/facts/1/report", json={})

    assert response.status_code == 401


async def test_the_plural_path_still_works_as_an_alias(client, fakes):
    _, fact_id = await researched_fact(client, fakes)

    response = await client.post(f"/api/v1/facts/{fact_id}/reports", json={})

    assert response.status_code == 201


async def test_a_report_on_a_deleted_fact_is_not_counted(client, fakes):
    from sqlalchemy import delete

    from scout.facts import Fact

    _, fact_id = await researched_fact(client, fakes)
    await client.post(f"/api/v1/facts/{fact_id}/report", json={})
    before = await metrics(client)
    async with client._transport.app.state.db() as db:
        await db.execute(delete(Fact).where(Fact.id == fact_id))
        await db.commit()

    after = await metrics(client)

    assert after["total"] == before["total"] - 1
    assert after["facts_reported"] == before["facts_reported"] - 1


async def test_the_report_rate_never_exceeds_one_when_a_reported_fact_is_not_shown(client, fakes):
    from sqlalchemy import update

    from scout.facts import Fact

    _, fact_id = await researched_fact(client, fakes)
    await client.post(f"/api/v1/facts/{fact_id}/report", json={})
    before = await metrics(client)
    async with client._transport.app.state.db() as db:
        await db.execute(update(Fact).where(Fact.id == fact_id).values(state="rejected"))
        await db.commit()

    after = await metrics(client)

    # a Fact users cannot see is outside both the counts and the rate
    assert after["facts_reported"] == before["facts_reported"] - 1  # it was shown before
    assert after["total"] == before["total"] - 1
    assert after["facts_reported"] <= after["facts_shown"]


async def test_a_report_needs_no_body(client, fakes):
    _, fact_id = await researched_fact(client, fakes)

    response = await client.post(f"/api/v1/facts/{fact_id}/report")

    assert response.status_code == 201, response.text
    assert response.json()["reason"] == ""
