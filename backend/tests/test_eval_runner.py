"""The eval runner: metrics computed offline from snapshotted pages, stored with the model and
prompt version, and shown by the Evaluation API.

Seams: `run_eval` against a small suite written to a temp dir (with the pipeline running for real
against Postgres), and the REST API for what a user sees."""

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import delete, func, select
from test_auth import signup

from scout.app import create_app
from scout.companies import Company
from scout.config import Settings
from scout.evaluation import METRICS
from scout.evalrunner import load_suite, propose_labels, run_eval
from scout.testing.fakes import FakeLlmClient

SUITE_DIR = Path(__file__).resolve().parents[2] / "evals" / "fixtures"

A_HOME = (
    "Acme builds payroll software for small teams. Founded in 2015 in Berlin. "
    "Acme raised a $10M Series A led by Foo Capital on 2025-12-15."
)
B_HOME = "Beta ships logistics tools for warehouses."


def fact(kind, value, url, evidence):
    return {"kind": kind, "value": value, "source_url": url, "evidence": evidence}


def company_a():
    url = "https://acme.eval.example/"
    return {
        "domain": "acme.eval.example",
        "pages": {url: A_HOME},
        "recorded_extraction": {
            "name": "Acme",
            "facts": [
                fact("description", "Payroll software", url, "Acme builds payroll software"),
                fact("founding_year", "2015", url, "Founded in 2015 in Berlin"),
                fact("location", "Paris", url, "Founded in 2015 in Berlin"),
                fact("leadership", "CEO Jane", url, "Jane Doe founded Acme on a Mars colony"),
            ],
            "signals": [
                {
                    "type": "funding",
                    "summary": "Series A",
                    "date": "2025-12-15",
                    "source_url": url,
                    "evidence": "Acme raised a $10M Series A led by Foo Capital",
                }
            ],
        },
        "labels": {
            "facts": [
                {"kind": "description", "evidence": "Acme builds payroll software", "label": "correct"},
                {"kind": "founding_year", "evidence": "Founded in 2015 in Berlin", "label": "correct"},
                {"kind": "location", "evidence": "Founded in 2015 in Berlin", "label": "incorrect"},
                {
                    "kind": "funding",
                    "evidence": "Acme raised a $10M Series A led by Foo Capital",
                    "label": "correct",
                },
            ],
            "missed": [],
            "signals": [
                {
                    "type": "funding",
                    "evidence": "Acme raised a $10M Series A led by Foo Capital",
                    "expected_recency": "recent",
                }
            ],
        },
        "draft": {
            "body": "Acme builds payroll software. We help HR teams.",
            "claims": [
                {
                    "text": "builds payroll software",
                    "source": "fact",
                    "fact": {"kind": "description", "value": "Payroll software"},
                },
                {"text": "We help HR teams", "source": "profile"},
            ],
        },
    }


def company_b():
    url = "https://beta.eval.example/"
    return {
        "domain": "beta.eval.example",
        "pages": {url: B_HOME},
        "recorded_extraction": {
            "name": "Beta",
            "facts": [fact("description", "Logistics tools", url, "Beta ships logistics tools")],
            "signals": [],
        },
        "labels": {
            "facts": [{"kind": "description", "evidence": "Beta ships logistics tools", "label": "correct"}],
            "missed": [],
            "signals": [],
        },
        "draft": {
            "body": "Beta was founded in 1999.",
            "claims": [
                {
                    "text": "founded in 1999",
                    "source": "fact",
                    "fact": {"kind": "founding_year", "value": "1999"},
                }
            ],
        },
    }


def write_suite(root: Path, *companies) -> Path:
    (root / "companies").mkdir(parents=True)
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "as_of": "2026-01-01",
                "recorded_model": "claude-sonnet-5-5",
                "recorded_prompt_version": "company_extract.v3",
            }
        )
    )
    for c in companies:
        (root / "companies" / f"{c['domain']}.json").write_text(json.dumps(c))
    return root


@pytest_asyncio.fixture(loop_scope="session")
async def app(fakes):
    app = create_app(Settings(), fakes)
    async with LifespanManager(app):
        yield app


