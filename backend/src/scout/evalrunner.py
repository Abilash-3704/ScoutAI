"""The eval runner: scores the research pipeline against a labelled test set.

A suite (`evals/fixtures`) holds a manifest and one JSON file per Company: snapshotted pages, the
model output recorded when the Company was labelled, and the human labels. A run puts each
Company through the real pipeline (scout.companies.research_company) with a fetcher that serves
only the snapshots, so it needs no network, and with either the recorded model output (replay:
reproducible, checks the code that verifies evidence and builds Signals and drafts' claims) or a
real model (live: checks a changed prompt or model). Metrics are defined in evals/README.md."""

import dataclasses
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy import delete, select

from scout.companies import Company, research_company
from scout.drafts import validate_claims
from scout.enrichment import ENRICHMENT_KINDS
from scout.evaluation import METRICS, EvalRun, current_config
from scout.facts import Fact
from scout.ports import LlmClient
from scout.signals import Signal, freshness_windows, recency
from scout.testing.fakes import FakeFetcher, FakeGitHub, FakeJobBoard, FixedClock

RESERVED_SUFFIX = ".example"  # RFC 2606: no real company can own such a domain


def app_state(db, settings, deps) -> SimpleNamespace:
    """The slice of an app that research_company and run_eval use, for callers with no FastAPI app
    (the eval command line, and the runner's sandbox with its own deps)."""
    return SimpleNamespace(state=SimpleNamespace(db=db, settings=settings, deps=deps))


# --- the suite: fixture JSON parsed once into typed values ---------------------------------------


@dataclass(frozen=True)
class FactLabel:
    """A human's verdict on one Fact the pipeline found. `label` is None until marked."""

    kind: str
    evidence: str
    label: str | None  # "correct" | "incorrect"


@dataclass(frozen=True)
class SignalLabel:
    """The recency a Signal should get. `kind` is the Signal type; None until marked."""

    kind: str
    evidence: str
    expected_recency: str | None  # "recent" | "stale"


@dataclass(frozen=True)
class RecordedDraft:
    body: str
    claims: list[dict]


@dataclass(frozen=True)
class CompanyFixture:
    """One Company's snapshotted pages, recorded model output and labels."""

    domain: str
    pages: dict[str, str]
    recorded_extraction: dict[str, Any]
    fact_labels: list[FactLabel]
    signal_labels: list[SignalLabel]
    missed: int  # real Facts the pipeline failed to find
    draft: RecordedDraft | None

    @classmethod
    def from_json(cls, data: dict) -> "CompanyFixture":
        labels = data.get("labels", {})  # a file being labelled for the first time has none
        draft = data.get("draft")
        return cls(
            domain=data["domain"],
            pages=dict(data["pages"]),
            recorded_extraction=data["recorded_extraction"],
            fact_labels=[
                FactLabel(m["kind"], m["evidence"], m["label"]) for m in labels.get("facts", [])
            ],
            signal_labels=[
                SignalLabel(m["type"], m["evidence"], m["expected_recency"])
                for m in labels.get("signals", [])
            ],
            missed=len(labels.get("missed", [])),
            draft=RecordedDraft(draft["body"], draft["claims"]) if draft else None,
        )


@dataclass
class Suite:
    as_of: datetime
    recorded_model: str
    recorded_prompt_version: str
    companies: list[CompanyFixture]


def load_suite(suite_dir: Path) -> Suite:
    suite = load_manifest(suite_dir / "manifest.json")
    suite.companies = [
        CompanyFixture.from_json(json.loads(p.read_text()))
        for p in sorted((suite_dir / "companies").glob("*.json"))
    ]
    return suite


def load_manifest(manifest: Path) -> Suite:
    data = json.loads(manifest.read_text())
    return Suite(
        as_of=datetime.fromisoformat(data["as_of"]).replace(tzinfo=UTC),
        recorded_model=data["recorded_model"],
        recorded_prompt_version=data["recorded_prompt_version"],
        companies=[],
    )


# --- models ---------------------------------------------------------------------------------------


class ReplayLlm:
    """Answers with the model output recorded when the Company was labelled."""

    def __init__(self, recorded: dict[str, Any]) -> None:
        self._recorded = recorded

    async def complete_json(self, prompt, schema, model=None) -> dict[str, Any]:
        return self._recorded


class RecordingLlm:
    """Passes calls to a real model and keeps its last answer."""

    def __init__(self, inner: LlmClient) -> None:
        self._inner = inner
        self.last_answer: dict[str, Any] | None = None

    async def complete_json(self, prompt, schema, model=None) -> dict[str, Any]:
        answer = await self._inner.complete_json(prompt, schema, model=model)
        self.last_answer = answer
        return answer


# --- observing one Company ------------------------------------------------------------------------


@dataclass(frozen=True)
class ObservedFact:
    kind: str
    evidence: str
    state: str  # every extracted Fact, rejected ones included


