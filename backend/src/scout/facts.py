"""The Fact table and the helpers shared by profile Facts and Signals.

A Fact is a claim with a source URL, a verbatim quote and a verification state. Nothing without a
source and a quote is ever displayed."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Float, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from scout.db import Base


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


def clean_text(value: Any) -> str:
    """A stripped string, or '' for anything that is not a string."""
    return value.strip() if isinstance(value, str) else ""


def shown_states(include_unverified: bool) -> list[str]:
    return ["verified", "unverified"] if include_unverified else ["verified"]


def displayable_filters(include_unverified: bool) -> tuple:
    """WHERE clauses for Facts that may be displayed. A Fact without a source and a quote never
    is (defence in depth: such Facts are not stored in the first place)."""
    return (
        Fact.state.in_(shown_states(include_unverified)),
        func.length(Fact.source_url) > 0,
        func.length(Fact.evidence) > 0,
    )


async def add_fact(
    db,
    *,
    company_id: int,
    page,
    kind: str,
    value: str,
    evidence: str,
    state: str,
    confidence: float,
    extracted_at: datetime,
) -> Fact:
    """Store a Fact sourced from `page` (a saved Page) and flush so it has an id."""
    fact = Fact(
        company_id=company_id,
        page_id=page.id,
        kind=kind,
        value=value,
        source_url=page.url,
        evidence=evidence,
        state=state,
        confidence=confidence,
        extracted_at=extracted_at,
    )
    db.add(fact)
    await db.flush()
    return fact


def fact_json(fact: Fact) -> dict:
    return {
        "id": fact.id,
        "kind": fact.kind,
        "value": fact.value,
        "source_url": fact.source_url,
        "evidence": fact.evidence,
        "state": fact.state,
        "confidence": round(fact.confidence, 3),
    }
