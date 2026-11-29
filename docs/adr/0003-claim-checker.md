# The claim checker is a model pass with a deterministic last word

A first-email Draft is written by the model from verified Facts and the seller profile only (never unverified or rejected Facts, never other Companies). It is then checked in three steps:

1. **Extract**: a second model call lists every factual claim in the email (verbatim words) and says what supports it: a verified Fact id, the seller profile, or nothing.
2. **Validate in code**: a claim counts as *mapped* only if its words really appear in the email and, for a Fact mapping, the id is one of the Company's verified Facts that were given to the model. Claims whose words are not in the email are dropped (they cannot be highlighted). A model that invents a Fact id, or cites an unverified one, therefore produces an unmapped claim.
3. **Rewrite once**: if any claim is unmapped, the model rewrites the email to remove or ground those claims, and the checker runs again on the result. Claims still unmapped are **flagged** (`claim_check.status = "flagged"`) and highlighted in the editor; there is no second rewrite and no blocking, the user decides.

The Draft stores the subject, body, the distinct Fact ids used (`fact_ids`), the full claim-check result (each claim with its Fact id or profile source and whether it is mapped, plus whether a rewrite happened), and the prompt versions and model used.

Why this over one combined call or a purely string-matching checker: a model is needed to judge whether a sentence is *supported by* a Fact (paraphrase), but it must not grade its own homework unchecked, so the parts that can be checked mechanically (id membership, claim present in the text) are. The price: two extra model calls per Draft, and a claim the model wrongly labels as supported by a real Fact still passes. Claims mapped to the seller profile are accepted without a Fact (the profile is the user's own words); the checker cannot tell whether the model mislabelled a company claim as a profile claim. Both limits are why unverifiable claims are surfaced for the user rather than hidden, and why the user approves every Draft.
