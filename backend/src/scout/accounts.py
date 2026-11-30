"""Accounts and Exclusions.

An Account is one user's relationship with one Company: status, notes, dismissal reason and an
activity history. The Company itself is shared research (docs/adr/0001-shared-company-research.md);
everything here carries a user_id, so two users see independent state for the same Company.

Exclusions keep Companies out of discovery silently: Companies the user has approved, contacted or
dismissed, plus the user's own exclusion list (Companies, domains, industries). `exclusions_for`
is the single rule Search discovery calls."""

from datetime import datetime
from enum import StrEnum

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func, select
from sqlalchemy.orm import Mapped, mapped_column

from scout.auth import current_user
from scout.companies import Company, normalize_domain
from scout.db import Base, User
from scout.facts import Fact


class AccountStatus(StrEnum):
    new = "new"
    reviewing = "reviewing"
    approved = "approved"
    contacted = "contacted"
    dismissed = "dismissed"


class DismissalReason(StrEnum):
    too_small = "too_small"
    too_large = "too_large"
    wrong_industry = "wrong_industry"
    wrong_location = "wrong_location"
    competitor = "competitor"
    existing_customer = "existing_customer"
    bad_timing = "bad_timing"
    other = "other"


class ExclusionKind(StrEnum):
    company = "company"
    domain = "domain"
    industry = "industry"


# Statuses that keep a Company out of this user's discovery results.
HIDDEN_STATUSES = (
    AccountStatus.approved.value,
    AccountStatus.contacted.value,
    AccountStatus.dismissed.value,
)
# Dismissing for these reasons also puts the domain on the exclusion list.
EXCLUDING_REASONS = (DismissalReason.competitor, DismissalReason.existing_customer)


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("user_id", "company_id", name="uq_accounts_user_company"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default="new")
    notes: Mapped[str] = mapped_column(Text, default="")
    dismissal_reason: Mapped[str | None] = mapped_column(String(30))
    dismissal_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AccountEvent(Base):
    """One entry in an Account's activity history."""

    __tablename__ = "account_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    # status_change | note_updated | dismissed
    kind: Mapped[str] = mapped_column(String(30))
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DraftDecision(Base):
    """A user's approval or rejection of one specific version of a Draft (`draft_id` groups the
    versions). A Draft with no decision is pending."""

    __tablename__ = "draft_decisions"
    __table_args__ = (UniqueConstraint(
            "account_id", "draft_id", "version", name="uq_draft_decisions_version"
        ),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    draft_id: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))  # approved | rejected
    version: Mapped[int]
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditEntry(Base):
    """Who did what to which Draft version, and when (approve, reject, mark_contacted)."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    action: Mapped[str] = mapped_column(String(30))
    draft_id: Mapped[int | None]
    version: Mapped[int | None]
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Exclusion(Base):
    __tablename__ = "exclusions"
    __table_args__ = (UniqueConstraint("user_id", "kind", "value", name="uq_exclusions_entry"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    value: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- the Exclusion rule used by discovery ------------------------------------------------------


async def exclusions_for(db, user_id: int, domains: list[str]) -> set[str]:
    """The subset of candidate `domains` this user's discovery must silently skip."""
    if not domains:
        return set()
    hidden = set(
        await db.scalars(
            select(Company.domain)
            .join(Account, Account.company_id == Company.id)
            .where(
                Account.user_id == user_id,
                Account.status.in_(HIDDEN_STATUSES),
                Company.domain.in_(domains),
            )
        )
    )
    entries = (
        await db.execute(select(Exclusion.kind, Exclusion.value).where(Exclusion.user_id == user_id))
    ).all()
    listed = {v for k, v in entries if k in ("company", "domain")}
    industries = [v.casefold() for k, v in entries if k == "industry"]
    industry_hits: set[str] = set()
    if industries:
        rows = await db.execute(
            select(Company.domain, Fact.value)
            .join(Fact, Fact.company_id == Company.id)
            .where(
                Company.domain.in_(domains),
                Fact.kind == "description",
                Fact.state == "verified",
            )
        )
        industry_hits = {
            domain for domain, text in rows if any(i in text.casefold() for i in industries)
        }
    return {
        d
        for d in domains
        if d in hidden
        or d in industry_hits
        or any(d == v or d.endswith("." + v) for v in listed)
    }


# --- Accounts API ------------------------------------------------------------------------------

router = APIRouter(prefix="/api/v1")