@dataclass(frozen=True)
class ObservedSignal:
    kind: str  # the Signal type
    evidence: str
    recency: str  # verified Signals only


@dataclass
class Observed:
    """What the pipeline produced for one Company."""

    facts: list[ObservedFact]
    signals: list[ObservedSignal]
    claims_passed: bool | None  # None: the Company has no recorded draft


def evidence_key(item: FactLabel | SignalLabel | ObservedFact | ObservedSignal) -> tuple[str, str]:
    """How labels and observations are matched: by kind (or Signal type) and evidence quote."""
    return (item.kind, item.evidence)


def _clean_claim_ref(claim: dict, verified: dict[tuple[str, str], int]) -> dict:
    """A recorded claim names its Fact by kind and value; Fact ids differ on every run."""
    ref = claim.get("fact") or {}
    fact_id = verified.get((ref.get("kind"), ref.get("value")), -1)
    return {"text": claim["text"], "source": claim.get("source"), "fact_id": fact_id}


async def _require_unused_eval_domain(app, domain: str) -> None:
    """The safety guard: a run deletes the Company it researched, so it must only ever touch
    reserved `.example` domains that nothing else has claimed."""
    if not domain.endswith(RESERVED_SUFFIX):
        raise ValueError(f"{domain}: suite domains must be reserved `{RESERVED_SUFFIX}` names")
    async with app.state.db() as db:
        if await db.scalar(select(Company.id).where(Company.domain == domain)):
            raise ValueError(
                f"{domain}: a Company with this domain already exists; the run would delete it"
            )


async def _research(app, suite: Suite, company: CompanyFixture, llm: LlmClient) -> None:
    """Run the real pipeline on the Company, serving only its snapshotted pages."""
    fetcher = FakeFetcher()
    fetcher.pages = dict(company.pages)
    deps = dataclasses.replace(
        app.state.deps,
        fetcher=fetcher,
        llm=llm,
        clock=FixedClock(suite.as_of),
        jobboards=FakeJobBoard(),
        github=FakeGitHub(),
    )
    sandbox = app_state(app.state.db, app.state.settings, deps)
    await research_company(sandbox, company.domain)


async def _read_results(app, suite: Suite, company: CompanyFixture) -> Observed:
    async with app.state.db() as db:
        row = await db.scalar(select(Company).where(Company.domain == company.domain))
        facts = (
            await db.scalars(
                select(Fact)
                .where(Fact.company_id == row.id, Fact.kind.notin_(ENRICHMENT_KINDS))
                .order_by(Fact.id)
            )
        ).all()
        signals = (
            await db.execute(
                select(Signal, Fact)
                .join(Fact, Fact.id == Signal.fact_id)
                .where(Signal.company_id == row.id, Fact.state == "verified")
            )
        ).all()
    windows = freshness_windows(app.state.settings)
    observed_signals = [
        ObservedSignal(s.type, f.evidence, recency(s.type, s.occurred_on, suite.as_of, windows))
        for s, f in signals
    ]
    verified = {(f.kind, f.value): f.id for f in facts if f.state == "verified"}
    passed = None
    if company.draft:
        raw = {"claims": [_clean_claim_ref(c, verified) for c in company.draft.claims]}
        checked = validate_claims(raw, company.draft.body, set(verified.values()))
        passed = all(claim["mapped"] for claim in checked)
    observed_facts = [ObservedFact(f.kind, f.evidence, f.state) for f in facts]
    return Observed(observed_facts, observed_signals, passed)


async def _remove_company(app, domain: str) -> None:
    """Remove all trace of the researched Company (it is shared research; see the guard)."""
    async with app.state.db() as db:
        await db.execute(delete(Company).where(Company.domain == domain))
        await db.commit()


async def _observe(app, suite: Suite, company: CompanyFixture, llm: LlmClient) -> Observed:
    """Research one Company from its snapshots, read the results, then remove all trace of it."""
    await _require_unused_eval_domain(app, company.domain)
    try:
        await _research(app, suite, company, llm)
        return await _read_results(app, suite, company)
    finally:
        await _remove_company(app, company.domain)


# --- scoring --------------------------------------------------------------------------------------


@dataclass
class Counts:
    """Tallies behind the metrics, for one Company or summed over a suite."""

    facts_extracted: int = 0
    rejected: int = 0
    incorrect: int = 0  # labelled incorrect and not rejected: shown or hidden, still wrong
    facts_shown: int = 0  # verified
    unlabelled: int = 0  # verified but not yet marked by a human
    scored: int = 0  # verified and labelled
    correct: int = 0
    incorrect_shown: int = 0
    signals_scored: int = 0
    signals_right: int = 0
    drafts_checked: int = 0
    drafts_passed: int = 0
    missed: int = 0

    def __add__(self, other: "Counts") -> "Counts":
        return Counts(
            **{f.name: getattr(self, f.name) + getattr(other, f.name) for f in dataclasses.fields(self)}
        )


