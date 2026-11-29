"""Match scoring: fit vs the ICP filters, timing from Signal strength and recency, overall from
the ICP's weights, plus a plain-language explanation. Seam: the REST API with fixed fake
research (the clock is fixed at 2026-01-01)."""

from test_auth import signup
from test_companies import fact, new_domain
from test_icps import PARSED, create_icp
from test_searches import hit, plan

FILTERS = {
    "location": ["Germany"],
    "industry": ["fintech"],
    "size": "50-200 employees",
    "stage": ["Series A"],
    "tech": ["Python"],
    "signals": [],
}
RAISED = "Acme raised a $10M Series A led by Foo Capital"


def research_answer(domain, location=None, description=None, size=None, stage=None, signals=()):
    """Fixed fake research: one home page whose sentences are the quotes of the Facts."""
    sentences, facts = [], []
    for kind, value in (
        ("location", location),
        ("description", description),
        ("size_estimate", size),
        ("stage", stage),
    ):
        if value:
            sentences.append(value)
            facts.append(fact(kind, value, f"https://{domain}/", value))
    sigs = []
    for kind, summary, quote, date in signals:
        sentences.append(quote)
        sigs.append(
            {
                "type": kind,
                "summary": summary,
                "date": date,
                "source_url": f"https://{domain}/",
                "evidence": quote,
            }
        )
    return " ".join(sentences) or "Hello", {"name": domain, "facts": facts, "signals": sigs}


def prepare(fakes, domain, **research):
    text, answer = research_answer(domain, **research)
    fakes.fetcher.pages[f"https://{domain}/"] = text
    fakes.llm.when(domain, answer)


async def icp_with(client, fakes, filters=FILTERS, fit=60, timing=40):
    icp = (await create_icp(client, fakes, parsed=PARSED)).json()
    body = {"name": icp["name"], "filters": filters, "fit_weight": fit, "timing_weight": timing}
    assert (await client.put(f"/api/v1/icps/{icp['id']}", json=body)).status_code == 200
    return icp["id"]


async def search_body(client, fakes, domains, icp_id=None, marker="scoring query", **params):
    fakes.llm.when(marker, plan("q"))
    fakes.search.results["q"] = [hit(d) for d in domains]
    body = {"query": marker, **({"icp_id": icp_id} if icp_id else {})}
    created = (await client.post("/api/v1/searches", json=body)).json()
    assert created["status"] == "completed"
    response = await client.get(f"/api/v1/searches/{created['id']}", params=params)
    return response.json()


async def search(client, fakes, domains, icp_id=None, marker="scoring query", **params):
    return (await search_body(client, fakes, domains, icp_id, marker, **params))["matches"]


async def test_a_match_gets_fit_timing_and_overall_scores_with_an_explanation(client, fakes):
    await signup(client)
    icp = await icp_with(client, fakes)
    a, b = new_domain(), new_domain()
    prepare(
        fakes, a, location="Berlin, Germany", description="Payments fintech",
        size="120 employees", stage="Series A",
        signals=[("funding", "Series A", RAISED, "2025-12-15")],
    )
    prepare(fakes, b, location="Austin, USA", description="Payments fintech", stage="Seed")

    matches = {m["domain"]: m for m in await search(client, fakes, [a, b], icp)}

    top = matches[a]
    assert (top["fit_score"], top["timing_score"], top["score"]) == (80, 100, 88)
    assert "Located in Germany" in top["explanation"]
    assert "Strong, recent funding signal" in top["explanation"]
    assert "Python" in top["explanation"]  # the one filter that did not match is explained too
    low = matches[b]
    assert (low["fit_score"], low["timing_score"], low["score"]) == (20, 0, 12)
    assert "No verified signals" in low["explanation"]


async def test_without_an_icp_fit_is_neutral_and_default_weights_apply(client, fakes):
    await signup(client)
    d = new_domain()
    prepare(fakes, d, signals=[("funding", "Series A", RAISED, "2025-12-15")])

    [match] = await search(client, fakes, [d])

    assert (match["fit_score"], match["timing_score"], match["score"]) == (50, 100, 70)
    assert "fit is neutral" in match["explanation"]


async def test_a_stale_signal_scores_lower_than_a_recent_one(client, fakes):
    await signup(client)
    icp = await icp_with(client, fakes, filters={**FILTERS, "location": []})
    recent, stale = new_domain(), new_domain()
    prepare(fakes, recent, signals=[("funding", "Series A", RAISED, "2025-12-15")])
    prepare(fakes, stale, signals=[("funding", "Series A", RAISED, "2024-01-15")])

    matches = {m["domain"]: m for m in await search(client, fakes, [recent, stale], icp)}

    assert matches[recent]["timing_score"] == 100
    assert matches[stale]["timing_score"] == 25
    assert "stale funding signal" in matches[stale]["explanation"]


async def test_extra_signals_add_a_little_and_never_exceed_100(client, fakes):
    await signup(client)
    d = new_domain()
    prepare(
        fakes, d,
        signals=[
            ("funding", "Series A", RAISED, "2024-01-15"),  # stale: 25
            ("launch", "Launched Pay", "Acme launched Pay", "2025-12-20"),  # recent: 100
            ("hiring", "Hiring", "Acme is hiring 12 engineers", "2025-12-20"),  # recent: 100
        ],
    )

    [match] = await search(client, fakes, [d])

    assert match["timing_score"] == 100
    assert sorted(match["signal_types"]) == ["funding", "hiring", "launch"]
    assert "Plus 2 more signals" in match["explanation"]


