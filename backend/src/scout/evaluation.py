"""Evaluation runs: stored eval runs and the API behind the Evaluation page.

An eval run (scout.evalrunner) stores the METRICS with the model and prompt version it was run
with. Fact reports (scout.fact_reports) are counted live and shown beside the runs."""

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy import DateTime, Float, Integer, String, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from scout.auth import current_user
from scout.db import Base, User
from scout.fact_reports import fact_report_metrics
from scout.prompts import load_prompt

HISTORY_LIMIT = 50
EXTRACT_PROMPT = "company_extract"

# The single list of eval metrics: each is an EvalRun column and an API field of the same name.
# Metric definitions live in evals/README.md.
METRICS = (
    "fact_precision",
    "hallucination_rate",
    "freshness_accuracy",
    "claim_check_pass_rate",
)


def current_config(settings) -> tuple[str, str]:
    """The model and prompt version the research pipeline would use right now."""
    prompt = load_prompt(settings.prompts_dir, EXTRACT_PROMPT)
    return settings.llm_model_company_extract, f"{prompt.name}.v{prompt.version}"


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


def run_json(run: EvalRun, configured: tuple[str, str]) -> dict:
    """A run as the API shows it. A replay run reports the model and prompt version its recordings
    came from; `needs_live_run` says those no longer match the configured ones, so the replay
    cannot tell how the current prompt or model performs."""
    model, prompt_version = configured
    return {
        "id": run.id,
        "created_at": run.created_at,
        "mode": run.mode,
        "model": run.model,
        "prompt_version": run.prompt_version,
        "companies": run.companies,
        **{name: getattr(run, name) for name in METRICS},
        "details": run.details,
        "configured_model": model,
        "configured_prompt_version": prompt_version,
        "needs_live_run": run.mode == "replay"
        and (run.model, run.prompt_version) != (model, prompt_version),
    }


router = APIRouter(prefix="/api/v1")


@router.get("/evaluation")
async def evaluation_history(request: Request, user: User = Depends(current_user)):
    configured = current_config(request.app.state.settings)
    async with request.app.state.db() as db:
        runs = (
            await db.scalars(select(EvalRun).order_by(EvalRun.id.desc()).limit(HISTORY_LIMIT))
        ).all()
        return {
            "latest": run_json(runs[0], configured) if runs else None,
            "history": [run_json(r, configured) for r in runs],
            "fact_reports": await fact_report_metrics(db),
        }
