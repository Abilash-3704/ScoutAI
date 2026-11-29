"""Searches: one request to find Companies, started from a plain-English query or a saved ICP.

Stages: plan (LLM -> 10-20 search queries) -> discover (SearchProvider -> candidate domains,
deduped by normalized domain) -> research each Company in parallel. Every Company a Search
finds becomes a Match, scored against the ICP (scores live only on Matches). One failed
Company never fails the Search. Progress streams over SSE, authenticated by the session cookie.

Searches and Matches belong to one user; the Companies they point at are shared research
(docs/adr/0001-shared-company-research.md)."""

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Mapped, mapped_column

from scout.accounts import exclusions_for
from scout.auth import current_user
from scout.companies import Company, normalize_domain, research_company
from scout.db import Base, User
from scout.feeds import discover_from_feeds
from scout.icps import Icp, parse_filters
from scout.llm import LlmError
from scout.prompts import load_prompt
from scout.scoring import score_company
from scout.search_providers import SearchNotConfigured

PROMPT_NAME = "query_plan"
MAX_PLANNED_QUERIES = 20
FINISHED = ("completed", "failed")
log = logging.getLogger(__name__)


class Search(Base):
    __tablename__ = "searches"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    icp_id: Mapped[int | None] = mapped_column(ForeignKey("icps.id", ondelete="SET NULL"))
    query: Mapped[str] = mapped_column(Text)
    count: Mapped[int]
    # running -> completed | failed (failed only when no Company could be discovered at all)
    status: Mapped[str] = mapped_column(String(20))
    error: Mapped[str | None] = mapped_column(Text)
    planned_queries: Mapped[list] = mapped_column(JSONB, default=list)
    prompt_version: Mapped[str | None] = mapped_column(String(100))
    # Filters parsed from the query of a plain-English Search (null with a saved ICP, or when
    # parsing failed); see docs/adr/0002-match-scoring-formula.md.
    filters: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Match(Base):
    """A Company's appearance in one Search."""

    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("search_id", "company_id", name="uq_matches_search_company"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    search_id: Mapped[int] = mapped_column(ForeignKey("searches.id", ondelete="CASCADE"))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    # pending -> researching -> done | failed
    status: Mapped[str] = mapped_column(String(20))
    error: Mapped[str | None] = mapped_column(Text)
    # Scores live on Matches only (docs/adr/0002-match-scoring-formula.md); null until scored.
    fit_score: Mapped[int | None] = mapped_column(Integer)
    timing_score: Mapped[int | None] = mapped_column(Integer)
    score: Mapped[int | None] = mapped_column(Integer)
    explanation: Mapped[str | None] = mapped_column(Text)
    breakdown: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def apply_scored(self, scored) -> None:
        """Record a Company's score (scores live only on Matches)."""
        self.fit_score, self.timing_score = scored.fit, scored.timing
        self.score, self.explanation = scored.overall, scored.explanation
        self.breakdown = scored.breakdown


class SearchIn(BaseModel):
    query: str | None = Field(default=None, min_length=1, max_length=5000)
    icp_id: int | None = None
    count: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def needs_a_query_or_an_icp(self):
        if self.query is None and self.icp_id is None:
            raise ValueError("describe who to find, or choose an ICP")
        return self


def _match_json(match: Match, company: Company) -> dict:
    attributes = (match.breakdown or {}).get("attributes", {})
    return {
        "id": match.id,
        "company_id": company.id,
        "domain": company.domain,
        "name": company.name,
        "low_data": company.low_data,
        "status": match.status,
        "error": match.error,
        "fit_score": match.fit_score,
        "timing_score": match.timing_score,
        "score": match.score,
        "explanation": match.explanation,
        "breakdown": match.breakdown,
        "location": attributes.get("location"),
        "size": attributes.get("size"),
        "stage": attributes.get("stage"),
        "signal_types": attributes.get("signal_types", []),
    }


async def latest_match_json(db, company_id: int, user_id: int) -> dict | None:
    """The user's most recent Match for a Company, labelled with its Search's ICP and query.
    Only the user's own Matches are ever visible."""
    row = (
        await db.execute(
            select(Match, Search, Icp.name)
            .join(Search, Search.id == Match.search_id)
            .outerjoin(Icp, Icp.id == Search.icp_id)
            .where(
                Match.company_id == company_id,
                Search.user_id == user_id,
                Match.score.is_not(None),
            )
            .order_by(Match.created_at.desc(), Match.id.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    match, search, icp_name = row
    return {
        "match_id": match.id,
        "search_id": search.id,
        "query": search.query,
        "icp_id": search.icp_id,
        "icp_name": icp_name,
        "fit_score": match.fit_score,
        "timing_score": match.timing_score,
        "score": match.score,
        "explanation": match.explanation,
        "created_at": match.created_at,
    }


SORT_KEYS = {"score": "score", "fit": "fit_score", "timing": "timing_score"}


def _text_filter(value: str | None, actual: str | None) -> bool:
    return value is None or (actual is not None and value.strip().lower() in actual.lower())


def _filtered_sorted(matches: list[dict], sort: str, filters: dict) -> list[dict]:
    kept = [
        m
        for m in matches
        if _text_filter(filters["location"], m["location"])
        and _text_filter(filters["size"], m["size"])
        and _text_filter(filters["stage"], m["stage"])
        and (filters["signal_type"] is None or filters["signal_type"] in m["signal_types"])
        and (filters["min_score"] is None or (m["score"] or 0) >= filters["min_score"])
    ]
    key = SORT_KEYS.get(sort)
    if key is None:
        return kept  # creation order
    # Highest first; Matches that are not scored yet go last.
    return sorted(kept, key=lambda m: (m[key] is None, -(m[key] or 0)))


async def _matches_json(db, search_id: int, *, hide_zero: bool = True) -> list[dict]:
    """A Search's Matches in creation order. A Match that scored 0 (no fit and no timing) is
    left out of results; the live stream passes `hide_zero=False` so an open page can still
    remove the card it showed while that Company was being researched."""
    query = (
        select(Match, Company)
        .join(Company, Company.id == Match.company_id)
        .where(Match.search_id == search_id)
        .order_by(Match.id)
    )
    if hide_zero:
        query = query.where(or_(Match.score.is_(None), Match.score > 0))
    return [_match_json(m, c) for m, c in await db.execute(query)]


def _search_json(search: Search, matches: list[dict]) -> dict:
    return {
        "id": search.id,
        "icp_id": search.icp_id,
        "query": search.query,
        "count": search.count,
        "status": search.status,
        "error": search.error,
        "planned_queries": search.planned_queries,
        "filters": search.filters,
        "created_at": search.created_at,
        "completed_at": search.completed_at,
        "matches": matches,
    }


# --- the job ---------------------------------------------------------------------------------


async def _fail(db, search: Search, message: str, now: datetime) -> None:
    search.status, search.error, search.completed_at = "failed", message, now
    await db.commit()


async def _plan(app, search: Search, filters: str) -> list[str]:
    settings = app.state.settings
    prompt = load_prompt(settings.prompts_dir, PROMPT_NAME)
    raw = await app.state.deps.llm.complete_json(
        prompt.render(description=search.query, filters=filters),
        {"type": "object"},
        model=settings.llm_model_query_plan,
    )
    search.prompt_version = f"{prompt.name}.v{prompt.version}"
    queries: list[str] = []
    for item in raw.get("queries") or []:
        if isinstance(item, str) and item.strip() and item.strip() not in queries:
            queries.append(item.strip())
    return queries[:MAX_PLANNED_QUERIES]


async def _parse_query(app, search: Search) -> dict | None:
    """Filters for a plain-English Search. A parser failure never fails the Search: it falls
    back to no filters (neutral fit) and says so."""
    try:
        filters, _, _ = await parse_filters(app, search.query)
    except Exception:
        log.warning("search %s: query could not be parsed into filters", search.id, exc_info=True)
        search.error = (
            "Your query could not be understood as filters, so fit scores are neutral."
        )
        return None
    search.filters = filters.model_dump(mode="json")
    return search.filters


async def _discover(app, queries: list[str], count: int, user_id: int) -> list[str]:
    """Candidate domains in query order, deduped by normalized domain, silently minus this
    user's Exclusions, at most `count`."""
    deps, settings = app.state.deps, app.state.settings
    answers = await asyncio.gather(
        *(deps.search.search(q, settings.search_results_per_query) for q in queries),
        return_exceptions=True,
    )
    if all(isinstance(a, BaseException) for a in answers):
        first = answers[0]
        if isinstance(first, SearchNotConfigured):
            raise first
        raise RuntimeError("The search provider failed for every query; try again shortly.")
    domains: list[str] = []
    for answer in answers:
        if isinstance(answer, BaseException):
            continue  # one failed query does not fail discovery
        for result in answer:
            domain = normalize_domain(str(result.get("url", "")))
            if domain and domain not in domains:
                domains.append(domain)
    return (await _without_exclusions(app, user_id, domains))[:count]


async def _without_exclusions(app, user_id: int, domains: list[str]) -> list[str]:
    """`domains` minus this user's Exclusions (silently)."""
    async with app.state.db() as db:
        excluded = await exclusions_for(db, user_id, domains)
    return [d for d in domains if d not in excluded]


def _interleave(search_domains: list[str], feed_domains: list[str]) -> list[str]:
    """Search and funding-feed candidates alternate, so a full Search still gets some of each.
    Deduped by domain (first sighting wins)."""
    merged: list[str] = []
    for i in range(max(len(search_domains), len(feed_domains))):
        for source in (search_domains, feed_domains):
            if i < len(source) and source[i] not in merged:
                merged.append(source[i])
    return merged


async def _set_match(app, match_id: int, status: str, error: str | None = None) -> None:
    async with app.state.db() as db:
        match = await db.get(Match, match_id)
        match.status, match.error = status, error
        await db.commit()


async def _research_match(app, match_id: int, domain: str, gate: asyncio.Semaphore) -> None:
    settings, deps = app.state.settings, app.state.deps
    async with gate:
        try:
            await _set_match(app, match_id, "researching")
            async with app.state.db() as db:
                company = await db.scalar(select(Company).where(Company.domain == domain))
                fresh_after = deps.clock.now() - timedelta(days=settings.page_cache_days)
                reusable = (
                    company.last_researched_at is not None
                    and company.last_researched_at >= fresh_after
                )
            if not reusable:
                await research_company(app, domain)
            async with app.state.db() as db:
                match = await db.get(Match, match_id)
                search = await db.get(Search, match.search_id)
                icp = await db.get(Icp, search.icp_id) if search.icp_id is not None else None
                company = await db.get(Company, match.company_id)
                scored = await score_company(
                    db, company, icp, deps.clock.now(), settings, search.filters
                )
                match.apply_scored(scored)
                await db.commit()
            await _set_match(app, match_id, "done")
        except Exception as exc:
            detail = getattr(exc, "detail", None) if hasattr(exc, "status_code") else None
            message = detail if isinstance(detail, str) else "Research failed for this Company."
            await _set_match(app, match_id, "failed", message)


async def run_search(ctx: dict[str, Any], search_id: int) -> None:
    """The job. Whatever goes wrong, the Search ends `failed` (never stuck `running`), so the
    event stream always reaches `done`."""
    app = ctx["app"]
    try:
        await _run_search(app, search_id)
    except Exception:
        log.exception("search %s crashed", search_id)
        async with app.state.db() as db:
            search = await db.get(Search, search_id)
            if search is not None and search.status not in FINISHED:
                await _fail(db, search, "Search failed unexpectedly.", app.state.deps.clock.now())


async def _run_search(app, search_id: int) -> None:
    settings, deps = app.state.settings, app.state.deps
    async with app.state.db() as db:
        search = await db.get(Search, search_id)
        filters = "none"
        if search.icp_id is not None:
            icp = await db.get(Icp, search.icp_id)
            if icp is not None:
                filters = json.dumps(icp.filters)
        else:
            parsed = await _parse_query(app, search)
            if parsed is not None:
                filters = json.dumps(parsed)
            await db.commit()
        try:
            queries = await _plan(app, search, filters)
            if not queries:
                raise LlmError("The planner returned no search queries; try rephrasing.")
            search.planned_queries = queries
            await db.commit()
            feed_domains = await discover_from_feeds(app, search.query)
            feed_domains = await _without_exclusions(app, search.user_id, feed_domains)
            try:
                domains = await _discover(app, queries, search.count, search.user_id)
            except Exception as exc:
                if not feed_domains:
                    raise
                domains = []
                # Keep going on the feed candidates, but tell the user web discovery is missing.
                known = isinstance(exc, (RuntimeError, SearchNotConfigured))
                search.error = (
                    f"Web search did not run ({exc}); results come from funding feeds only."
                    if known
                    else "Web search failed; results come from funding feeds only."
                )
                await db.commit()
            domains = _interleave(domains, feed_domains)[: search.count]
        except (LlmError, SearchNotConfigured) as exc:
            await _fail(db, search, str(exc), deps.clock.now())
            return
        except Exception as exc:
            log.exception("search %s failed during planning/discovery", search_id)
            message = str(exc) if isinstance(exc, RuntimeError) else "Search failed unexpectedly."
            await _fail(db, search, message, deps.clock.now())
            return

        planned: list[tuple[int, str]] = []
        for domain in domains:
            await db.execute(
                pg_insert(Company)
                .values(domain=domain, low_data=True)
                .on_conflict_do_nothing(index_elements=["domain"])
            )
            company = await db.scalar(select(Company).where(Company.domain == domain))
            match = Match(search_id=search.id, company_id=company.id, status="pending")
            db.add(match)
            await db.flush()
            planned.append((match.id, domain))
        await db.commit()

    gate = asyncio.Semaphore(settings.research_concurrency)
    await asyncio.gather(*(_research_match(app, mid, d, gate) for mid, d in planned))

    async with app.state.db() as db:
        search = await db.get(Search, search_id)
        search.status, search.completed_at = "completed", deps.clock.now()
        await db.commit()


# --- the API ---------------------------------------------------------------------------------

router = APIRouter(prefix="/api/v1/searches")


async def _own_search(db, search_id: int, user: User) -> Search:
    """Another user's Search looks exactly like a missing one."""
    search = await db.get(Search, search_id)
    if search is None or search.user_id != user.id:
        raise HTTPException(status_code=404, detail="Search not found")
    return search


@router.post("", status_code=201)
async def start_search(body: SearchIn, request: Request, user: User = Depends(current_user)):
    app = request.app
    settings = app.state.settings
    count = body.count if body.count is not None else settings.search_default_count
    if count > settings.search_max_count:
        raise HTTPException(
            status_code=422, detail=f"A Search returns at most {settings.search_max_count} Companies"
        )
    async with app.state.db() as db:
        query = body.query
        if body.icp_id is not None:
            icp = await db.get(Icp, body.icp_id)
            if icp is None or icp.user_id != user.id:
                raise HTTPException(status_code=404, detail="ICP not found")
            query = query or icp.description
        search = Search(
            user_id=user.id,
            icp_id=body.icp_id,
            query=query,
            count=count,
            status="running",
            planned_queries=[],
        )
        db.add(search)
        await db.commit()
        search_id = search.id
    await app.state.deps.queue.enqueue("run_search", search_id)
    async with app.state.db() as db:
        search = await db.get(Search, search_id)
        return _search_json(search, await _matches_json(db, search_id))


@router.get("")
async def list_searches(request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        rows = await db.scalars(
            select(Search).where(Search.user_id == user.id).order_by(Search.id.desc())
        )
        return [_search_json(s, []) for s in rows]


@router.get("/{search_id}")
async def get_search(
    search_id: int,
    request: Request,
    sort: str | None = None,
    signal_type: str | None = None,
    location: str | None = None,
    size: str | None = None,
    stage: str | None = None,
    min_score: int | None = None,
    user: User = Depends(current_user),
):
    """Matches in creation order, or `sort=score|fit|timing` (highest first), optionally
    filtered by Signal type, location/size/stage text and a minimum overall score."""
    if sort is not None and sort not in SORT_KEYS:
        raise HTTPException(status_code=422, detail="sort must be score, fit or timing")
    filters = {
        "signal_type": signal_type or None,
        "location": location or None,
        "size": size or None,
        "stage": stage or None,
        "min_score": min_score,
    }
    async with request.app.state.db() as db:
        search = await _own_search(db, search_id, user)
        matches = _filtered_sorted(await _matches_json(db, search_id), sort or "", filters)
        return _search_json(search, matches)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.get("/{search_id}/events")
async def search_events(search_id: int, request: Request, user: User = Depends(current_user)):
    """Server-sent events: a `match` event whenever a Match appears or changes, then `done`."""
    app = request.app
    async with app.state.db() as db:
        await _own_search(db, search_id, user)

    async def stream():
        seen: dict[int, tuple] = {}
        while True:
            async with app.state.db() as db:
                search = await db.get(Search, search_id)
                matches = await _matches_json(db, search_id, hide_zero=False)
            for match in matches:
                state = (match["status"], match["name"], match["error"], match["score"])
                if seen.get(match["id"]) != state:
                    seen[match["id"]] = state
                    yield _sse("match", match)
            if search is None or search.status in FINISHED:
                yield _sse(
                    "done",
                    {"status": search.status if search else "failed",
                     "error": search.error if search else None},
                )
                return
            await asyncio.sleep(app.state.settings.search_events_poll_seconds)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