async def test_a_replay_run_computes_the_four_metrics_from_snapshots(app, fakes, tmp_path):
    suite = write_suite(tmp_path / "suite", company_a(), company_b())

    run = await run_eval(app, suite)

    assert run.companies == 2
    assert run.fact_precision == pytest.approx(4 / 5)  # the wrong "Paris" Fact is displayed
    assert run.hallucination_rate == pytest.approx(2 / 6)  # fabricated quote + the wrong Fact
    assert run.freshness_accuracy == pytest.approx(1.0)
    assert run.claim_check_pass_rate == pytest.approx(1 / 2)  # Beta cites a Fact that is not there


async def test_a_run_is_offline_and_leaves_no_research_behind(app, fakes, tmp_path):
    suite = write_suite(tmp_path / "suite", company_a())

    await run_eval(app, suite)

    assert fakes.llm.prompts == [] and fakes.fetcher.calls == []  # the app's own ports unused
    async with app.state.db() as db:
        left = await db.scalar(
            select(func.count()).select_from(Company).where(Company.domain.like("%.eval.example"))
        )
    assert left == 0


async def test_a_suite_company_on_a_real_domain_is_refused_and_nothing_is_deleted(app, tmp_path):
    real = company_a()
    real["domain"] = "acme-eval-real.com"
    async with app.state.db() as db:
        db.add(Company(domain="acme-eval-real.com", low_data=False))
        await db.commit()
    suite = write_suite(tmp_path / "suite", real)

    with pytest.raises(ValueError, match="reserved"):
        await run_eval(app, suite)

    async with app.state.db() as db:
        assert await db.scalar(select(Company).where(Company.domain == "acme-eval-real.com"))
        await db.execute(delete(Company).where(Company.domain == "acme-eval-real.com"))
        await db.commit()


async def test_an_existing_company_on_a_suite_domain_is_never_deleted(app, tmp_path):
    async with app.state.db() as db:
        db.add(Company(domain="acme.eval.example", name="Someone's real research"))
        await db.commit()
    suite = write_suite(tmp_path / "suite", company_a())

    try:
        with pytest.raises(ValueError, match="already exists"):
            await run_eval(app, suite)
        async with app.state.db() as db:
            kept = await db.scalar(select(Company).where(Company.domain == "acme.eval.example"))
        assert kept is not None and kept.name == "Someone's real research"
    finally:
        async with app.state.db() as db:
            await db.execute(delete(Company).where(Company.domain == "acme.eval.example"))
            await db.commit()


async def test_a_replay_run_also_stores_the_configured_model_and_prompt_version(app, tmp_path):
    suite = write_suite(tmp_path / "suite", company_a())

    run = await run_eval(app, suite)

    assert run.details["configured_model"] == app.state.settings.llm_model_company_extract
    assert run.details["configured_prompt_version"].startswith("company_extract.v")


async def test_the_evaluation_endpoint_flags_a_replay_whose_recording_is_out_of_date(
    app, client, tmp_path
):
    suite = write_suite(tmp_path / "suite", company_b())  # recorded as company_extract.v3
    await run_eval(app, suite)
    await signup(client)

    latest = (await client.get("/api/v1/evaluation")).json()["latest"]

    assert latest["configured_model"] == app.state.settings.llm_model_company_extract
    assert latest["configured_prompt_version"].startswith("company_extract.v")
    differs = latest["prompt_version"] != latest["configured_prompt_version"]
    assert latest["needs_live_run"] == differs


async def test_a_replay_matching_the_configuration_does_not_need_a_live_run(app, client, tmp_path):
    from scout.evaluation import current_config

    model, prompt = current_config(app.state.settings)
    suite = write_suite(tmp_path / "suite", company_b())
    manifest = json.loads((suite / "manifest.json").read_text())
    manifest.update(recorded_model=model, recorded_prompt_version=prompt)
    (suite / "manifest.json").write_text(json.dumps(manifest))
    await run_eval(app, suite)
    await signup(client)

    latest = (await client.get("/api/v1/evaluation")).json()["latest"]

    assert latest["needs_live_run"] is False


async def test_a_replay_run_is_stored_with_the_recorded_model_and_prompt_version(app, tmp_path):
    suite = write_suite(tmp_path / "suite", company_a())

    run = await run_eval(app, suite)

    assert (run.mode, run.model, run.prompt_version) == (
        "replay",
        "claude-sonnet-5-5",
        "company_extract.v3",
    )


