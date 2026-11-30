"""Researching one Company by domain: fetch up to ~8 pages, save the raw text, have the LLM
extract Facts with evidence quotes, and verify every quote against the saved page.

Companies, pages, Facts and suggested contacts are shared research (no owning user): see
docs/adr/0001-shared-company-research.md."""

import hashlib
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, delete, func, select
from sqlalchemy.orm import Mapped, mapped_column

from scout.auth import current_user
from scout.db import Base, User
from scout.discovery import pick_pages
from scout.enrichment import (
    add_hiring,
    add_tech,
    open_roles_json,
    tech_names,
    tech_stack_json,
)
from scout.evidence import Thresholds, match_evidence
from scout.facts import Fact, add_fact, clean_text, displayable_filters, fact_json
from scout.llm import LlmError, LlmNotConfigured
from scout.ports import FetchedPage
from scout.prompts import load_prompt
from scout.signals import signals_json, store_signals

PROMPT_NAME = "company_extract"
FACT_KINDS = {
    "description",
    "products",
    "target_customers",
    "location",
    "size_estimate",
    "founding_year",
    "leadership",
    "stage",  # funding stage such as "Series A", used by fit scoring
}
ENRICHMENT_PAGE_KINDS = {"jobs", "tech", "github"}
MAX_PAGE_CHARS_IN_PROMPT = 12000
_DOMAIN = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    domain: Mapped[str] = mapped_column(String(253), unique=True)
    name: Mapped[str | None] = mapped_column(String(300))
    low_data: Mapped[bool] = mapped_column(Boolean, default=False)
    prompt_version: Mapped[str | None] = mapped_column(String(100))
    extract_model: Mapped[str | None] = mapped_column(String(100))
    last_researched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Fingerprint of the pages (and prompt and model) the stored Facts were extracted from.
    extraction_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(2000), unique=True)
    kind: Mapped[str] = mapped_column(String(50))
    text: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SuggestedContact(Base):
    __tablename__ = "contacts_suggested"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(200))
    name: Mapped[str | None] = mapped_column(String(300))
    public_url: Mapped[str | None] = mapped_column(String(2000))
    source_url: Mapped[str | None] = mapped_column(String(2000))


class CompanyIn(BaseModel):
    domain: str


def normalize_domain(raw: str) -> str | None:
    """'  https://www.Acme.com/about?x=1 ' -> 'acme.com'; None if it is not a domain."""
    value = raw.strip().lower()
    if "//" not in value:
        value = "//" + value
    try:
        host = urlsplit(value).hostname or ""
    except ValueError:
        return None
    host = host.removeprefix("www.").rstrip(".")
    return host if len(host) <= 253 and _DOMAIN.match(host) else None


def _on_company_site(url: str, domain: str) -> bool:
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return host == domain or host.endswith("." + domain)


async def _company_json(
    db, company: Company, include_unverified: bool, clock, settings, user: User
) -> dict:
    from scout.searches import latest_match_json  # searches builds on companies


    signals = await signals_json(db, company, include_unverified, clock.now(), settings)
    facts = await db.scalars(
        select(Fact)
        .where(
            Fact.company_id == company.id,
            Fact.kind.in_(FACT_KINDS),  # Signal Facts are shown as Signals
            *displayable_filters(include_unverified),
        )
        .order_by(Fact.id)
    )
    unverified = await db.scalar(
        select(func.count()).select_from(Fact).where(
            Fact.company_id == company.id,
            Fact.kind.in_(FACT_KINDS),
            Fact.state == "unverified",
        )
    )
    pages = await db.scalars(select(Page).where(Page.company_id == company.id).order_by(Page.id))
    contacts = await db.scalars(
        select(SuggestedContact).where(SuggestedContact.company_id == company.id).order_by(
            SuggestedContact.id
        )
    )
    return {
        "id": company.id,
        "domain": company.domain,
        "name": company.name,
        "low_data": company.low_data,
        "last_researched_at": company.last_researched_at,
        "prompt_version": company.prompt_version,
        "facts": [fact_json(fact) for fact in facts],
        "signals": signals,
        "open_roles": await open_roles_json(db, company, include_unverified),
        "tech_stack": await tech_stack_json(db, company, include_unverified),
        "unverified_count": unverified or 0,
        "latest_match": await latest_match_json(db, company.id, user.id),
        "pages": [{"url": page.url, "kind": page.kind, "fetched_at": page.fetched_at}
            for page in pages],
        "suggested_contacts": [
            {
                "role": contact.role,
                "name": contact.name,
                "public_url": contact.public_url,
                "source_url": contact.source_url,
            }
            for contact in contacts
        ],
    }


