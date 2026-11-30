"""Weekly refresh, diffing and the email digest.
Seams: the REST API in-process (fake LLM, fetcher, mailer and clock), and `run_due` for the
scheduler."""

from datetime import UTC, datetime, timedelta

import httpx
from asgi_lifespan import LifespanManager
from sqlalchemy import text
from test_auth import PASSWORD, email, signup
from test_companies import new_domain, research
from test_signals import signal, with_signals

from scout.app import create_app
from scout.config import Settings
from scout.monitoring import run_due

URL = "/api/v1/watchlists"
FUNDING = "Acme raised a $10M Series A led by Foo Capital"
LAUNCH = "Acme launched Acme Pay, a new payments product"
PAGE = f"{FUNDING}. "


def funding_signal(d):
    return signal("funding", "Series A of $10M", f"https://{d}/blog", FUNDING, "2025-12-15")


def launch_signal(d):
    return signal("launch", "Launched Acme Pay", f"https://{d}/blog", LAUNCH, "2026-01-02")


async def watched_company(client, fakes, signals=(funding_signal,), text=PAGE, list_name="Priority"):
    """Research a Company with `signals`, put it on a new watchlist, return (domain, id, list)."""
    d = new_domain()
    fakes.fetcher.pages[f"https://{d}/blog"] = text
    fakes.llm.responses.append(with_signals([s(d) for s in signals]))
    company = (await research(client, d)).json()
    watchlist = (await client.post(URL, json={"name": list_name})).json()
    added = await client.post(f"{URL}/{watchlist['id']}/items", json={"company_id": company["id"]})
    assert added.status_code == 201
    return d, company["id"], watchlist["id"]


async def refresh(client):
    response = await client.post(f"{URL}/refresh")
    assert response.status_code == 202, response.text


def change_page(fakes, d, text):
    """The Company's page changed, so its Facts are extracted again (and get new ids)."""
    fakes.fetcher.pages[f"https://{d}/blog"] = text


async def test_signals_that_existed_before_the_refresh_never_alert(client, fakes):
    await signup(client)
    d, _, _ = await watched_company(client, fakes)
    change_page(fakes, d, PAGE + "We are also on social media.")
    fakes.llm.responses.append(with_signals([funding_signal(d)]))  # the same Signal, extracted again

    await refresh(client)
    await refresh(client)

    assert fakes.mailer.sent == []


async def test_a_new_signal_alerts_once_in_a_digest_with_a_link_to_the_account(client, fakes):
    address = email()
    await signup(client, address)
    d, company_id, _ = await watched_company(client, fakes)
    change_page(fakes, d, f"{PAGE}{LAUNCH}.")
    fakes.llm.responses.append(with_signals([funding_signal(d), launch_signal(d)]))

    await refresh(client)

    [mail] = fakes.mailer.sent
    assert mail["to"] == address
    assert "1 new signal" in mail["subject"]
    assert "Launched Acme Pay" in mail["text"]
    assert "Series A" not in mail["text"]  # already known, not re-announced
    assert f"/?company={company_id}" in mail["text"]
    assert f"/?company={company_id}" in mail["html"]

    # Nothing changed since: no second alert for the same Signal
    change_page(fakes, d, f"{PAGE}{LAUNCH}. Updated.")
    fakes.llm.responses.append(with_signals([funding_signal(d), launch_signal(d)]))
    await refresh(client)
    assert len(fakes.mailer.sent) == 1


async def test_the_refresh_fetches_fresh_pages_even_inside_the_reuse_window(client, fakes):
    await signup(client)
    d, _, _ = await watched_company(client, fakes)
    before = fakes.fetcher.calls.count(f"https://{d}/blog")

    await refresh(client)  # the Company was researched moments ago

    assert fakes.fetcher.calls.count(f"https://{d}/blog") == before + 1


async def test_a_signal_a_company_already_had_when_added_is_not_news(client, fakes):
    await signup(client)
    d, company_id, _ = await watched_company(client, fakes)
    second = (await client.post(URL, json={"name": "Later"})).json()
    await client.post(f"{URL}/{second['id']}/items", json={"company_id": company_id})

    await refresh(client)  # unchanged pages: extraction is reused

    assert fakes.mailer.sent == []


async def test_a_company_on_two_lists_alerts_once_and_each_user_gets_their_own_digest(client, fakes):
    first, second = email(), email()
    await signup(client, first)
    d, company_id, first_list = await watched_company(client, fakes)
    other_list = (await client.post(URL, json={"name": "Also"})).json()
    await client.post(f"{URL}/{other_list['id']}/items", json={"company_id": company_id})
    await client.post("/api/v1/auth/logout")
    await signup(client, second)
    await research(client, d)  # they researched it too, so it is theirs to watch
    mine = (await client.post(URL, json={"name": "Mine"})).json()
    await client.post(f"{URL}/{mine['id']}/items", json={"company_id": company_id})

    change_page(fakes, d, f"{PAGE}{LAUNCH}.")
    fakes.llm.responses.append(with_signals([funding_signal(d), launch_signal(d)]))
    await refresh(client)  # the second user refreshes: only their digest goes out
    assert [m["to"] for m in fakes.mailer.sent] == [second]

    await client.post("/api/v1/auth/logout")
    await client.post("/api/v1/auth/login", json={"email": first, "password": PASSWORD})
    await refresh(client)  # the first user still gets the Signal they have not seen
    [_, mail] = fakes.mailer.sent
    assert mail["to"] == first
    assert mail["text"].count("Launched Acme Pay") == 1  # two lists, one alert


