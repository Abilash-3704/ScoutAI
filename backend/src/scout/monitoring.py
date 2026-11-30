"""Monitoring: the weekly re-research of watchlisted Companies and the email digest.

A refresh re-researches each watched Company with fresh fetches (ignoring the research reuse
window, like "dig deeper" does), then compares the Company's Signals with the ones each watching
user has already seen. Only Signals not seen before become alerts; alerts are emailed once, in a
digest. The scheduler (`run_due`) is driven by the injected Clock, so tests move time by hand.

Jobs take an arq-style ``ctx``: ``ctx["app"].state`` carries the sessionmaker, settings and ports."""

import html
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Column, DateTime, MetaData, String, Table, select, update
from sqlalchemy.exc import IntegrityError

from scout.accounts import Account
from scout.companies import Company, research_company
from scout.db import User
from scout.drafts import Draft
from scout.watchlists import (
    SeenSignal,
    SignalAlert,
    Watchlist,
    WatchlistItem,
    current_signals,
)

log = logging.getLogger(__name__)

SCHEDULER_JOB = "watchlist_refresh"
# Same table as the migration; a Core table is enough for the claim-by-compare-and-set below.
_scheduler_runs = Table(
    "scheduler_runs",
    MetaData(),
    Column("name", String(100), primary_key=True),
    Column("last_run_at", DateTime(timezone=True), nullable=False),
)


@dataclass
class RefreshResult:
    companies: int = 0
    failed: int = 0
    new_signals: int = 0
    digests: int = 0

    def json(self) -> dict:
        return {
            "companies": self.companies,
            "failed": self.failed,
            "new_signals": self.new_signals,
            "digests": self.digests,
        }


async def detect_new_signals(db, user_id: int, company_id: int, now) -> int:
    """Turn the Company's Signals this user has not seen yet into alerts. Returns how many."""
    seen = set(
        await db.scalars(
            select(SeenSignal.key).where(
                SeenSignal.user_id == user_id, SeenSignal.company_id == company_id
            )
        )
    )
    new = 0
    for key, signal, fact in await current_signals(db, company_id):
        if key in seen:
            continue
        seen.add(key)
        db.add(SeenSignal(user_id=user_id, company_id=company_id, key=key))
        db.add(
            SignalAlert(
                user_id=user_id,
                company_id=company_id,
                type=signal.type,
                summary=fact.value,
                occurred_on=signal.occurred_on,
                source_url=fact.source_url,
                created_at=now,
            )
        )
        new += 1
    return new


async def _watched(db, user_id: int | None) -> list[tuple[int, int]]:
    """(user_id, company_id) pairs, one per user per Company however many lists it is on."""
    query = (
        select(Watchlist.user_id, WatchlistItem.company_id)
        .join(Watchlist, Watchlist.id == WatchlistItem.watchlist_id)
        .distinct()
        .order_by(WatchlistItem.company_id, Watchlist.user_id)
    )
    if user_id is not None:
        query = query.where(Watchlist.user_id == user_id)
    return [(u, c) for u, c in (await db.execute(query)).all()]


async def refresh_watchlists(app, user_id: int | None = None) -> RefreshResult:
    """Re-research every watched Company (of one user, or of everyone) with fresh fetches and
    record the Signals each watcher has not seen. Does not send email."""
    result = RefreshResult()
    now = app.state.deps.clock.now
    async with app.state.db() as db:
        pairs = await _watched(db, user_id)
        domains = {
            c.id: c.domain
            for c in await db.scalars(select(Company).where(Company.id.in_({c for _, c in pairs})))
        }
    for company_id in dict.fromkeys(c for _, c in pairs):  # each Company once, in order
        result.companies += 1
        try:
            await research_company(app, domains[company_id], refresh=True)
        except HTTPException as exc:  # e.g. the LLM is down or not configured
            log.warning("refresh of %s failed: %s", domains[company_id], exc.detail)
            result.failed += 1
        except Exception:
            log.exception("refresh of %s failed", domains[company_id])
            result.failed += 1
    async with app.state.db() as db:
        for watcher, company_id in pairs:
            result.new_signals += await detect_new_signals(db, watcher, company_id, now())
        await db.commit()
    return result


# --- the digest --------------------------------------------------------------------------------


async def _latest_drafts(db, user_id: int, company_id: int) -> list[Draft]:
    rows = await db.scalars(
        select(Draft)
        .join(Account, Account.id == Draft.account_id)
        .where(Account.user_id == user_id, Account.company_id == company_id)
        .order_by(Draft.draft_id, Draft.version.desc())
    )
    latest: dict[int, Draft] = {}
    for draft in rows:
        latest.setdefault(draft.draft_id, draft)
    return list(latest.values())


