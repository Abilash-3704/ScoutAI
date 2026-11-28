"""Production entrypoint: ``uvicorn scout.main:app``."""

from datetime import UTC, datetime
from typing import Any

from scout.app import create_app
from scout.config import Settings
from scout.deps import Dependencies
from scout.jobs import ArqJobQueue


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
        fetcher=_NotConfigured("Fetcher"),
        llm=_NotConfigured("LlmClient"),
        crm=_NotConfigured("CrmConnector"),
        clock=_SystemClock(),
        queue=ArqJobQueue(settings.redis_url),
    ),
)