async def test_only_signal_types_the_icp_wants_count_toward_timing(client, fakes):
    await signup(client)
    icp = await icp_with(client, fakes, filters={**FILTERS, "signals": ["hiring"]})
    d = new_domain()
    prepare(
        fakes, d, location="Berlin, Germany",
        signals=[("funding", "Series A", RAISED, "2025-12-15")],
    )

    [match] = await search(client, fakes, [d], icp)

    assert match["timing_score"] == 0
    assert "types the ICP wants" in match["explanation"]


async def test_the_overall_score_uses_the_icps_weights(client, fakes):
    await signup(client)
    icp = await icp_with(client, fakes, fit=10, timing=90)
    d = new_domain()
    prepare(
        fakes, d, location="Berlin, Germany", description="Payments fintech",
        signals=[("funding", "Series A", RAISED, "2025-12-15")],
    )

    [match] = await search(client, fakes, [d], icp)

    assert (match["fit_score"], match["timing_score"]) == (40, 100)
    assert match["score"] == 94  # (40 * 10 + 100 * 90) / 100


async def test_unverified_facts_and_signals_do_not_score(client, fakes):
    await signup(client)
    icp = await icp_with(client, fakes)
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/"] = "We build things in Berlin."
    fakes.llm.when(
        d,
        {
            "name": d,
            "facts": [fact("location", "Germany", f"https://{d}/", "Offices across Germany")],
            "signals": [
                {
                    "type": "funding", "summary": "Series A", "date": "2025-12-15",
                    "source_url": f"https://{d}/", "evidence": "Raised a huge round",
                }
            ],
        },
    )

    body = await search_body(client, fakes, [d], icp)

    # Neither the fact nor the signal verified, so the Match scores 0 and is left out of results;
    # the live stream still announces it with its zero scores.
    assert body["matches"] == []
    events = (await client.get(f"/api/v1/searches/{body['id']}/events")).text
    assert '"fit_score": 0, "timing_score": 0, "score": 0' in events


async def test_results_sort_by_score_and_filter_by_signal_type_location_size_and_stage(
    client, fakes
):
    await signup(client)
    icp = await icp_with(client, fakes)
    best, mid, low = new_domain(), new_domain(), new_domain()
    prepare(
        fakes, best, location="Berlin, Germany", description="Payments fintech",
        size="120 employees", stage="Series A",
        signals=[("funding", "Series A", RAISED, "2025-12-15")],
    )
    prepare(
        fakes, mid, location="Munich, Germany", size="500 employees", stage="Series B",
        signals=[("hiring", "Hiring", "Acme is hiring 12 engineers", "2025-12-15")],
    )
    prepare(fakes, low, location="Austin, USA")  # no fit, no signals: scores 0, left out
    domains = [low, mid, best]

    def names(matches):
        return [m["domain"] for m in matches]

    assert names(await search(client, fakes, domains, icp, sort="score")) == [best, mid]
    assert names(await search(client, fakes, domains, icp, sort="fit")) == [best, mid]
    assert names(await search(client, fakes, domains, icp)) == [mid, best]  # creation order
    assert names(await search(client, fakes, domains, icp, signal_type="hiring")) == [mid]
    assert set(names(await search(client, fakes, domains, icp, location="germany"))) == {best, mid}
    assert names(await search(client, fakes, domains, icp, size="120")) == [best]
    assert names(await search(client, fakes, domains, icp, stage="series b")) == [mid]
    assert names(await search(client, fakes, domains, icp, min_score=60, sort="score")) == [best]


async def test_an_unknown_sort_is_rejected(client, fakes):
    await signup(client)
    d = new_domain()
    prepare(fakes, d)
    fakes.llm.when("sorting", plan("q"))
    created = (await client.post("/api/v1/searches", json={"query": "sorting"})).json()

    response = await client.get(f"/api/v1/searches/{created['id']}", params={"sort": "vibes"})

    assert response.status_code == 422


async def test_scores_live_on_matches_and_the_account_page_shows_the_latest_labelled(client, fakes):
    await signup(client)
    icp = await icp_with(client, fakes)
    d = new_domain()
    prepare(fakes, d, location="Berlin, Germany", signals=[("funding", "A", RAISED, "2025-12-15")])
    [first] = await search(client, fakes, [d], icp, marker="first query")
    [second] = await search(client, fakes, [d], marker="second plain query")

    company = (await client.get(f"/api/v1/companies/{first['company_id']}")).json()

    assert not {"fit_score", "timing_score", "score", "explanation"} & set(company)
    latest = company["latest_match"]
    assert latest["match_id"] == second["id"]
    assert latest["query"] == "second plain query"
    assert latest["icp_name"] is None
    assert latest["score"] == second["score"]
    assert latest["explanation"] == second["explanation"]
    assert latest["fit_score"] == 50 and latest["timing_score"] == 100


async def test_the_account_page_labels_the_icp_and_never_shows_another_users_match(client, fakes):
    await signup(client)
    icp = await icp_with(client, fakes)
    d = new_domain()
    prepare(fakes, d, location="Berlin, Germany")
    [mine] = await search(client, fakes, [d], icp, marker="mine query")

    company = (await client.get(f"/api/v1/companies/{mine['company_id']}")).json()
    assert company["latest_match"]["icp_name"] == "DACH fintech"
    assert company["latest_match"]["query"] == "mine query"

    await client.post("/api/v1/auth/logout")
    await signup(client)
    other = (await client.get(f"/api/v1/companies/{mine['company_id']}")).json()
    assert other["latest_match"] is None
