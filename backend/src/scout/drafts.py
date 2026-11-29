"""Drafts: first-email outreach written only from verified Facts and the seller profile, then
checked by the claim checker (design: docs/adr/0003-claim-checker.md).

The checker is a pipeline with a deterministic last word: the model writes the email, a second
model call lists the email's claims and what supports each, and plain code accepts a mapping only
if the claim's words really are in the email and its Fact id is one of the Company's verified
Facts that were given to the model. Unsupported claims trigger one rewrite, then are flagged."""

from datetime import datetime
from typing import Any, Literal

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

TONES = {
    "friendly": "friendly: warm and conversational",
    "formal": "formal: polished and respectful, no slang",
    "short": "short: as brief as possible, under 60 words",
    "direct": "direct: plain and to the point, lead with the ask",
}
DEFAULT_TONE = "polite and professional"
ANGLES = (
    "Angle: open with the most relevant fact about the company.",
    "Angle: open with the seller's key benefit, then tie it to the company.",
    "Angle: open with a question the contact would care about, grounded in a listed fact.",
)


class Draft(Base):
    __tablename__ = "drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(30))
    contact_role: Mapped[str] = mapped_column(String(100))
    draft_id: Mapped[int] = mapped_column(Integer, index=True)  # groups a Draft's versions
    version: Mapped[int] = mapped_column(Integer, default=1)
    tone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    origin: Mapped[str] = mapped_column(String(20), default="generated")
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


def claim_result(claims: list[dict], rewritten: bool) -> dict:
    flagged = any(not c["mapped"] for c in claims)
    return {
        "fact_ids": sorted({c["fact_id"] for c in claims if c["fact_id"] is not None}),
        "claim_check": {
            "status": "flagged" if flagged else "passed",
            "rewritten": rewritten,
            "claims": claims,
        },
    }


async def check_claims(app, body: str, profile, facts) -> list[dict]:
    """Claim-check an email body as is (used for user edits: no rewrite, the user decides)."""
    settings = app.state.settings
    prompt = load_prompt(settings.prompts_dir, "draft_claims")
    raw = await app.state.deps.llm.complete_json(
        prompt.render(body=body, **_profile_values(profile), facts=facts_block(facts)),
        {},
        model=settings.llm_model_draft,
    )
    return validate_claims(raw, body, {f.id for f in facts})


async def write_checked_email(
    app, *, company_name, role, profile, facts, tone: str | None = None, angle: int = 0
) -> dict:
    """Generate, claim-check, rewrite once if needed, and return the result to store."""
    settings = app.state.settings
    llm = app.state.deps.llm
    model = settings.llm_model_draft
    prompts = {
        n: load_prompt(settings.prompts_dir, n)
        for n in ("draft_first_email", "draft_claims", "draft_rewrite")
    }
    common = {**_profile_values(profile), "facts": facts_block(facts)}
    tone_text = TONES.get(tone or "", DEFAULT_TONE)
    verified_ids = {f.id for f in facts}

    async def check(body: str) -> list[dict]:
        raw = await llm.complete_json(
            prompts["draft_claims"].render(body=body, **common), {}, model=model
        )
        return validate_claims(raw, body, verified_ids)

    email = _email(
        await llm.complete_json(
            prompts["draft_first_email"].render(
                contact_role=role,
                company_name=company_name,
                tone=tone_text,
                angle=ANGLES[angle % len(ANGLES)],
                **common,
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
                    tone=tone_text,
                    **common,
                ),
                _Email.model_json_schema(),
                model=model,
            )
        )
        claims = await check(email.body)
    return {
        "subject": email.subject,
        "body": email.body,
        **claim_result(claims, rewritten),
        "tone": tone,
        "prompt_version": ", ".join(f"{p.name}.v{p.version}" for p in prompts.values()),
        "model": model,
    }


# --- API ---------------------------------------------------------------------------------------

router = APIRouter(prefix="/api/v1")

ToneName = Literal["friendly", "formal", "short", "direct"]


class DraftIn(BaseModel):
    contact_role: str = Field(max_length=100)
    tone: ToneName | None = None

    @field_validator("contact_role")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("choose a contact role")
        return v


