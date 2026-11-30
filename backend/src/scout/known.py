"""Which Companies a user may see. Companies are shared research (docs/adr/0001), so a user only
"knows" a Company they have met: they have an Account for it (researching one yourself creates
it), or one of their Searches matched it. One rule for the REST API and for MCP."""

from sqlalchemy import select

from scout.accounts import Account
from scout.companies import Company, normalize_domain
from scout.searches import Match, Search


def known_company_ids(user_id: int):
    met = select(Account.company_id).where(Account.user_id == user_id)
    matched = (
        select(Match.company_id)
        .join(Search, Search.id == Match.search_id)
        .where(Search.user_id == user_id)
    )
    return met.union(matched)


async def find_known_company(db, user_id: int, ref: str | int) -> Company | None:
    """The Company for a company id or a domain, or None if there is none the user knows."""
    text = str(ref).strip()
    if text.isdigit():
        condition = Company.id == int(text)
    else:
        domain = normalize_domain(text)
        if domain is None:
            return None
        condition = Company.domain == domain
    return await db.scalar(
        select(Company).where(condition, Company.id.in_(known_company_ids(user_id)))
    )
