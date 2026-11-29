"""Searches: a plain-English query is planned into search queries, discovery finds candidate
domains, and Companies are researched in parallel. Seam: the REST API with fakes at the ports."""

from test_auth import signup
from test_companies import HOME_TEXT, fact, llm_answer, new_domain

PLAN_MARKER = "payroll buyers"


def plan(*queries):
    return {"queries": list(queries)}


def hit(domain, path=""):
    return {"url": f"https://www.{domain}{path}", "title": domain}


def prepare_company(fakes, domain):
    fakes.fetcher.pages[f"https://{domain}/"] = HOME_TEXT
    fakes.llm.when(
        domain,
        llm_answer(
            facts=[fact("description", "payroll software", f"https://{domain}/", "payroll software")],
            name=domain,
        ),
    )


async def start(client, fakes, queries, results, query=PLAN_MARKER, **body):
    fakes.llm.when(query, plan(*queries))
    for q, found in results.items():
        fakes.search.results[q] = found
    return await client.post("/api/v1/searches", json={"query": query, **body})


async def test_a_query_is_planned_discovered_deduped_by_domain_and_researched(client, fakes):
    await signup(client)
    a, b = new_domain(), new_domain()
    for d in (a, b):
        prepare_company(fakes, d)

    response = await start(
        client,
        fakes,
        ["q one", "q two"],
        {"q one": [hit(a), hit(b, "/about")], "q two": [hit(a, "/pricing"), hit(a.upper())]},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "completed"
    assert body["query"] == PLAN_MARKER
    assert [m["domain"] for m in body["matches"]] == [a, b]
    assert all(m["status"] == "done" and m["company_id"] for m in body["matches"])
    assert body["matches"][0]["name"] == a
    assert sorted(fakes.search.queries) == ["q one", "q two"]


async def test_one_failed_company_never_fails_the_search(client, fakes):
    from scout.llm import LlmError

    await signup(client)
    good, bad = new_domain(), new_domain()
    prepare_company(fakes, good)
    prepare_company(fakes, bad)
    original = fakes.llm.complete_json

    async def flaky(prompt, schema, model=None):
        if bad in prompt and "=== PAGE" in prompt:
            raise LlmError("The model call failed")
        return await original(prompt, schema, model)

    fakes.llm.complete_json = flaky
    try:
        body = (await start(client, fakes, ["q"], {"q": [hit(bad), hit(good)]})).json()
    finally:
        fakes.llm.complete_json = original

    assert body["status"] == "completed"
    by_domain = {m["domain"]: m for m in body["matches"]}
    assert by_domain[good]["status"] == "done"
    assert by_domain[bad]["status"] == "failed"
    assert by_domain[bad]["error"] == "The model call failed"


async def test_a_failing_search_query_is_skipped_but_all_failing_fails_the_search(client, fakes):
    await signup(client)
    d = new_domain()
    prepare_company(fakes, d)
    fakes.search.errors["boom"] = RuntimeError("provider down")

    ok = (await start(client, fakes, ["boom", "fine"], {"fine": [hit(d)]})).json()
    assert ok["status"] == "completed" and [m["domain"] for m in ok["matches"]] == [d]

    fakes.search.errors["boom2"] = RuntimeError("provider down")
    failed = (await start(client, fakes, ["boom2"], {}, query="every query fails")).json()
    assert failed["status"] == "failed"
    assert "search provider" in failed["error"]
    assert failed["matches"] == []


async def test_planned_queries_are_capped_at_twenty_and_blanks_dropped(client, fakes):
    await signup(client)
    many = [f"query {i}" for i in range(30)]

    body = (await start(client, fakes, ["  ", *many], {}, query="many queries wanted")).json()

    assert body["planned_queries"] == many[:20]
    assert len(fakes.search.queries) >= 20


async def test_an_empty_plan_fails_the_search_clearly(client, fakes):
    await signup(client)

    empty = (await start(client, fakes, [], {}, query="nothing planned")).json()

    assert empty["status"] == "failed"
    assert "no search queries" in empty["error"]


async def test_result_count_defaults_to_twenty_and_can_be_lowered(client, fakes):
    await signup(client)
    domains = [new_domain() for _ in range(25)]
    for d in domains:
        prepare_company(fakes, d)

    found = {f"q{i}": [hit(d) for d in domains[i * 9 : i * 9 + 9]] for i in range(3)}
    default = (await start(client, fakes, list(found), found, query="default count")).json()
    three = (await start(client, fakes, ["q0"], {}, query="three please", count=3)).json()

    assert default["count"] == 20 and len(default["matches"]) == 20
    assert three["count"] == 3 and len(three["matches"]) == 3


async def test_count_must_be_between_one_and_one_hundred(client, fakes):
    await signup(client)

    for bad in (0, 101):
        response = await client.post("/api/v1/searches", json={"query": "x", "count": bad})
        assert response.status_code == 422
    assert (await client.post("/api/v1/searches", json={})).status_code == 422


async def test_a_search_can_start_from_a_saved_icp(client, fakes):
    from test_icps import PARSED, create_icp

    await signup(client)
    icp = (await create_icp(client, fakes, text="Series A fintechs in Germany icpdesc")).json()
    from test_scoring import prepare

    d = new_domain()
    prepare(fakes, d, location="Berlin, Germany")  # some fit, so the Match is not left out as 0
    fakes.llm.when("icpdesc", plan("icp q"))
    fakes.search.results["icp q"] = [hit(d)]

    response = await client.post("/api/v1/searches", json={"icp_id": icp["id"]})

    body = response.json()
    assert body["icp_id"] == icp["id"]
    assert body["query"] == "Series A fintechs in Germany icpdesc"
    assert [m["domain"] for m in body["matches"]] == [d]
    planner_prompt = next(p for p in fakes.llm.prompts if "icpdesc" in p and "queries" in p)
    assert PARSED["industry"][0] in planner_prompt


async def test_searches_are_private_to_their_user(client, fakes):
    from test_icps import create_icp

    await signup(client)
    mine = (await start(client, fakes, ["q"], {})).json()
    icp = (await create_icp(client, fakes)).json()
    await client.post("/api/v1/auth/logout")
    await signup(client)

    assert (await client.get("/api/v1/searches")).json() == []
    assert (await client.get(f"/api/v1/searches/{mine['id']}")).status_code == 404
    assert (await client.get(f"/api/v1/searches/{mine['id']}/events")).status_code == 404
    assert (await client.post("/api/v1/searches", json={"icp_id": icp["id"]})).status_code == 404


async def test_companies_researched_within_the_cache_window_are_reused(client, fakes):
    await signup(client)
    d = new_domain()
    prepare_company(fakes, d)
    await start(client, fakes, ["q"], {"q": [hit(d)]}, query="first reuse")
    extractions = sum(1 for p in fakes.llm.prompts if "=== PAGE" in p)

    again = (await start(client, fakes, ["q"], {}, query="second reuse")).json()

    assert again["matches"][0]["status"] == "done"
    assert sum(1 for p in fakes.llm.prompts if "=== PAGE" in p) == extractions


async def test_progress_streams_over_sse_and_requires_login(client, fakes):
    import json

    await signup(client)
    a, b = new_domain(), new_domain()
    for d in (a, b):
        prepare_company(fakes, d)
    search = (
        await start(client, fakes, ["q"], {"q": [hit(a), hit(b)]}, query="stream me")
    ).json()

    response = await client.get(f"/api/v1/searches/{search['id']}/events")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [
        (block.split("\n")[0].removeprefix("event: "), json.loads(block.split("\n")[1][6:]))
        for block in response.text.strip().split("\n\n")
    ]
    assert events[-1][0] == "done" and events[-1][1]["status"] == "completed"
    assert {d["domain"] for k, d in events if k == "match" and d["status"] == "done"} == {a, b}

    await client.post("/api/v1/auth/logout")
    assert (await client.get(f"/api/v1/searches/{search['id']}/events")).status_code == 401


async def test_an_unexpected_error_after_discovery_fails_the_search_and_ends_the_stream(
    client, fakes, monkeypatch
):
    from scout import searches

    async def boom(*args, **kwargs):
        raise ValueError("kaboom")

    monkeypatch.setattr(searches, "_research_match", boom)
    await signup(client)
    a = new_domain()
    prepare_company(fakes, a)

    search = (await start(client, fakes, ["q"], {"q": [hit(a)]}, query="stream me")).json()

    assert search["status"] == "failed"
    assert search["error"]
    response = await client.get(f"/api/v1/searches/{search['id']}/events")
    events = [block.split("\n")[0] for block in response.text.strip().split("\n\n")]
    assert events[-1] == "event: done"
