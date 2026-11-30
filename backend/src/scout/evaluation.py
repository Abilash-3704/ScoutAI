"""Evaluation: stored eval runs, Fact reports and the API behind the Evaluation page.

An eval run (scout.evalrunner) stores four metrics with the model and prompt version it was run
with. A Fact report is a user's claim that a displayed Fact is wrong: it is recorded next to the
Fact and counted in the metrics, and never changes the Fact's state (see GLOSSARY.md)."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Float, ForeignKey, Integer, String, Text, func, select
from sqlalchemy import DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from scout.auth import current_user
from scout.db import Base, User
from scout.facts import Fact, displayable_filters

HISTORY_LIMIT = 50


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    mode: Mapped[str] = mapped_column(String(20))  # "replay" (recorded model output) or "live"
    model: Mapped[str] = mapped_column(String(100))
    prompt_version: Mapped[str] = mapped_column(String(100))
    companies: Mapped[int] = mapped_column(Integer)
    fact_precision: Mapped[float | None] = mapped_column(Float)
    hallucination_rate: Mapped[float | None] = mapped_column(Float)
    freshness_accuracy: Mapped[float | None] = mapped_column(Float)
    claim_check_pass_rate: Mapped[float | None] = mapped_column(Float)
    details: Mapped[dict] = mapped_column(JSONB)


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


class FactReportIn(BaseModel):
    reason: str = Field(default="", max_length=1000)


def run_json(run: EvalRun) -> dict:
    return {
        "id": run.id,
        "created_at": run.created_at,
        "mode": run.mode,
        "model": run.model,
        "prompt_version": run.prompt_version,
        "companies": run.companies,
        "fact_precision": run.fact_precision,
        "hallucination_rate": run.hallucination_rate,
        "freshness_accuracy": run.freshness_accuracy,
        "claim_check_pass_rate": run.claim_check_pass_rate,
        "details": run.details,
    }


async def fact_report_metrics(db) -> dict:
    """Live counts: reports received, and how many distinct Facts they cover, against the number
    of Facts users can currently see."""
    total = await db.scalar(select(func.count()).select_from(FactReport))
    reported = await db.scalar(select(func.count(func.distinct(FactReport.fact_id))))
    shown = await db.scalar(
        select(func.count()).select_from(Fact).where(*displayable_filters(False))
    )
    return {
        "total": total or 0,
        "facts_reported": reported or 0,
        "facts_shown": shown or 0,
        "report_rate": round((reported or 0) / shown, 4) if shown else None,
    }


router = APIRouter(prefix="/api/v1")


@router.post("/facts/{fact_id}/reports", status_code=201)
async def report_fact(
    fact_id: int,
    body: FactReportIn,
    request: Request,
    response: Response,
    user: User = Depends(current_user),
):
    async with request.app.state.db() as db:
        fact = await db.get(Fact, fact_id)
        if fact is None:
            raise HTTPException(status_code=404, detail="Fact not found")
        existing = await db.scalar(
            select(FactReport).where(FactReport.user_id == user.id, FactReport.fact_id == fact_id)
        )
        created = existing is None
        report = existing or FactReport(
            user_id=user.id,
            fact_id=fact.id,
            company_id=fact.company_id,
            kind=fact.kind,
            value=fact.value,
            source_url=fact.source_url,
            evidence=fact.evidence,
            reason=body.reason.strip(),
            created_at=request.app.state.deps.clock.now(),
        )
        if created:
            db.add(report)
            await db.commit()
        else:
            response.status_code = 200  # already reported by this user: nothing new is counted
        return {"id": report.id, "fact_id": fact_id, "reason": report.reason}


@router.get("/evaluation")
async def evaluation(request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        runs = (
            await db.scalars(select(EvalRun).order_by(EvalRun.id.desc()).limit(HISTORY_LIMIT))
        ).all()
        return {
            "latest": run_json(runs[0]) if runs else None,
            "history": [run_json(r) for r in runs],
            "fact_reports": await fact_report_metrics(db),
        }
