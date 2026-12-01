"""Sending Approvals to a connected CRM, and reading the CRM's Companies for discovery.

Approval is recorded first and always wins. If the user has HubSpot connected, each approved Draft
version then gets one `CrmSync` row and a background job that finds-or-creates the Company by
normalized domain and adds one note (the Draft, its suggested contact role and its sources). The
row remembers the CRM ids it already got, so a retry after a partial failure resumes instead of
repeating, and a synced row is never sent again. Failures are kept on the row (visible in
Settings -> Integrations, retryable) and never raise into the Approval. Mapping decisions:
docs/adr/0004-hubspot-mapping.md. Users without a connection are not touched at all."""

import logging
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, NamedTuple

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, select, update
from sqlalchemy.orm import Mapped, mapped_column

from scout.auth import current_user
from scout.companies import Company, normalize_domain
from scout.crm import CrmError
from scout.db import Base, User
from scout.facts import Fact
from scout.integrations import HUBSPOT, Integration, StoredTokens, hubspot_integration
from scout.vault import SecretKeyMissing, Vault

log = logging.getLogger(__name__)



class SyncStatus(StrEnum):
    PENDING = "pending"  # queued, not yet attempted
    RUNNING = "running"  # a worker (or a retry) is sending it right now
    SYNCED = "synced"
    FAILED = "failed"


REFRESH_MARGIN = timedelta(minutes=2)
STALE_RUNNING = timedelta(minutes=10)  # a RUNNING row this old belongs to a worker that died
JOB = "sync_to_crm"


class ApprovedDraft(NamedTuple):
    company_id: int
    draft_pk: int  # drafts.id of the approved version


