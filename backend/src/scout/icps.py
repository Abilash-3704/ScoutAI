"""Ideal Customer Profiles: plain-English description parsed by the LLM into structured
filters that the user confirms and edits. Every ICP belongs to one user."""

from datetime import datetime
from enum import StrEnum

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import DateTime, ForeignKey, String, Text, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from scout.auth import current_user
from scout.db import Base, User
from scout.llm import LlmError, LlmNotConfigured
from scout.prompts import load_prompt

PROMPT_NAME = "icp_parse"
DEFAULT_FIT_WEIGHT = 60
DEFAULT_TIMING_WEIGHT = 40


class SignalType(StrEnum):
    funding = "funding"
    hiring = "hiring"
    launch = "launch"
    leadership_change = "leadership_change"
    expansion = "expansion"
    partnership = "partnership"
    tech_change = "tech_change"
    award_event = "award_event"


class Filters(BaseModel):
    location: list[str] = []
    industry: list[str] = []
    size: str | None = None
    stage: list[str] = []
    tech: list[str] = []
    signals: list[SignalType] = []


class Icp(Base):
    __tablename__ = "icps"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    filters: Mapped[dict] = mapped_column(JSONB)
    fit_weight: Mapped[int]
    timing_weight: Mapped[int]
    prompt_version: Mapped[str] = mapped_column(String(100))
    parse_model: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IcpIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=5000)


class IcpUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    filters: Filters
    fit_weight: int = Field(ge=0, le=100)
    timing_weight: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def weights_sum_to_100(self):
        if self.fit_weight + self.timing_weight != 100:
            raise ValueError("fit_weight and timing_weight must add up to 100")
        return self


def _json(icp: Icp) -> dict:
    return {
        "id": icp.id,
        "name": icp.name,
        "description": icp.description,
        "filters": icp.filters,
        "fit_weight": icp.fit_weight,
        "timing_weight": icp.timing_weight,
        "prompt_version": icp.prompt_version,
        "parse_model": icp.parse_model,
    }


async def parse_filters(app, description: str) -> tuple[Filters, str, str]:
    """Plain English -> filters via the LLM. Returns (filters, prompt version, model); raises
    LlmError / LlmNotConfigured / ValidationError, which callers turn into their own handling."""
    settings = app.state.settings
    prompt = load_prompt(settings.prompts_dir, PROMPT_NAME)
    model = settings.llm_model_icp_parse
    raw = await app.state.deps.llm.complete_json(
        prompt.render(description=description), Filters.model_json_schema(), model=model
    )
    return Filters.model_validate(raw), f"{prompt.name}.v{prompt.version}", model


router = APIRouter(prefix="/api/v1/icps")


async def _own_icp(db, icp_id: int, user: User) -> Icp:
    """Another user's ICP looks exactly like a missing one."""
    icp = await db.get(Icp, icp_id)
    if icp is None or icp.user_id != user.id:
        raise HTTPException(status_code=404, detail="ICP not found")
    return icp


@router.get("")
async def list_icps(request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        rows = await db.scalars(select(Icp).where(Icp.user_id == user.id).order_by(Icp.id))
        return [_json(i) for i in rows]


@router.get("/{icp_id}")
async def get_icp(icp_id: int, request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        return _json(await _own_icp(db, icp_id, user))


@router.post("", status_code=201)
async def create_icp(body: IcpIn, request: Request, user: User = Depends(current_user)):
    app = request.app
    try:
        filters, version, model = await parse_filters(app, body.description)
    except LlmNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except LlmError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    except ValidationError:
        raise HTTPException(
            status_code=502, detail="Could not understand the model's answer; try again"
        )
    async with app.state.db() as db:
        icp = Icp(
            user_id=user.id,
            name=body.name,
            description=body.description,
            filters=filters.model_dump(mode="json"),
            fit_weight=DEFAULT_FIT_WEIGHT,
            timing_weight=DEFAULT_TIMING_WEIGHT,
            prompt_version=version,
            parse_model=model,
        )
        db.add(icp)
        await db.commit()
        return _json(icp)


@router.put("/{icp_id}")
async def update_icp(
    icp_id: int, body: IcpUpdate, request: Request, user: User = Depends(current_user)
):
    async with request.app.state.db() as db:
        icp = await _own_icp(db, icp_id, user)
        icp.name = body.name
        icp.filters = body.filters.model_dump(mode="json")
        icp.fit_weight = body.fit_weight
        icp.timing_weight = body.timing_weight
        icp.updated_at = request.app.state.deps.clock.now()
        await db.commit()
        return _json(icp)


@router.delete("/{icp_id}", status_code=204)
async def delete_icp(icp_id: int, request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        await db.delete(await _own_icp(db, icp_id, user))
        await db.commit()
