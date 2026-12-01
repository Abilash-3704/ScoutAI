"""Drafts: first-email outreach written only from verified Facts and the seller profile, then
checked by the claim checker (design: docs/adr/0003-claim-checker.md).

The checker is a pipeline with a deterministic last word: the model writes the email, a second
model call lists the email's claims and what supports each, and plain code accepts a mapping only
if the claim's words really are in the email and its Fact id is one of the Company's verified
Facts that were given to the model. Unsupported claims trigger one rewrite, then are flagged."""

import csv
import io
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from scout.accounts import (
    Account,
    AccountStatus,
    DraftDecision,
    _account,
    _event,
    _remove_dismissal_exclusion,
    audit,
)
from scout.searches import Match, _own_search
from scout.auth import current_user
from scout.companies import Company
from scout.crm_sync import ApprovedDraft, request_sync
from scout.db import Base, SellerProfile, User
from scout.facts import Fact, displayable_filters, fact_json
from scout.llm import LlmError, LlmNotConfigured
from scout.prompts import load_prompt

KIND_FIRST_EMAIL = "first_email"
KIND_LINKEDIN_NOTE = "linkedin_note"
FOLLOW_UP_PREFIX = "follow_up_d"  # one kind per step day, so each step is its own slot
COPY_ONLY_KINDS = {KIND_LINKEDIN_NOTE}  # never emailed or exported as mail: the user copies it
NOTE_MAX_CHARS = 300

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
    sequence_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    variant_of: Mapped[int | None] = mapped_column(Integer, nullable=True)  # draft_id it varies
    step_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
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


