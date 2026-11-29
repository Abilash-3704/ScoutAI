"""SearchProvider adapters and fallback. Seam: the provider interface; HTTP is a fake transport."""

import httpx
import pytest

from scout.config import Settings
from scout.search_providers import (
    ExaSearch,
    FallbackSearch,
    SearchNotConfigured,
    SearchRateLimited,
    TavilySearch,
    UnconfiguredSearch,
    build_search_provider,
)


def client_returning(status, payload, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


class Scripted:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result or [], error, 0

    async def search(self, query, limit):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


async def test_tavily_maps_results_to_url_and_title():
    seen = []
    http = client_returning(
        200, {"results": [{"url": "https://acme.com/x", "title": "Acme", "content": "..."}]}, seen
    )

    found = await TavilySearch(http, "tvly-key").search("payroll", 5)

    assert found == [{"url": "https://acme.com/x", "title": "Acme"}]
    assert seen[0].headers["authorization"] == "Bearer tvly-key"


async def test_exa_maps_results_to_url_and_title():
    http = client_returning(200, {"results": [{"url": "https://beta.io", "title": None}]})

    assert await ExaSearch(http, "k").search("payroll", 5) == [
        {"url": "https://beta.io", "title": ""}
    ]


@pytest.mark.parametrize("status", [429, 432, 433])
async def test_tavily_rate_limit_and_quota_answers_are_reported_as_rate_limited(status):
    with pytest.raises(SearchRateLimited):
        await TavilySearch(client_returning(status, {}), "k").search("q", 5)


@pytest.mark.parametrize("status", [429, 402])
async def test_exa_rate_limit_and_quota_answers_are_reported_as_rate_limited(status):
    with pytest.raises(SearchRateLimited):
        await ExaSearch(client_returning(status, {}), "k").search("q", 5)


async def test_fallback_moves_on_only_when_the_first_provider_is_rate_limited():
    limited = Scripted(error=SearchRateLimited("quota"))
    backup = Scripted(result=[{"url": "https://b.io", "title": ""}])

    assert await FallbackSearch([limited, backup]).search("q", 5) == backup.result

    broken = Scripted(error=RuntimeError("boom"))
    with pytest.raises(RuntimeError):
        await FallbackSearch([broken, backup]).search("q", 5)
    assert backup.calls == 1


async def test_when_every_provider_is_limited_the_error_surfaces():
    with pytest.raises(SearchRateLimited):
        await FallbackSearch([Scripted(error=SearchRateLimited("a"))]).search("q", 5)


def test_exa_is_not_used_unless_explicitly_enabled():
    http = httpx.AsyncClient()
    keys = dict(TAVILY_API_KEY="t", EXA_API_KEY="e")

    assert isinstance(build_search_provider(Settings(**keys), http), TavilySearch)
    both = build_search_provider(Settings(**keys, exa_enabled=True), http)
    assert isinstance(both, FallbackSearch)
    # Exa enabled but no Exa key, or no Tavily key at all: nothing unexpected is turned on.
    assert isinstance(build_search_provider(Settings(TAVILY_API_KEY="t", exa_enabled=True), http), TavilySearch)
    assert isinstance(build_search_provider(Settings(), http), UnconfiguredSearch)


async def test_an_unconfigured_provider_explains_how_to_fix_it():
    with pytest.raises(SearchNotConfigured, match="TAVILY_API_KEY"):
        await UnconfiguredSearch().search("q", 5)