async def test_a_live_run_uses_the_given_llm_and_records_the_current_model_and_prompt(
    app, tmp_path
):
    suite = write_suite(tmp_path / "suite", company_a())
    llm = FakeLlmClient()
    llm.responses.append(company_a()["recorded_extraction"])

    run = await run_eval(app, suite, llm=llm)

    assert run.mode == "live"
    assert run.model == app.state.settings.llm_model_company_extract
    assert run.prompt_version.startswith("company_extract.v")
    assert len(llm.prompts) == 1


async def test_facts_without_a_label_are_counted_not_guessed(app, tmp_path):
    a = company_a()
    a["labels"]["facts"] = a["labels"]["facts"][:1]
    suite = write_suite(tmp_path / "suite", a)

    run = await run_eval(app, suite)

    assert run.fact_precision == pytest.approx(1.0)  # only the one labelled Fact is scored
    assert run.details["unlabelled_facts"] == 3  # founding_year, location, funding


async def test_runs_show_on_the_evaluation_endpoint_latest_first(app, client, tmp_path):
    suite = write_suite(tmp_path / "suite", company_b())
    first = await run_eval(app, suite)
    second = await run_eval(app, suite)
    await signup(client)

    body = (await client.get("/api/v1/evaluation")).json()

    # `client` is a separate app instance over the same database
    assert body["latest"]["id"] == second.id
    assert [r["id"] for r in body["history"]][:2] == [second.id, first.id]
    assert body["latest"]["model"] == "claude-sonnet-5-5"
    assert body["latest"]["prompt_version"] == "company_extract.v3"


async def test_proposing_labels_lists_candidate_facts_for_a_human_to_mark(app, tmp_path):
    a = company_a()
    done = a["labels"]["facts"][0]
    a["labels"] = {"facts": [done], "missed": [], "signals": []}
    path = write_suite(tmp_path / "suite", a) / "companies" / "acme.eval.example.json"
    llm = FakeLlmClient()
    llm.responses.append(a["recorded_extraction"])

    await propose_labels(app, path, llm)

    saved = json.loads(path.read_text())
    labels = {l["evidence"]: l["label"] for l in saved["labels"]["facts"]}
    assert labels["Acme builds payroll software"] == "correct"  # a human's mark is kept
    assert labels["Founded in 2015 in Berlin"] is None  # proposed, waiting for a human
    assert "Jane Doe founded Acme on a Mars colony" not in labels  # not on the page: no candidate
    assert saved["recorded_extraction"] == a["recorded_extraction"]


def test_the_shipped_suite_has_twenty_to_thirty_fully_labelled_companies():
    suite = load_suite(SUITE_DIR)

    assert 20 <= len(suite.companies) <= 30
    for company in suite.companies:
        assert company.fact_labels, company.domain
        assert all(l.label in ("correct", "incorrect") for l in company.fact_labels)


async def test_the_shipped_suite_runs_offline_and_reports_every_metric(app):
    run = await run_eval(app, SUITE_DIR)

    assert run.companies >= 20
    assert run.details["unlabelled_facts"] == 0
    for name in METRICS:
        metric = getattr(run, name)
        assert metric is not None and 0 <= metric <= 1


def test_score_company_counts_labelled_facts_signals_and_drafts():
    from scout.evalrunner import (
        CompanyFixture, FactLabel, Observed, ObservedFact, ObservedSignal, SignalLabel, score_company,
    )

    company = CompanyFixture(
        domain="x.example", pages={}, recorded_extraction={}, missed=2, draft=None,
        fact_labels=[FactLabel("location", "Berlin", "correct"), FactLabel("stage", "Series A", "incorrect")],
        signal_labels=[SignalLabel("funding", "raised", "recent"), SignalLabel("hiring", "roles", None)],
    )
    observed = Observed(
        facts=[
            ObservedFact("location", "Berlin", "verified"),
            ObservedFact("stage", "Series A", "unverified"),
            ObservedFact("products", "Widgets", "verified"),
            ObservedFact("size_estimate", "50", "rejected"),
        ],
        signals=[ObservedSignal("funding", "raised", "stale")],
        claims_passed=True,
    )

    counts = score_company(company, observed)

    assert (counts.facts_extracted, counts.rejected, counts.incorrect) == (4, 1, 1)
    assert (counts.facts_shown, counts.scored, counts.correct, counts.unlabelled) == (2, 1, 1, 1)
    assert (counts.signals_scored, counts.signals_right) == (1, 0)
    assert (counts.drafts_checked, counts.drafts_passed, counts.missed) == (1, 1, 2)
