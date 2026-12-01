"""The user's Accounts as one list: each Company they have an Account for, with the Account's
status and notes, the latest Match and the verified Signals. Backs the dashboard.

`list_accounts` is the one function; the REST route (and any later MCP tool) calls it. Companies
are shared research (docs/adr/0001-shared-company-research.md), so everything here is scoped by
the Account's `user_id`."""

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select

from scout.accounts import Account, AccountEvent, AccountStatus
from scout.auth import current_user
from scout.companies import Company
from scout.db import User
from scout.facts import Fact, displayable_filters
from scout.searches import Match, Search
from scout.signals import Signal

router = APIRouter(prefix="/api/v1")

SortKey = Literal["recent", "name", "score"]


async def list_accounts(
    db, user_id: int, *, status: str | None = None, q: str | None = None, sort: SortKey = "recent"
) -> list[dict]:
    query = (
        select(Account, Company)
        .join(Company, Company.id == Account.company_id)
        .where(Account.user_id == user_id)
    )
    if status:
        query = query.where(Account.status == status)
    if q and q.strip():
        pattern = f"%{q.strip().replace('%', r'\%').replace('_', r'\_')}%"
        query = query.where(
            Company.name.ilike(pattern, escape="\\")
            | Company.domain.ilike(pattern, escape="\\")
            | Account.notes.ilike(pattern, escape="\\")
        )
    pairs = (await db.execute(query)).all()
    ids = [account.id for account, _ in pairs]
    company_ids = [company.id for _, company in pairs]

    last_event = dict(
        (await db.execute(
            select(AccountEvent.account_id, func.max(AccountEvent.created_at))
            .where(AccountEvent.account_id.in_(ids))
            .group_by(AccountEvent.account_id)
        )).all()
    )

    matches: dict[int, Match] = {}
    for match in await db.scalars(
        select(Match)
        .join(Search, Search.id == Match.search_id)
        .where(
            Search.user_id == user_id,
            Match.company_id.in_(company_ids),
            Match.score.is_not(None),
        )
        .order_by(Match.created_at.desc(), Match.id.desc())
    ):
        matches.setdefault(match.company_id, match)

    signals: dict[int, list[tuple[Signal, Fact]]] = {}
    for signal, fact in (
        await db.execute(
            select(Signal, Fact)
            .join(Fact, Fact.id == Signal.fact_id)
            .where(Signal.company_id.in_(company_ids), *displayable_filters(False))
            .order_by(Signal.occurred_on.desc(), Signal.id)
        )
    ).all():
        signals.setdefault(signal.company_id, []).append((signal, fact))

    rows = []
    for account, company in pairs:
        match = matches.get(company.id)
        found = signals.get(company.id, [])
        hottest = found[0] if found else None
        stamps = [account.created_at, last_event.get(account.id), company.last_researched_at]
        rows.append(
            {
                "company_id": company.id,
                "name": company.name or company.domain,
                "domain": company.domain,
                "low_data": company.low_data,
                "status": account.status,
                "notes": account.notes,
                "latest_match": match
                and {
                    "score": match.score,
                    "fit_score": match.fit_score,
                    "timing_score": match.timing_score,
                },
                "signal_count": len(found),
                "hottest_signal": hottest
                and {
                    "type": hottest[0].type,
                    "summary": hottest[1].value,
                    "occurred_on": hottest[0].occurred_on.isoformat(),
                },
                "updated_at": max(s for s in stamps if s is not None),
            }
        )
    if sort == "name":
        rows.sort(key=lambda r: r["name"].casefold())
    elif sort == "score":
        rows.sort(key=lambda r: -(r["latest_match"] or {"score": -1})["score"])
    else:
        rows.sort(key=lambda r: r["updated_at"], reverse=True)
    return rows


@router.get("/accounts")
async def accounts_list(
    request: Request,
    status: AccountStatus | None = None,
    q: str | None = Query(default=None, max_length=200),
    sort: SortKey = "recent",
    user: User = Depends(current_user),
):
    async with request.app.state.db() as db:
        return await list_accounts(
            db, user.id, status=status.value if status else None, q=q, sort=sort
        )
