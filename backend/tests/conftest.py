"""Test harness: the REST API called in-process against real Postgres and Redis.

Jobs run inline (no worker process) and the external ports are fakes that
tests can inspect or replace via the ``fakes`` fixture.
"""

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from scout.app import create_app
from scout.config import Settings
from scout.deps import Dependencies
from scout.jobs import InlineJobQueue
from scout.testing.fakes import (
    FakeCrmConnector,
    FakeFetcher,
    FakeGitHub,
    FakeJobBoard,
    FakeFeedReader,
    FakeLlmClient,
    FakeMailer,
    FakeSearchProvider,
    FixedClock,
)


@pytest_asyncio.fixture(loop_scope="session")
async def fakes():
    return Dependencies(
        search=FakeSearchProvider(),
        fetcher=FakeFetcher(),
        llm=FakeLlmClient(),
        crm=FakeCrmConnector(),
        clock=FixedClock(),
        queue=InlineJobQueue(),
        jobboards=FakeJobBoard(),
        github=FakeGitHub(),
        feeds=FakeFeedReader(),
        mailer=FakeMailer(),
    )


@pytest_asyncio.fixture(loop_scope="session")
async def client(fakes):
    app = create_app(Settings(), fakes)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
