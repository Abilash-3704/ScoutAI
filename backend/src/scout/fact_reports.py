"""Fact reports: a user's claim that a displayed Fact is wrong.

A report is recorded next to the Fact and counted in the evaluation metrics; it never changes the
Fact's state (see GLOSSARY.md)."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, String, Text, func, select
from sqlalchemy.orm import Mapped, mapped_column

from scout.auth import current_user
from scout.db import Base, User
from scout.facts import Fact, displayable_filters


class FactReport(Base):
    __tablename__ = "fact_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    fact_id: Mapped[int | None] = mapped_column(ForeignKey("facts.id", ondelete="SET NULL"))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(50))
    value: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(String(2000))
    evidence: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    @classmethod
    def from_fact(cls, fact: Fact, user: User, reason: str, created_at: datetime) -> "FactReport":
        """A report keeps a copy of what the Fact said, so it stays meaningful if the Fact goes."""
        return cls(
            user_id=user.id,
            fact_id=fact.id,
            company_id=fact.company_id,
            kind=fact.kind,
            value=fact.value,
            source_url=fact.source_url,
            evidence=fact.evidence,
            reason=reason.strip(),
            created_at=created_at,
        )


class FactReportIn(BaseModel):
    reason: str = Field(default="", max_length=1000)


async def fact_report_metrics(db) -> dict:
    """Live counts over the Facts users can currently see: reports on them, how many distinct Facts
    those cover, and that as a share of the Facts shown. A report whose Fact was deleted or is no
    longer displayed is outside all three, so the rate cannot pass 100%."""
    shown_facts = select(Fact.id).where(*displayable_filters(False))
    total = await db.scalar(
        select(func.count()).select_from(FactReport).where(FactReport.fact_id.in_(shown_facts))
    )
    reported = await db.scalar(
        select(func.count(func.distinct(FactReport.fact_id))).where(
            FactReport.fact_id.in_(shown_facts)
        )
    )
    shown = await db.scalar(select(func.count()).select_from(shown_facts.subquery()))
    return {
        "total": total or 0,
        "facts_reported": reported or 0,
        "facts_shown": shown or 0,
        "report_rate": round((reported or 0) / shown, 4) if shown else None,
    }


router = APIRouter(prefix="/api/v1")


@router.post("/facts/{fact_id}/report", status_code=201)  # the path in PRD.md
@router.post("/facts/{fact_id}/reports", status_code=201, include_in_schema=False)  # alias
async def report_fact(
    fact_id: int,
    request: Request,
    response: Response,
    body: FactReportIn | None = None,  # the reason is optional, so is the body
    user: User = Depends(current_user),
):
    async with request.app.state.db() as db:
        fact = await db.get(Fact, fact_id)
        if fact is None:
            raise HTTPException(status_code=404, detail="Fact not found")
        existing = await db.scalar(
            select(FactReport).where(FactReport.user_id == user.id, FactReport.fact_id == fact_id)
        )
        report = existing or FactReport.from_fact(
            fact, user, body.reason if body else "", request.app.state.deps.clock.now()
        )
        if existing is None:
            db.add(report)
            await db.commit()
        else:
            response.status_code = 200  # already reported by this user: nothing new is counted
        return {"id": report.id, "fact_id": fact_id, "reason": report.reason}
