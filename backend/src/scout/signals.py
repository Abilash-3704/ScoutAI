"""Signals: dated Facts that indicate buying timing.

A Signal is backed by exactly one primary Fact and inherits that Fact's state. Freshness only
changes the recency label, never the Fact state. Verified Facts from other sources that report
the same event (same type, dates within a few days) are linked as corroborating Facts and raise
the Signal's confidence."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import Date, ForeignKey, String, func, select
from sqlalchemy.orm import Mapped, mapped_column

from scout.config import Settings
from scout.db import Base
from scout.evidence import FactState, Thresholds, match_evidence

SIGNAL_TYPES = (
    "funding",
    "hiring",
    "launch",
    "leadership_change",
    "expansion",
    "partnership",
    "tech_change",
    "award_event",
)
# Default freshness windows in days: a Signal at most this old is "recent".
DEFAULT_FRESHNESS_DAYS = {
    "funding": 270,  # 9 months
    "hiring": 60,
    "launch": 90,
    "leadership_change": 180,
    "expansion": 180,
    "partnership": 180,
    "tech_change": 180,
    "award_event": 90,
}
STRONG_CONFIDENCE = 0.9
MODERATE_CONFIDENCE = 0.75

Recency = Literal["recent", "stale"]
Strength = Literal["strong", "moderate", "weak"]
_YEAR_MONTH = re.compile(r"^\d{4}-\d{2}$")


class Signal(Base):
    __tablename__ = "signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    fact_id: Mapped[int] = mapped_column(ForeignKey("facts.id", ondelete="CASCADE"), unique=True)
    type: Mapped[str] = mapped_column(String(50))
    occurred_on: Mapped[date] = mapped_column(Date)


class SignalCorroboration(Base):
    __tablename__ = "signal_corroborations"

    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id", ondelete="CASCADE"), primary_key=True
    )
    fact_id: Mapped[int] = mapped_column(
        ForeignKey("facts.id", ondelete="CASCADE"), primary_key=True
    )


def parse_date(raw: Any) -> date | None:
    """'2025-12-15' or '2025-12' (first of the month); None for anything else."""
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    if _YEAR_MONTH.match(value):
        value += "-01"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def freshness_windows(settings: Settings) -> dict[str, int]:
    return {**DEFAULT_FRESHNESS_DAYS, **settings.signal_freshness_days}


def recency(signal_type: str, occurred_on: date, now: datetime, windows: dict[str, int]) -> Recency:
    age_days = (now.date() - occurred_on).days
    return "recent" if age_days <= windows[signal_type] else "stale"


def signal_confidence(
    fact_confidence: float, corroborating_sources: int, settings: Settings
) -> float:
    """A single source is discounted; each distinct corroborating source closes part of the gap."""
    base = fact_confidence * settings.signal_single_source_factor
    gap = (1 - base) * settings.signal_corroboration_gap_factor**corroborating_sources
    return round(1 - gap, 3)


def strength(confidence: float) -> Strength:
    if confidence >= STRONG_CONFIDENCE:
        return "strong"
    return "moderate" if confidence >= MODERATE_CONFIDENCE else "weak"


@dataclass
class _Candidate:
    type: str
    summary: str
    occurred_on: date
    url: str
    evidence: str
    page: Any
    state: FactState
    score: float


async def store_signals(
    db, company, items: list, by_url: dict, thresholds: Thresholds, now: datetime, settings: Settings
) -> None:
    """Persist extracted signals (invalid ones dropped) and link corroborating Facts."""
    from scout.companies import Fact

    candidates: list[_Candidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        sig_type = str(item.get("type") or "").strip()
        summary = str(item.get("summary") or "").strip()
        url = str(item.get("source_url") or "").strip()
        evidence = str(item.get("evidence") or "").strip()
        when = parse_date(item.get("date"))
        page = by_url.get(url)
        if sig_type not in SIGNAL_TYPES or not summary or not evidence or when is None or page is None:
            continue
        result = match_evidence(evidence, page.text, thresholds)
        candidates.append(
            _Candidate(sig_type, summary, when, url, evidence, page, result.state, result.score)
        )

    async def add_fact(c: _Candidate) -> Fact:
        fact = Fact(
            company_id=company.id,
            page_id=c.page.id,
            kind=c.type,
            value=c.summary,
            source_url=c.url,
            evidence=c.evidence,
            state=c.state,
            confidence=c.score,
            extracted_at=now,
        )
        db.add(fact)
        await db.flush()
        return fact

    # Verified reports first, so a verified report is always a primary that others can corroborate.
    primaries: list[tuple[_Candidate, Signal, set[str]]] = []
    for c in sorted(candidates, key=lambda c: c.state != "verified"):
        if c.state == "verified":
            same_event = next(
                (
                    p
                    for p in primaries
                    if p[0].type == c.type
                    and p[0].state == "verified"
                    and abs((p[0].occurred_on - c.occurred_on).days)
                    <= settings.signal_corroboration_window_days
                ),
                None,
            )
            if same_event is not None:
                _, signal, sources = same_event
                if c.url in sources:
                    continue  # the same source twice is not corroboration
                fact = await add_fact(c)
                db.add(SignalCorroboration(signal_id=signal.id, fact_id=fact.id))
                sources.add(c.url)
                continue
        fact = await add_fact(c)
        signal = Signal(
            company_id=company.id, fact_id=fact.id, type=c.type, occurred_on=c.occurred_on
        )
        db.add(signal)
        await db.flush()
        primaries.append((c, signal, {c.url}))


async def signals_json(
    db, company, include_unverified: bool, now: datetime, settings: Settings
) -> list[dict]:
    from scout.companies import Fact

    shown = ["verified", "unverified"] if include_unverified else ["verified"]
    windows = freshness_windows(settings)
    rows = await db.execute(
        select(Signal, Fact)
        .join(Fact, Fact.id == Signal.fact_id)
        .where(
            Signal.company_id == company.id,
            Fact.state.in_(shown),
            func.length(Fact.source_url) > 0,
            func.length(Fact.evidence) > 0,
        )
        .order_by(Signal.occurred_on.desc(), Signal.id)
    )
    out = []
    for signal, fact in rows.all():
        linked = (
            await db.scalars(
                select(Fact)
                .join(SignalCorroboration, SignalCorroboration.fact_id == Fact.id)
                .where(SignalCorroboration.signal_id == signal.id, Fact.state == "verified")
                .order_by(Fact.id)
            )
        ).all()
        confidence = signal_confidence(
            fact.confidence, len({f.source_url for f in linked}), settings
        )
        out.append(
            {
                "id": signal.id,
                "type": signal.type,
                "summary": fact.value,
                "occurred_on": signal.occurred_on.isoformat(),
                "source_url": fact.source_url,
                "evidence": fact.evidence,
                "state": fact.state,  # inherited from the primary Fact
                "confidence": confidence,
                "strength": strength(confidence),
                "recency": recency(signal.type, signal.occurred_on, now, windows),
                "corroborations": [
                    {
                        "fact_id": f.id,
                        "source_url": f.source_url,
                        "evidence": f.evidence,
                        "confidence": round(f.confidence, 3),
                    }
                    for f in linked
                ],
            }
        )
    return out
