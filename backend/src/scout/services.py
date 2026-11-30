"""The application service layer for one user: what an agent (MCP) can ask Scout to do.

`UserServices` is built per request around the authenticated user and calls the same domain code
as the REST API, in-process. Every method is scoped to that user. A problem the caller can fix
raises `ServiceError` with a message that says how (MCP shows it to the agent verbatim).

Writes are deliberately narrow: a pending Draft, a watchlist item, and a CSV export. There is no
method here to approve a Draft, mark an Account contacted or sync to a CRM; Approval stays in the
app, and a test pins this public surface.

"Known" Companies are those this user has met: they have an Account for it, or one of their
Searches matched it. Companies are shared research, so anything else stays invisible."""

from dataclasses import dataclass
from datetime import date

from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from scout import watchlists
from scout.accounts import Account, AccountStatus, _account, _account_json
from scout.companies import Company, _company_json
from scout.config import Settings
from scout.db import SellerProfile, User
from scout.drafts import TONES, _draft_json, _new_draft, accounts_csv, write_checked_email
from scout.facts import Fact, displayable_filters
from scout.known import find_known_company, known_company_ids
from scout.llm import LlmError, LlmNotConfigured
from scout.ports import Clock
from scout.searches import Match, Search, latest_match_json
from scout.signals import SIGNAL_TYPES, signals_json

MAX_LIMIT = 100
RECENT_SEARCHES_SHOWN = 5


class ServiceError(Exception):
    """A request the caller can correct; the message says how."""


