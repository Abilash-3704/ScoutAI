"""External ports. Real adapters arrive in later tickets; the app and the test
harness depend only on these interfaces."""

from datetime import datetime
from typing import Any, Protocol


class SearchProvider(Protocol):
    async def search(self, query: str, limit: int) -> list[dict[str, Any]]: ...


class Fetcher(Protocol):
    async def fetch(self, url: str) -> str: ...


class LlmClient(Protocol):
    async def complete_json(
        self, prompt: str, schema: dict[str, Any], model: str | None = None
    ) -> dict[str, Any]: ...


class CrmConnector(Protocol):
    async def find_or_create_company(self, domain: str) -> str: ...


class Clock(Protocol):
    def now(self) -> datetime: ...
