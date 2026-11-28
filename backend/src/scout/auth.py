"""User sign-up, login and server-side sessions. Routes live in `router`; protected endpoints depend on
`current_user`, which returns 401 when there is no valid session."""

import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from scout.db import Session, User

COOKIE = "scout_session"
_hasher = PasswordHasher()
# Verified against when the email is unknown, so login timing doesn't reveal which emails exist.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(min_length=8, max_length=256)
    remember_me: bool = False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _user_json(user: User) -> dict:
    return {"id": user.id, "email": user.email}


async def _start_session(request: Request, response: Response, db, user: User, remember: bool):
    s = request.app.state.settings
    now = request.app.state.deps.clock.now()
    lifetime = timedelta(days=s.remember_me_days) if remember else timedelta(hours=s.session_hours)
    token = secrets.token_urlsafe(32)
    db.add(
        Session(
            token_hash=_token_hash(token),
            user_id=user.id,
            remember_me=remember,
            created_at=now,
            expires_at=now + lifetime,
        )
    )
    await db.commit()
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=s.cookie_secure,
        path="/",
        # No max-age for non-remembered sessions: the cookie ends with the browser session.
        max_age=int(lifetime.total_seconds()) if remember else None,
    )


async def current_user(request: Request) -> User:
    token = request.cookies.get(COOKIE)
    if token:
        now = request.app.state.deps.clock.now()
        async with request.app.state.db() as db:
            row = await db.get(Session, _token_hash(token))
            if row is not None and row.expires_at > now:
                user = await db.get(User, row.user_id)
                if user is not None:
                    return user
    raise HTTPException(status_code=401, detail="Not authenticated")


router = APIRouter(prefix="/api/v1/auth")


@router.post("/signup", status_code=201)
async def signup(body: Credentials, request: Request, response: Response):
    async with request.app.state.db() as db:
        user = User(email=body.email.strip().lower(), password_hash=_hasher.hash(body.password))
        db.add(user)
        try:
            await db.commit()
        except IntegrityError:
            raise HTTPException(status_code=409, detail="That email is already registered")
        await _start_session(request, response, db, user, body.remember_me)
        return _user_json(user)


@router.post("/login")
async def login(body: Credentials, request: Request, response: Response):
    async with request.app.state.db() as db:
        user = await db.scalar(select(User).where(User.email == body.email.strip().lower()))
        stored = user.password_hash if user else _DUMMY_HASH
        try:
            _hasher.verify(stored, body.password)
            valid = user is not None
        except VerificationError:
            valid = False
        if not valid:
            raise HTTPException(status_code=401, detail="Invalid email or password")
        await _start_session(request, response, db, user, body.remember_me)
        return _user_json(user)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        async with request.app.state.db() as db:
            await db.execute(delete(Session).where(Session.token_hash == _token_hash(token)))
            await db.commit()
    response.delete_cookie(COOKIE, path="/")


@router.get("/session")
async def session(user: User = Depends(current_user)):
    return _user_json(user)
