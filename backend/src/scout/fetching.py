"""The real Fetcher adapter: a polite crawler.

Identifies itself with a User-Agent, obeys robots.txt (fetched once per domain) and waits at
least `delay_seconds` between requests to the same domain. Returns readable page text.
Page caching by URL lives in research (scout.companies), not here."""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from scout.ports import FetchedPage

MAX_BYTES = 2_000_000
_SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}
_BLOCK_TAGS = {
    "p", "div", "br", "li", "ul", "ol", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
    "section", "article", "header", "footer", "table", "blockquote",
}  # fmt: skip


class FetchError(Exception):
    """The page could not be fetched or was not a text page."""


class FetchBlocked(FetchError):
    """robots.txt does not allow fetching this page."""


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip += 1
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    text = "".join(parser.parts)
    lines = (re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


_NOT_PAGES = {
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".zip",
    ".mp3", ".mp4", ".mov", ".xml", ".json", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
}  # fmt: skip


class _LinkExtractor(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self._base = base_url
        self._open: tuple[str, list[str]] | None = None
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        self._flush()
        href = (dict(attrs).get("href") or "").strip()
        url = urldefrag(urljoin(self._base, href))[0] if href else ""
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and not any(
            parts.path.lower().endswith(ext) for ext in _NOT_PAGES
        ):
            self._open = (url, [])

    def handle_data(self, data):
        if self._open:
            self._open[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a":
            self._flush()

    def _flush(self):
        if self._open:
            self.links.append((self._open[0], " ".join("".join(self._open[1]).split())))
            self._open = None

    def close(self):
        super().close()
        self._flush()


def extract_links(html: str, base_url: str) -> list[tuple[str, str]]:
    """(absolute url, anchor text) of every http(s) link to a page; fragments are dropped,
    mailto/tel/javascript and asset or file links are ignored."""
    parser = _LinkExtractor(base_url)
    parser.feed(html)
    parser.close()
    return parser.links


class PoliteFetcher:
    def __init__(
        self,
        client: httpx.AsyncClient,
        user_agent: str,
        delay_seconds: float = 2.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._ua = user_agent
        self._delay = delay_seconds
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | None] = {}  # None = domain fully blocked
        self._locks: dict[str, asyncio.Lock] = {}

    async def _get(self, host: str, url: str) -> httpx.Response:
        """One request to `host`, spaced from the previous one to the same host."""
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            last = self._last_request.get(host)
            if last is not None:
                wait = self._delay - (self._monotonic() - last)
                if wait > 0:
                    await self._sleep(wait)
            try:
                return await self._client.get(
                    url, headers={"User-Agent": self._ua}, follow_redirects=True
                )
            except httpx.HTTPError as exc:
                raise FetchError(f"could not fetch {url}") from exc
            finally:
                self._last_request[host] = self._monotonic()

    async def _allowed(self, scheme: str, host: str, url: str) -> bool:
        if host not in self._robots:
            parser: RobotFileParser | None = RobotFileParser()
            try:
                response = await self._get(host, f"{scheme}://{host}/robots.txt")
            except FetchError:
                parser = None
            else:
                if response.status_code >= 500:
                    parser = None
                elif response.status_code >= 400:
                    parser.parse([])  # no robots.txt: everything allowed
                else:
                    parser.parse(response.text.splitlines())
            self._robots[host] = parser
        parser = self._robots[host]
        return parser is not None and parser.can_fetch(self._ua, url)

    async def fetch(self, url: str) -> str:
        return (await self.fetch_page(url)).text

    async def fetch_page(self, url: str) -> FetchedPage:
        parts = urlsplit(url)
        host = parts.netloc.lower()
        if not await self._allowed(parts.scheme, host, url):
            raise FetchBlocked(f"robots.txt does not allow fetching {url}")
        response = await self._get(host, url)
        if response.status_code >= 400:
            raise FetchError(f"{url} returned {response.status_code}")
        content_type = response.headers.get("content-type", "text/html").lower()
        if not (content_type.startswith("text/") or "html" in content_type):
            raise FetchError(f"{url} is not a text page")
        body = response.text[:MAX_BYTES]
        if "html" in content_type or "<" in body[:200]:
            return FetchedPage(
                html_to_text(body),
                extract_links(body, str(response.url)),
                body,
                {name.lower(): value for name, value in response.headers.items()},
            )
        return FetchedPage(body, [])