class _Note(BaseModel):
    body: str = Field(min_length=1, max_length=NOTE_MAX_CHARS)

    @field_validator("body")
    @classmethod
    def stripped(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("empty")
        return v.strip()


def _note(raw: dict) -> _Email:
    try:
        return _Email.model_construct(subject="", body=_Note.model_validate(raw).body)
    except ValidationError:
        raise LlmError("The language model's LinkedIn note was unusable; try again")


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


def _rewrite_name(kind: str) -> str:
    return "draft_note_rewrite" if kind == KIND_LINKEDIN_NOTE else "draft_rewrite"


def _prompt_name(kind: str) -> str:
    if kind == KIND_LINKEDIN_NOTE:
        return "draft_linkedin_note"
    return "draft_follow_up" if kind.startswith(FOLLOW_UP_PREFIX) else "draft_first_email"


async def write_checked_email(
    app,
    *,
    company_name,
    role,
    profile,
    facts,
    tone: str | None = None,
    angle: int = 0,
    kind: str = KIND_FIRST_EMAIL,
    prior: Draft | None = None,
) -> dict:
    """Generate, claim-check, rewrite once if needed, and return the result to store. `kind`
    picks the writing prompt; a follow-up is written against `prior`, the first email."""
    settings = app.state.settings
    llm = app.state.deps.llm
    model = settings.llm_model_draft
    prompts = {
        n: load_prompt(settings.prompts_dir, n)
        for n in (_prompt_name(kind), "draft_claims", _rewrite_name(kind))
    }
    write_prompt = prompts[_prompt_name(kind)]
    is_note = kind == KIND_LINKEDIN_NOTE
    parse = _note if is_note else _email
    schema = _Note.model_json_schema() if is_note else _Email.model_json_schema()
    follow_up = {}
    if kind.startswith(FOLLOW_UP_PREFIX):
        follow_up = {
            "day": kind[len(FOLLOW_UP_PREFIX) :],
            "previous_subject": prior.subject if prior else "",
            "previous_body": prior.body if prior else "",
        }
    common = {**_profile_values(profile), "facts": facts_block(facts)}
    tone_text = TONES.get(tone or "", DEFAULT_TONE)
    verified_ids = {f.id for f in facts}

    async def check(body: str) -> list[dict]:
        raw = await llm.complete_json(
            prompts["draft_claims"].render(body=body, **common), {}, model=model
        )
        return validate_claims(raw, body, verified_ids)

    async def write(prompt: str):
        """One model call, parsed; an unusable answer (e.g. an overlong note) gets one retry."""
        try:
            return parse(await llm.complete_json(prompt, schema, model=model))
        except LlmError:
            return parse(await llm.complete_json(prompt, schema, model=model))

    email = await write(
        write_prompt.render(
            contact_role=role,
            company_name=company_name,
            tone=tone_text,
            angle=ANGLES[angle % len(ANGLES)],
            **follow_up,
            **common,
        )
    )
    claims = await check(email.body)
    unmapped = [c for c in claims if not c["mapped"]]
    rewritten = bool(unmapped)
    if unmapped:
        email = await write(
            prompts[_rewrite_name(kind)].render(
                unsupported="\n".join(f"- {c['text']}" for c in unmapped),
                subject=email.subject,
                body=email.body,
                tone=tone_text,
                **common,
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
    subject: str = ""  # a copy-only Draft (LinkedIn note) has none
    body: str

    @field_validator("subject", "body")
    @classmethod
    def trimmed(cls, v: str) -> str:
        return v.strip()

    @field_validator("body")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v:
            raise ValueError("cannot be empty")
        return v


class RegenerateIn(BaseModel):
    tone: ToneName | None = None


class VariantsIn(BaseModel):
    count: int = Field(default=2, ge=2, le=3)
    tone: ToneName | None = None


PENDING, APPROVED, REJECTED, CLOSED = "pending", "approved", "rejected", "closed"
QUEUE_FILTERS = (PENDING, APPROVED, REJECTED, CLOSED, "all")


async def _state(db, draft: Draft) -> dict:
    """Where a Draft version stands: an approval of the Draft, else a rejection of this very
    version (a newer version supersedes an old rejection), else `closed` if a sibling Variant
    was approved, else `pending`."""
    decisions = list(
        await db.scalars(
            select(DraftDecision).where(
                DraftDecision.account_id == draft.account_id,
                DraftDecision.draft_id == draft.draft_id,
            )
        )
    )
    approved = next((d for d in decisions if d.status == APPROVED), None)
    if approved is not None:
        return {"status": APPROVED, "approved_version": approved.version, "reject_reason": None}
    rejected = next((d for d in decisions if d.version == draft.version), None)
    if rejected is not None:
        return {"status": REJECTED, "approved_version": None, "reject_reason": rejected.reason}
    group = draft.variant_of or draft.draft_id  # Variants share the Draft they vary
    sibling_approved = await db.scalar(
        select(DraftDecision.id)
        .join(
            Draft,
            and_(
                Draft.account_id == DraftDecision.account_id,
                Draft.draft_id == DraftDecision.draft_id,
            ),
        )
        .where(
            DraftDecision.account_id == draft.account_id,
            DraftDecision.status == APPROVED,
            func.coalesce(Draft.variant_of, Draft.draft_id) == group,
        )
        .limit(1)
    )
    return {
        "status": CLOSED if sibling_approved else PENDING,
        "approved_version": None,
        "reject_reason": None,
    }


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
        "copy_only": draft.kind in COPY_ONLY_KINDS,
        "sequence_id": draft.sequence_id,
        "step_day": draft.step_day,
        "subject": draft.subject,
        "body": draft.body,
        "fact_ids": draft.fact_ids,
        "claim_check": draft.claim_check,
        "facts": [fact_json(f) for f in facts],
        "prompt_version": draft.prompt_version,
        "model": draft.model,
        "created_at": draft.created_at,
        **await _state(db, draft),
    }


async def _not_approved(db, current: Draft) -> None:
    """An approved Draft is final: a newer version would sit beside an approval of the old one."""
    if (await _state(db, current))["status"] == APPROVED:
        raise HTTPException(
            status_code=409,
            detail="This Draft is approved and cannot be changed; make a Variant instead",
        )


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


async def _generate(
    app, db, user, company_id, facts, *, role, tone, angle=0, kind=KIND_FIRST_EMAIL, prior=None
) -> dict:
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
        kind=kind,
        prior=prior,
    )


async def _new_draft(
    db,
    account,
    role,
    result,
    origin="generated",
    *,
    kind=KIND_FIRST_EMAIL,
    sequence_id=None,
    step_day=None,
    variant_of=None,
) -> Draft:
    draft = Draft(
        account_id=account.id,
        kind=kind,
        contact_role=role,
        version=1,
        draft_id=0,
        origin=origin,
        sequence_id=sequence_id,
        step_day=step_day,
        variant_of=variant_of,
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


async def _prior(db, account, current: Draft) -> Draft | None:
    """The first email a follow-up answers: the current version of its Sequence's day-1 Draft."""
    if not current.kind.startswith(FOLLOW_UP_PREFIX) or current.sequence_id is None:
        return None
    return await db.scalar(
        select(Draft)
        .where(
            Draft.account_id == account.id,
            Draft.sequence_id == current.sequence_id,
            Draft.kind == KIND_FIRST_EMAIL,
            Draft.variant_of.is_(None),
        )
        .order_by(Draft.version.desc())
        .limit(1)
    )


def _next_version(current: Draft, origin: str, **fields) -> Draft:
    keep = {
        "account_id": current.account_id,
        "kind": current.kind,
        "contact_role": current.contact_role,
        "draft_id": current.draft_id,
        "sequence_id": current.sequence_id,
        "step_day": current.step_day,
        "variant_of": current.variant_of,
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
        await _not_approved(db, current)
        if current.kind in COPY_ONLY_KINDS:
            edit.subject = ""
            if len(edit.body) > NOTE_MAX_CHARS:
                raise HTTPException(
                    status_code=422, detail=f"A LinkedIn note is at most {NOTE_MAX_CHARS} characters"
                )
        elif not edit.subject:
            raise HTTPException(status_code=422, detail="The subject cannot be empty")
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
        await _not_approved(db, current)
        facts = await _verified_facts(db, company_id)
        result = await _generate(
            app,
            db,
            user,
            company_id,
            facts,
            role=current.contact_role,
            tone=body.tone or current.tone,
            kind=current.kind,
            prior=await _prior(db, account, current),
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
        prior = await _prior(db, account, current)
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
                kind=current.kind,
                prior=prior,
            )
            made.append(
                await _new_draft(
                    db,
                    account,
                    current.contact_role,
                    result,
                    "variant",
                    kind=current.kind,
                    sequence_id=current.sequence_id,
                    step_day=current.step_day,
                    variant_of=current.variant_of or current.draft_id,
                )
            )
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


# --- approval, queue, export -------------------------------------------------------------------


class VersionIn(BaseModel):
    version: int = Field(ge=1)


class RejectIn(VersionIn):
    reason: str = Field(max_length=2000)

    @field_validator("reason")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("say why you are rejecting this Draft")
        return v


async def _decidable(db, account, draft_id: int, version: int) -> Draft:
    """The named version of a still-pending Draft; it must be the version the user was shown."""
    versions = await _versions(db, account, draft_id)
    chosen = next((d for d in versions if d.version == version), None)
    if chosen is None:
        raise HTTPException(status_code=404, detail="That version does not exist")
    if chosen.version != versions[0].version:
        raise HTTPException(
            status_code=409, detail="This Draft has a newer version; review it before deciding"
        )
    status = (await _state(db, chosen))["status"]
    if status != PENDING:
        raise HTTPException(status_code=409, detail=f"This Draft is already {status}")
    return chosen


async def _approve(db, user, account, draft: Draft, now, detail: str | None = None) -> None:
    """Record the approval of one Draft version: decision, audit entry, Account to approved
    (unless the user has already marked it contacted)."""
    db.add(
        DraftDecision(
            account_id=account.id,
            draft_id=draft.draft_id,
            status=APPROVED,
            version=draft.version,
            created_at=now,
        )
    )
    audit(db, user, account, now, "approve", draft.draft_id, draft.version, detail)
    if account.status not in (AccountStatus.approved, AccountStatus.contacted):
        if account.status == AccountStatus.dismissed:
            await _remove_dismissal_exclusion(db, user, account)
        db.add(_event(account, now, "status_change", account.status, "approved"))
        account.status = AccountStatus.approved.value
        account.dismissal_reason = account.dismissal_note = None


async def _commit_decision(db) -> None:
    """Commit a decision; losing a race with another decision on the same version is a 409."""
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="This Draft was just decided; reload it")


@router.post("/accounts/{company_id}/drafts/{draft_id}/approve")
async def approve_draft(
    company_id: int,
    draft_id: int,
    body: VersionIn,
    request: Request,
    user: User = Depends(current_user),
):
    """Approve one version: closes its sibling Variants and moves the Account to approved
    (unless the user has already marked it contacted)."""
    now = request.app.state.deps.clock.now()
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        draft = await _decidable(db, account, draft_id, body.version)
        await _approve(db, user, account, draft, now)
        draft_pk = draft.id
        await _commit_decision(db)
        await request_sync(request.app, user.id, [ApprovedDraft(company_id, draft_pk)])
        return await _draft_json(db, draft, company_id)


@router.post("/accounts/{company_id}/drafts/{draft_id}/reject")
async def reject_draft(
    company_id: int,
    draft_id: int,
    body: RejectIn,
    request: Request,
    user: User = Depends(current_user),
):
    now = request.app.state.deps.clock.now()
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        draft = await _decidable(db, account, draft_id, body.version)
        db.add(
            DraftDecision(
                account_id=account.id,
                draft_id=draft_id,
                status=REJECTED,
                version=draft.version,
                reason=body.reason,
                created_at=now,
            )
        )
        audit(db, user, account, now, "reject", draft_id, draft.version, body.reason)
        await _commit_decision(db)
        return await _draft_json(db, draft, company_id)


@router.get("/drafts")
async def drafts_queue(request: Request, status: str = PENDING, user: User = Depends(current_user)):
    """The Drafts queue: every Draft across the user's Accounts at its current version, newest
    first. Defaults to the pending ones; `status=all` shows every state."""
    if status not in QUEUE_FILTERS:
        raise HTTPException(
            status_code=422, detail=f"status must be one of {', '.join(QUEUE_FILTERS)}"
        )
    async with request.app.state.db() as db:
        rows = await db.execute(
            select(Draft, Account.company_id, Account.status)
            .join(Account, Account.id == Draft.account_id)
            .where(Account.user_id == user.id)
            .order_by(Draft.version.desc())
        )
        current: dict[tuple[int, int], tuple[Draft, int]] = {}
        account_status: dict[int, str] = {}
        for d, company_id, acct_status in rows:
            current.setdefault((d.account_id, d.draft_id), (d, company_id))
            account_status[company_id] = acct_status
        companies = {
            c.id: c
            for c in await db.scalars(
                select(Company).where(Company.id.in_({cid for _, cid in current.values()}))
            )
        }
        out = []
        for draft, company_id in sorted(current.values(), key=lambda t: t[0].draft_id, reverse=True):
            item = await _draft_json(db, draft, company_id)
            if status != "all" and item["status"] != status:
                continue
            company = companies[company_id]
            out.append(
                {
                    **item,
                    "company_name": company.name or company.domain,
                    "domain": company.domain,
                    "account_status": account_status[company_id],
                }
            )
        return out


def _cell(value) -> str:
    """Spreadsheet-safe text: a leading = + - @ would be run as a formula when opened."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


CSV_COLUMNS = [
    "company",
    "domain",
    "account_status",
    "score",
    "contact_role",
    "kind",
    "step_day",
    "subject",
    "body",
    "version",
]


async def _approved_drafts(db, account) -> list[Draft]:
    decisions = await db.scalars(
        select(DraftDecision)
        .where(DraftDecision.account_id == account.id, DraftDecision.status == APPROVED)
        .order_by(DraftDecision.id)
    )
    drafts = [
        await db.scalar(
            select(Draft).where(
                Draft.account_id == account.id,
                Draft.draft_id == dec.draft_id,
                Draft.version == dec.version,
            )
        )
        for dec in decisions
    ]
    # copy-only Drafts (LinkedIn notes) are never mail, so they are not exported
    return [d for d in drafts if d is not None and d.kind not in COPY_ONLY_KINDS]


async def accounts_csv(db, user_id: int, entries: list[tuple[Company, float | None]]) -> str:
    """CSV text for (Company, score) pairs: one row per approved Draft (an Account with none gets
    one row with empty Draft columns). Shared by the REST export and the MCP export."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for company, score in entries:
        account = await db.scalar(
            select(Account).where(Account.user_id == user_id, Account.company_id == company.id)
        )
        approved = await _approved_drafts(db, account) if account else []
        head = [
            company.name or company.domain,
            company.domain,
            account.status if account else AccountStatus.new.value,
            score,
        ]
        for d in approved or [None]:
            tail = (
                [d.contact_role, d.kind, d.step_day or "", d.subject, d.body, d.version]
                if d
                else [""] * 6
            )
            writer.writerow([_cell(v) for v in head + tail])
    return out.getvalue()


@router.get("/searches/{search_id}/export.csv")
async def export_search(search_id: int, request: Request, user: User = Depends(current_user)):
    """CSV of a Search's Accounts, one row per approved Draft (an Account with none gets one row
    with empty Draft columns)."""
    async with request.app.state.db() as db:
        search = await _own_search(db, search_id, user)
        matches = (
            await db.execute(
                select(Match, Company)
                .join(Company, Company.id == Match.company_id)
                .where(Match.search_id == search.id)
                .order_by(Match.id)
            )
        ).all()
        text = await accounts_csv(db, user.id, [(company, match.score) for match, company in matches])
    return Response(
        text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="scout-search-{search.id}.csv"'},
    )


# --- Sequences, LinkedIn notes and bulk approve ------------------------------------------------


class SequenceIn(BaseModel):
    contact_role: str = Field(max_length=100)
    tone: ToneName | None = None
    days: list[int] = Field(default=[4, 10], min_length=1, max_length=3)  # follow-up days

    @field_validator("contact_role")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("choose a contact role")
        return v

    @field_validator("days")
    @classmethod
    def ascending_days(cls, v: list[int]) -> list[int]:
        if any(d < 2 or d > 60 for d in v) or v != sorted(set(v)):
            raise ValueError("follow-up days must be increasing numbers from 2 to 60")
        return v


class SequenceApproveIn(BaseModel):
    versions: dict[int, int]  # draft id -> the version the user reviewed


async def _sequence_json(db, account, sequence_id: int, company_id: int) -> dict:
    rows = list(
        await db.scalars(
            select(Draft)
            .where(
                Draft.account_id == account.id,
                Draft.sequence_id == sequence_id,
                Draft.variant_of.is_(None),  # a step's Variants are alternatives, not extra steps
            )
            .order_by(Draft.version.desc())
        )
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Sequence not found")
    current: dict[int, Draft] = {}
    for d in rows:
        current.setdefault(d.draft_id, d)
    steps = sorted(current.values(), key=lambda d: (d.step_day or 0, d.draft_id))
    return {
        "id": sequence_id,
        "company_id": company_id,
        "contact_role": steps[0].contact_role,
        "drafts": [await _draft_json(db, d, company_id) for d in steps],
    }


@router.post("/accounts/{company_id}/sequences", status_code=201)
async def create_sequence(
    company_id: int, body: SequenceIn, request: Request, user: User = Depends(current_user)
):
    """A first email (day 1) plus follow-ups on the chosen days, each claim-checked."""
    app = request.app
    async with app.state.db() as db:
        account = await _account(db, user, company_id)
        facts = await _verified_facts(db, company_id)
        first_result = await _generate(
            app, db, user, company_id, facts, role=body.contact_role, tone=body.tone
        )
        first = await _new_draft(db, account, body.contact_role, first_result, step_day=1)
        first.sequence_id = first.draft_id
        for day in body.days:
            kind = f"{FOLLOW_UP_PREFIX}{day}"
            result = await _generate(
                app,
                db,
                user,
                company_id,
                facts,
                role=body.contact_role,
                tone=body.tone,
                kind=kind,
                prior=first,
            )
            await _new_draft(
                db,
                account,
                body.contact_role,
                result,
                kind=kind,
                sequence_id=first.sequence_id,
                step_day=day,
            )
        await db.commit()
        return await _sequence_json(db, account, first.sequence_id, company_id)


@router.get("/accounts/{company_id}/sequences")
async def list_sequences(company_id: int, request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        await db.commit()
        ids = list(
            await db.scalars(
                select(Draft.sequence_id)
                .where(Draft.account_id == account.id, Draft.sequence_id.is_not(None))
                .distinct()
                .order_by(Draft.sequence_id.desc())
            )
        )
        return [await _sequence_json(db, account, i, company_id) for i in ids]


@router.post("/accounts/{company_id}/sequences/{sequence_id}/approve")
async def approve_sequence(
    company_id: int,
    sequence_id: int,
    body: SequenceApproveIn,
    request: Request,
    user: User = Depends(current_user),
):
    """Approve every Draft of a Sequence at the version the user reviewed, or none of them."""
    now = request.app.state.deps.clock.now()
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        sequence = await _sequence_json(db, account, sequence_id, company_id)
        steps = sequence["drafts"]
        if {d["id"] for d in steps} != set(body.versions):
            raise HTTPException(
                status_code=422, detail="Name the version of every Draft in the Sequence"
            )
        approved_pks = []
        for step in steps:
            draft = await _decidable(db, account, step["id"], body.versions[step["id"]])
            await _approve(db, user, account, draft, now, f"sequence {sequence_id}")
            approved_pks.append(ApprovedDraft(company_id, draft.id))
        await _commit_decision(db)
        await request_sync(request.app, user.id, approved_pks)
        return await _sequence_json(db, account, sequence_id, company_id)


@router.post("/accounts/{company_id}/linkedin-notes", status_code=201)
async def create_linkedin_note(
    company_id: int, body: DraftIn, request: Request, user: User = Depends(current_user)
):
    """A short connection note, written from verified Facts. Copy-only: Scout never sends it."""
    app = request.app
    async with app.state.db() as db:
        account = await _account(db, user, company_id)
        facts = await _verified_facts(db, company_id)
        result = await _generate(
            app,
            db,
            user,
            company_id,
            facts,
            role=body.contact_role,
            tone=body.tone,
            kind=KIND_LINKEDIN_NOTE,
        )
        draft = await _new_draft(db, account, body.contact_role, result, kind=KIND_LINKEDIN_NOTE)
        await db.commit()
        await db.refresh(draft)
        return await _draft_json(db, draft, company_id)


class BulkItem(BaseModel):
    company_id: int
    draft_id: int
    version: int = Field(ge=1)


class BulkApproveIn(BaseModel):
    items: list[BulkItem] = Field(min_length=1, max_length=200)


@router.post("/drafts/bulk-approve")
async def bulk_approve(body: BulkApproveIn, request: Request, user: User = Depends(current_user)):
    """Approve many Drafts from the queue, one audit entry each. Only high-confidence Drafts
    (claim check passed: every claim backed by a verified Fact) are approved; the rest are
    skipped with the reason, so the user can review them one by one."""
    now = request.app.state.deps.clock.now()
    approved: list[dict] = []
    skipped: list[dict] = []
    approved_pks: list[tuple[int, int]] = []
    async with request.app.state.db() as db:
        for item in body.items:
            try:
                account = await _account(db, user, item.company_id)
                draft = await _decidable(db, account, item.draft_id, item.version)
            except HTTPException as exc:
                skipped.append({**item.model_dump(), "reason": str(exc.detail)})
                continue
            if draft.claim_check.get("status") != "passed":
                skipped.append(
                    {**item.model_dump(), "reason": "Some claims are not backed by a verified Fact"}
                )
                continue
            try:
                async with db.begin_nested():
                    await _approve(db, user, account, draft, now, "bulk approve")
                    await db.flush()
            except IntegrityError:
                skipped.append(
                    {**item.model_dump(), "reason": "This Draft was just decided; reload it"}
                )
                continue
            approved.append(await _draft_json(db, draft, item.company_id) | {"draft_id": draft.draft_id})
            approved_pks.append(ApprovedDraft(item.company_id, draft.id))
        await db.commit()
    await request_sync(request.app, user.id, approved_pks)
    return {"approved": approved, "skipped": skipped}