class AccountPatch(BaseModel):
    status: AccountStatus | None = None
    notes: str | None = Field(default=None, max_length=10000)

    @model_validator(mode="after")
    def not_dismissed_here(self):
        if self.status == AccountStatus.dismissed:
            raise ValueError("dismiss a Company with a reason through the dismiss action")
        if self.status == AccountStatus.approved:
            raise ValueError("a Company is approved by approving a Draft, not by setting a status")
        return self


class DismissIn(BaseModel):
    reason: DismissalReason
    note: str | None = Field(default=None, max_length=2000)


async def _account(db, user: User, company_id: int) -> Account:
    """The user's Account for a Company, created as `new` on first touch."""
    if await db.get(Company, company_id) is None:
        raise HTTPException(status_code=404, detail="Company not found")
    account = await db.scalar(
        select(Account).where(Account.user_id == user.id, Account.company_id == company_id)
    )
    if account is None:
        account = Account(user_id=user.id, company_id=company_id, status="new", notes="")
        db.add(account)
        await db.flush()
    return account


async def _account_json(db, account: Account) -> dict:
    events = await db.scalars(
        select(AccountEvent).where(AccountEvent.account_id == account.id).order_by(AccountEvent.id)
    )
    return {
        "company_id": account.company_id,
        "status": account.status,
        "notes": account.notes,
        "dismissal_reason": account.dismissal_reason,
        "dismissal_note": account.dismissal_note,
        "activity": [
            {
                "id": e.id,
                "kind": e.kind,
                "from_status": e.from_status,
                "to_status": e.to_status,
                "detail": e.detail,
                "created_at": e.created_at,
            }
            for e in events
        ],
    }


def _event(account, now, kind, from_status=None, to_status=None, detail=None) -> AccountEvent:
    return AccountEvent(
        account_id=account.id,
        kind=kind,
        from_status=from_status,
        to_status=to_status,
        detail=detail,
        created_at=now,
    )


def audit(db, user, account, now, action, draft_id=None, version=None, detail=None) -> None:
    db.add(
        AuditEntry(
            user_id=user.id,
            account_id=account.id,
            action=action,
            draft_id=draft_id,
            version=version,
            detail=detail,
            created_at=now,
        )
    )


async def _mark_contacted(db, user: User, account: Account, now) -> None:
    """The only way an Account becomes contacted: an explicit user action, audited with the
    approved Draft version (if any) that the user says they sent."""
    if account.status == AccountStatus.contacted:
        return
    approved = await db.scalar(
        select(DraftDecision)
        .where(DraftDecision.account_id == account.id, DraftDecision.status == "approved")
        .order_by(DraftDecision.id.desc())
    )
    if account.status == AccountStatus.dismissed:
        await _remove_dismissal_exclusion(db, user, account)
    db.add(_event(account, now, "status_change", account.status, "contacted"))
    audit(
        db, user, account, now, "mark_contacted",
        approved.draft_id if approved else None, approved.version if approved else None,
    )
    account.status = "contacted"
    account.dismissal_reason = account.dismissal_note = None


@router.post("/accounts/{company_id}/contacted")
async def mark_contacted(company_id: int, request: Request, user: User = Depends(current_user)):
    now = request.app.state.deps.clock.now()
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        await _mark_contacted(db, user, account, now)
        await db.commit()
        return await _account_json(db, account)


@router.get("/audit-log")
async def audit_log(request: Request, user: User = Depends(current_user)):
    """The user's audit entries, oldest first."""
    async with request.app.state.db() as db:
        rows = await db.execute(
            select(AuditEntry, Account.company_id)
            .join(Account, Account.id == AuditEntry.account_id)
            .where(AuditEntry.user_id == user.id)
            .order_by(AuditEntry.id)
        )
        return [
            {
                "id": e.id,
                "user_id": user.id,
                "user_email": user.email,
                "company_id": company_id,
                "action": e.action,
                "draft_id": e.draft_id,
                "version": e.version,
                "detail": e.detail,
                "created_at": e.created_at,
            }
            for e, company_id in rows
        ]


