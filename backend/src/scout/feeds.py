"""Funding-news RSS/Atom feeds as a discovery source.

Feed entries are news articles, not Company sites, so an LLM picks the funded Companies that fit
the Search out of the headlines; a Company whose website the article does not state is resolved
with the SearchProvider. The domains returned join the Search's other candidates and then go
through the same dedupe (and Exclusions) as search results."""

import asyncio
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from scout.companies import normalize_domain
from scout.ports import FeedEntry
from scout.prompts import load_prompt

PROMPT_NAME = "feed_companies"
MAX_FEED_BYTES = 2_000_000
# Sites that write about or list Companies; never a Company's own website.
NEWS_AND_DIRECTORIES = {
    "crunchbase.com", "linkedin.com", "pitchbook.com", "techcrunch.com", "wikipedia.org",
    "bloomberg.com", "reuters.com", "forbes.com", "twitter.com", "x.com", "facebook.com",
    "youtube.com", "medium.com", "prnewswire.com", "businesswire.com", "globenewswire.com",
    "tracxn.com", "cbinsights.com", "dealroom.co", "sifted.eu", "venturebeat.com",
}  # fmt: skip


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _text(node: ET.Element, name: str) -> str:
    child = next((c for c in node if _local(c.tag) == name), None)
    return " ".join((child.text or "").split()) if child is not None else ""


def _date(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        return parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_feed(xml: str) -> list[FeedEntry]:
    """RSS 2.0 `item`s and Atom `entry`s; anything that is not a feed yields no entries."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    entries: list[FeedEntry] = []
    for node in root.iter():
        kind = _local(node.tag)
        if kind not in ("item", "entry"):
            continue
        title = _text(node, "title")
        if not title:
            continue
        link = _text(node, "link")
        if not link:  # Atom puts the URL in an attribute
            for child in node:
                if _local(child.tag) == "link" and child.get("href"):
                    link = child.get("href", "")
                    if child.get("rel", "alternate") == "alternate":
                        break
        summary = _text(node, "description") or _text(node, "summary")
        published = _date(_text(node, "pubDate") or _text(node, "published") or _text(node, "updated"))
        entries.append(FeedEntry(title=title, link=link, summary=summary, published=published))
    return entries


class HttpFeedReader:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def entries(self, url: str) -> list[FeedEntry]:
        response = await self._http.get(url, headers={"Accept": "application/rss+xml, application/atom+xml, */*"})
        response.raise_for_status()
        return parse_feed(response.text[:MAX_FEED_BYTES])


def _own_domain(raw: Any, news_domains: set[str]) -> str | None:
    domain = normalize_domain(str(raw)) if raw else None
    if domain is None or domain in news_domains or _is_news(domain):
        return None
    return domain


def _is_news(domain: str) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in NEWS_AND_DIRECTORIES)


async def _resolve(deps, name: str, news_domains: set[str], limit: int) -> str | None:
    try:
        results = await deps.search.search(f"{name} official website", limit)
    except Exception:
        return None
    for result in results:
        domain = _own_domain(result.get("url", ""), news_domains)
        if domain:
            return domain
    return None


async def discover_from_feeds(app, description: str) -> list[str]:
    """Candidate domains of recently funded Companies from the configured feeds. Never raises:
    a feed or the LLM failing just means no candidates from that source."""
    settings, deps = app.state.settings, app.state.deps
    if not settings.funding_feeds:
        return []
    answers = await asyncio.gather(
        *(deps.feeds.entries(url) for url in settings.funding_feeds), return_exceptions=True
    )
    entries: list[FeedEntry] = []
    for answer in answers:
        if not isinstance(answer, BaseException):
            entries.extend(answer[: settings.funding_feed_max_entries])
    if not entries:
        return []
    news_domains = {d for e in entries if (d := normalize_domain(e.link))}
    listing = "\n".join(
        f"- {e.title}" + (f" -- {e.summary[:300]}" if e.summary else "") for e in entries
    )
    try:
        prompt = load_prompt(settings.prompts_dir, PROMPT_NAME)
        raw = await deps.llm.complete_json(
            prompt.render(description=description, entries=listing),
            {"type": "object"},
            model=settings.llm_model_query_plan,
        )
    except Exception:
        return []
    named = [c for c in raw.get("companies") or [] if isinstance(c, dict)]
    domains: list[str | None] = [_own_domain(c.get("domain"), news_domains) for c in named]
    unresolved = [
        i for i, d in enumerate(domains) if d is None and isinstance(named[i].get("name"), str)
    ]
    found = await asyncio.gather(
        *(
            _resolve(deps, named[i]["name"], news_domains, settings.search_results_per_query)
            for i in unresolved
        )
    )
    for i, domain in zip(unresolved, found):
        domains[i] = domain
    return list(dict.fromkeys(d for d in domains if d))
