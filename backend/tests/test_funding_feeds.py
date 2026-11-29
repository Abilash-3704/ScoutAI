"""Funding-news feeds as a discovery source. Seam: the Searches REST API with a fake feed reader
(and the real RSS/Atom parser on saved XML)."""

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from test_auth import signup
from test_companies import new_domain
from test_searches import PLAN_MARKER, hit, plan, prepare_company

from scout.app import create_app
from scout.config import Settings
from scout.feeds import parse_feed
from scout.ports import FeedEntry

FEED = "https://news.example/funding.xml"
FEED_MARKER = "FUNDING NEWS ENTRIES"


def entry(title, link="https://news.example/a", summary=""):
    return FeedEntry(title=title, link=link, summary=summary, published=None)


@pytest_asyncio.fixture(loop_scope="session")
async def feed_client(fakes):
    app = create_app(Settings(funding_feeds=[FEED]), fakes)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


async def run(client, fakes, queries, results, found):
    """The feed answer is registered first so it wins over the planner rule for its own prompt."""
    fakes.llm.rules.insert(0, (FEED_MARKER, {"companies": found}))
    fakes.llm.when(PLAN_MARKER, plan(*queries))
    fakes.search.results.update(results)
    return await client.post("/api/v1/searches", json={"query": PLAN_MARKER})


async def test_companies_from_feeds_join_search_results_deduped_by_domain(feed_client, fakes):
    await signup(feed_client)
    a, b = new_domain(), new_domain()
    for d in (a, b):
        prepare_company(fakes, d)
    fakes.feeds.feeds[FEED] = [entry(f"{b} raises $5M"), entry(f"{a} raises $9M")]

    response = await run(
        feed_client,
        fakes,
        ["q"],
        {"q": [hit(a)]},
        [{"name": "B", "domain": f"https://www.{b}/"}, {"name": "A", "domain": a}],
    )

    body = response.json()
    assert body["status"] == "completed"
    assert sorted(m["domain"] for m in body["matches"]) == sorted([a, b])
    assert all(m["status"] == "done" for m in body["matches"])


async def test_a_feed_company_without_a_website_is_resolved_with_the_search_provider(
    feed_client, fakes
):
    await signup(feed_client)
    c = new_domain()
    prepare_company(fakes, c)
    fakes.feeds.feeds[FEED] = [entry("Zed Corp raises $5M")]
    fakes.search.results["Zed Corp official website"] = [
        {"url": "https://www.crunchbase.com/organization/zed", "title": "Zed"},
        hit(c),
    ]

    response = await run(feed_client, fakes, ["q"], {}, [{"name": "Zed Corp", "domain": None}])

    assert [m["domain"] for m in response.json()["matches"]] == [c]


async def test_a_feed_that_fails_never_fails_the_search(feed_client, fakes):
    await signup(feed_client)
    a = new_domain()
    prepare_company(fakes, a)
    fakes.feeds.failing.add(FEED)

    response = await run(feed_client, fakes, ["q"], {"q": [hit(a)]}, [])

    body = response.json()
    assert body["status"] == "completed"
    assert [m["domain"] for m in body["matches"]] == [a]
    fakes.feeds.failing.discard(FEED)


async def test_a_search_that_continues_on_feeds_after_discovery_failed_says_so(feed_client, fakes):
    from scout.search_providers import SearchNotConfigured

    await signup(feed_client)
    a = new_domain()
    prepare_company(fakes, a)
    fakes.feeds.feeds[FEED] = [entry(f"{a} raises")]
    fakes.search.errors["q-broken"] = SearchNotConfigured("Set TAVILY_API_KEY to search the web")

    response = await run(feed_client, fakes, ["q-broken"], {}, [{"name": "A", "domain": a}])

    body = response.json()
    assert body["status"] == "completed"
    assert [m["domain"] for m in body["matches"]] == [a]
    assert "TAVILY_API_KEY" in body["error"]
    fakes.search.errors.clear()


async def test_a_search_can_be_fed_by_feeds_alone(feed_client, fakes):
    await signup(feed_client)
    a = new_domain()
    prepare_company(fakes, a)
    fakes.feeds.feeds[FEED] = [entry(f"{a} raises")]

    response = await run(feed_client, fakes, ["q-none"], {}, [{"name": "A", "domain": a}])

    assert response.json()["status"] == "completed"
    assert [m["domain"] for m in response.json()["matches"]] == [a]


async def test_no_feeds_are_read_unless_configured(client, fakes):
    await signup(client)
    a = new_domain()
    prepare_company(fakes, a)
    fakes.feeds.feeds[FEED] = [entry("Nobody raises")]
    fakes.feeds.urls.clear()
    fakes.search.results["q"] = [hit(a)]
    fakes.llm.when(PLAN_MARKER, plan("q"))

    response = await client.post("/api/v1/searches", json={"query": PLAN_MARKER})

    assert response.json()["status"] == "completed"
    assert fakes.feeds.urls == []


def test_rss_items_are_parsed():
    xml = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
    <item><title>Acme raises $5M</title><link>https://n.example/1</link>
    <description>Series A led by X</description>
    <pubDate>Mon, 02 Nov 2026 10:00:00 GMT</pubDate></item>
    <item><title>No link</title></item></channel></rss>"""
    entries = parse_feed(xml)
    assert [e.title for e in entries] == ["Acme raises $5M", "No link"]
    assert entries[0].link == "https://n.example/1"
    assert entries[0].summary == "Series A led by X"
    assert entries[0].published.year == 2026


def test_atom_entries_are_parsed():
    xml = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Beta raises</title>
    <link rel="alternate" href="https://n.example/2"/><summary>seed round</summary>
    <updated>2026-11-02T10:00:00Z</updated></entry></feed>"""
    entries = parse_feed(xml)
    assert entries[0].title == "Beta raises"
    assert entries[0].link == "https://n.example/2"
    assert entries[0].published.month == 11


def test_garbage_is_not_a_feed():
    assert parse_feed("<html>nope") == []
    assert parse_feed("not xml at all") == []
