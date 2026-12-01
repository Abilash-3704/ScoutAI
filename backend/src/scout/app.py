import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from redis.asyncio import Redis
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from scout.account_list import router as account_list_router
from scout.accounts import router as accounts_router
from scout.auth import router as auth_router
from scout.drafts import router as drafts_router
from scout.evaluation import router as evaluation_router
from scout.fact_reports import router as fact_reports_router
from scout.icps import router as icps_router
from scout.companies import router as companies_router
from scout.config import Settings
from scout.db import Heartbeat, make_engine, make_sessionmaker, run_migrations
from scout.deps import Dependencies
from scout.mcp_server import mount_mcp
from scout.jobs import ArqJobQueue, InlineJobQueue
from scout.integrations import router as integrations_router
from scout.crm_sync import router as crm_sync_router
from scout.profile import router as profile_router
from scout.searches import router as searches_router
from scout.watchlist_routes import router as watchlists_router
from scout.tokens import router as tokens_router


class HeartbeatIn(BaseModel):
    note: str = Field(max_length=200)


def create_app(settings: Settings, deps: Dependencies) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.run_migrations:
            await asyncio.to_thread(run_migrations, settings.database_url)
        engine = make_engine(settings.database_url)
        db = make_sessionmaker(engine)
        redis = Redis.from_url(settings.redis_url)
        app.state.db = db
        app.state.settings = settings
        app.state.redis = redis
        app.state.deps = deps
        if isinstance(deps.queue, InlineJobQueue):
            deps.queue.ctx = {"db": db, "app": app}
        async with mcp_server.session_manager.run():
            yield
        if isinstance(deps.queue, ArqJobQueue):
            await deps.queue.close()
        await redis.aclose()
        await engine.dispose()

    app = FastAPI(title="Scout", lifespan=lifespan)
    mcp_server = mount_mcp(app)
    app.include_router(auth_router)
    app.include_router(icps_router)
    app.include_router(companies_router)
    app.include_router(profile_router)
    app.include_router(searches_router)
    app.include_router(accounts_router)
    app.include_router(account_list_router)
    app.include_router(drafts_router)
    app.include_router(evaluation_router)
    app.include_router(fact_reports_router)
    app.include_router(watchlists_router)
    app.include_router(tokens_router)
    app.include_router(integrations_router)
    app.include_router(crm_sync_router)

    @app.get("/api/v1/health")
    async def health(request: Request):
        result = {"status": "ok", "database": "ok", "redis": "ok"}
        try:
            async with request.app.state.db() as session:
                await session.execute(text("select 1"))
        except Exception:
            result["database"] = "down"
        try:
            await request.app.state.redis.ping()
        except Exception:
            result["redis"] = "down"
        if "down" in (result["database"], result["redis"]):
            result["status"] = "degraded"
        return result

    @app.post("/api/v1/diagnostics/heartbeats", status_code=202)
    async def enqueue_heartbeat(body: HeartbeatIn, request: Request):
        await request.app.state.deps.queue.enqueue("record_heartbeat", body.note)
        return {"queued": True}

    @app.get("/api/v1/diagnostics/heartbeats")
    async def list_heartbeats(request: Request):
        async with request.app.state.db() as session:
            rows = await session.scalars(
                select(Heartbeat).order_by(Heartbeat.id.desc()).limit(20)
            )
            return [{"id": r.id, "note": r.note, "created_at": r.created_at} for r in rows]

    return app
