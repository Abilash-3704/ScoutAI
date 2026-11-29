"""Production entrypoint: ``uvicorn scout.main:app``."""

from datetime import UTC, datetime
from typing import Any

import httpx

from scout.app import create_app
from scout.config import Settings
from scout.deps import Dependencies
from scout.fetching import PoliteFetcher
from scout.github import HttpGitHub
from scout.jobboards import HttpJobBoard
from scout.jobs import ArqJobQueue
from scout.llm import build_llm


class _NotConfigured:
    """Placeholder until a real adapter lands in a later ticket."""

    def __init__(self, port: str) -> None:
        self._port = port

    def __getattr__(self, name: str) -> Any:
        raise NotImplementedError(f"{self._port} adapter is not implemented yet")


class _SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


settings = Settings()
app = create_app(
    settings,
    Dependencies(
        search=_NotConfigured("SearchProvider"),
        fetcher=PoliteFetcher(
            httpx.AsyncClient(timeout=15),
            user_agent=settings.fetch_user_agent,
            delay_seconds=settings.fetch_delay_seconds,
        ),
        llm=build_llm(settings.anthropic_api_key),
        crm=_NotConfigured("CrmConnector"),
        clock=_SystemClock(),
        queue=ArqJobQueue(settings.redis_url),
        jobboards=HttpJobBoard(httpx.AsyncClient(timeout=15)),
        github=HttpGitHub(httpx.AsyncClient(timeout=15), settings.github_token),
    ),
)
