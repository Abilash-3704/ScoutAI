"""Background jobs (arq) and the queue port used to enqueue them.

Job functions take an arq-style ``ctx`` dict. ``ctx["db"]`` is the async
sessionmaker. In production ``ArqJobQueue`` pushes to Redis and the worker
process runs the job; in tests ``InlineJobQueue`` runs it immediately.
"""

from types import SimpleNamespace
from typing import Any, Protocol

from arq import cron
from arq.connections import ArqRedis, RedisSettings, create_pool

from scout.config import Settings
from scout.crm_sync import sync_to_crm
from scout.db import Heartbeat, make_engine, make_sessionmaker
from scout.monitoring import refresh_watchlists_job, watchlist_tick
from scout.searches import run_search


async def record_heartbeat(ctx: dict[str, Any], note: str) -> None:
    async with ctx["db"]() as session:
        session.add(Heartbeat(note=note))
        await session.commit()


JOBS = [record_heartbeat, run_search, refresh_watchlists_job, sync_to_crm]


class JobQueue(Protocol):
    async def enqueue(self, name: str, *args: Any) -> None: ...


class ArqJobQueue:
    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._pool: ArqRedis | None = None

    async def enqueue(self, name: str, *args: Any) -> None:
        if self._pool is None:
            self._pool = await create_pool(RedisSettings.from_dsn(self._redis_url))
        await self._pool.enqueue_job(name, *args)

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()


class InlineJobQueue:
    """Runs jobs synchronously inside ``enqueue``. Bound to a ctx by the app."""

    def __init__(self) -> None:
        self.ctx: dict[str, Any] = {}

    async def enqueue(self, name: str, *args: Any) -> None:
        job = next(j for j in JOBS if j.__name__ == name)
        await job(self.ctx, *args)


async def _worker_startup(ctx: dict[str, Any]) -> None:
    settings = Settings()
    ctx["engine"] = make_engine(settings.database_url)
    ctx["db"] = make_sessionmaker(ctx["engine"])
    # Jobs reach settings and ports the way request handlers do: through `app.state`.
    from scout.wiring import build_dependencies

    queue = ArqJobQueue(settings.redis_url)
    ctx["app"] = SimpleNamespace(
        state=SimpleNamespace(
            db=ctx["db"], settings=settings, deps=build_dependencies(settings, queue)
        )
    )


async def _worker_shutdown(ctx: dict[str, Any]) -> None:
    await ctx["engine"].dispose()


class WorkerSettings:
    functions = JOBS
    # Every 5 minutes: runs the weekly watchlist refresh when its interval has passed.
    cron_jobs = [cron(watchlist_tick, minute=set(range(0, 60, 5)), run_at_startup=True)]
    on_startup = _worker_startup
    on_shutdown = _worker_shutdown
    redis_settings = RedisSettings.from_dsn(Settings().redis_url)
