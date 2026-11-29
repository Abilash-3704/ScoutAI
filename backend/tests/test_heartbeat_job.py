async def test_heartbeat_job_runs_inline_and_is_visible_through_the_api(client):
    before = (await client.get("/api/v1/diagnostics/heartbeats")).json()

    response = await client.post("/api/v1/diagnostics/heartbeats", json={"note": "hello"})
    assert response.status_code == 202

    after = (await client.get("/api/v1/diagnostics/heartbeats")).json()
    assert len(after) == len(before) + 1
    assert after[0]["note"] == "hello"
