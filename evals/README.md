# Evals

A labelled test set of Companies and the runner that scores the research pipeline against it.

## Layout

```
evals/fixtures/manifest.json          as_of date, plus the model and prompt version the recordings came from
evals/fixtures/companies/<domain>.json one Company
```

A Company file holds:

- `pages`: snapshots of its pages, by URL (the eval never touches the network).
- `recorded_extraction`: what the model answered when the Company was labelled.
- `labels.facts`: `{kind, evidence, label}` where `label` is `correct` or `incorrect`.
- `labels.missed`: Facts a human found that the model did not.
- `labels.signals`: `{type, evidence, expected_recency}` (`recent` or `stale` as of the manifest's `as_of`).
- `draft`: one recorded first email and the claims the claim checker saw (`fact` claims name a Fact by kind and value).

The shipped 24 Companies are synthetic (invented businesses on reserved `.example` domains), so the suite is reproducible and contains no real company data. Replace or extend them with real snapshots using the labelling helper.

## Running

From `backend/`:

```
uv run python -m scout.evalcli run          # replay: recorded model output, fully offline
uv run python -m scout.evalcli run --live   # call the real model (needs ANTHROPIC_API_KEY); use after changing a prompt or model
```

Each run is stored (`eval_runs`) with its mode, model and prompt version and appears on the Evaluation page. A replay run records the model and prompt version the recordings came from (and, in `details`, the configured ones); a live run records the configured ones. The Evaluation page flags a replay whose recorded model or prompt version differs from the configured ones: a replay cannot measure a prompt or model change, so run `--live`. Run both after changing `prompts/company_extract.*` or a `SCOUT_LLM_MODEL_*` setting and compare with the history.

The pipeline runs for real against the database, with a fetcher that only serves the snapshots. The suite's Companies are removed again when the run ends. To make sure that can never touch real research, the runner refuses any suite domain that is not a reserved `.example` name, and refuses one whose Company already exists in the database.

## Labelling helper

```
uv run python -m scout.evalcli propose evals/fixtures/companies/<domain>.json
```

Runs the pipeline with the real model on the file's pages, records the answer as `recorded_extraction`, and adds every Fact and Signal it found to the labels with `label: null`. Mark each one by hand (`correct` or `incorrect`; `expected_recency` for Signals) and add missed Facts under `labels.missed`. Existing marks are kept. Unmarked entries are not scored; the run reports how many there were.

## Metrics

- **Fact precision**: of the Facts the pipeline shows (state `verified`) that a human has labelled, the share labelled `correct`.
- **Hallucination rate**: of all Facts the model produced, the share whose quote is not on the page (`rejected`) or that a human labelled `incorrect`. `unverified` Facts (the quote is on the page but the Fact is not shown) stay in the denominator and count as hallucinations only if labelled `incorrect`. Facts with no label are never guessed: a shown Fact without a label is left out of precision and counted in `unlabelled_facts`, which the Evaluation page displays.
- **Signal freshness accuracy**: of the labelled Signals, the share whose computed recency matches `expected_recency`. A labelled Signal the pipeline lost counts as wrong.
- **Claim validation pass rate** (`claim_check_pass_rate`): of the recorded drafts, the share whose claims are all mapped to a verified Fact (or the seller profile) by the claim checker's deterministic validation step (docs/adr/0003-claim-checker.md). It does not test the model's judgement that a claim is supported.

Reports from users (Fact reports) are shown next to these: how many were filed and what share of the currently shown Facts they cover. Reports whose Fact was deleted or is no longer shown are not counted, so the share cannot exceed 100%. A report never changes a Fact's state.