class DraftEdit(BaseModel):
    subject: str
    body: str

    @field_validator("subject", "body")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("cannot be empty")
        return v


class RegenerateIn(BaseModel):
    tone: ToneName | None = None


class VariantsIn(BaseModel):
    count: int = Field(default=2, ge=2, le=3)
    tone: ToneName | None = None


async def _draft_json(db, draft: Draft, company_id: int) -> dict:
    """The Draft plus the Facts it cites, so the editor can show each claim's Fact and source."""
    ids = draft.fact_ids
    facts = (
        list(await db.scalars(select(Fact).where(Fact.id.in_(ids)).order_by(Fact.id)))
        if ids
        else []
    )
    return {
        "id": draft.draft_id,
        "company_id": company_id,
        "kind": draft.kind,
        "contact_role": draft.contact_role,
        "slot": f"{draft.kind}:{draft.contact_role}",
        "version": draft.version,
        "tone": draft.tone,
        "origin": draft.origin,
        "subject": draft.subject,
        "body": draft.body,
        "fact_ids": draft.fact_ids,
        "claim_check": draft.claim_check,
        "facts": [fact_json(f) for f in facts],
        "prompt_version": draft.prompt_version,
        "model": draft.model,
        "created_at": draft.created_at,
    }


async def _verified_facts(db, company_id: int) -> list[Fact]:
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
    return facts


def _llm_errors(call):
    """Run a model-backed step, turning model failures into HTTP errors."""

    async def run(*args, **kwargs):
        try:
            return await call(*args, **kwargs)
        except LlmNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except LlmError as exc:
            raise HTTPException(status_code=502, detail=str(exc))

    return run


async def _generate(app, db, user, company_id, facts, *, role, tone, angle=0) -> dict:
    company = await db.get(Company, company_id)
    profile = await db.get(SellerProfile, user.id)
    return await _llm_errors(write_checked_email)(
        app,
        company_name=company.name or company.domain,
        role=role,
        profile=profile,
        facts=facts,
        tone=tone,
        angle=angle,
    )


async def _new_draft(db, account, role, result, origin="generated") -> Draft:
    draft = Draft(
        account_id=account.id,
        kind=KIND_FIRST_EMAIL,
        contact_role=role,
        version=1,
        draft_id=0,
        origin=origin,
        **result,
    )
    db.add(draft)
    await db.flush()
    draft.draft_id = draft.id
    return draft


