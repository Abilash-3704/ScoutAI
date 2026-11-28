import httpx
from asgi_lifespan import LifespanManager
from test_auth import signup

from scout.app import create_app
from scout.config import Settings

PARSED = {
    "location": ["Germany"],
    "industry": ["fintech"],
    "size": "50-200 employees",
    "stage": ["Series A"],
    "tech": ["Python"],
    "signals": ["hiring", "funding"],
}


async def create_icp(
    client, fakes, name="DACH fintech", parsed=PARSED, text="Series A fintechs in Germany"
):
    fakes.llm.responses.append(parsed)
    return await client.post("/api/v1/icps", json={"name": name, "description": text})


async def test_creating_an_icp_from_plain_english_returns_parsed_filters(client, fakes):
    await signup(client)

    response = await create_icp(client, fakes)

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "DACH fintech"
    assert body["description"] == "Series A fintechs in Germany"
    assert body["filters"] == PARSED
    assert "Series A fintechs in Germany" in fakes.llm.prompts[0]


async def test_a_user_can_save_several_named_icps_and_list_only_their_own(client, fakes):
    await signup(client)
    first = (await create_icp(client, fakes, name="DACH fintech")).json()
    second = (await create_icp(client, fakes, name="US devtools")).json()

    listed = (await client.get("/api/v1/icps")).json()
    assert [i["name"] for i in listed] == ["DACH fintech", "US devtools"]
    assert (await client.get(f"/api/v1/icps/{first['id']}")).json()["filters"] == PARSED

    await client.post("/api/v1/auth/logout")
    await signup(client)
    assert (await client.get("/api/v1/icps")).json() == []
    assert (await client.get(f"/api/v1/icps/{second['id']}")).status_code == 404


async def test_filters_weights_and_name_are_editable_and_saved(client, fakes):
    await signup(client)
    icp = (await create_icp(client, fakes)).json()
    edited = {
        "name": "Series B fintech",
        "filters": {**PARSED, "stage": ["Series B"], "tech": [], "signals": ["launch"]},
        "fit_weight": 30,
        "timing_weight": 70,
    }

    response = await client.put(f"/api/v1/icps/{icp['id']}", json=edited)

    assert response.status_code == 200
    saved = (await client.get(f"/api/v1/icps/{icp['id']}")).json()
    assert saved["name"] == "Series B fintech"
    assert saved["filters"] == edited["filters"]
    assert (saved["fit_weight"], saved["timing_weight"]) == (30, 70)
    assert saved["description"] == "Series A fintechs in Germany"


async def test_invalid_edits_are_rejected_and_nothing_changes(client, fakes):
    await signup(client)
    icp = (await create_icp(client, fakes)).json()
    url = f"/api/v1/icps/{icp['id']}"
    ok = {"name": "x", "filters": PARSED, "fit_weight": 50, "timing_weight": 50}

    assert (await client.put(url, json={**ok, "fit_weight": 80})).status_code == 422
    bad_signal = {**PARSED, "signals": ["vibes"]}
    assert (await client.put(url, json={**ok, "filters": bad_signal})).status_code == 422
    assert (await client.get(url)).json()["name"] == "DACH fintech"


async def test_one_user_cannot_edit_or_delete_anothers_icp(client, fakes):
    await signup(client)
    icp = (await create_icp(client, fakes)).json()
    url = f"/api/v1/icps/{icp['id']}"
    await client.post("/api/v1/auth/logout")
    await signup(client)
    ok = {"name": "hijack", "filters": PARSED, "fit_weight": 50, "timing_weight": 50}

    assert (await client.put(url, json=ok)).status_code == 404
    assert (await client.delete(url)).status_code == 404


async def test_deleting_an_icp_removes_it(client, fakes):
    await signup(client)
    keep = (await create_icp(client, fakes, name="keep")).json()
    gone = (await create_icp(client, fakes, name="gone")).json()

    assert (await client.delete(f"/api/v1/icps/{gone['id']}")).status_code == 204

    assert [i["id"] for i in (await client.get("/api/v1/icps")).json()] == [keep["id"]]
    assert (await client.get(f"/api/v1/icps/{gone['id']}")).status_code == 404


async def test_icp_records_the_prompt_version_and_uses_the_default_model(client, fakes):
    await signup(client)

    icp = (await create_icp(client, fakes)).json()

    assert icp["prompt_version"] == "icp_parse.v1"
    assert icp["parse_model"] == "claude-haiku-5-5"
    assert fakes.llm.models == ["claude-haiku-5-5"]


async def test_icp_parsing_model_is_configurable_per_stage_via_env(fakes, monkeypatch):
    monkeypatch.setenv("SCOUT_LLM_MODEL_ICP_PARSE", "claude-sonnet-5-5")
    app = create_app(Settings(), fakes)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            await signup(c)
            icp = (await create_icp(c, fakes)).json()

    assert icp["parse_model"] == "claude-sonnet-5-5"
    assert fakes.llm.models == ["claude-sonnet-5-5"]


async def test_an_unusable_model_answer_is_a_clear_error_and_saves_nothing(client, fakes):
    await signup(client)

    response = await create_icp(client, fakes, parsed={"signals": ["vibes"]})

    assert response.status_code == 502
    assert (await client.get("/api/v1/icps")).json() == []


async def _client_with_llm(fakes, llm):
    fakes.llm = llm
    app = create_app(Settings(), fakes)
    manager = LifespanManager(app)
    await manager.__aenter__()
    transport = httpx.ASGITransport(app=app)
    c = httpx.AsyncClient(transport=transport, base_url="http://test")
    return manager, c


async def test_missing_api_key_gives_an_actionable_error_and_saves_nothing(fakes):
    from scout.llm import UnconfiguredLlm

    manager, c = await _client_with_llm(fakes, UnconfiguredLlm())
    try:
        await signup(c)
        response = await c.post(
            "/api/v1/icps", json={"name": "x", "description": "fintechs in Germany"}
        )
        assert response.status_code == 503
        assert "ANTHROPIC_API_KEY" in response.json()["detail"]
        assert (await c.get("/api/v1/icps")).json() == []
    finally:
        await c.aclose()
        await manager.__aexit__(None, None, None)


async def test_a_failing_llm_call_is_a_clear_error_not_a_crash(fakes):
    from scout.llm import LlmError

    class Broken:
        async def complete_json(self, prompt, schema, model=None):
            raise LlmError("The language model is unavailable; try again")

    manager, c = await _client_with_llm(fakes, Broken())
    try:
        await signup(c)
        response = await c.post("/api/v1/icps", json={"name": "x", "description": "y"})
        assert response.status_code == 502
    finally:
        await c.aclose()
        await manager.__aexit__(None, None, None)


async def test_icps_require_login(client):
    assert (await client.get("/api/v1/icps")).status_code == 401
