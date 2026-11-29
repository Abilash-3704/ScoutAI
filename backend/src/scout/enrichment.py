"""Hiring and tech stack research for one Company.

Open roles come from the public Greenhouse/Lever/Ashby boards (port `JobBoard`); the tech stack
comes from the home page's HTML, scripts and headers (scout.techstack) and from the public
GitHub organization (port `GitHub`). No new tables: each source is saved as a Page (kinds
`jobs`, `tech`, `github`) and every role or technology is a Fact whose evidence is a line of that
Page, verified like any other. Hiring (and newly adopted technology) also become Signals.

Every lookup is best effort: a board or GitHub that is down never fails the research."""

import logging
from datetime import datetime

from sqlalchemy import select

from scout.config import Settings
from scout.evidence import Thresholds, match_evidence
from scout.facts import Fact, add_fact, displayable_filters
from scout.ports import FetchedPage
from scout.signals import store_signals
from scout.techstack import detect_tech

log = logging.getLogger(__name__)

ROLE_KIND = "open_role"
TECH_KIND = "tech_stack"
ENRICHMENT_KINDS = (ROLE_KIND, TECH_KIND)
_SEP = " — "


def org_slug(domain: str) -> str:
    """'acme.com' -> 'acme': the name a company usually has on job boards and GitHub."""
    return domain.split(".")[0]


async def _save_page(db, company, url: str, kind: str, text: str, now: datetime):
    from scout.companies import Page  # companies imports this module

    page = await db.scalar(select(Page).where(Page.url == url))
    if page is None:
        page = Page(company_id=company.id, url=url, kind=kind, text=text, fetched_at=now)
        db.add(page)
    else:
        page.company_id, page.kind, page.text, page.fetched_at = company.id, kind, text, now
    await db.flush()
    return page


def parse_role_line(line: str) -> tuple[str, str, str]:
    """(title, location, posting url) from a line written by `_roles_text`."""
    parts = line.split(_SEP)
    if len(parts) == 1:
        return parts[0], "", ""
    if len(parts) == 2:
        return parts[0], "", parts[1]
    return _SEP.join(parts[:-2]), parts[-2], parts[-1]


def verify_against_raw(evidence: str, raw: str, thresholds: Thresholds):
    """Match `evidence` against the source's raw payload, not the text we synthesised from it.

    A line we composed ("title — location — url") is not itself in the payload, so each of its
    parts must be (title, location and url separately; "name: content" for meta tags)."""
    whole = match_evidence(evidence, raw, thresholds)
    if whole.state == "verified":
        return whole
    parts = [p for p in evidence.replace(": ", _SEP, 1).split(_SEP) if p]
    if len(parts) < 2:
        return whole
    results = [match_evidence(part, raw, thresholds) for part in parts]
    if all(r.state == "verified" for r in results):
        return results[0]
    return min(results, key=lambda r: r.score)


async def add_hiring(db, company, deps, settings: Settings, thresholds: Thresholds, now) -> None:
    try:
        listing = await deps.jobboards.open_roles(org_slug(company.domain))
    except Exception:
        log.warning("job board lookup failed for %s", company.domain, exc_info=True)
        return
    roles = listing.roles[: settings.max_open_roles] if listing else []
    if listing is None or not roles:
        return
    count = f"{len(listing.roles)} open role{'s' if len(listing.roles) != 1 else ''}"
    header = f"{count} at {org_slug(company.domain)} on {listing.board}"
    lines = [
        _SEP.join(part for part in (r.title, r.location, r.url) if part) for r in roles
    ]
    page = await _save_page(db, company, listing.url, "jobs", "\n".join([header, *lines]), now)
    verified_roles = 0
    for role, line in zip(roles, lines):
        result = verify_against_raw(line, listing.raw, thresholds)
        verified_roles += result.state == "verified"
        await add_fact(
            db, company_id=company.id, page=page, kind=ROLE_KIND, value=role.title,
            evidence=line, state=result.state, confidence=result.score, extracted_at=now,
        )  # fmt: skip
    if not verified_roles:  # the header is synthesised, so only verified roles back a signal
        return
    signal = {
        "type": "hiring",
        "summary": f"{header[0].upper()}{header[1:]}",
        "date": now.date().isoformat(),
        "source_url": page.url,
        "evidence": header,
    }
    await store_signals(db, company, [signal], {page.url: page}, thresholds, now, settings)


