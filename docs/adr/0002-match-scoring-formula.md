# Match scores are simple, rule-based and explained by the rules that fired

Each Match gets three 0-100 scores, computed from verified Facts and Signals only and stored on the Match (never on Company or Account), plus a plain-language explanation built from the same rules:

- **Fit** compares the Company with the ICP's filters (location, industry, size, stage, tech). Every filter the ICP sets counts equally; a filter is matched or not (location, industry, stage and tech by case-insensitive text match, size by overlapping number ranges), and a filter with no verified Fact behind it counts as not matched. Fit is the matched share. With no ICP filters (a plain-English Search) fit is a neutral 50.
- **Timing** looks at verified Signals (only the ICP's wanted Signal types if it names any). A Signal is worth 100 x strength (strong 1.0, moderate 0.6, weak 0.3) x recency (recent 1.0, stale 0.25, from the per-type freshness windows). Timing is the best Signal plus 30% of the rest, capped at 100; no Signals is 0.
- **Overall** is `round((fit x fit_weight + timing x timing_weight) / 100)` with the ICP's weights (60/40 without an ICP).

We chose this over an LLM-judged score or learned weights so scores are deterministic, testable with fixed fake research, and every point can be explained by a rule; the price is coarse fit (all filters equal, no partial credit). The numbers above are constants in `scoring.py` and can be tuned without a data change. Dismissal-reason penalties are a separate rule layer, planned as T12 (#13); Accounts only record the reasons. Scores are snapshots: they are computed when a Search finishes researching a Company and are not recomputed when the ICP or the research later changes.
