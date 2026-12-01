"""Settings -> Integrations: connect and disconnect a CRM (HubSpot) for the logged-in user.

Connecting is OAuth. `POST` returns the CRM's authorize URL; the CRM redirects the browser back to
`/callback` with a code and the `state` we issued. The state is sealed (Fernet) with the user's id
and expires after ten minutes, so a callback only counts for the user it was issued to. Tokens are
sealed with the same key before they reach the database. Nothing else in Scout reads this table,
so disconnecting (deleting the row) leaves every other feature untouched."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, delete, select
from sqlalchemy.orm import Mapped, mapped_column

from scout.auth import current_user
from scout.crm import CrmError
from scout.db import Base, User
from scout.vault import SecretKeyMissing, Vault

HUBSPOT = "hubspot"
STATE_MAX_AGE_SECONDS = 600


class Integration(Base):
    __tablename__ = "integrations"
    __table_args__ = (UniqueConstraint("user_id", "provider", name="uq_integrations_user_provider"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(30))
    encrypted_tokens: Mapped[str] = mapped_column(Text)
    account: Mapped[str] = mapped_column(String(255))  # shown in Settings; not secret
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


router = APIRouter(prefix="/api/v1/integrations/hubspot")


def _vault(request: Request) -> Vault:
    try:
        return Vault(request.app.state.settings.secret_key)
    except SecretKeyMissing as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _redirect_uri(request: Request) -> str:
    settings = request.app.state.settings
    return settings.hubspot_redirect_uri or (
        f"{settings.public_url.rstrip('/')}/api/v1/integrations/hubspot/callback"
    )


def _back_to_settings(request: Request, outcome: str) -> RedirectResponse:
    base = request.app.state.settings.public_url.rstrip("/")
    return RedirectResponse(f"{base}/?hubspot={outcome}", status_code=303)


@router.get("")
async def status(request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        row = await db.scalar(
            select(Integration).where(Integration.user_id == user.id, Integration.provider == HUBSPOT)
        )
    if row is None:
        return {"connected": False}
    return {"connected": True, "account": row.account, "connected_at": row.connected_at}


@router.post("")
async def start_connect(request: Request, user: User = Depends(current_user)):
    vault = _vault(request)
    state = vault.seal({"user_id": user.id, "purpose": HUBSPOT})
    try:
        url = request.app.state.deps.crm.authorize_url(state, _redirect_uri(request))
    except CrmError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"authorize_url": url}


@router.get("/callback")
async def callback(request: Request, code: str = "", state: str = ""):
    """The browser lands here after HubSpot; always answers with a redirect back to Settings."""
    try:
        user = await current_user(request)
    except HTTPException:
        return _back_to_settings(request, "failed")
    sealed = _vault(request).open(state, STATE_MAX_AGE_SECONDS) if state else None
    if not code or sealed is None or sealed != {"user_id": user.id, "purpose": HUBSPOT}:
        return _back_to_settings(request, "failed")
    try:
        tokens = await request.app.state.deps.crm.exchange_code(code, _redirect_uri(request))
    except CrmError:
        return _back_to_settings(request, "failed")
    stored = _vault(request).seal(
        {
            "access_token": tokens.access_token,
            "refresh_token": tokens.refresh_token,
            "expires_at": tokens.expires_at.isoformat(),
        }
    )
    async with request.app.state.db() as db:
        row = await db.scalar(
            select(Integration).where(Integration.user_id == user.id, Integration.provider == HUBSPOT)
        )
        if row is None:
            row = Integration(user_id=user.id, provider=HUBSPOT)
            db.add(row)
        row.encrypted_tokens = stored
        row.account = tokens.account
        row.connected_at = request.app.state.deps.clock.now()
        await db.commit()
    return _back_to_settings(request, "connected")


@router.delete("", status_code=204)
async def disconnect(request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        await db.execute(
            delete(Integration).where(Integration.user_id == user.id, Integration.provider == HUBSPOT)
        )
        await db.commit()
    return Response(status_code=204)
