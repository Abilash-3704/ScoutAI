"""Watchlists: named lists of Companies a user monitors for new Signals.

This module is the reusable service layer (no HTTP): the REST routes in
`scout.watchlist_routes` and, later, the MCP `add_to_watchlist` tool both call it. Companies are
shared research; watchlists, alerts and the record of Signals a user has already seen belong to
one user.

A Signal the user has already seen never alerts again. Facts are rebuilt on every re-research, so
Signals are matched by a stable key (see `signal_key`), not by id."""

import hashlib
from datetime import date, datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from scout.companies import Company
from scout.db import Base
from scout.facts import Fact
from scout.known import find_known_company
from scout.signals import Signal

DEFAULT_WATCHLIST = "Watchlist"


class Watchlist(Base):
    __tablename__ = "watchlists"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_watchlists_user_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"
    __table_args__ = (UniqueConstraint("watchlist_id", "company_id", name="uq_watchlist_items"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    watchlist_id: Mapped[int] = mapped_column(ForeignKey("watchlists.id", ondelete="CASCADE"))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SeenSignal(Base):
    """A Signal this user already knows about for a Company: it never alerts."""

    __tablename__ = "seen_signals"
    __table_args__ = (UniqueConstraint("user_id", "company_id", "key", name="uq_seen_signals"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(64))  # sha256 hex of the Signal's identity


class SignalAlert(Base):
    """A new Signal on a watched Company, waiting for (or already in) a digest email."""

    __tablename__ = "signal_alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(50))
    summary: Mapped[str] = mapped_column(Text)
    occurred_on: Mapped[date]
    source_url: Mapped[str] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    digested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WatchlistError(Exception):
    """Base for errors the caller can show to the user."""


class WatchlistNotFound(WatchlistError):
    pass


class CompanyNotFound(WatchlistError):
    pass


class WatchlistNameTaken(WatchlistError):
    pass


class InvalidName(WatchlistError):
    pass


def signal_key(signal_type: str, occurred_on: date, summary: str, source_url: str) -> str:
    """What makes a Signal "the same one" across re-researches, as a fixed-size digest (summaries
    and URLs are unbounded, a unique index is not). Hiring and tech-change Signals are dated the
    day they were noticed, so the date can't identify them: hiring is one Signal per jobs page,
    tech change is identified by what was adopted. Any other Signal is its type and date: Signals
    of one type reported within days of each other are one event (see `store_signals`)."""
    if signal_type == "hiring":
        identity = f"hiring|{source_url}"
    elif signal_type == "tech_change":
        identity = f"tech_change|{summary.strip().lower()}"
    else:
        identity = f"{signal_type}|{occurred_on.isoformat()}"
    return hashlib.sha256(identity.encode()).hexdigest()


async def current_signals(db, company_id: int) -> list[tuple[str, Signal, Fact]]:
    """The verified Signals stored for a Company, with their stable keys."""
    rows = await db.execute(
        select(Signal, Fact)
        .join(Fact, Fact.id == Signal.fact_id)
        .where(Signal.company_id == company_id, Fact.state == "verified")
        .order_by(Signal.id)
    )
    return [
        (signal_key(s.type, s.occurred_on, f.value, f.source_url), s, f) for s, f in rows.all()
    ]


async def mark_signals_seen(db, user_id: int, company_id: int) -> None:
    """Record every current Signal as already seen, so none of them alerts."""
    seen = set(
        await db.scalars(
            select(SeenSignal.key).where(
                SeenSignal.user_id == user_id, SeenSignal.company_id == company_id
            )
        )
    )
    for key, _, _ in await current_signals(db, company_id):
        if key not in seen:
            seen.add(key)
            db.add(SeenSignal(user_id=user_id, company_id=company_id, key=key))


def _clean_name(name: str) -> str:
    name = (name or "").strip()
    if not name or len(name) > 100:
        raise InvalidName("A watchlist name is 1 to 100 characters")
    return name


async def get_watchlist(db, user_id: int, watchlist_id: int) -> Watchlist:
    watchlist = await db.get(Watchlist, watchlist_id)
    if watchlist is None or watchlist.user_id != user_id:
        raise WatchlistNotFound("Watchlist not found")
    return watchlist


async def create_watchlist(db, user_id: int, name: str) -> Watchlist:
    name = _clean_name(name)
    if await db.scalar(
        select(Watchlist.id).where(Watchlist.user_id == user_id, Watchlist.name == name)
    ):
        raise WatchlistNameTaken("You already have a watchlist with that name")
    watchlist = Watchlist(user_id=user_id, name=name)
    db.add(watchlist)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise WatchlistNameTaken("You already have a watchlist with that name")
    return watchlist


async def rename_watchlist(db, user_id: int, watchlist_id: int, name: str) -> Watchlist:
    watchlist = await get_watchlist(db, user_id, watchlist_id)
    name = _clean_name(name)
    taken = await db.scalar(
        select(Watchlist.id).where(
            Watchlist.user_id == user_id, Watchlist.name == name, Watchlist.id != watchlist.id
        )
    )
    if taken:
        raise WatchlistNameTaken("You already have a watchlist with that name")
    watchlist.name = name
    return watchlist


async def delete_watchlist(db, user_id: int, watchlist_id: int) -> None:
    await db.delete(await get_watchlist(db, user_id, watchlist_id))


async def list_watchlists(db, user_id: int) -> list[dict]:
    """The user's watchlists, each with its Companies."""
    lists = (
        await db.scalars(select(Watchlist).where(Watchlist.user_id == user_id).order_by(Watchlist.id))
    ).all()
    rows = await db.execute(
        select(WatchlistItem, Company)
        .join(Company, Company.id == WatchlistItem.company_id)
        .where(WatchlistItem.watchlist_id.in_([w.id for w in lists]))
        .order_by(WatchlistItem.id)
    )
    items: dict[int, list[dict]] = {w.id: [] for w in lists}
    for item, company in rows.all():
        items[item.watchlist_id].append(
            {"company_id": company.id, "domain": company.domain, "name": company.name}
        )
    return [watchlist_json(w, items[w.id]) for w in lists]


def watchlist_json(watchlist: Watchlist, items: list[dict] | None = None) -> dict:
    return {"id": watchlist.id, "name": watchlist.name, "items": items or []}


async def find_company(
    db, user_id: int, *, company_id: int | None = None, domain: str | None = None
) -> Company:
    """A Company the user knows (see `scout.known`), by id or domain."""
    ref = company_id if company_id is not None else domain
    company = None if ref is None else await find_known_company(db, user_id, ref)
    if company is None:
        raise CompanyNotFound("Company not found. Research it first, then add it to a watchlist")
    return company


async def add_company(
    db,
    user_id: int,
    now: datetime,
    *,
    watchlist_id: int | None = None,
    company_id: int | None = None,
    domain: str | None = None,
) -> tuple[WatchlistItem, bool]:
    """Put a researched Company on a watchlist (the user's default one when `watchlist_id` is
    None). Returns the item and whether it was newly added. The Company's Signals as of now
    count as seen: only Signals that appear later alert."""
    company = await find_company(db, user_id, company_id=company_id, domain=domain)
    if watchlist_id is None:
        watchlist = await db.scalar(
            select(Watchlist).where(Watchlist.user_id == user_id, Watchlist.name == DEFAULT_WATCHLIST)
        ) or await create_watchlist(db, user_id, DEFAULT_WATCHLIST)
    else:
        watchlist = await get_watchlist(db, user_id, watchlist_id)
    item = await db.scalar(
        select(WatchlistItem).where(
            WatchlistItem.watchlist_id == watchlist.id, WatchlistItem.company_id == company.id
        )
    )
    if item is not None:
        return item, False
    item = WatchlistItem(watchlist_id=watchlist.id, company_id=company.id, added_at=now)
    db.add(item)
    await mark_signals_seen(db, user_id, company.id)
    await db.flush()
    return item, True


async def remove_company(db, user_id: int, watchlist_id: int, company_id: int) -> None:
    watchlist = await get_watchlist(db, user_id, watchlist_id)
    item = await db.scalar(
        select(WatchlistItem).where(
            WatchlistItem.watchlist_id == watchlist.id, WatchlistItem.company_id == company_id
        )
    )
    if item is None:
        raise CompanyNotFound("That Company is not on this watchlist")
    await db.delete(item)