async def _versions(db, account, draft_id: int) -> list[Draft]:
    """All versions of one Draft, newest first (404 if it is not this user's)."""
    rows = list(
        await db.scalars(
            select(Draft)
            .where(Draft.account_id == account.id, Draft.draft_id == draft_id)
            .order_by(Draft.version.desc())
        )
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Draft not found")
    return rows


def _next_version(current: Draft, origin: str, **fields) -> Draft:
    keep = {
        "account_id": current.account_id,
        "kind": current.kind,
        "contact_role": current.contact_role,
        "draft_id": current.draft_id,
        "version": current.version + 1,
        "tone": current.tone,
        "prompt_version": current.prompt_version,
        "model": current.model,
    }
    return Draft(**{**keep, "origin": origin, **fields})


@router.post("/accounts/{company_id}/drafts", status_code=201)
async def create_draft(
    company_id: int, body: DraftIn, request: Request, user: User = Depends(current_user)
):
    app = request.app
    async with app.state.db() as db:
        account = await _account(db, user, company_id)
        facts = await _verified_facts(db, company_id)
        result = await _generate(
            app, db, user, company_id, facts, role=body.contact_role, tone=body.tone
        )
        draft = await _new_draft(db, account, body.contact_role, result)
        await db.commit()
        await db.refresh(draft)
        return await _draft_json(db, draft, company_id)


@router.get("/accounts/{company_id}/drafts")
async def list_drafts(company_id: int, request: Request, user: User = Depends(current_user)):
    """Each Draft (and Variant) at its current version, newest first."""
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        await db.commit()
        rows = await db.scalars(
            select(Draft).where(Draft.account_id == account.id).order_by(Draft.version.desc())
        )
        current: dict[int, Draft] = {}
        for d in rows:
            current.setdefault(d.draft_id, d)
        ordered = sorted(current.values(), key=lambda d: d.draft_id, reverse=True)
        return [await _draft_json(db, d, company_id) for d in ordered]


@router.get("/accounts/{company_id}/drafts/{draft_id}/versions")
async def draft_versions(
    company_id: int, draft_id: int, request: Request, user: User = Depends(current_user)
):
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        await db.commit()
        rows = await _versions(db, account, draft_id)
        return [await _draft_json(db, d, company_id) for d in rows]


@router.put("/accounts/{company_id}/drafts/{draft_id}")
async def edit_draft(
    company_id: int,
    draft_id: int,
    edit: DraftEdit,
    request: Request,
    user: User = Depends(current_user),
):
    """A user edit: saved as a new version and claim-checked, but never rewritten."""
    app = request.app
    async with app.state.db() as db:
        account = await _account(db, user, company_id)
        current = (await _versions(db, account, draft_id))[0]
        facts = await _verified_facts(db, company_id)
        profile = await db.get(SellerProfile, user.id)
        claims = await _llm_errors(check_claims)(app, edit.body, profile, facts)
        draft = _next_version(
            current, "edited", subject=edit.subject, body=edit.body, **claim_result(claims, False)
        )
        db.add(draft)
        await db.commit()
        await db.refresh(draft)
        return await _draft_json(db, draft, company_id)


@router.post("/accounts/{company_id}/drafts/{draft_id}/regenerate")
async def regenerate_draft(
    company_id: int,
    draft_id: int,
    body: RegenerateIn,
    request: Request,
    user: User = Depends(current_user),
):
    """Write the Draft again (optionally in a new tone), with the full claim check."""
    app = request.app
    async with app.state.db() as db:
        account = await _account(db, user, company_id)
        current = (await _versions(db, account, draft_id))[0]
        facts = await _verified_facts(db, company_id)
        result = await _generate(
            app,
            db,
            user,
            company_id,
            facts,
            role=current.contact_role,
            tone=body.tone or current.tone,
        )
        draft = _next_version(current, "tone" if body.tone else "regenerated", **result)
        db.add(draft)
        await db.commit()
        await db.refresh(draft)
        return await _draft_json(db, draft, company_id)


@router.post("/accounts/{company_id}/drafts/{draft_id}/variants", status_code=201)
async def create_variants(
    company_id: int,
    draft_id: int,
    body: VariantsIn,
    request: Request,
    user: User = Depends(current_user),
):
    """2-3 sibling Drafts for the same slot (account, kind and contact role)."""
    app = request.app
    async with app.state.db() as db:
        account = await _account(db, user, company_id)
        current = (await _versions(db, account, draft_id))[0]
        facts = await _verified_facts(db, company_id)
        made = []
        for i in range(body.count):
            result = await _generate(
                app,
                db,
                user,
                company_id,
                facts,
                role=current.contact_role,
                tone=body.tone or current.tone,
                angle=i,
            )
            made.append(await _new_draft(db, account, current.contact_role, result, "variant"))
        await db.commit()
        return [await _draft_json(db, d, company_id) for d in made]


async def _suggest(app, subject: str, body: str) -> list[str]:
    settings = app.state.settings
    prompt = load_prompt(settings.prompts_dir, "draft_subjects")
    raw = await app.state.deps.llm.complete_json(
        prompt.render(subject=subject, body=body), {}, model=settings.llm_model_draft
    )
    items = raw.get("subjects") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise LlmError("Subject suggestions were unusable; try again")
    return [s.strip() for s in items if isinstance(s, str) and s.strip()][:3]


@router.post("/accounts/{company_id}/drafts/{draft_id}/subjects")
async def suggest_subjects(
    company_id: int, draft_id: int, request: Request, user: User = Depends(current_user)
):
    """Alternative subject lines for the current version; nothing is saved until the user edits."""
    app = request.app
    async with app.state.db() as db:
        account = await _account(db, user, company_id)
        current = (await _versions(db, account, draft_id))[0]
        await db.commit()
    return {"subjects": await _llm_errors(_suggest)(app, current.subject, current.body)}
