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
from scout.evaluation import EvalRun, current_config
from scout.facts import Fact
from scout.ports import LlmClient
from scout.signals import Signal, freshness_windows, recency
from scout.testing.fakes import FakeFetcher, FakeGitHub, FakeJobBoard, FixedClock

RESERVED_SUFFIX = ".example"  # RFC 2606: no real company can own such a domain


def app_state(db, settings, deps) -> SimpleNamespace:
    """The slice of an app that research_company and run_eval use, for callers with no FastAPI app
    (the eval command line, and the runner's sandbox with its own deps)."""
    return SimpleNamespace(state=SimpleNamespace(db=db, settings=settings, deps=deps))


@dataclass
class Suite:
    as_of: datetime
    recorded_model: str
    recorded_prompt_version: str
    companies: list[dict]


def load_suite(suite_dir: Path) -> Suite:
    suite = load_manifest(suite_dir / "manifest.json")
    suite.companies = [
        json.loads(p.read_text()) for p in sorted((suite_dir / "companies").glob("*.json"))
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


@dataclass
class Observed:
    """What the pipeline produced for one Company."""

    facts: list[dict]  # kind, evidence, state (every extracted Fact, rejected ones included)
    signals: list[dict]  # type, evidence, recency (verified Signals only)
    claims_passed: bool | None  # None: the Company has no recorded draft


def _clean_claim_ref(claim: dict, verified: dict[tuple[str, str], int]) -> dict:
    """A recorded claim names its Fact by kind and value; Fact ids differ on every run."""
    ref = claim.get("fact") or {}
    fact_id = verified.get((ref.get("kind"), ref.get("value")), -1)
    return {"text": claim["text"], "source": claim.get("source"), "fact_id": fact_id}


async def _observe(app, suite: Suite, company: dict, llm: LlmClient) -> Observed:
    """Research one Company from its snapshots, read the results, then remove all trace of it
    (the Company is shared research; domains in a suite are reserved `.example` names)."""
    domain = company["domain"]
    if not domain.endswith(RESERVED_SUFFIX):
        raise ValueError(f"{domain}: suite domains must be reserved `{RESERVED_SUFFIX}` names")
    async with app.state.db() as db:
        if await db.scalar(select(Company.id).where(Company.domain == domain)):
            raise ValueError(
                f"{domain}: a Company with this domain already exists; the run would delete it"
            )
    fetcher = FakeFetcher()
    fetcher.pages = dict(company["pages"])
    deps = dataclasses.replace(
        app.state.deps,
        fetcher=fetcher,
        llm=llm,
        clock=FixedClock(suite.as_of),
        jobboards=FakeJobBoard(),
        github=FakeGitHub(),
    )
    sandbox = app_state(app.state.db, app.state.settings, deps)
    settings = app.state.settings
    try:
        await research_company(sandbox, domain)
        async with app.state.db() as db:
            row = await db.scalar(select(Company).where(Company.domain == domain))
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
            windows = freshness_windows(settings)
            observed_signals = [
                {
                    "type": s.type,
                    "evidence": f.evidence,
                    "recency": recency(s.type, s.occurred_on, suite.as_of, windows),
                }
                for s, f in signals
            ]
            verified = {(f.kind, f.value): f.id for f in facts if f.state == "verified"}
            draft = company.get("draft")
            passed = None
            if draft:
                raw = {"claims": [_clean_claim_ref(claim, verified) for claim in draft["claims"]]}
                checked = validate_claims(raw, draft["body"], set(verified.values()))
                passed = all(claim["mapped"] for claim in checked)
            return Observed(
                [{"kind": f.kind, "evidence": f.evidence, "state": f.state} for f in facts],
                observed_signals,
                passed,
            )
    finally:
        async with app.state.db() as db:
            await db.execute(delete(Company).where(Company.domain == domain))
            await db.commit()


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


async def run_eval(app, suite_dir: Path, llm: LlmClient | None = None) -> EvalRun:
    """Score the suite and store the run. `llm=None` replays the recorded model output; passing a
    model runs it live (needs network only for that model)."""
    suite = load_suite(suite_dir)
    settings = app.state.settings
    shown = correct = unlabelled = rejected = incorrect = total = 0
    fresh_right = fresh_total = claim_passed = claim_total = missed = 0
    per_company = []
    for company in suite.companies:
        observed = await _observe(app, suite, company, llm or ReplayLlm(company["recorded_extraction"]))
        marks = {(m["kind"], m["evidence"]): m["label"] for m in company["labels"]["facts"]}
        stats = {"domain": company["domain"], "facts_shown": 0, "correct": 0, "incorrect": 0}
        for f in observed.facts:
            total += 1
            label = marks.get((f["kind"], f["evidence"]))
            rejected += f["state"] == "rejected"
            incorrect += f["state"] != "rejected" and label == "incorrect"
            if f["state"] == "verified":
                stats["facts_shown"] += 1
                if label is None:
                    unlabelled += 1
                else:
                    shown += 1
                    correct += label == "correct"
                    stats["correct"] += label == "correct"
                    stats["incorrect"] += label == "incorrect"
        expected = {(s["type"], s["evidence"]): s["expected_recency"] for s in company["labels"]["signals"]}
        seen = {(s["type"], s["evidence"]): s["recency"] for s in observed.signals}
        for key, want in expected.items():
            if want is None:
                continue  # proposed by the labelling helper, not yet marked
            fresh_total += 1
            fresh_right += seen.get(key) == want  # a labelled Signal that was lost counts as wrong
        if observed.claims_passed is not None:
            claim_total += 1
            claim_passed += observed.claims_passed
        missed += len(company["labels"].get("missed", []))
        per_company.append(stats)

    configured = current_config(settings)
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
        fact_precision=_rate(correct, shown),
        hallucination_rate=_rate(rejected + incorrect, total),
        freshness_accuracy=_rate(fresh_right, fresh_total),
        claim_check_pass_rate=_rate(claim_passed, claim_total),
        details={
            "configured_model": configured[0],
            "configured_prompt_version": configured[1],
            "facts_extracted": total,
            "facts_scored": shown,
            "unlabelled_facts": unlabelled,
            "missed_facts": missed,
            "fact_recall": _rate(correct, correct + missed),
            "signals_scored": fresh_total,
            "drafts_checked": claim_total,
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
    company = json.loads(path.read_text())
    suite = load_manifest(path.parent.parent / "manifest.json")
    recorder = RecordingLlm(llm)
    observed = await _observe(app, suite, company, recorder)
    if recorder.last_answer is not None:
        company["recorded_extraction"] = recorder.last_answer
    labels = company.setdefault("labels", {"facts": [], "missed": [], "signals": []})
    known = {(m["kind"], m["evidence"]) for m in labels["facts"]}
    for f in observed.facts:
        if f["state"] != "rejected" and (f["kind"], f["evidence"]) not in known:
            known.add((f["kind"], f["evidence"]))
            labels["facts"].append({"kind": f["kind"], "evidence": f["evidence"], "label": None})
    known_signals = {(m["type"], m["evidence"]) for m in labels["signals"]}
    for s in observed.signals:
        if (s["type"], s["evidence"]) not in known_signals:
            labels["signals"].append(
                {"type": s["type"], "evidence": s["evidence"], "expected_recency": None}
            )
    path.write_text(json.dumps(company, indent=2, ensure_ascii=False) + "\n")

