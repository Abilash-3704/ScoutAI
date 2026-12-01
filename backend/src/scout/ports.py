"""External ports. Real adapters arrive in later tickets; the app and the test
harness depend only on these interfaces."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, NamedTuple, Protocol

from scout.crm import CrmTokens


class SearchProvider(Protocol):
    async def search(self, query: str, limit: int) -> list[dict[str, Any]]: ...


class FetchedPage(NamedTuple):
    text: str
    links: list[tuple[str, str]]  # (absolute url, anchor text), in document order
    html: str = ""  # the raw page, for tech detection (empty for non-HTML pages)
    headers: dict[str, str] = {}  # response headers, lower-case names


class Fetcher(Protocol):
    async def fetch(self, url: str) -> str: ...

    async def fetch_page(self, url: str) -> FetchedPage:
        """Like `fetch`, but also returns the links on the page (for page discovery)."""
        ...


@dataclass
class OpenRole:
    title: str
    location: str
    url: str  # the posting itself


@dataclass
class JobBoardListing:
    board: str  # "Greenhouse", "Lever" or "Ashby"
    url: str  # the public board page
    roles: list[OpenRole] = field(default_factory=list)
    raw: str = ""  # the board's raw API response; roles are verified against it


class JobBoard(Protocol):
    async def open_roles(self, slug: str) -> JobBoardListing | None:
        """Open roles on the first public board (Greenhouse, Lever, Ashby) that has `slug`."""
        ...


@dataclass
class GitHubRepo:
    name: str
    language: str | None
    url: str


@dataclass
class GitHubOrg:
    login: str
    url: str
    homepage: str | None  # the website the organization lists, used to confirm it is the Company
    repos: list[GitHubRepo] = field(default_factory=list)
    raw: str = ""  # the raw repos API response; languages are verified against it


class GitHub(Protocol):
    async def organization(self, slug: str) -> GitHubOrg | None: ...


@dataclass
class FeedEntry:
    title: str
    link: str
    summary: str
    published: datetime | None


class FeedReader(Protocol):
    async def entries(self, url: str) -> list[FeedEntry]:
        """The entries of one RSS/Atom feed, newest first as the feed lists them."""
        ...


class LlmClient(Protocol):
    async def complete_json(
        self, prompt: str, schema: dict[str, Any], model: str | None = None
    ) -> dict[str, Any]: ...


class CrmConnector(Protocol):
    def authorize_url(self, state: str, redirect_uri: str) -> str:
        """Where to send the user to approve Scout. Raises CrmNotConfigured without credentials."""
        ...

    async def exchange_code(self, code: str, redirect_uri: str) -> CrmTokens:
        """Trade the code from the redirect for tokens. Raises CrmError if refused."""
        ...

    async def refresh_tokens(self, refresh_token: str) -> CrmTokens:
        """New tokens for a refresh token. `account` is empty: the caller keeps the one it has."""
        ...

    async def find_or_create_company(
        self, access_token: str, domain: str, name: str | None = None
    ) -> str:
        """The CRM id of the Company with this normalized domain, created if absent."""
        ...

    async def add_note(self, access_token: str, company_id: str, text: str) -> str:
        """Add a note to the CRM Company; returns the note's CRM id."""
        ...

    async def company_domains(self, access_token: str) -> set[str]:
        """Normalized domains of every Company in the CRM."""
        ...


class Mailer(Protocol):
    async def send(self, to: str, subject: str, text: str, html: str | None = None) -> None: ...


class Clock(Protocol):
    def now(self) -> datetime: ...