@router.get("/accounts/{company_id}")
async def get_account(company_id: int, request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        await db.commit()
        return await _account_json(db, account)


async def _remove_dismissal_exclusion(db, user: User, account: Account) -> None:
    """Undoing a dismissal removes the exclusion that dismissal created, if it created one."""
    last_dismissal = await db.scalar(
        select(func.max(AccountEvent.id)).where(
            AccountEvent.account_id == account.id, AccountEvent.kind == "dismissed"
        )
    )
    added = await db.scalar(
        select(AccountEvent).where(
            AccountEvent.account_id == account.id,
            AccountEvent.kind == "exclusion_added",
            AccountEvent.id > (last_dismissal or 0),
        )
    )
    if added is None:
        return
    entry = await db.scalar(
        select(Exclusion).where(
            Exclusion.user_id == user.id,
            Exclusion.kind == ExclusionKind.domain.value,
            Exclusion.value == added.detail,
        )
    )
    if entry is not None:
        await db.delete(entry)
    await db.delete(added)


@router.patch("/accounts/{company_id}")
async def update_account(
    company_id: int, body: AccountPatch, request: Request, user: User = Depends(current_user)
):
    now = request.app.state.deps.clock.now()
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        if body.status == AccountStatus.contacted:
            await _mark_contacted(db, user, account, now)
        elif body.status is not None and body.status != account.status:
            if account.status == AccountStatus.dismissed:
                await _remove_dismissal_exclusion(db, user, account)
            db.add(_event(account, now, "status_change", account.status, body.status.value))
            account.status = body.status.value
            account.dismissal_reason = account.dismissal_note = None
        if body.notes is not None and body.notes != account.notes:
            account.notes = body.notes
            db.add(_event(account, now, "note_updated"))
        await db.commit()
        return await _account_json(db, account)


@router.post("/accounts/{company_id}/dismiss")
async def dismiss_account(
    company_id: int, body: DismissIn, request: Request, user: User = Depends(current_user)
):
    now = request.app.state.deps.clock.now()
    async with request.app.state.db() as db:
        account = await _account(db, user, company_id)
        detail = body.reason.value + (f": {body.note}" if body.note else "")
        db.add(_event(account, now, "dismissed", account.status, "dismissed", detail))
        account.status = "dismissed"
        account.dismissal_reason = body.reason.value
        account.dismissal_note = body.note
        if body.reason in EXCLUDING_REASONS:
            company = await db.get(Company, company_id)
            _, created = await _add_exclusion(db, user, ExclusionKind.domain, company.domain)
            if created:  # remembered so that undoing the dismissal removes only this one
                db.add(_event(account, now, "exclusion_added", detail=company.domain))
        await db.commit()
        return await _account_json(db, account)


# --- Exclusion list API ------------------------------------------------------------------------


class ExclusionIn(BaseModel):
    kind: ExclusionKind
    value: str = Field(min_length=1, max_length=300)


def _exclusion_json(e: Exclusion) -> dict:
    return {"id": e.id, "kind": e.kind, "value": e.value, "created_at": e.created_at}


async def _add_exclusion(db, user: User, kind: ExclusionKind, value: str) -> tuple[Exclusion, bool]:
    existing = await db.scalar(
        select(Exclusion).where(
            Exclusion.user_id == user.id, Exclusion.kind == kind.value, Exclusion.value == value
        )
    )
    if existing is not None:
        return existing, False
    entry = Exclusion(user_id=user.id, kind=kind.value, value=value)
    db.add(entry)
    await db.flush()
    return entry, True


@router.get("/exclusions")
async def list_exclusions(request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        rows = await db.scalars(
            select(Exclusion).where(Exclusion.user_id == user.id).order_by(Exclusion.id)
        )
        return [_exclusion_json(e) for e in rows]


@router.post("/exclusions", status_code=201)
async def add_exclusion(
    body: ExclusionIn, request: Request, response: Response, user: User = Depends(current_user)
):
    value = body.value.strip()
    if body.kind != ExclusionKind.industry:
        value = normalize_domain(value)
        if value is None:
            raise HTTPException(status_code=422, detail="Enter a valid domain, such as acme.com")
    async with request.app.state.db() as db:
        entry, created = await _add_exclusion(db, user, body.kind, value)
        await db.commit()
        if not created:
            response.status_code = 200
        return _exclusion_json(entry)


@router.delete("/exclusions/{exclusion_id}", status_code=204)
async def remove_exclusion(
    exclusion_id: int, request: Request, user: User = Depends(current_user)
):
    async with request.app.state.db() as db:
        entry = await db.get(Exclusion, exclusion_id)
        if entry is None or entry.user_id != user.id:
            raise HTTPException(status_code=404, detail="Exclusion not found")
        await db.delete(entry)
        await db.commit()