async def _gather_pages(
    db, company: Company, app, *, dig_deeper: bool = False, refresh: bool = False
) -> tuple[list[Page], FetchedPage | None]:
    """Fetch (or reuse cached) pages. A page that fails or is blocked is skipped.

    Home comes first; its links decide the rest (see scout.discovery). Cached pages keep no
    links, so a cached home falls back to guessed paths. Also returns the home page as just
    fetched (raw HTML and headers, for tech detection), or None when it came from the cache."""
    settings, deps = app.state.settings, app.state.deps
    now = deps.clock.now()
    fresh_after = now - timedelta(days=settings.page_cache_days)
    limit = settings.max_pages_per_company + (
        settings.dig_deeper_extra_pages if dig_deeper else 0
    )
    pages: list[Page] = []
    links: list[tuple[str, str]] = []
    home: FetchedPage | None = None

    async def get(url: str, kind: str, first: bool) -> None:
        nonlocal links, home
        page = await db.scalar(select(Page).where(Page.url == url))
        if not (dig_deeper or refresh) and page is not None and page.fetched_at >= fresh_after:
            pages.append(page)
            return
        try:
            fetched = await deps.fetcher.fetch_page(url)
        except Exception:
            return
        if first:
            links, home = fetched.links, fetched
        text = fetched.text
        if not text or not text.strip():
            return
        if page is None:
            page = Page(company_id=company.id, url=url, kind=kind, text=text, fetched_at=now)
            db.add(page)
        else:
            page.text, page.fetched_at = text, now
        await db.flush()
        pages.append(page)

    home_url, home_kind = pick_pages(company.domain, [], 1)[0]
    await get(home_url, home_kind, first=True)
    for url, kind in pick_pages(company.domain, links, limit)[1:]:
        await get(url, kind, first=False)
    return pages, home


def _render_pages(pages: list[Page]) -> str:
    return "\n\n".join(
        f"=== PAGE {page.url} ===\n{page.text[:MAX_PAGE_CHARS_IN_PROMPT]}" for page in pages
    )


def _extraction_hash(pages: list[Page], prompt_id: str, model: str) -> str:
    """Same pages, same text, same prompt and model: the same extraction would come back."""
    parts = sorted(f"{page.url}\0{hashlib.sha256(page.text.encode()).hexdigest()}" for page in pages)
    return hashlib.sha256("\n".join([prompt_id, model, *parts]).encode()).hexdigest()


