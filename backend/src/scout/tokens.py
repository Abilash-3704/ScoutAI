"""Personal API tokens: how an agent (over MCP) acts as a user.

The secret is shown once, when it is created; only its SHA-256 is stored. Tokens are random 256-bit
values, so a plain hash is enough (no password-style stretching needed). Revoking deletes the row."""

import hashlib
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, String, select
from sqlalchemy.orm import Mapped, mapped_column

from scout.auth import current_user
from scout.db import Base, User

TOKEN_PREFIX = "scout_"
DISPLAY_PREFIX_LENGTH = len(TOKEN_PREFIX) + 4


class ApiToken(Base):
    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # The first characters of the secret, so a user can tell their tokens apart.
    prefix: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def user_for_token(db, token: str, now: datetime) -> User | None:
    """The user a bearer token belongs to (recording that it was used), or None."""
    row = await db.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(token)))
    if row is None:
        return None
    row.last_used_at = now
    user = await db.get(User, row.user_id)
    await db.commit()
    return user


def _token_json(t: ApiToken) -> dict:
    return {
        "id": t.id,
        "name": t.name,
        "prefix": t.prefix,
        "created_at": t.created_at,
        "last_used_at": t.last_used_at,
    }


router = APIRouter(prefix="/api/v1/tokens")


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


@router.get("")
async def list_tokens(request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        rows = await db.scalars(
            select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.id)
        )
        return [_token_json(t) for t in rows]


@router.post("", status_code=201)
async def create_token(body: TokenIn, request: Request, user: User = Depends(current_user)):
    secret = TOKEN_PREFIX + secrets.token_urlsafe(32)
    async with request.app.state.db() as db:
        row = ApiToken(
            user_id=user.id,
            name=body.name.strip(),
            token_hash=hash_token(secret),
            prefix=secret[:DISPLAY_PREFIX_LENGTH],
            created_at=request.app.state.deps.clock.now(),
        )
        db.add(row)
        await db.commit()
        return {**_token_json(row), "token": secret}


@router.delete("/{token_id}", status_code=204)
async def revoke_token(token_id: int, request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        row = await db.get(ApiToken, token_id)
        if row is None or row.user_id != user.id:
            raise HTTPException(status_code=404, detail="Token not found")
        await db.delete(row)
        await db.commit()