class CrmSync(Base):
    __tablename__ = "crm_syncs"
    __table_args__ = (UniqueConstraint("user_id", "provider", "draft_pk", name="uq_crm_syncs_draft"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    draft_pk: Mapped[int] = mapped_column(ForeignKey("drafts.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(30), default=HUBSPOT)
    status: Mapped[str] = mapped_column(String(20), default=SyncStatus.PENDING)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    crm_company_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    crm_note_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


async def _access_token(app, db, integration: Integration) -> str:
    """A usable access token, refreshing (and storing the new tokens) when it is about to expire."""
    vault = Vault(app.state.settings.secret_key)
    tokens = StoredTokens.open(vault, integration.encrypted_tokens)
    if tokens is None:
        raise CrmError("The stored HubSpot connection cannot be read. Reconnect HubSpot.")
    now = app.state.deps.clock.now()
    if tokens.expires_at - REFRESH_MARGIN <= now:
        tokens = StoredTokens.from_crm(await app.state.deps.crm.refresh_tokens(tokens.refresh_token))
        integration.encrypted_tokens = tokens.seal(vault)
        await db.commit()
    return tokens.access_token


async def forget_crm_ids(db, user_id: int) -> None:
    """Called when the user's HubSpot connection ends or moves to another portal: ids a
    half-done sync got from the old one are meaningless to the new one. Synced rows keep theirs."""
    await db.execute(
        update(CrmSync)
        .where(CrmSync.user_id == user_id, CrmSync.status != SyncStatus.SYNCED)
        .values(crm_company_id=None, crm_note_id=None)
    )


async def request_sync(app, user_id: int, approved: list[ApprovedDraft]) -> None:
    """Called after Approval is committed, with each approved version.
    Does nothing unless the user has HubSpot connected. Never raises."""
    try:
        async with app.state.db() as db:
            if await hubspot_integration(db, user_id) is None:
                return
            now = app.state.deps.clock.now()
            sync_ids = []
            for company_id, draft_pk in approved:
                row = await db.scalar(
                    select(CrmSync).where(
                        CrmSync.user_id == user_id,
                        CrmSync.provider == HUBSPOT,
                        CrmSync.draft_pk == draft_pk,
                    )
                )
                if row is None:
                    row = CrmSync(
                        user_id=user_id, company_id=company_id, draft_pk=draft_pk, updated_at=now
                    )
                    db.add(row)
                    await db.flush()
                sync_ids.append(row.id)
            await db.commit()
        for sync_id in sync_ids:
            await app.state.deps.queue.enqueue(JOB, sync_id)
    except Exception:
        log.exception("could not queue the CRM sync for user %s", user_id)


async def _note_text(db, draft) -> str:
    facts = (
        list(await db.scalars(select(Fact).where(Fact.id.in_(draft.fact_ids)).order_by(Fact.id)))
        if draft.fact_ids
        else []
    )
    sources = list(dict.fromkeys(f.source_url for f in facts))
    lines = [
        f"Scout outreach approved. Suggested contact role: {draft.contact_role}",
        "",
        f"Subject: {draft.subject}",
        "",
        draft.body,
    ]
    if sources:
        lines += ["", "Sources:", *(f"- {url}" for url in sources)]
    return "\n".join(lines)


async def _claim(app, db, sync_id: int) -> CrmSync | SyncStatus | None:
    """Take the row for this worker: lock it, and mark it RUNNING so a queued job and a retry
    cannot both send it. Returns the row, or the status that made us leave it alone (SYNCED, or
    RUNNING by someone else), or None if it does not exist."""
    sync = await db.scalar(select(CrmSync).where(CrmSync.id == sync_id).with_for_update())
    if sync is None:
        return None
    now = app.state.deps.clock.now()
    if sync.status == SyncStatus.SYNCED:
        return SyncStatus.SYNCED
    if sync.status == SyncStatus.RUNNING and now - sync.updated_at < STALE_RUNNING:
        return SyncStatus.RUNNING
    sync.status, sync.attempts, sync.updated_at = SyncStatus.RUNNING, sync.attempts + 1, now
    await db.commit()  # releases the lock; RUNNING keeps the others away
    return sync


async def _run(app, sync_id: int) -> SyncStatus | None:
    """Send one row. Returns None if it ran (see the row for the outcome), else the status that
    made it skip the row (see `_claim`)."""
    from scout.drafts import Draft  # drafts imports this module

    crm = app.state.deps.crm
    async with app.state.db() as db:
        sync = await _claim(app, db, sync_id)
        if not isinstance(sync, CrmSync):
            return sync
        try:
            integration = await hubspot_integration(db, sync.user_id)
            if integration is None:
                raise CrmError("HubSpot is not connected. Connect it in Settings, then retry.")
            token = await _access_token(app, db, integration)
            company = await db.get(Company, sync.company_id)
            if sync.crm_company_id is None:
                sync.crm_company_id = await crm.find_or_create_company(
                    token, company.domain, company.name
                )
                await db.commit()
            if sync.crm_note_id is None:
                draft = await db.get(Draft, sync.draft_pk)
                sync.crm_note_id = await crm.add_note(
                    token, sync.crm_company_id, await _note_text(db, draft)
                )
                await db.commit()  # a crash after this must not add the note a second time
            sync.status, sync.error = SyncStatus.SYNCED, None
        except (CrmError, SecretKeyMissing) as exc:
            sync.status, sync.error = SyncStatus.FAILED, str(exc)
        except Exception:
            log.exception("CRM sync %s crashed", sync_id)
            sync.status, sync.error = SyncStatus.FAILED, "Something went wrong sending this to HubSpot."
        sync.updated_at = app.state.deps.clock.now()
        await db.commit()
    return None


async def sync_to_crm(ctx: dict[str, Any], sync_id: int) -> None:
    """The job. Whatever goes wrong ends as a `failed` row, never as an error in a worker."""
    try:
        await _run(ctx["app"], sync_id)
    except Exception:
        log.exception("CRM sync %s could not be recorded", sync_id)


async def crm_domains(app, user_id: int) -> set[str]:
    """Normalized domains of the user's CRM Companies, to keep out of discovery. Empty when the
    user has no connection or the CRM cannot be read right now (discovery must not fail for it)."""
    try:
        async with app.state.db() as db:
            integration = await hubspot_integration(db, user_id)
            if integration is None:
                return set()
            token = await _access_token(app, db, integration)
        found = await app.state.deps.crm.company_domains(token)
        return {d for raw in found if (d := normalize_domain(raw))}
    except Exception:
        log.exception("could not read the CRM's Companies for user %s", user_id)
        return set()


# --- visibility and retry ----------------------------------------------------------------------

router = APIRouter(prefix="/api/v1/integrations/hubspot/syncs")


def _json(sync: CrmSync, company: Company) -> dict:
    return {
        "id": sync.id,
        "company_id": company.id,
        "company": company.name or company.domain,
        "domain": company.domain,
        "status": sync.status,
        "error": sync.error,
        "attempts": sync.attempts,
        "updated_at": sync.updated_at,
    }


@router.get("")
async def list_syncs(request: Request, status: SyncStatus | None = None, user: User = Depends(current_user)):
    """The user's syncs, newest first; `status=failed` is the list that needs attention."""
    query = (
        select(CrmSync, Company)
        .join(Company, Company.id == CrmSync.company_id)
        .where(CrmSync.user_id == user.id)
        .order_by(CrmSync.updated_at.desc(), CrmSync.id.desc())
    )
    if status is not None:
        query = query.where(CrmSync.status == status)
    async with request.app.state.db() as db:
        return [_json(s, c) for s, c in (await db.execute(query)).all()]


@router.post("/{sync_id}/retry")
async def retry_sync(sync_id: int, request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        sync = await db.get(CrmSync, sync_id)
        if sync is None or sync.user_id != user.id:
            raise HTTPException(status_code=404, detail="That sync does not exist")
    if await _run(request.app, sync_id) == SyncStatus.RUNNING:
        raise HTTPException(status_code=409, detail="This is being sent right now. Check back shortly.")
    async with request.app.state.db() as db:
        sync = await db.get(CrmSync, sync_id)
        return _json(sync, await db.get(Company, sync.company_id))
