"""SearchProvider adapters: Tavily (default), Exa (opt-in fallback), and the fallback chain.

Each returns dicts with at least ``url`` and ``title``. A rate-limit or exhausted-quota answer
raises ``SearchRateLimited`` so the chain can move on to the next provider."""

from typing import Any

import httpx

from scout.config import Settings
from scout.ports import SearchProvider


class SearchRateLimited(Exception):
    """The provider refused because of a rate limit or an exhausted quota."""


class SearchNotConfigured(Exception):
    """No search provider has a key. The message is user-safe."""


def _check(response: httpx.Response, quota_statuses: set[int]) -> None:
    if response.status_code == 429 or response.status_code in quota_statuses:
        raise SearchRateLimited(f"search provider limit reached ({response.status_code})")
    response.raise_for_status()


class TavilySearch:
    def __init__(self, http: httpx.AsyncClient, api_key: str) -> None:
        self._http, self._key = http, api_key

    async def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        response = await self._http.post(
            "https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {self._key}"},
            json={"query": query, "max_results": limit},
        )
        _check(response, {432, 433})  # Tavily: plan limit / pay-as-you-go limit exceeded
        return [
            {"url": r["url"], "title": r.get("title", "")}
            for r in response.json().get("results", [])
            if r.get("url")
        ]


class ExaSearch:
    def __init__(self, http: httpx.AsyncClient, api_key: str) -> None:
        self._http, self._key = http, api_key

    async def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        response = await self._http.post(
            "https://api.exa.ai/search",
            headers={"x-api-key": self._key},
            json={"query": query, "numResults": limit},
        )
        _check(response, {402})  # Exa: payment required / credits exhausted
        return [
            {"url": r["url"], "title": r.get("title") or ""}
            for r in response.json().get("results", [])
            if r.get("url")
        ]


class FallbackSearch:
    """Tries providers in order; moves on only when one is rate-limited or out of quota."""

    def __init__(self, providers: list[SearchProvider]) -> None:
        self._providers = providers

    async def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        last: SearchRateLimited | None = None
        for provider in self._providers:
            try:
                return await provider.search(query, limit)
            except SearchRateLimited as exc:
                last = exc
        raise last or SearchRateLimited("no search provider available")


class UnconfiguredSearch:
    async def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        raise SearchNotConfigured(
            "No search provider is configured. Set TAVILY_API_KEY (see .env.example) "
            "and restart the api and worker."
        )


def build_search_provider(settings: Settings, http: httpx.AsyncClient) -> SearchProvider:
    """Tavily when keyed; Exa only when explicitly enabled (and keyed)."""
    providers: list[SearchProvider] = []
    if settings.tavily_api_key:
        providers.append(TavilySearch(http, settings.tavily_api_key))
    if settings.exa_enabled and settings.exa_api_key:
        providers.append(ExaSearch(http, settings.exa_api_key))
    if not providers:
        return UnconfiguredSearch()
    return providers[0] if len(providers) == 1 else FallbackSearch(providers)