async def open_roles_json(db, company, include_unverified: bool) -> list[dict]:
    facts = await db.scalars(
        select(Fact)
        .where(
            Fact.company_id == company.id,
            Fact.kind == ROLE_KIND,
            *displayable_filters(include_unverified),
        )
        .order_by(Fact.id)
    )
    out = []
    for fact in facts:
        title, location, url = parse_role_line(fact.evidence)
        out.append(
            {
                "id": fact.id,
                "title": fact.value,
                "location": location,
                "posting_url": url,
                "source_url": fact.source_url,
                "evidence": fact.evidence,
                "state": fact.state,
            }
        )
    return out


async def tech_names(db, company) -> set[str]:
    """Technologies currently on record for the Company (read before research rewrites Facts)."""
    return set(
        await db.scalars(
            select(Fact.value).where(Fact.company_id == company.id, Fact.kind == TECH_KIND)
        )
    )


def _tech_lines(text: str) -> list[tuple[str, str]]:
    """(name, evidence snippet) for each line written by `add_tech`."""
    out = []
    for line in text.splitlines():
        name, sep, snippet = line.partition(_SEP)
        if sep and name and snippet:
            out.append((name, snippet))
    return out


async def _github_lines(deps, company) -> tuple[str, str, list[tuple[str, str]], str] | None:
    """(page url, page text, [(language, line)], raw payload) for the Company's GitHub organization, only if
    the organization lists the Company's website (a same-named but unrelated one is ignored)."""
    from scout.companies import normalize_domain  # companies imports this module

    try:
        org = await deps.github.organization(org_slug(company.domain))
    except Exception:
        log.warning("GitHub lookup failed for %s", company.domain, exc_info=True)
        return None
    if org is None or not org.homepage or normalize_domain(org.homepage) != company.domain:
        return None
    lines = [(r.language, f"{r.name}{_SEP}{r.language}") for r in org.repos if r.language]
    if not lines:
        return None
    return org.url, "\n".join(line for _, line in lines), lines, org.raw


async def add_tech(
    db,
    company,
    deps,
    settings: Settings,
    thresholds: Thresholds,
    now: datetime,
    home: FetchedPage | None,
    previous: set[str],
) -> None:
    from scout.companies import Page  # companies imports this module

    # (page, [(name, evidence)], raw payload to verify against) per source, in display order.
    sources: list[tuple[Page, list[tuple[str, str]], str | None]] = []

    url = f"https://{company.domain}/#tech-stack"
    home_raw: str | None = None  # None: page kept from last time, verified then against its text
    if home is not None and home.html:
        home_raw = home.html + "\n" + "\n".join(f"{k}: {v}" for k, v in home.headers.items())
        text = "\n".join(
            f"{d.name}{_SEP}{d.evidence}" for d in detect_tech(home.html, home.headers)
        )
        if text:
            await _save_page(db, company, url, "tech", text, now)
    page = await db.scalar(select(Page).where(Page.url == url))  # fresh, or kept from last time
    if page is not None and page.company_id == company.id:
        sources.append((page, _tech_lines(page.text), home_raw))

    github = await _github_lines(deps, company)
    if github is not None:
        gh_url, gh_text, lines, gh_raw = github
        gh_page = await _save_page(db, company, gh_url, "github", gh_text, now)
        by_language: dict[str, str] = {}
        for language, line in lines:
            by_language.setdefault(language, line)
        sources.append(
            (gh_page, [(lang, line.partition(_SEP)[0] + _SEP + lang) for lang, line in by_language.items()], gh_raw)
        )

    seen: set[str] = set()
    for page, items, raw in sources:
        new_here: list[tuple[str, str]] = []
        for name, snippet in items:
            if name in seen:
                continue
            seen.add(name)
            result = (
                match_evidence(snippet, page.text, thresholds)
                if raw is None
                else verify_against_raw(snippet, raw, thresholds)
            )
            await add_fact(
                db, company_id=company.id, page=page, kind=TECH_KIND, value=name,
                evidence=snippet, state=result.state, confidence=result.score, extracted_at=now,
            )  # fmt: skip
            if previous and name not in previous:
                new_here.append((name, snippet))
        if new_here:
            names = ", ".join(name for name, _ in new_here)
            signal = {
                "type": "tech_change",
                "summary": f"Started using {names}",
                "date": now.date().isoformat(),
                "source_url": page.url,
                "evidence": new_here[0][1],
            }
            await store_signals(db, company, [signal], {page.url: page}, thresholds, now, settings)


async def tech_stack_json(db, company, include_unverified: bool) -> list[dict]:
    facts = await db.scalars(
        select(Fact)
        .where(
            Fact.company_id == company.id,
            Fact.kind == TECH_KIND,
            *displayable_filters(include_unverified),
        )
        .order_by(Fact.id)
    )
    return [
        {
            "id": fact.id,
            "name": fact.value,
            "source_url": fact.source_url,
            "evidence": fact.evidence,
            "state": fact.state,
        }
        for fact in facts
    ]
