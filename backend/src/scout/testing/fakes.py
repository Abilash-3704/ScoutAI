"""Deterministic fakes for the external ports. Tests program them by setting
the public attributes."""

from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

from scout.crm import CrmError, CrmTokens
from scout.fetching import extract_links, html_to_text
from scout.ports import FeedEntry, FetchedPage, GitHubOrg, JobBoardListing


class FakeSearchProvider:
    def __init__(self) -> None:
        self.results: dict[str, list[dict[str, Any]]] = {}
        self.queries: list[str] = []
        self.errors: dict[str, Exception] = {}

    async def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        self.queries.append(query)
        if query in self.errors:
            raise self.errors[query]
        return self.results.get(query, [])[:limit]


class FakeFetcher:
    def __init__(self) -> None:
        self.pages: dict[str, str] = {}
        self.headers: dict[str, dict[str, str]] = {}  # response headers by URL
        self.calls: list[str] = []

    async def fetch(self, url: str) -> str:
        self.calls.append(url)
        if url not in self.pages:
            raise LookupError(f"no fake page for {url}")
        return self.pages[url]

    async def fetch_page(self, url: str) -> FetchedPage:
        """Pages may be plain text or saved HTML (then text and links are extracted)."""
        body = await self.fetch(url)
        headers = self.headers.get(url, {})
        if "<" in body[:200]:
            return FetchedPage(html_to_text(body), extract_links(body, url), body, headers)
        return FetchedPage(body, [], "", headers)


class FakeJobBoard:
    """`listings` by slug; slugs in `failing` raise, like a board that is down."""

    def __init__(self) -> None:
        self.listings: dict[str, JobBoardListing] = {}
        self.failing: set[str] = set()
        self.slugs: list[str] = []

    async def open_roles(self, slug: str) -> JobBoardListing | None:
        self.slugs.append(slug)
        if slug in self.failing:
            raise RuntimeError("job board unavailable")
        return self.listings.get(slug)


class FakeGitHub:
    def __init__(self) -> None:
        self.orgs: dict[str, GitHubOrg] = {}

    async def organization(self, slug: str) -> GitHubOrg | None:
        return self.orgs.get(slug)


class FakeFeedReader:
    """`feeds` by URL; URLs in `failing` raise, like a feed that is down."""

    def __init__(self) -> None:
        self.feeds: dict[str, list[FeedEntry]] = {}
        self.failing: set[str] = set()
        self.urls: list[str] = []

    async def entries(self, url: str) -> list[FeedEntry]:
        self.urls.append(url)
        if url in self.failing:
            raise RuntimeError("feed unavailable")
        return self.feeds.get(url, [])


class FakeLlmClient:
    def __init__(self) -> None:
        self.responses: list[dict[str, Any]] = []
        self.prompts: list[str] = []
        self.models: list[str | None] = []
        self.rules: list[tuple[str, dict[str, Any]]] = []

    def when(self, prompt_contains: str, response: dict[str, Any]) -> None:
        """Answer any prompt containing the text, ahead of the FIFO `responses` (order-proof
        for parallel work)."""
        self.rules.append((prompt_contains, response))

    async def complete_json(
        self, prompt: str, schema: dict[str, Any], model: str | None = None
    ) -> dict[str, Any]:
        self.prompts.append(prompt)
        self.models.append(model)
        for marker, response in self.rules:
            if marker in prompt:
                return response
        return self.responses.pop(0) if self.responses else {}


class FakeCrmConnector:
    """A CRM that approves any code except "denied". `companies` maps domain -> CRM id; `notes`
    records every note added; `fail` makes record calls raise CrmError."""

    def __init__(self) -> None:
        self.companies: dict[str, str] = {}
        self.notes: list[dict[str, str]] = []
        self.existing_domains: set[str] = set()
        self.fail = False
        self.refreshed_with: list[str] = []
        self.calls_with: list[str] = []

    def authorize_url(self, state: str, redirect_uri: str) -> str:
        return "https://crm.example/authorize?" + urlencode({"state": state, "redirect_uri": redirect_uri})

    async def exchange_code(self, code: str, redirect_uri: str) -> CrmTokens:
        if code == "denied":
            raise CrmError("The CRM rejected the authorisation.")
        return CrmTokens(
            access_token=f"access-{code}",
            refresh_token=f"refresh-{code}",
            expires_at=datetime(2026, 1, 1, 0, 30, tzinfo=UTC),
            account="acme-portal.example",
        )

    async def refresh_tokens(self, refresh_token: str) -> CrmTokens:
        self.refreshed_with.append(refresh_token)
        return CrmTokens(
            access_token=f"refreshed-{len(self.refreshed_with)}",
            refresh_token=f"{refresh_token}+",
            expires_at=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
            account="",
        )

    def _check(self, access_token: str) -> None:
        self.calls_with.append(access_token)
        if self.fail:
            raise CrmError("HubSpot is unavailable right now.")

    async def find_or_create_company(
        self, access_token: str, domain: str, name: str | None = None
    ) -> str:
        self._check(access_token)
        return self.companies.setdefault(domain, f"crm-{len(self.companies) + 1}")

    async def add_note(self, access_token: str, company_id: str, text: str) -> str:
        self._check(access_token)
        self.notes.append({"company_id": company_id, "text": text})
        return f"note-{len(self.notes)}"

    async def company_domains(self, access_token: str) -> set[str]:
        self._check(access_token)
        return set(self.existing_domains) | set(self.companies)


class FakeMailer:
    """Collects mail instead of sending it. `fail` makes every send raise."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.fail = False

    async def send(self, to: str, subject: str, text: str, html: str | None = None) -> None:
        if self.fail:
            raise ConnectionError("SMTP is down")
        self.sent.append({"to": to, "subject": subject, "text": text, "html": html})


class FixedClock:
    def __init__(self, now: datetime | None = None) -> None:
        self._now = now or datetime(2026, 1, 1, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def set(self, now: datetime) -> None:
        self._now = now