async def test_a_failed_send_is_retried_without_alerting_twice(client, fakes):
    await signup(client)
    d, _, _ = await watched_company(client, fakes)
    change_page(fakes, d, f"{PAGE}{LAUNCH}.")
    fakes.llm.responses.append(with_signals([funding_signal(d), launch_signal(d)]))
    fakes.mailer.fail = True
    await refresh(client)
    assert fakes.mailer.sent == []

    fakes.mailer.fail = False
    await refresh(client)

    [mail] = fakes.mailer.sent
    assert mail["text"].count("Launched Acme Pay") == 1


async def test_one_company_failing_to_refresh_does_not_stop_the_rest(client, fakes):
    from scout.llm import LlmError

    await signup(client)
    d1, _, _ = await watched_company(client, fakes)
    d2, _, _ = await watched_company(client, fakes, list_name="Second")
    change_page(fakes, d1, "changed")
    change_page(fakes, d2, f"{PAGE}{LAUNCH}.")
    fakes.llm.when(d2, with_signals([funding_signal(d2), launch_signal(d2)]))
    answer = fakes.llm.complete_json

    async def flaky(prompt, schema, model=None):
        if d1 in prompt:
            raise LlmError("model overloaded")
        return await answer(prompt, schema, model)

    fakes.llm.complete_json = flaky

    await refresh(client)

    [mail] = fakes.mailer.sent
    assert d2 in mail["text"] and d1 not in mail["text"]


async def test_refresh_needs_login(client):
    assert (await client.post(f"{URL}/refresh")).status_code == 401


# --- the scheduler ------------------------------------------------------------------------------


async def scheduled_app(fakes, **settings):
    app = create_app(Settings(**settings), fakes)
    manager = LifespanManager(app)
    await manager.__aenter__()
    return app, manager


async def test_the_scheduler_runs_once_per_configured_interval_on_a_fake_clock(fakes):
    fakes.clock.set(datetime(2026, 3, 1, tzinfo=UTC))
    app, manager = await scheduled_app(fakes, watchlist_refresh_interval_hours=48)
    async with app.state.db() as db:  # a clean slate: earlier runs left their claim behind
        await db.execute(text("delete from scheduler_runs"))
        await db.commit()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        await signup(client)
        d, _, _ = await watched_company(client, fakes)
        # The first run happens at once (it never ran before) and starts the interval
        await run_due(app)
        change_page(fakes, d, f"{PAGE}{LAUNCH}.")
        fakes.llm.responses.append(with_signals([funding_signal(d), launch_signal(d)]))

        fakes.clock.set(fakes.clock.now() + timedelta(hours=47))
        assert await run_due(app) is False
        assert fakes.mailer.sent == []

        fakes.clock.set(fakes.clock.now() + timedelta(hours=1))
        assert await run_due(app) is True
        [mail] = fakes.mailer.sent
        assert "Launched Acme Pay" in mail["text"]

        assert await run_due(app) is False  # not again until another 48 hours pass
    await manager.__aexit__(None, None, None)


async def test_the_default_interval_is_a_week(fakes):
    assert Settings().watchlist_refresh_interval_hours == 24 * 7


async def test_a_crashed_scheduled_run_is_retried_soon_not_a_week_later(fakes, monkeypatch):
    import scout.monitoring as monitoring

    fakes.clock.set(datetime(2026, 4, 1, tzinfo=UTC))
    app, manager = await scheduled_app(fakes, watchlist_refresh_interval_hours=168)
    async with app.state.db() as db:
        await db.execute(text("delete from scheduler_runs"))
        await db.commit()
    runs = []
    real = monitoring.run_watchlist_job

    async def crash(app_, user_id=None):
        runs.append("crash")
        raise RuntimeError("database went away")

    monkeypatch.setattr(monitoring, "run_watchlist_job", crash)
    try:
        await run_due(app)
    except RuntimeError:
        pass
    assert runs == ["crash"]

    monkeypatch.setattr(monitoring, "run_watchlist_job", real)
    assert await run_due(app) is True  # the claim was given back: no week-long wait
    assert await run_due(app) is False
    await manager.__aexit__(None, None, None)


async def test_concurrent_digest_sends_email_each_alert_once(client, fakes):
    import asyncio

    from scout.monitoring import send_digests

    address = email()
    await signup(client, address)
    d, _, _ = await watched_company(client, fakes)
    change_page(fakes, d, f"{PAGE}{LAUNCH}.")
    fakes.llm.responses.append(with_signals([funding_signal(d), launch_signal(d)]))
    fakes.mailer.fail = True
    await refresh(client)  # the alert is recorded, its email is not delivered
    fakes.mailer.fail = False

    original = fakes.mailer.send

    async def slow_send(*args, **kwargs):
        await asyncio.sleep(0.3)  # long enough for the second caller to arrive mid-send
        await original(*args, **kwargs)

    fakes.mailer.send = slow_send
    app = client._transport.app
    await asyncio.gather(send_digests(app), send_digests(app))

    assert [m["to"] for m in fakes.mailer.sent].count(address) == 1
