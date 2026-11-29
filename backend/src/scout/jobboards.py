"""The real JobBoard adapter: public, unauthenticated posting APIs of Greenhouse, Lever and Ashby.

A company's board name is guessed from its domain (see scout.enrichment.org_slug); the first
board that answers with open roles wins."""

import logging
from collections.abc import Callable

import httpx

from scout.ports import JobBoardListing, OpenRole

log = logging.getLogger(__name__)


def _greenhouse(data) -> list[OpenRole]:
    return [
        OpenRole(j["title"], (j.get("location") or {}).get("name") or "", j.get("absolute_url") or "")
        for j in data.get("jobs", [])
        if j.get("title")
    ]


def _lever(data) -> list[OpenRole]:
    return [
        OpenRole(j["text"], (j.get("categories") or {}).get("location") or "", j.get("hostedUrl") or "")
        for j in data
        if j.get("text")
    ]


def _ashby(data) -> list[OpenRole]:
    return [
        OpenRole(j["title"], j.get("location") or "", j.get("jobUrl") or "")
        for j in data.get("jobs", [])
        if j.get("title")
    ]


# (board, API url, public board url, parser)
_BOARDS: list[tuple[str, str, str, Callable]] = [
    ("Greenhouse", "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
     "https://boards.greenhouse.io/{}", _greenhouse),
    ("Lever", "https://api.lever.co/v0/postings/{}?mode=json", "https://jobs.lever.co/{}", _lever),
    ("Ashby", "https://api.ashbyhq.com/posting-api/job-board/{}",
     "https://jobs.ashbyhq.com/{}", _ashby),
]  # fmt: skip


class HttpJobBoard:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def open_roles(self, slug: str) -> JobBoardListing | None:
        for board, api_url, public_url, parse in _BOARDS:
            try:
                response = await self._client.get(api_url.format(slug))
                if response.status_code != 200:
                    continue
                roles = parse(response.json())
                raw = response.text
            except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                log.info("%s lookup for %s failed", board, slug, exc_info=True)
                continue
            if roles:
                return JobBoardListing(board, public_url.format(slug), roles, raw)
        return None
