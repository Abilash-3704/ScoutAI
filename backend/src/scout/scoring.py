"""Match scoring (formula: docs/adr/0002-match-scoring-formula.md).

Pure rules over a Company's verified Facts and Signals and an ICP's filters and weights. The
caller stores the result on the Match; scores never live on Company or Account."""

import re
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select

from scout.config import Settings
from scout.facts import Fact
from scout.signals import signals_json

STRENGTH_POINTS = {"strong": 1.0, "moderate": 0.6, "weak": 0.3}
RECENCY_POINTS = {"recent": 1.0, "stale": 0.25}
OTHER_SIGNALS_SHARE = 0.3
NEUTRAL_FIT = 50
DEFAULT_WEIGHTS = (60, 40)
PROFILE_KINDS = ("location", "description", "products", "target_customers", "size_estimate", "stage")
SIGNAL_LABELS = {
    "funding": "funding",
    "hiring": "hiring",
    "launch": "launch",
    "leadership_change": "leadership change",
    "expansion": "expansion",
    "partnership": "partnership",
    "tech_change": "tech change",
    "award_event": "award or event",
}


@dataclass
class Scored:
    fit: int
    timing: int
    overall: int
    explanation: str
    breakdown: dict = field(default_factory=dict)


def _contains(haystack: str, needle: str) -> bool:
    return needle.strip().lower() in haystack.lower()


def _numbers(text: str) -> list[int]:
    return [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text)]


def _size_matches(wanted: str, actual: str) -> bool:
    want, have = _numbers(wanted), _numbers(actual)
    if want and have:
        return min(want) <= max(have) and min(have) <= max(want)
    return _contains(actual, wanted)


def _fit(filters: dict, facts: dict[str, str], tech: list[str]) -> tuple[int, list[dict]]:
    """One entry per filter the ICP sets, equally weighted."""
    rules: list[dict] = []

    def rule(name: str, matched: bool, text: str) -> None:
        rules.append({"rule": name, "matched": matched, "text": text})

    if filters.get("location"):
        wanted, actual = filters["location"], facts.get("location", "")
        hit = next((w for w in wanted if _contains(actual, w)), None)
        label = ", ".join(wanted)
        if hit:
            rule("location", True, f"Located in {hit}.")
        elif actual:
            rule("location", False, f"Location ({actual}) is not in {label}.")
        else:
            rule("location", False, f"No verified location to compare with {label}.")
    if filters.get("industry"):
        wanted = filters["industry"]
        text = " ".join(facts.get(k, "") for k in ("description", "products", "target_customers"))
        hit = next((w for w in wanted if _contains(text, w)), None)
        label = ", ".join(wanted)
        if hit:
            rule("industry", True, f"Works in {hit}.")
        elif text.strip():
            rule("industry", False, f"Nothing verified places it in {label}.")
        else:
            rule("industry", False, f"No verified description to compare with {label}.")
    if filters.get("size"):
        wanted, actual = filters["size"], facts.get("size_estimate", "")
        if actual and _size_matches(wanted, actual):
            rule("size", True, f"Size ({actual}) fits {wanted}.")
        elif actual:
            rule("size", False, f"Size ({actual}) is outside {wanted}.")
        else:
            rule("size", False, f"No verified size to compare with {wanted}.")
    if filters.get("stage"):
        wanted, actual = filters["stage"], facts.get("stage", "")
        hit = next((w for w in wanted if _contains(actual, w)), None)
        label = ", ".join(wanted)
        if hit:
            rule("stage", True, f"At the {hit} stage.")
        elif actual:
            rule("stage", False, f"Stage ({actual}) is not {label}.")
        else:
            rule("stage", False, f"No verified stage to compare with {label}.")
    if filters.get("tech"):
        lowered = {t.lower() for t in tech}
        found = [t for t in filters["tech"] if t.strip().lower() in lowered]
        if found:
            rule("tech", True, f"Uses {', '.join(found)}.")
        else:
            rule("tech", False, f"No {', '.join(filters['tech'])} found in its tech stack.")
    matched = sum(1 for r in rules if r["matched"])
    return round(100 * matched / len(rules)), rules


