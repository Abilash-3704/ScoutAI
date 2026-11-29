"""External ports. Real adapters arrive in later tickets; the app and the test
harness depend only on these interfaces."""

from datetime import datetime
from typing import Any, NamedTuple, Protocol


class SearchProvider(Protocol):
    async def search(self, query: str, limit: int) -> list[dict[str, Any]]: ...


class FetchedPage(NamedTuple):
    text: str
    links: list[tuple[str, str]]  # (absolute url, anchor text), in document order


class Fetcher(Protocol):
    async def fetch(self, url: str) -> str: ...

    async def fetch_page(self, url: str) -> FetchedPage:
        """Like `fetch`, but also returns the links on the page (for page discovery)."""
        ...


class LlmClient(Protocol):
    async def complete_json(
        self, prompt: str, schema: dict[str, Any], model: str | None = None
    ) -> dict[str, Any]: ...


class CrmConnector(Protocol):
    async def find_or_create_company(self, domain: str) -> str: ...


class Clock(Protocol):
    def now(self) -> datetime: ...