@dataclass
class UserServices:
    db: async_sessionmaker[AsyncSession]
    settings: Settings
    clock: Clock
    user: User
    app: FastAPI | None = None  # the drafting service reads its LLM client and settings

    # --- shared helpers (write services reuse these) ---------------------------------------

    def _known_company_ids(self):
        return known_company_ids(self.user.id)

    async def _recent_searches_hint(self, db) -> str:
        rows = (
            await db.scalars(
                select(Search)
                .where(Search.user_id == self.user.id)
                .order_by(Search.id.desc())
                .limit(RECENT_SEARCHES_SHOWN)
            )
        ).all()
        if not rows:
            return "You have no Searches yet; start one in the Scout app."
        listing = "; ".join(f"#{s.id} \"{s.query[:60]}\"" for s in rows)
        return f"Your most recent Searches: {listing}."

    async def _find_company(self, db, company: str) -> Company:
        """Resolve a company id or domain to a Company this user knows (see `scout.known`)."""
        row = await find_known_company(db, self.user.id, company)
        if row is None:
            raise ServiceError(
                f"No Account found for '{company.strip()}'. Use search_accounts to list the "
                "user's Accounts and pass a company_id or domain from its results."
            )
        return row

    # --- read services ---------------------------------------------------------------------

    async def search_accounts(
        self,
        query: str | None = None,
        status: str | None = None,
        search_id: int | None = None,
        limit: int = 20,
    ) -> list[dict]:
        limit = max(1, min(limit, MAX_LIMIT))
        return (await self._accounts(query, status, search_id))[:limit]

    async def _accounts(
        self, query: str | None, status: str | None, search_id: int | None
    ) -> list[dict]:
        if status is not None and status not in {s.value for s in AccountStatus}:
            allowed = ", ".join(s.value for s in AccountStatus)
            raise ServiceError(f"Unknown status '{status}'. Use one of: {allowed}.")
        async with self.db() as db:
            if search_id is not None:
                search = await db.get(Search, search_id)
                if search is None or search.user_id != self.user.id:
                    hint = await self._recent_searches_hint(db)
                    raise ServiceError(f"Search #{search_id} was not found. {hint}")
                ids = select(Match.company_id).where(Match.search_id == search_id)
            else:
                ids = self._known_company_ids()
            companies = (
                await db.scalars(select(Company).where(Company.id.in_(ids)).order_by(Company.id))
            ).all()
            accounts = {
                a.company_id: a
                for a in await db.scalars(select(Account).where(Account.user_id == self.user.id))
            }
            needle = query.strip().lower() if query else None
            found = []
            for company in companies:
                account = accounts.get(company.id)
                account_status = account.status if account else "new"
                if status is not None and account_status != status:
                    continue
                if needle and needle not in company.domain and needle not in (
                    company.name or ""
                ).lower():
                    continue
                match = await latest_match_json(db, company.id, self.user.id)
                found.append(
                    {
                        "company_id": company.id,
                        "domain": company.domain,
                        "name": company.name,
                        "status": account_status,
                        "score": match["score"] if match else None,
                        "fit_score": match["fit_score"] if match else None,
                        "timing_score": match["timing_score"] if match else None,
                        "explanation": match["explanation"] if match else None,
                    }
                )
            # Best match first; Companies without a score go last.
            found.sort(key=lambda a: (a["score"] is None, -(a["score"] or 0), a["company_id"]))
            return found

    async def get_account(self, company: str) -> dict:
        """One Account with the Company's verified Facts and Signals. Never creates the Account."""
        async with self.db() as db:
            row = await self._find_company(db, company)
            detail = await _company_json(
                db, row, False, self.clock, self.settings, self.user
            )
            detail.pop("pages")
            detail["company_id"] = detail.pop("id")
            account = await db.scalar(
                select(Account).where(
                    Account.user_id == self.user.id, Account.company_id == row.id
                )
            )
            if account is not None:
                detail.update(await _account_json(db, account))
            else:
                detail.update(
                    status="new", notes="", dismissal_reason=None, dismissal_note=None, activity=[]
                )
            return detail

    async def list_signals(
        self,
        company: str | None = None,
        signal_type: str | None = None,
        limit: int = 50,
        types: list[str] | None = None,
        since: str | None = None,
    ) -> list[dict]:
        """Verified Signals, newest first. `signal_type` (one) and `types` (several) combine;
        `since` is an ISO date (YYYY-MM-DD): only Signals that happened on or after it."""
        wanted = ([signal_type] if signal_type else []) + list(types or [])
        unknown = [t for t in wanted if t not in SIGNAL_TYPES]
        if unknown:
            raise ServiceError(
                f"Unknown signal type '{unknown[0]}'. Use any of: {', '.join(SIGNAL_TYPES)}."
            )
        since_date = None
        if since:
            try:
                since_date = date.fromisoformat(since.strip())
            except ValueError:
                raise ServiceError(
                    f"since must be a date like 2026-01-31 (YYYY-MM-DD), not '{since}'."
                ) from None
        limit = max(1, min(limit, MAX_LIMIT))
        async with self.db() as db:
            if company is not None:
                companies = [await self._find_company(db, company)]
            else:
                companies = (
                    await db.scalars(
                        select(Company)
                        .where(Company.id.in_(self._known_company_ids()))
                        .order_by(Company.id)
                    )
                ).all()
            out = []
            for row in companies:
                for signal in await signals_json(
                    db, row, False, self.clock.now(), self.settings
                ):
                    if wanted and signal["type"] not in wanted:
                        continue
                    if since_date and date.fromisoformat(signal["occurred_on"]) < since_date:
                        continue
                    out.append({"company_id": row.id, "domain": row.domain, **signal})
            out.sort(key=lambda s: s["occurred_on"], reverse=True)
            return out[:limit]

    # --- write services (the only writes MCP gets) -----------------------------------------

    async def draft_email(self, company: str, contact_role: str, tone: str | None = None) -> dict:
        """Write a first email from the Company's verified Facts, claim-check it and save it as a
        pending Draft in the app's Drafts queue. Approving it is the user's job, in the app."""
        role = contact_role.strip()
        if not role:
            raise ServiceError(
                "contact_role is required, e.g. 'CFO' or 'Head of People'. get_account lists "
                "suggested contact roles."
            )
        if tone is not None and tone not in TONES:
            raise ServiceError(f"Unknown tone '{tone}'. Use one of: {', '.join(TONES)}, or omit it.")
        async with self.db() as db:
            row = await self._find_company(db, company)
            facts = list(
                await db.scalars(
                    select(Fact)
                    .where(Fact.company_id == row.id, *displayable_filters(False))
                    .order_by(Fact.id)
                )
            )
            if not facts:
                raise ServiceError(
                    f"{row.domain} has no verified Facts yet, so there is nothing to write from. "
                    "Research it in the Scout app first."
                )
            account = await _account(db, self.user, row.id)
            profile = await db.get(SellerProfile, self.user.id)
            try:
                result = await write_checked_email(
                    self.app,
                    company_name=row.name or row.domain,
                    role=role,
                    profile=profile,
                    facts=facts,
                    tone=tone,
                )
            except LlmNotConfigured as e:
                raise ServiceError(f"Drafting is unavailable: {e}") from None
            except LlmError as e:
                raise ServiceError(f"{e}. Nothing was saved; try again.") from None
            draft = await _new_draft(db, account, role, result)
            await db.commit()
            await db.refresh(draft)
            return await _draft_json(db, draft, row.id)

    async def add_to_watchlist(self, company: str, watchlist_id: int | None = None) -> dict:
        """Put a Company the user knows (one of their Accounts, or found by their Searches) on a
        watchlist (the default one when none is given)."""
        async with self.db() as db:
            row = await self._find_company(db, company)
            try:
                item, added = await watchlists.add_company(
                    db, self.user.id, self.clock.now(), watchlist_id=watchlist_id, company_id=row.id
                )
            except watchlists.WatchlistNotFound:
                lists = await watchlists.list_watchlists(db, self.user.id)
                known = "; ".join(f'#{w["id"]} "{w["name"]}"' for w in lists)
                hint = (
                    f"Your watchlists: {known}."
                    if known
                    else "You have none; omit watchlist_id to use the default watchlist."
                )
                raise ServiceError(f"Watchlist #{watchlist_id} was not found. {hint}") from None
            except watchlists.WatchlistError as e:
                raise ServiceError(str(e)) from None
            await db.commit()
            return {
                "watchlist_id": item.watchlist_id,
                "company_id": row.id,
                "domain": row.domain,
                "added": added,
            }

    async def export_accounts(
        self, query: str | None = None, status: str | None = None, search_id: int | None = None
    ) -> str:
        """CSV text of the user's Accounts (the app's export columns; approved Drafts only)."""
        accounts = await self._accounts(query, status, search_id)
        async with self.db() as db:
            by_id = {
                c.id: c
                for c in await db.scalars(
                    select(Company).where(Company.id.in_([a["company_id"] for a in accounts]))
                )
            }
            return await accounts_csv(
                db, self.user.id, [(by_id[a["company_id"]], a["score"]) for a in accounts]
            )