def _render_digest(base_url: str, sections: list[dict]) -> tuple[str, str, str]:
    count = sum(len(s["alerts"]) for s in sections)
    subject = f"Scout weekly digest: {count} new signal{'s' if count != 1 else ''}"
    text = [f"{count} new signal{'s' if count != 1 else ''} on the companies you watch.", ""]
    page = [f"<p>{count} new signal{'s' if count != 1 else ''} on the companies you watch.</p>"]
    for s in sections:
        link = f"{base_url.rstrip('/')}/?company={s['company_id']}"
        text += [f"{s['name']} ({s['domain']})", f"  Account: {link}"]
        page.append(f'<h3><a href="{html.escape(link)}">{html.escape(s["name"])}</a> '
                    f"({html.escape(s['domain'])})</h3><ul>")
        for a in s["alerts"]:
            text.append(f"  - [{a.type}] {a.summary} ({a.occurred_on}) {a.source_url}")
            page.append(
                f"<li>[{html.escape(a.type)}] {html.escape(a.summary)} ({a.occurred_on}) "
                f'<a href="{html.escape(a.source_url)}">source</a></li>'
            )
        page.append("</ul>")
        for d in s["drafts"]:
            text.append(f"  Draft ({d.contact_role}): {d.subject or d.kind} {link}")
            page.append(
                f'<p>Draft ({html.escape(d.contact_role)}): '
                f'<a href="{html.escape(link)}">{html.escape(d.subject or d.kind)}</a></p>'
            )
        text.append("")
    return subject, "\n".join(text), "\n".join(page)


async def send_digests(app, user_id: int | None = None) -> int:
    """Email each user their undelivered alerts, one digest per user. The alerts are locked while
    the email goes out (`FOR UPDATE SKIP LOCKED`): a concurrent caller (a manual refresh and the
    scheduler) skips them instead of sending them twice. An alert is marked delivered only after
    its email was accepted; a failed send, or a crash, releases the lock and it is retried."""
    deps = app.state.deps
    sent = 0
    async with app.state.db() as db:
        query = select(SignalAlert.user_id).where(SignalAlert.digested_at.is_(None)).distinct()
        if user_id is not None:
            query = query.where(SignalAlert.user_id == user_id)
        for uid in (await db.scalars(query.order_by(SignalAlert.user_id))).all():
            alerts = (
                await db.scalars(
                    select(SignalAlert)
                    .where(SignalAlert.user_id == uid, SignalAlert.digested_at.is_(None))
                    .order_by(SignalAlert.company_id, SignalAlert.id)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            if not alerts:  # another sender has them (or just delivered them)
                await db.rollback()
                continue
            user = await db.get(User, uid)
            sections: list[dict] = []
            for alert in alerts:
                if not sections or sections[-1]["company_id"] != alert.company_id:
                    company = await db.get(Company, alert.company_id)
                    sections.append(
                        {
                            "company_id": company.id,
                            "domain": company.domain,
                            "name": company.name or company.domain,
                            "alerts": [],
                            "drafts": await _latest_drafts(db, uid, company.id),
                        }
                    )
                sections[-1]["alerts"].append(alert)
            subject, text, page = _render_digest(app.state.settings.public_url, sections)
            try:
                await deps.mailer.send(user.email, subject, text, page)
            except Exception:
                log.exception("digest for user %s could not be sent", uid)
                await db.rollback()  # releases the lock; the alerts stay undelivered
                continue
            now = deps.clock.now()
            for alert in alerts:
                alert.digested_at = now
            await db.commit()
            sent += 1
    return sent


async def run_watchlist_job(app, user_id: int | None = None) -> RefreshResult:
    result = await refresh_watchlists(app, user_id)
    result.digests = await send_digests(app, user_id)
    return result


# --- the scheduler -----------------------------------------------------------------------------


async def run_due(app) -> bool:
    """Run the weekly job if `watchlist_refresh_interval_hours` have passed since it last ran
    (or it never ran). Safe to call often and from several workers: one caller claims each run."""
    now = app.state.deps.clock.now()
    interval = timedelta(hours=app.state.settings.watchlist_refresh_interval_hours)
    async with app.state.db() as db:
        last = await db.scalar(
            select(_scheduler_runs.c.last_run_at).where(_scheduler_runs.c.name == SCHEDULER_JOB)
        )
        if last is None:
            try:
                await db.execute(
                    _scheduler_runs.insert().values(name=SCHEDULER_JOB, last_run_at=now)
                )
                await db.commit()
            except IntegrityError:  # another worker got there first
                await db.rollback()
                return False
        elif now - last >= interval:
            claimed = await db.execute(
                update(_scheduler_runs)
                .where(_scheduler_runs.c.name == SCHEDULER_JOB, _scheduler_runs.c.last_run_at == last)
                .values(last_run_at=now)
            )
            await db.commit()
            if claimed.rowcount != 1:
                return False
        else:
            return False
    try:
        await run_watchlist_job(app)
    except BaseException:
        await _release_claim(app, now, last)  # retry at the next tick, not a week from now
        raise
    return True


async def _release_claim(app, claimed_at, previous) -> None:
    """Undo `run_due`'s claim after a failed run, unless someone claimed a later run meanwhile."""
    async with app.state.db() as db:
        where = (
            _scheduler_runs.c.name == SCHEDULER_JOB,
            _scheduler_runs.c.last_run_at == claimed_at,
        )
        if previous is None:
            await db.execute(_scheduler_runs.delete().where(*where))
        else:
            await db.execute(update(_scheduler_runs).where(*where).values(last_run_at=previous))
        await db.commit()


async def refresh_watchlists_job(ctx: dict[str, Any], user_id: int) -> None:
    await run_watchlist_job(ctx["app"], user_id)


async def watchlist_tick(ctx: dict[str, Any]) -> None:
    """Cron entry point (every few minutes): runs the weekly job when it is due."""
    await run_due(ctx["app"])
