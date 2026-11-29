"""Researching one Company by domain: fetch up to ~8 pages, save the raw text, have the LLM
extract Facts with evidence quotes, and verify every quote against the saved page.

Companies, pages, Facts and suggested contacts are shared research (no owning user): see
docs/adr/0001-shared-company-research.md."""

import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String, Text, delete, func, select
from sqlalchemy.orm import Mapped, mapped_column

from scout.auth import current_user
from scout.db import Base, User
from scout.evidence import Thresholds, match_evidence
from scout.llm import LlmError, LlmNotConfigured
from scout.prompts import load_prompt

PROMPT_NAME = "company_extract"
FACT_KINDS = {
    "description",
    "products",
    "target_customers",
    "location",
    "size_estimate",
    "founding_year",
    "leadership",
}
# Pages tried in order; the first `max_pages_per_company` are fetched.
PAGE_PATHS = [
    ("", "home"),
    ("about", "about"),
    ("product", "product"),
    ("pricing", "pricing"),
    ("careers", "careers"),
    ("team", "team"),
    ("blog", "blog"),
    ("press", "press"),
    ("news", "news"),
    ("customers", "customers"),
]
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(2000), unique=True)
    kind: Mapped[str] = mapped_column(String(50))
    text: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Fact(Base):
    __tablename__ = "facts"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(50))
    value: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(String(2000))
    evidence: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[float] = mapped_column(Float)
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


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


def candidate_pages(domain: str, limit: int) -> list[tuple[str, str]]:
    return [(f"https://{domain}/{path}", kind) for path, kind in PAGE_PATHS][:limit]


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _on_company_site(url: str, domain: str) -> bool:
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return host == domain or host.endswith("." + domain)


def _fact_json(f: Fact) -> dict:
    return {
        "id": f.id,
        "kind": f.kind,
        "value": f.value,
        "source_url": f.source_url,
        "evidence": f.evidence,
        "state": f.state,
        "confidence": round(f.confidence, 3),
    }


async def _company_json(db, company: Company, include_unverified: bool, app) -> dict:
    from scout.signals import signals_json

    shown = ["verified", "unverified"] if include_unverified else ["verified"]
    signals = await signals_json(
        db, company, include_unverified, app.state.deps.clock.now(), app.state.settings
    )
    facts = await db.scalars(
        select(Fact)
        .where(
            Fact.company_id == company.id,
            Fact.kind.in_(FACT_KINDS),  # Signal Facts are shown as Signals
            Fact.state.in_(shown),
            # Defence in depth: a Fact without a source and a quote is never displayed.
            func.length(Fact.source_url) > 0,
            func.length(Fact.evidence) > 0,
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
        "facts": [_fact_json(f) for f in facts],
        "signals": signals,
        "unverified_count": unverified or 0,
        "pages": [{"url": p.url, "kind": p.kind, "fetched_at": p.fetched_at} for p in pages],
        "suggested_contacts": [
            {"role": c.role, "name": c.name, "public_url": c.public_url, "source_url": c.source_url}
            for c in contacts
        ],
    }


async def _gather_pages(db, company: Company, app) -> list[Page]:
    """Fetch (or reuse cached) pages. A page that fails or is blocked is skipped."""
    settings, deps = app.state.settings, app.state.deps
    now = deps.clock.now()
    fresh_after = now - timedelta(days=settings.page_cache_days)
    pages: list[Page] = []
    for url, kind in candidate_pages(company.domain, settings.max_pages_per_company):
        page = await db.scalar(select(Page).where(Page.url == url))
        if page is not None and page.fetched_at >= fresh_after:
            pages.append(page)
            continue
        try:
            text = await deps.fetcher.fetch(url)
        except Exception:
            continue
        if not text or not text.strip():
            continue
        if page is None:
            page = Page(company_id=company.id, url=url, kind=kind, text=text, fetched_at=now)
            db.add(page)
        else:
            page.text, page.fetched_at = text, now
        await db.flush()
        pages.append(page)
    return pages


def _render_pages(pages: list[Page]) -> str:
    return "\n\n".join(
        f"=== PAGE {p.url} ===\n{p.text[:MAX_PAGE_CHARS_IN_PROMPT]}" for p in pages
    )


async def research_company(app, domain: str) -> Company:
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
        pages = await _gather_pages(db, company, app)
        by_url = {p.url: p for p in pages}

        raw: dict[str, Any] = {}
        prompt = load_prompt(settings.prompts_dir, PROMPT_NAME)
        model = settings.llm_model_company_extract
        if pages:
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
        await db.execute(delete(Fact).where(Fact.company_id == company.id))
        await db.execute(delete(SuggestedContact).where(SuggestedContact.company_id == company.id))

        verified = 0
        for item in raw.get("facts") or []:
            if not isinstance(item, dict):
                continue
            kind, value = _text(item.get("kind")), _text(item.get("value"))
            url, evidence = _text(item.get("source_url")), _text(item.get("evidence"))
            page = by_url.get(url)
            # No source, no quote, or a source we never saved: not a usable Fact, not stored.
            if kind not in FACT_KINDS or not value or not evidence or page is None:
                continue
            result = match_evidence(evidence, page.text, thresholds)
            verified += result.state == "verified"
            db.add(
                Fact(
                    company_id=company.id,
                    page_id=page.id,
                    kind=kind,
                    value=value,
                    source_url=url,
                    evidence=evidence,
                    state=result.state,
                    confidence=result.score,
                    extracted_at=now,
                )
            )

        from scout.signals import store_signals

        await store_signals(db, company, raw.get("signals") or [], by_url, thresholds, now, settings)

        for item in raw.get("contacts") or []:
            if not isinstance(item, dict) or not _text(item.get("role")):
                continue
            name, url = _text(item.get("name")), _text(item.get("source_url"))
            public_url = _text(item.get("public_url"))
            page = by_url.get(url)
            named = False
            if name and page is not None and _text(item.get("evidence")):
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
                    role=_text(item["role"])[:200],
                    name=name[:300] if named else None,
                    public_url=public_url if keep_url else None,
                    source_url=url if named else None,
                )
            )

        company.name = _text(raw.get("name")) or company.name
        company.low_data = verified < settings.low_data_min_facts
        company.prompt_version = f"{prompt.name}.v{prompt.version}"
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
    company = await research_company(request.app, domain)
    async with request.app.state.db() as db:
        return await _company_json(db, await db.get(Company, company.id), False, request.app)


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
        return await _company_json(db, company, include_unverified, request.app)