def score_company(company: CompanyFixture, observed: Observed) -> Counts:
    """Compare what the pipeline produced with the human labels for one Company."""
    marks = {evidence_key(m): m.label for m in company.fact_labels}
    counts = Counts(missed=company.missed)
    for fact in observed.facts:
        label = marks.get(evidence_key(fact))
        counts.facts_extracted += 1
        counts.rejected += fact.state == "rejected"
        counts.incorrect += fact.state != "rejected" and label == "incorrect"
        if fact.state == "verified":
            counts.facts_shown += 1
            if label is None:
                counts.unlabelled += 1
            else:
                counts.scored += 1
                counts.correct += label == "correct"
                counts.incorrect_shown += label == "incorrect"
    seen = {evidence_key(s): s.recency for s in observed.signals}
    for signal in company.signal_labels:
        if signal.expected_recency is None:
            continue  # proposed by the labelling helper, not yet marked
        counts.signals_scored += 1
        # a labelled Signal that was lost counts as wrong
        counts.signals_right += seen.get(evidence_key(signal)) == signal.expected_recency
    if observed.claims_passed is not None:
        counts.drafts_checked += 1
        counts.drafts_passed += observed.claims_passed
    return counts


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def metric_values(c: Counts) -> dict[str, float | None]:
    """The METRICS from the counts, keyed by metric name (a metric missing here fails loudly)."""
    values = {
        "fact_precision": _rate(c.correct, c.scored),
        "hallucination_rate": _rate(c.rejected + c.incorrect, c.facts_extracted),
        "freshness_accuracy": _rate(c.signals_right, c.signals_scored),
        "claim_check_pass_rate": _rate(c.drafts_passed, c.drafts_checked),
    }
    return {name: values[name] for name in METRICS}


async def run_eval(app, suite_dir: Path, llm: LlmClient | None = None) -> EvalRun:
    """Score the suite and store the run. `llm=None` replays the recorded model output; passing a
    model runs it live (needs network only for that model)."""
    suite = load_suite(suite_dir)
    totals = Counts()
    per_company = []
    for company in suite.companies:
        model_llm = llm or ReplayLlm(company.recorded_extraction)
        counts = score_company(company, await _observe(app, suite, company, model_llm))
        totals += counts
        per_company.append(
            {
                "domain": company.domain,
                "facts_shown": counts.facts_shown,
                "correct": counts.correct,
                "incorrect": counts.incorrect_shown,
            }
        )

    configured = current_config(app.state.settings)
    if llm is None:
        mode, model, prompt_version = "replay", suite.recorded_model, suite.recorded_prompt_version
    else:
        mode = "live"
        model, prompt_version = configured
    run = EvalRun(
        created_at=app.state.deps.clock.now(),
        mode=mode,
        model=model,
        prompt_version=prompt_version,
        companies=len(suite.companies),
        **metric_values(totals),
        details={
            "configured_model": configured[0],
            "configured_prompt_version": configured[1],
            "facts_extracted": totals.facts_extracted,
            "facts_scored": totals.scored,
            "unlabelled_facts": totals.unlabelled,
            "missed_facts": totals.missed,
            "fact_recall": _rate(totals.correct, totals.correct + totals.missed),
            "signals_scored": totals.signals_scored,
            "drafts_checked": totals.drafts_checked,
            "per_company": per_company,
        },
    )
    async with app.state.db() as db:
        db.add(run)
        await db.commit()
    return run


async def propose_labels(app, path: Path, llm: LlmClient) -> None:
    """Labelling helper: run the pipeline on one Company file with a real model, record what it
    said, and add every Fact it found (and its Signals) to the file's labels for a human to mark.
    Existing marks are kept; new entries get `label: null` and are skipped by the eval until marked."""
    raw = json.loads(path.read_text())  # edited and written back, so kept as JSON
    suite = load_manifest(path.parent.parent / "manifest.json")
    recorder = RecordingLlm(llm)
    observed = await _observe(app, suite, CompanyFixture.from_json(raw), recorder)
    if recorder.last_answer is not None:
        raw["recorded_extraction"] = recorder.last_answer
    labels = raw.setdefault("labels", {"facts": [], "missed": [], "signals": []})
    known = {(m["kind"], m["evidence"]) for m in labels["facts"]}
    for f in observed.facts:
        if f.state != "rejected" and evidence_key(f) not in known:
            known.add(evidence_key(f))
            labels["facts"].append({"kind": f.kind, "evidence": f.evidence, "label": None})
    known_signals = {(m["type"], m["evidence"]) for m in labels["signals"]}
    for s in observed.signals:
        if evidence_key(s) not in known_signals:
            labels["signals"].append(
                {"type": s.kind, "evidence": s.evidence, "expected_recency": None}
            )
    path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
