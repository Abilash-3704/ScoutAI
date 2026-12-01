"""Production wiring of the external ports, shared by the api (scout.main) and the worker."""

from datetime import UTC, datetime
from typing import Any

import httpx

from scout.config import Settings
from scout.deps import Dependencies
from scout.feeds import HttpFeedReader
from scout.fetching import PoliteFetcher
from scout.github import HttpGitHub
from scout.hubspot import HttpHubSpot
from scout.jobboards import HttpJobBoard
from scout.jobs import JobQueue
from scout.llm import build_llm
from scout.mailer import SmtpMailer
from scout.search_providers import build_search_provider


class NotConfigured:
    """Placeholder until a real adapter lands in a later ticket."""

    def __init__(self, port: str) -> None:
        self._port = port

    def __getattr__(self, name: str) -> Any:
        raise NotImplementedError(f"{self._port} adapter is not implemented yet")


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


def build_dependencies(settings: Settings, queue: JobQueue) -> Dependencies:
    return Dependencies(
        search=build_search_provider(settings, httpx.AsyncClient(timeout=15)),
        fetcher=PoliteFetcher(
            httpx.AsyncClient(timeout=15),
            user_agent=settings.fetch_user_agent,
            delay_seconds=settings.fetch_delay_seconds,
        ),
        llm=build_llm(settings.anthropic_api_key),
        crm=HttpHubSpot(
            httpx.AsyncClient(timeout=15), settings.hubspot_client_id, settings.hubspot_client_secret
        ),
        clock=SystemClock(),
        queue=queue,
        jobboards=HttpJobBoard(httpx.AsyncClient(timeout=15)),
        github=HttpGitHub(httpx.AsyncClient(timeout=15), settings.github_token),
        feeds=HttpFeedReader(httpx.AsyncClient(timeout=15, follow_redirects=True)),
        mailer=SmtpMailer(settings),
    )
