"""Plain-English Searches (no saved ICP) get filters parsed from the query, used to plan and
to score. Seam: the REST API with a fake LLM and fixed fake research."""

from test_auth import signup
from test_companies import new_domain
from test_scoring import FILTERS, icp_with, prepare, search_body
from test_searches import hit, plan

PARSE_MARKER = "Ideal customer description"
QUERY = "fintechs in Germany hiring sales reps"
PARSED_QUERY = {**FILTERS, "stage": [], "tech": [], "size": None, "signals": ["hiring"]}


async def plain_search(client, fakes, domains, marker=QUERY):
    fakes.llm.when(marker, plan("q"))
    fakes.search.results["q"] = [hit(d) for d in domains]
    created = (await client.post("/api/v1/searches", json={"query": marker})).json()
    assert created["status"] == "completed"
    return (await client.get(f"/api/v1/searches/{created['id']}")).json()


async def test_a_plain_english_search_is_parsed_into_filters_that_plan_and_score(client, fakes):
    await signup(client)
    fakes.llm.rules.insert(0, (PARSE_MARKER, PARSED_QUERY))
    good, bad = new_domain(), new_domain()
    prepare(fakes, good, location="Berlin, Germany", description="Payments fintech")
    prepare(fakes, bad, location="Austin, USA", description="Payments fintech")

    body = await plain_search(client, fakes, [good, bad])

    assert body["filters"] == PARSED_QUERY
    matches = {m["domain"]: m for m in body["matches"]}
    assert matches[good]["fit_score"] == 100
    assert matches[bad]["fit_score"] == 50  # industry matched, location missed
    assert "Located in Germany" in matches[good]["explanation"]
    assert "Germany" in matches[bad]["explanation"]
    plan_prompt = next(p for p in fakes.llm.prompts if "Structured filters" in p)
    assert '"Germany"' in plan_prompt


async def test_a_search_from_a_saved_icp_uses_its_filters_and_never_calls_the_parser(client, fakes):
    await signup(client)
    icp = await icp_with(client, fakes)
    fakes.llm.prompts.clear()
    d = new_domain()
    prepare(fakes, d, location="Berlin, Germany")

    body = await search_body(client, fakes, [d], icp)

    assert body["filters"] is None
    assert not any(PARSE_MARKER in p for p in fakes.llm.prompts)


async def test_parser_failure_or_empty_result_leaves_fit_neutral_and_the_search_completed(
    client, fakes
):
    from scout.llm import LlmError

    await signup(client)
    empty, broken = new_domain(), new_domain()
    prepare(fakes, empty)
    prepare(fakes, broken)

    fakes.llm.rules.insert(0, (PARSE_MARKER, {"location": [], "industry": []}))
    first = await plain_search(client, fakes, [empty], marker="something vague")
    assert first["matches"][0]["fit_score"] == 50

    original = fakes.llm.complete_json

    async def parser_down(prompt, schema, model=None):
        if PARSE_MARKER in prompt:
            raise LlmError("The model call failed")
        return await original(prompt, schema, model)

    fakes.llm.complete_json = parser_down
    try:
        second = await plain_search(client, fakes, [broken], marker="another vague one")
    finally:
        fakes.llm.complete_json = original

    assert second["status"] == "completed" and second["filters"] is None
    assert second["matches"][0]["fit_score"] == 50
    assert "fit is neutral" in second["matches"][0]["explanation"]
    assert "could not be understood" in second["error"]


async def test_matches_that_score_zero_are_left_out_of_the_results(client, fakes):
    await signup(client)
    fakes.llm.rules.insert(0, (PARSE_MARKER, PARSED_QUERY))
    fits, zero = new_domain(), new_domain()
    prepare(fakes, fits, location="Berlin, Germany", description="Payments fintech")
    prepare(fakes, zero, location="Austin, USA", description="Artisan bakery")

    body = await plain_search(client, fakes, [fits, zero])

    assert [m["domain"] for m in body["matches"]] == [fits]
    # The live stream still announces it, so an open page can drop the card it showed earlier.
    events = (await client.get(f"/api/v1/searches/{body['id']}/events")).text
    assert zero in events and '"score": 0' in events
