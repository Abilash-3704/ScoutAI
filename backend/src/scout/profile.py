"""The seller profile: what the user sells, who it helps, benefits and proof points.
One row per user, always read and written through the logged-in user."""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from scout.auth import current_user
from scout.db import SellerProfile, User

router = APIRouter(prefix="/api/v1/profile")

_FIELDS = ("what_you_sell", "who_it_helps", "key_benefits", "proof_points")


class ProfileIn(BaseModel):
    what_you_sell: str = Field("", max_length=5000)
    who_it_helps: str = Field("", max_length=5000)
    key_benefits: str = Field("", max_length=5000)
    proof_points: str = Field("", max_length=5000)


def _json(row: SellerProfile | None) -> dict:
    return {f: (getattr(row, f) if row else "") for f in _FIELDS}


@router.get("")
async def get_profile(request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        row = await db.scalar(select(SellerProfile).where(SellerProfile.user_id == user.id))
        return _json(row)


@router.put("")
async def put_profile(body: ProfileIn, request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        row = await db.get(SellerProfile, user.id)
        if row is None:
            row = SellerProfile(user_id=user.id)
            db.add(row)
        for field, value in body.model_dump().items():
            setattr(row, field, value)
        await db.commit()
        return _json(row)