def _timing(signals: list[dict], wanted_types: list[str]) -> tuple[int, list[dict]]:
    counted = [s for s in signals if not wanted_types or s["type"] in wanted_types]
    scored = sorted(
        (
            (100 * STRENGTH_POINTS[s["strength"]] * RECENCY_POINTS[s["recency"]], s)
            for s in counted
        ),
        key=lambda pair: -pair[0],
    )
    rules = [
        {
            "rule": "signal",
            "type": s["type"],
            "strength": s["strength"],
            "recency": s["recency"],
            "points": points,
        }
        for points, s in scored
    ]
    if not scored:
        return 0, rules
    best, rest = scored[0][0], sum(p for p, _ in scored[1:])
    return min(100, round(best + OTHER_SIGNALS_SHARE * rest)), rules


def _timing_text(rules: list[dict], signals: list[dict], wanted: list[str]) -> str:
    if not rules:
        if wanted:
            return "No verified signals of the types the ICP wants."
        return "No verified signals, so no sign of timing."
    top = rules[0]
    label = SIGNAL_LABELS[top["type"]]
    summary = next(s["summary"] for s in signals if s["type"] == top["type"])
    text = f"{top['strength'].capitalize()}, {top['recency']} {label} signal: {summary}."
    if len(rules) > 1:
        more = len(rules) - 1
        text += f" Plus {more} more signal{'s' if more > 1 else ''}."
    return text


def score(
    filters: dict,
    weights: tuple[int, int],
    facts: dict[str, str],
    tech: list[str],
    signals: list[dict],
) -> Scored:
    fit_rules: list[dict] = []
    if any(filters.get(k) for k in ("location", "industry", "size", "stage", "tech")):
        fit, fit_rules = _fit(filters, facts, tech)
        fit_text = " ".join(r["text"] for r in fit_rules)
    else:
        fit, fit_text = NEUTRAL_FIT, "No ICP filters to compare with, so fit is neutral."
    wanted = filters.get("signals") or []
    timing, timing_rules = _timing(signals, wanted)
    fit_weight, timing_weight = weights
    overall = round((fit * fit_weight + timing * timing_weight) / 100)
    return Scored(
        fit=fit,
        timing=timing,
        overall=overall,
        explanation=f"{fit_text} {_timing_text(timing_rules, signals, wanted)}",
        breakdown={
            "fit": fit_rules,
            "timing": timing_rules,
            "weights": {"fit": fit_weight, "timing": timing_weight},
            # What the filters and sort on the results page look at, as of scoring time.
            "attributes": {
                "location": facts.get("location"),
                "size": facts.get("size_estimate"),
                "stage": facts.get("stage"),
                "signal_types": sorted({s["type"] for s in signals}),
            },
        },
    )


async def score_company(
    db, company, icp, now: datetime, settings: Settings, search_filters: dict | None = None
) -> Scored:
    """Score a researched Company against an ICP's filters, or (no ICP) the filters parsed
    from a plain-English Search's query, if any, with the default weights."""
    from scout.enrichment import tech_stack_json

    rows = await db.scalars(
        select(Fact)
        .where(
            Fact.company_id == company.id,
            Fact.kind.in_(PROFILE_KINDS),
            Fact.state == "verified",
        )
        .order_by(Fact.id)
    )
    facts: dict[str, str] = {}
    for fact in rows:
        facts.setdefault(fact.kind, fact.value)
    tech = [t["name"] for t in await tech_stack_json(db, company, False)]
    signals = await signals_json(db, company, False, now, settings)
    filters = icp.filters if icp is not None else (search_filters or {})
    weights = (icp.fit_weight, icp.timing_weight) if icp is not None else DEFAULT_WEIGHTS
    return score(filters, weights, facts, tech, signals)
