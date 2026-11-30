"""Signals: dated Facts that indicate buying timing.

A Signal is backed by exactly one primary Fact and inherits that Fact's state. Freshness only
changes the recency label, never the Fact state. Verified Facts from other sources that report
the same event (same type, dates within a few days) are linked as corroborating Facts and raise
the Signal's confidence."""

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import Date, ForeignKey, String, select
from sqlalchemy.orm import Mapped, mapped_column

from scout.config import Settings
from scout.db import Base
from scout.evidence import FactState, Thresholds, match_evidence
from scout.facts import Fact, add_fact, clean_text, displayable_filters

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
# Strength rule (confidence comes from signal_confidence, with the default 0.9 single-source factor):
#   strong   >= 0.9: one exact-quote verified source (1.0 * 0.9), or a fuzzy-verified quote
#                    (score 0.9-0.99) plus at least one more distinct source;
#   moderate >= 0.75: one fuzzy-verified source;
#   weak     below that.
# Strength is about evidence quality only; how recent the event is stays separate (`recency`).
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
    """'2025-12-15', or '2025-12' (the LAST day of the month: the exact day is unknown, and
    assuming the latest keeps a mid-month event from being labelled stale early); else None."""
    value = clean_text(raw)
    try:
        if _YEAR_MONTH.match(value):
            year, month = int(value[:4]), int(value[5:])
            return date(year, month, calendar.monthrange(year, month)[1])
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value)
    except ValueError:
        pass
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
    page: Any
    evidence: str
    state: FactState
    score: float


@dataclass
class _Primary:
    candidate: _Candidate
    signal: Signal
    source_urls: set[str] = field(default_factory=set)


def _same_event(primary: _Primary, candidate: _Candidate, window_days: int) -> bool:
    return (
        primary.candidate.type == candidate.type
        and primary.candidate.state == "verified"
        and abs((primary.candidate.occurred_on - candidate.occurred_on).days) <= window_days
    )


async def store_signals(
    db, company, items: list, by_url: dict, thresholds: Thresholds, now: datetime, settings: Settings
) -> None:
    """Persist extracted signals (invalid ones dropped) and link corroborating Facts."""
    candidates: list[_Candidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        signal_type = clean_text(item.get("type"))
        summary = clean_text(item.get("summary"))
        evidence = clean_text(item.get("evidence"))
        occurred_on = parse_date(item.get("date"))
        page = by_url.get(clean_text(item.get("source_url")))
        if (
            signal_type not in SIGNAL_TYPES
            or not summary
            or not evidence
            or occurred_on is None
            or page is None
        ):
            continue
        result = match_evidence(evidence, page.text, thresholds)
        candidates.append(
            _Candidate(signal_type, summary, occurred_on, page, evidence, result.state, result.score)
        )

    async def store_fact(candidate: _Candidate) -> Fact:
        return await add_fact(
            db,
            company_id=company.id,
            page=candidate.page,
            kind=candidate.type,
            value=candidate.summary,
            evidence=candidate.evidence,
            state=candidate.state,
            confidence=candidate.score,
            extracted_at=now,
        )

    # Verified reports first, so a verified report is always a primary that others can corroborate.
    primaries: list[_Primary] = []
    for candidate in sorted(candidates, key=lambda c: c.state != "verified"):
        if candidate.state == "verified":
            primary = next(
                (
                    p
                    for p in primaries
                    if _same_event(p, candidate, settings.signal_corroboration_window_days)
                ),
                None,
            )
            if primary is not None:
                if candidate.page.url in primary.source_urls:
                    continue  # the same source twice is not corroboration
                fact = await store_fact(candidate)
                db.add(SignalCorroboration(signal_id=primary.signal.id, fact_id=fact.id))
                primary.source_urls.add(candidate.page.url)
                continue
        fact = await store_fact(candidate)
        signal = Signal(
            company_id=company.id,
            fact_id=fact.id,
            type=candidate.type,
            occurred_on=candidate.occurred_on,
        )
        db.add(signal)
        await db.flush()
        primaries.append(_Primary(candidate, signal, {candidate.page.url}))


async def signals_json(
    db, company, include_unverified: bool, now: datetime, settings: Settings
) -> list[dict]:
    windows = freshness_windows(settings)
    rows = await db.execute(
        select(Signal, Fact)
        .join(Fact, Fact.id == Signal.fact_id)
        .where(
            Signal.company_id == company.id,
            *displayable_filters(include_unverified),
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
                "fact_id": fact.id,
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
