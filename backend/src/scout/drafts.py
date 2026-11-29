"""Drafts: first-email outreach written only from verified Facts and the seller profile, then
checked by the claim checker (design: docs/adr/0003-claim-checker.md).

The checker is a pipeline with a deterministic last word: the model writes the email, a second
model call lists the email's claims and what supports each, and plain code accepts a mapping only
if the claim's words really are in the email and its Fact id is one of the Company's verified
Facts that were given to the model. Unsupported claims trigger one rewrite, then are flagged."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from scout.accounts import _account
from scout.auth import current_user
from scout.companies import Company
from scout.db import Base, SellerProfile, User
from scout.facts import Fact, displayable_filters, fact_json
from scout.llm import LlmError, LlmNotConfigured
from scout.prompts import load_prompt

KIND_FIRST_EMAIL = "first_email"


class Draft(Base):
    __tablename__ = "drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(30))
    contact_role: Mapped[str] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer, default=1)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    fact_ids: Mapped[list] = mapped_column(JSONB)
    claim_check: Mapped[dict] = mapped_column(JSONB)
    prompt_version: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- the claim checker -------------------------------------------------------------------------


def facts_block(facts: list[Fact]) -> str:
    return "\n".join(f"[{f.id}] {f.kind}: {f.value}" for f in facts)


def _profile_values(profile: SellerProfile | None) -> dict[str, str]:
    keys = ("what_you_sell", "who_it_helps", "key_benefits", "proof_points")
    return {k: (getattr(profile, k) if profile else "") or "(not provided)" for k in keys}


def validate_claims(raw: Any, body: str, verified_ids: set[int]) -> list[dict]:
    """Turn the model's claim list into checked claims. Claims whose words are not in the email
    are dropped (they cannot be highlighted); a claim counts as mapped only to a verified Fact id
    that was given to the model, or to the seller profile."""
    items = raw.get("claims") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise LlmError("The language model's claim check was unusable; try again")
    checked: list[dict] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if not isinstance(text, str) or not text.strip() or text not in body or text in seen:
            continue
        seen.add(text)
        fact_id = item.get("fact_id")
        if item.get("source") == "fact" and isinstance(fact_id, int) and fact_id in verified_ids:
            checked.append({"text": text, "source": "fact", "fact_id": fact_id, "mapped": True})
        elif item.get("source") == "profile":
            checked.append({"text": text, "source": "profile", "fact_id": None, "mapped": True})
        else:
            checked.append({"text": text, "source": "none", "fact_id": None, "mapped": False})
    return checked


class _Email(BaseModel):
    subject: str = Field(min_length=1)
    body: str = Field(min_length=1)

    @field_validator("subject", "body")
    @classmethod
    def stripped(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("empty")
        return v.strip()


def _email(raw: dict) -> _Email:
    try:
        return _Email.model_validate(raw)
    except ValidationError:
        raise LlmError("The language model's draft was unusable; try again")


async def write_checked_email(app, *, company_name, role, profile, facts) -> dict:
    """Generate, claim-check, rewrite once if needed, and return the result to store."""
    settings = app.state.settings
    llm = app.state.deps.llm
    model = settings.llm_model_draft
    prompts = {
        n: load_prompt(settings.prompts_dir, n)
        for n in ("draft_first_email", "draft_claims", "draft_rewrite")
    }
    common = {**_profile_values(profile), "facts": facts_block(facts)}
    verified_ids = {f.id for f in facts}

    async def check(body: str) -> list[dict]:
        raw = await llm.complete_json(
            prompts["draft_claims"].render(body=body, **common), {}, model=model
        )
        return validate_claims(raw, body, verified_ids)

    email = _email(
        await llm.complete_json(
            prompts["draft_first_email"].render(
                contact_role=role, company_name=company_name, **common
            ),
            _Email.model_json_schema(),
            model=model,
        )
    )
    claims = await check(email.body)
    unmapped = [c for c in claims if not c["mapped"]]
    rewritten = bool(unmapped)
    if unmapped:
        email = _email(
            await llm.complete_json(
                prompts["draft_rewrite"].render(
                    unsupported="\n".join(f"- {c['text']}" for c in unmapped),
                    subject=email.subject,
                    body=email.body,
                    **common,
                ),
                _Email.model_json_schema(),
                model=model,
            )
        )
        claims = await check(email.body)
    flagged = any(not c["mapped"] for c in claims)
    return {
        "subject": email.subject,
        "body": email.body,
        "fact_ids": sorted({c["fact_id"] for c in claims if c["fact_id"] is not None}),
        "claim_check": {
            "status": "flagged" if flagged else "passed",
            "rewritten": rewritten,
            "claims": claims,
        },
        "prompt_version": ", ".join(f"{p.name}.v{p.version}" for p in prompts.values()),
        "model": model,
    }


# --- API ---------------------------------------------------------------------------------------

router = APIRouter(prefix="/api/v1")


class DraftIn(BaseModel):
    contact_role: str = Field(max_length=100)

    @field_validator("contact_role")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("choose a contact role")
        return v


async def _draft_json(db, draft: Draft) -> dict:
    """The Draft plus the Facts it cites, so the editor can show each claim's Fact and source."""
    ids = draft.fact_ids
    facts = (
        list(await db.scalars(select(Fact).where(Fact.id.in_(ids)).order_by(Fact.id)))
        if ids
        else []
    )
    return {
        "id": draft.id,
        "company_id": None,
        "kind": draft.kind,
        "contact_role": draft.contact_role,
        "version": draft.version,
        "subject": draft.subject,
        "body": draft.body,
        "fact_ids": draft.fact_ids,
        "claim_check": draft.claim_check,
        "facts": [fact_json(f) for f in facts],
        "prompt_version": draft.prompt_version,
        "model": draft.model,
        "created_at": draft.created_at,
    }


@router.post("/accounts/{company_id}/drafts", status_code=201)
async def create_draft(
    company_id: int, body: DraftIn, request: Request, user: User = Depends(current_user)
):
    app = request.app
    async with app.state.db() as db:
        account = await _account(db, user, company_id)
        company = await db.get(Company, company_id)
        facts = list(
            await db.scalars(
                select(Fact)
                .where(Fact.company_id == company_id, *displayable_filters(False))
                .order_by(Fact.id)
            )
        )
        if not facts:
            raise HTTPException(
                status_code=422,
                detail="This Company has no verified Facts yet, so there is nothing to write from",
            )
        profile = await db.get(SellerProfile, user.id)
        try:
            result = await write_checked_email(
                app,
                company_name=company.name or company.domain,
                role=body.contact_role,
                profile=profile,
                facts=facts,
            )
        except LlmNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except LlmError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
        draft = Draft(
            account_id=account.id,
            kind=KIND_FIRST_EMAIL,
            contact_role=body.contact_role,
            version=1,
            **result,
        )
        db.add(draft)
        await db.commit()
        await db.refresh(draft)
        out = await _draft_json(db, draft)
        out["company_id"] = company_id
        return out


@router.get("/accounts/{company_id}/drafts")
async def list_drafts(company_id: int, request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        await db.commit()
        rows = await db.scalars(
            select(Draft).where(Draft.account_id == account.id).order_by(Draft.id.desc())
        )
        out = []
        for draft in rows:
            item = await _draft_json(db, draft)
            item["company_id"] = company_id
            out.append(item)
        return out
