from dataclasses import dataclass

from scout.jobs import JobQueue
from scout.ports import (
    Clock,
    CrmConnector,
    FeedReader,
    Fetcher,
    GitHub,
    JobBoard,
    LlmClient,
    Mailer,
    SearchProvider,
)


@dataclass
class Dependencies:
    """Everything the app reaches outside itself for. Tests inject fakes."""

    search: SearchProvider
    fetcher: Fetcher
    llm: LlmClient
    crm: CrmConnector
    clock: Clock
    queue: JobQueue
    jobboards: JobBoard
    github: GitHub
    feeds: FeedReader
    mailer: Mailer