async def research_company(
    app, domain: str, *, dig_deeper: bool = False, refresh: bool = False
) -> Company:
    """Research a Company. Research inside the reuse window is returned as is; dig_deeper
    ignores the window and the page cache and looks at extra pages; refresh (the weekly
    watchlist job) ignores them too but looks at the usual pages. Only a research that found
    enough (not low_data) is reused; the page cache keeps retrying a thin one cheap. Pages whose text is
    unchanged since the last extraction skip the LLM."""
    settings, deps = app.state.settings, app.state.deps
    thresholds = Thresholds(
        verified=settings.evidence_verified_threshold,
        unverified=settings.evidence_unverified_threshold,
    )
    async with app.state.db() as db:
        company = await db.scalar(select(Company).where(Company.domain == domain))
        if company is None:
            company = Company(domain=domain, low_data=True)
            db.add(company)
            await db.flush()
        elif (
            not (dig_deeper or refresh)
            and company.last_researched_at is not None
            and not company.low_data  # a thin first pass (site down, nothing found) is retried
            and company.last_researched_at
            >= deps.clock.now() - timedelta(days=settings.research_reuse_days)
        ):
            return company
        pages, home = await _gather_pages(
            db, company, app, dig_deeper=dig_deeper, refresh=refresh
        )
        previous_tech = await tech_names(db, company)
        by_url = {page.url: page for page in pages}

        raw: dict[str, Any] = {}
        prompt = load_prompt(settings.prompts_dir, PROMPT_NAME)
        model = settings.llm_model_company_extract
        prompt_id = f"{prompt.name}.v{prompt.version}"
        fingerprint = _extraction_hash(pages, prompt_id, model)
        unchanged = bool(pages) and fingerprint == company.extraction_hash
        if pages and not unchanged:
            try:
                raw = await deps.llm.complete_json(
                    prompt.render(domain=domain, pages=_render_pages(pages)),
                    {"type": "object"},
                    model=model,
                )
            except LlmNotConfigured as exc:
                await db.rollback()
                raise HTTPException(status_code=503, detail=str(exc))
            except LlmError as exc:
                await db.rollback()
                raise HTTPException(status_code=502, detail=str(exc))

        now = deps.clock.now()
        verified = None
        if not unchanged:
            await db.execute(delete(Fact).where(Fact.company_id == company.id))
            await db.execute(delete(SuggestedContact).where(SuggestedContact.company_id == company.id))

            verified = 0
            for item in raw.get("facts") or []:
                if not isinstance(item, dict):
                    continue
                kind, value = clean_text(item.get("kind")), clean_text(item.get("value"))
                url, evidence = clean_text(item.get("source_url")), clean_text(item.get("evidence"))
                page = by_url.get(url)
                # No source, no quote, or a source we never saved: not a usable Fact, not stored.
                if kind not in FACT_KINDS or not value or not evidence or page is None:
                    continue
                result = match_evidence(evidence, page.text, thresholds)
                verified += result.state == "verified"
                await add_fact(
                    db,
                    company_id=company.id,
                    page=page,
                    kind=kind,
                    value=value,
                    evidence=evidence,
                    state=result.state,
                    confidence=result.score,
                    extracted_at=now,
                )

            await store_signals(db, company, raw.get("signals") or [], by_url, thresholds, now, settings)
        else:
            # Extraction is kept; only the Facts that came from job boards, GitHub and tech
            # detection are rebuilt below (their Signals go with them).
            await db.execute(
                delete(Fact).where(
                    Fact.company_id == company.id,
                    Fact.page_id.in_(
                        select(Page.id).where(
                            Page.company_id == company.id, Page.kind.in_(ENRICHMENT_PAGE_KINDS)
                        )
                    ),
                )
            )
        await add_hiring(db, company, deps, settings, thresholds, now)
        await add_tech(db, company, deps, settings, thresholds, now, home, previous_tech)

        for item in raw.get("contacts") or []:
            if not isinstance(item, dict) or not clean_text(item.get("role")):
                continue
            name, url = clean_text(item.get("name")), clean_text(item.get("source_url"))
            public_url = clean_text(item.get("public_url"))
            page = by_url.get(url)
            named = False
            if name and page is not None and clean_text(item.get("evidence")):
                found = match_evidence(item["evidence"], page.text, thresholds)
                named = found.state == "verified" and match_evidence(
                    name, page.text, thresholds
                ).state == "verified"
            keep_url = bool(
                named
                and public_url
                and (_on_company_site(public_url, domain) or public_url in page.text)
            )
            db.add(
                SuggestedContact(
                    company_id=company.id,
                    role=clean_text(item["role"])[:200],
                    name=name[:300] if named else None,
                    public_url=public_url if keep_url else None,
                    source_url=url if named else None,
                )
            )

        if not unchanged:
            company.name = clean_text(raw.get("name")) or company.name
            company.low_data = verified < settings.low_data_min_facts
        company.extraction_hash = fingerprint
        company.prompt_version = prompt_id
        company.extract_model = model
        company.last_researched_at = now
        await db.commit()
        return company


router = APIRouter(prefix="/api/v1/companies")


@router.post("", status_code=201)
async def create_company(
    body: CompanyIn, request: Request, user: User = Depends(current_user)
):
    domain = normalize_domain(body.domain)
    if domain is None:
        raise HTTPException(status_code=422, detail="Enter a company domain such as acme.com")
    from scout.accounts import _account  # accounts builds on companies

    company = await research_company(request.app, domain)
    async with request.app.state.db() as db:
        await _account(db, user, company.id)  # researching a Company makes it known to you
        await db.commit()
        return await _company_json(
            db,
            await db.get(Company, company.id),
            False,
            request.app.state.deps.clock,
            request.app.state.settings,
            user,
        )


@router.get("/{company_id}")
async def get_company(
    company_id: int,
    request: Request,
    include_unverified: bool = False,
    user: User = Depends(current_user),
):
    async with request.app.state.db() as db:
        company = await db.get(Company, company_id)
        if company is None:
            raise HTTPException(status_code=404, detail="Company not found")
        return await _company_json(
            db,
            company,
            include_unverified,
            request.app.state.deps.clock,
            request.app.state.settings,
            user,
        )


@router.post("/{company_id}/dig-deeper")
async def dig_deeper(company_id: int, request: Request, user: User = Depends(current_user)):
    from scout.known import find_known_company  # known builds on companies

    async with request.app.state.db() as db:
        company = await find_known_company(db, user.id, company_id)
        if company is None:
            raise HTTPException(status_code=404, detail="Company not found")
        domain = company.domain
    await research_company(request.app, domain, dig_deeper=True)
    async with request.app.state.db() as db:
        return await _company_json(
            db,
            await db.get(Company, company_id),
            False,
            request.app.state.deps.clock,
            request.app.state.settings,
            user,
        )
