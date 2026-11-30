"""REST routes for watchlists (PRD section 10). The logic lives in `scout.watchlists`."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, model_validator

from scout import watchlists as service
from scout.auth import current_user
from scout.db import User

router = APIRouter(prefix="/api/v1/watchlists")

_STATUS = {
    service.WatchlistNotFound: 404,
    service.CompanyNotFound: 404,
    service.WatchlistNameTaken: 409,
    service.InvalidName: 422,
}


def _http(exc: service.WatchlistError) -> HTTPException:
    return HTTPException(status_code=_STATUS[type(exc)], detail=str(exc))


class WatchlistIn(BaseModel):
    name: str


class ItemIn(BaseModel):
    company_id: int | None = None
    domain: str | None = None

    @model_validator(mode="after")
    def _one_of(self):
        if self.company_id is None and not (self.domain or "").strip():
            raise ValueError("Give a company_id or a domain")
        return self


@router.post("/refresh", status_code=202)
async def refresh_now(request: Request, user: User = Depends(current_user)):
    """Re-research this user's watched Companies now and email the digest, without waiting for
    the weekly schedule."""
    await request.app.state.deps.queue.enqueue("refresh_watchlists_job", user.id)
    return {"queued": True}


@router.get("")
async def list_watchlists(request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        return await service.list_watchlists(db, user.id)


@router.post("", status_code=201)
async def create_watchlist(body: WatchlistIn, request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        try:
            watchlist = await service.create_watchlist(db, user.id, body.name)
        except service.WatchlistError as exc:
            raise _http(exc)
        await db.commit()
        return service.watchlist_json(watchlist)


@router.patch("/{watchlist_id}")
async def rename_watchlist(
    watchlist_id: int, body: WatchlistIn, request: Request, user: User = Depends(current_user)
):
    async with request.app.state.db() as db:
        try:
            watchlist = await service.rename_watchlist(db, user.id, watchlist_id, body.name)
        except service.WatchlistError as exc:
            raise _http(exc)
        await db.commit()
        return service.watchlist_json(watchlist)


@router.delete("/{watchlist_id}", status_code=204)
async def delete_watchlist(watchlist_id: int, request: Request, user: User = Depends(current_user)):
    async with request.app.state.db() as db:
        try:
            await service.delete_watchlist(db, user.id, watchlist_id)
        except service.WatchlistError as exc:
            raise _http(exc)
        await db.commit()
    return Response(status_code=204)


@router.post("/{watchlist_id}/items", status_code=201)
async def add_item(
    watchlist_id: int,
    body: ItemIn,
    request: Request,
    response: Response,
    user: User = Depends(current_user),
):
    async with request.app.state.db() as db:
        try:
            item, added = await service.add_company(
                db,
                user.id,
                request.app.state.deps.clock.now(),
                watchlist_id=watchlist_id,
                company_id=body.company_id,
                domain=body.domain,
            )
        except service.WatchlistError as exc:
            raise _http(exc)
        await db.commit()
        response.status_code = 201 if added else 200
        return {"watchlist_id": item.watchlist_id, "company_id": item.company_id}


@router.delete("/{watchlist_id}/items/{company_id}", status_code=204)
async def remove_item(
    watchlist_id: int, company_id: int, request: Request, user: User = Depends(current_user)
):
    async with request.app.state.db() as db:
        try:
            await service.remove_company(db, user.id, watchlist_id, company_id)
        except service.WatchlistError as exc:
            raise _http(exc)
        await db.commit()
    return Response(status_code=204)
