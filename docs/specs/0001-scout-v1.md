# Spec: Scout v1 — AI sales research agent

Published as https://github.com/Abilash-3704/ScoutAI/issues/1 (`ready-for-agent`). The issue is canonical; this file is a snapshot.
Source: PRD.md, grilling session 2026-11-28, GLOSSARY.md, ADR 0001.

## Problem Statement

Founders, small sales teams and agencies know that good outreach needs research on each Company — what it does, what changed recently, who to talk to — but that research takes 15–30 minutes per Company across websites, careers pages and news. So they either send generic emails that get ignored, or only research a handful of Companies. Asking a chatbot is a one-off: nothing is verified, nothing is remembered about who was already contacted, nothing is monitored for new Signals, and there is no workflow from research to an approved message.

## Solution

Scout is a self-hosted web app (plus an MCP server) that turns "research 20 companies and write tailored emails" into a few minutes of work. The user describes what they sell and their ideal customer in plain English. Scout discovers matching Companies from public sources, researches each one, extracts Facts and Signals that each carry a source URL and exact evidence quote, verifies every quote against the saved page, ranks Companies by fit and timing with plain-language explanations, and drafts outreach that only uses verified Facts. The user reviews and approves everything; nothing is sent by Scout and nothing is synced to a CRM without Approval. All of the user's work persists across logins. HubSpot sync is optional; the product works fully without it.

## User Stories

### Accounts and login
1. As a new user, I want to sign up with email and password, so that I have my own private workspace in Scout.
2. As a returning user, I want to log in and land on my dashboard with all my previous Searches, Accounts, Drafts and watchlists, so that I can continue where I left off.
3. As a user, I want a "Remember me" option that keeps me logged in for 30 days, so that I don't type my password every day.
4. As a user who did not tick "Remember me", I want to be logged out when I close the browser, so that a shared computer doesn't expose my work.
5. As a user, I want to log out explicitly, so that I can end my session immediately.
6. As a user, I want my login to survive server and Docker restarts, so that restarting the stack doesn't log me out.
7. As a user, I want my password stored only as a secure hash, so that a database leak doesn't reveal it.
8. As one of several people sharing an install, I want to see only my own Accounts, Drafts, ICPs and Searches, so that my pipeline stays private.

### Seller profile and ICP
9. As a user, I want to describe what I sell, who it helps, key benefits and proof points, so that drafts can speak to my offer.
10. As a user, I want to describe my ideal customer in plain English and see it parsed into structured filters (location, industry, size, stage, tech, desired Signals), so that I can confirm Scout understood me.
11. As a user, I want to edit the parsed filters, so that I can correct misunderstandings.
12. As a user, I want to save multiple named ICPs, so that I can target different segments.
13. As a user, I want to adjust fit vs timing weights per ICP, so that ranking reflects what matters for that segment.
14. As a user, I want to maintain exclusion lists of Companies, domains and industries, so that discovery never surfaces them.
15. As a new user, I want a guided onboarding (seller profile → ICP → optional HubSpot), so that I get to my first Search quickly.

### Discovery
16. As a user, I want to type a plain-English query and start a Search, so that I can find matching Companies without building filters.
17. As a user, I want to start a Search with one click from a saved ICP, so that repeat prospecting is fast.
18. As a user, I want to paste a Company URL and "find more like this", so that I can expand from a known good customer.
19. As a user, I want to upload a CSV of Company names and/or domains for enrichment and scoring, so that I can research a list I already have.
20. As a user, I want to choose how many Companies a Search returns (default 20, max 100), so that I control time and cost.
21. As a user, I want Companies deduplicated by normalized domain, so that I never see the same Company twice in one Search.
22. As a user, I want Companies I've contacted, approved, dismissed or excluded silently left out of discovery, so that I only see new prospects.
23. As a user with HubSpot connected, I want Companies already in my CRM left out of discovery, so that I don't prospect existing relationships.
24. As a user uploading a CSV or seeding with a Company I've already handled, I want those Companies shown with an "already contacted"/"dismissed" badge rather than dropped, so that my explicit request is respected.

### Research
25. As a user, I want to watch Companies appear and fill in live while a Search runs, so that I see progress and get first results within about 30 seconds.
26. As a user, I want 20 Companies researched in 5 minutes or less, so that the tool beats manual research decisively.
27. As a user, I want each Company profile to include description, products, target customers, location, size estimate and founding year, so that I understand who they are.
28. As a user, I want funding history from public announcements, so that I know their stage and budget.
29. As a user, I want hiring data from careers pages and public job boards (Greenhouse, Lever, Ashby), so that I see where they are growing.
30. As a user, I want launches and announcements from blog, changelog and press pages, so that I have timely hooks.
31. As a user, I want tech stack detection from site HTML/scripts and GitHub, so that I can target by technology.
32. As a user, I want leadership/team info from the Company's own pages, so that I know who to address.
33. As a user, I want a failed page or Company never to fail the whole Search, so that I still get partial results.
34. As a user, I want to "dig deeper" on a single Company, so that I can get more pages researched when the first pass is thin.
35. As a user, I want Companies with little public data labelled "low data" and ranked lower, so that I'm not misled by sparse profiles.
36. As a user, I want research reused if the Company was researched in the last 7 days, so that Searches are fast and cheap.
37. As a site owner being researched, I want Scout to respect robots.txt, wait at least 2 seconds between requests to my domain and identify itself, so that it is a polite crawler.

### Signals and verification
38. As a user, I want to see buying Signals (funding, hiring, launch, leadership change, expansion, partnership, tech change, award/event) for each Company, so that I can time my outreach.
39. As a user, I want every Signal to show its date, summary, source URL, exact quote and confidence, so that I can trust and check it.
40. As a user, I want Signals labelled by strength and recency, so that I can spot the hottest ones.
41. As a user, I want Facts whose quote cannot be found in the saved source rejected, so that hallucinations never reach me.
42. As a user, I want near-miss Facts (unverified) hidden by default but viewable, so that I can inspect borderline evidence if I choose.
43. As a user, I want old Facts kept verified but treated as less timely, so that history is accurate while timing reflects freshness.
44. As a user, I want Facts confirmed by multiple sources to show higher confidence, so that I can prioritise well-corroborated claims.
45. As a user, I want a "facts verified" metric per Search and overall, so that I can see how trustworthy the output is.
46. As a user, I want to report a wrong Fact, so that quality issues are captured and measured.

### Scoring and ranking
47. As a user, I want each Match to have a fit score (0–100) against my ICP, so that I see how well the Company matches.
48. As a user, I want each Match to have a timing score (0–100) from Signal strength and recency, so that I see who to contact now.
49. As a user, I want an overall score with a plain-language explanation, so that I understand why a Company ranked where it did.
50. As a user, I want to sort and filter results by score, Signal type, location, size and stage, so that I can slice the list.
51. As a user, I want to dismiss an Account with a reason from a fixed list plus an optional note, so that my feedback is structured.
52. As a user, I want repeated dismissal reasons to penalise similar Companies in future Searches, so that ranking learns my preferences.
53. As a user, I want dismissing as "competitor" or "existing customer" to add the domain to my exclusion list, so that it never comes back.

### Account detail
54. As a user, I want an Account page with overview, why it matched, and score breakdown from the most recent Match, so that I can evaluate the Company quickly.
55. As a user, I want a Signals timeline with sources on the Account page, so that I see what changed and when.
56. As a user, I want suggested contact roles, with public names/profile links only when found on the Company's own pages, so that I know who to write to without privacy concerns.
57. As a user, I want notes, Account status and activity history on each Account, so that I can track my work.
58. As a user, I want to mark an Account "contacted" myself after I've actually sent outreach, so that status reflects reality.

### Drafting
59. As a user, I want to pick a contact role and get a first-email Draft built only from verified Facts and my seller profile, so that every claim is provable.
60. As a user, I want every factual statement in a Draft mapped to a verified Fact by a claim checker, so that I can send with confidence.
61. As a user, I want unmapped claims rewritten once and then flagged if still unmapped, so that I see any unsupported statement.
62. As a user, I want to hover a sentence in the editor and see the Fact and source behind it, so that I can verify claims instantly.
63. As a user, I want to switch tone (friendly, formal, short, direct), so that the message fits my style.
64. As a user, I want 2–3 Variants and subject line suggestions, so that I can choose the best one.
65. As a user, I want a follow-up Sequence (e.g. day 1, 4, 10), so that I have a complete outreach plan.
66. As a user, I want a LinkedIn connection note I can send manually, so that I can reach out on another channel.
67. As a user, I want to edit inline and regenerate, with every change saved as a new version, so that I never lose a good version.

### Review and approval
68. As a user, I want a Drafts queue of everything pending, so that I can review in one place.
69. As a user, I want to approve, edit or reject a Draft with a reason, so that I stay in control.
70. As a user, I want Approval to apply to a specific Draft version and move the Account to approved, so that what I signed off is unambiguous.
71. As a user, I want approving one Variant to close its siblings, so that only one version per slot is live.
72. As a user, I want to approve a Sequence as a whole, so that follow-ups stay consistent with the first email.
73. As a user, I want to bulk approve high-confidence Accounts, so that I can move fast when quality is high.
74. As a user, I want to copy an approved Draft to the clipboard or export to CSV, so that I can send it from my own tools.
75. As a user, I want an audit log of who did what, when, and to which version, so that there's a trustworthy record.

### CRM (optional)
76. As a user, I want to connect and disconnect HubSpot via OAuth in Settings → Integrations, so that sync is opt-in.
77. As a user with HubSpot connected, I want Approval to find-or-create the Company by domain, add the contact role, and add a note with the Draft and sources, so that my CRM is updated without duplicates.
78. As a user, I want disconnecting HubSpot to leave Scout fully working, so that the CRM is never a dependency.
79. As a user, I want my OAuth tokens stored encrypted, so that a database leak doesn't expose my CRM.

### Watchlists and monitoring
80. As a user, I want to add and remove Companies from named watchlists, so that I can monitor priority prospects.
81. As a user, I want watchlisted Companies re-researched weekly with fresh fetches, so that I catch new Signals.
82. As a user, I want only genuinely new Signals to alert me, so that the digest isn't noise.
83. As a user, I want a weekly email digest linking to the Accounts and refreshed Drafts, so that I can act on new Signals quickly.

### MCP
84. As a user of Claude or another agent, I want to search for Accounts, get an Account, list Signals, draft an email, add to a watchlist and export Accounts via MCP tools, so that I can use Scout without leaving my agent.
85. As a user, I want to authenticate MCP with a personal API token generated in Settings, so that the agent acts as me.
86. As a user, I want to revoke a personal API token, so that I can cut off an agent's access.
87. As a user, I want Drafts created via MCP to appear as pending in the app, so that Approval still happens in Scout.
88. As a user, I want no MCP tool to approve Drafts, mark Accounts contacted or sync to the CRM, so that human Approval can't be bypassed.
89. As an agent, I want clear, actionable error messages (e.g. listing recent Searches when an id isn't found), so that I can recover without human help.

### Dashboard, analytics and evaluation
90. As a user, I want a dashboard of Accounts found, hot Signals, Drafts waiting and facts verified, so that I see my pipeline at a glance.
91. As a user, I want search history with saved results, so that I can revisit past Searches.
92. As a user, I want approval rates by Signal type and tone and a breakdown of dismissal reasons, so that I learn what works.
93. As a user, I want usage and cost per Search (search calls, LLM tokens, estimated cost), so that I can control spending.
94. As the builder, I want a labelled test set of 20–30 Companies and an eval runner computing fact precision, hallucination rate, Signal freshness accuracy and claim-check pass rate, so that quality is measured.
95. As the builder, I want eval results shown per prompt/model version on an Evaluation page, so that I can catch regressions when prompts or models change.
96. As the builder labelling the test set, I want Scout to propose candidate Facts for me to mark correct/incorrect and fill gaps, so that labelling is fast but human-verified.

### Limits, privacy and data
97. As a user, I want at most 2 Searches running at once, so that the system stays responsive and costs stay bounded.
98. As a user, I want a monthly estimated-cost cap (default $20) that blocks new Searches with a clear message but never interrupts a running one, so that I don't get surprise bills.
99. As a user, I want "delete my data" to remove everything tied to me while leaving shared public Company research, so that my personal data is gone without breaking others.
100. As a user, I want no personal email addresses stored by default, so that Scout stays on the right side of privacy.
101. As an operator, I want a fresh setup to work from the README with Docker Compose on macOS and Linux, so that anyone can run Scout.
102. As an operator, I want the README to warn that removing the database volume deletes all data and to provide a backup command, so that work isn't lost by accident.

## Implementation Decisions

### Architecture and tenancy
- Self-hosted via Docker Compose: api, worker, postgres, redis, web. Multi-user capable data model; built and tested primarily as single-user.
- ADR 0001: Company research (Companies, pages, Facts, Signals, suggested contacts) is a shared global cache with no owner. Accounts, Matches, Searches, Drafts, ICPs, watchlists, Fact reports, integrations, API tokens and audit entries carry the user id.
- Monorepo: a Python backend package (FastAPI, arq workers, MCP) managed with uv; a React + TypeScript + Vite web app managed with pnpm; versioned prompts; eval fixtures; under git.
- One application service layer used by both REST and MCP. MCP is served as a Streamable HTTP endpoint on the API process, authenticated with a bearer personal API token. MCP does not call REST.

### External ports (adapters behind interfaces)
- `SearchProvider`: Tavily default, Exa fallback on rate-limit/quota errors. Exa's storage/caching terms must be confirmed before relying on it.
- `Fetcher`: httpx + readability-style text extraction; page cache by URL; robots.txt; ≥ 2 s per-domain delay; identifiable user agent.
- `LlmClient`: Anthropic SDK with strict structured JSON outputs. Default models: `claude-sonnet-5-5` for extraction, drafting and claim checking; `claude-haiku-5-5` for query planning and ICP parsing; each overridable per pipeline stage via config. Token usage recorded per call.
- `CrmConnector`: HubSpot implementation first; find-or-create by normalized domain; idempotent.
- A clock abstraction so freshness, reuse windows, caps and schedules are testable.

### Auth
- Email + password, argon2 hashing.
- Server-side sessions in a Postgres sessions table, referenced by an httpOnly cookie. "Remember me" → 30-day session; otherwise a browser-session cookie. Logout deletes the session. Sessions survive restarts.
- Personal API tokens (hashed at rest, revocable) for MCP.

### Pipeline
- Stages: Plan (ICP filters → 10–20 search queries) → Discover (search, funding RSS, job boards → candidate domains; dedupe by normalized domain; apply Exclusions) → Fetch (up to ~8 pages per Company) → Extract (Facts and Signals with source URL and evidence quote) → Verify → Score → Draft on demand.
- Research reuse: a Company researched within 7 days (configurable) is reused; older research is re-fetched, and pages with an unchanged content hash skip extraction. "Dig deeper" and the weekly watchlist refresh always fetch fresh.
- One failed page or Company never fails a Search; retries with backoff; partial results shown.
- Live progress over SSE (cookie-authenticated).
- Prompts live in versioned files; the prompt version is recorded with every output and eval run.

### Verification
- Normalize both texts (Unicode NFKC, collapse whitespace, unify quote characters, lowercase), then fuzzy partial-ratio match evidence against saved page text.
- similarity ≥ 0.90 → `verified`; 0.75–0.90 → `unverified`; < 0.75 → `rejected`. Evidence shorter than 20 characters must match exactly. Thresholds configurable and tuned by the eval suite.
- Freshness rules per Signal type (e.g. funding "recent" ≤ 9 months, hiring ≤ 60 days) affect only timing score and recency labels, never Fact state.
- A Signal references exactly one primary Fact; Corroborating Facts from other sources are linked and raise confidence (not many-to-many).
- A Fact report is a separate record; it never changes Fact state automatically.
- A Fact without source URL and evidence is never displayed or used.

### Scoring
- Scores belong to Matches (one Company within one Search): fit, timing, overall, explanation generated from matched rules. Never stored on Company or Account.
- Account detail shows the most recent Match, labelled with its Search's ICP/query.
- Per-ICP weights for fit vs timing.
- Dismissal reasons are a fixed enum: `too_small`, `too_large`, `wrong_industry`, `wrong_location`, `competitor`, `existing_customer`, `bad_timing`, `other`, plus optional free text. Rule-based penalties map reasons to ICP dimensions (e.g. after ≥ 3 `too_small`, Companies below the median size of dismissed ones get a fit penalty). `competitor` and `existing_customer` also add the domain to the user's exclusion list.
- Detailed scoring formula to be decided at the start of M2.

### Exclusions
- Discovery silently excludes Accounts with status `approved`, `contacted` or `dismissed`, exclusion-list entries, and (if connected) CRM Companies.
- CSV uploads and seed Companies keep excluded Companies but badge them.

### Accounts, Drafts and Approval
- Account status: `new`, `reviewing`, `approved`, `contacted`, `dismissed`. Approving any Draft sets `approved`; `contacted` is set only by an explicit user action in the app.
- A Draft is one piece of outreach (first email, a follow-up, or a LinkedIn note) for one Account and contact role, with a version history; edits and regenerations append versions.
- Variants are sibling Drafts for the same slot; approving one closes the others.
- A Sequence is an ordered set of Drafts approved as a whole.
- Approval targets a specific version and writes an audit entry; if a CRM is connected, Approval triggers the sync.
- Claim checker: extract claims from the Draft, map each to a verified Fact id; unmapped → rewrite once, then flag. Detailed design decided at the start of M3.

### Data model (main entities)
- users, sessions, api_tokens, seller_profiles, icps, exclusions, searches, companies, matches (search × company scores), pages, facts, fact_corroborations, fact_reports, signals, accounts (user × company status/notes/dismissal), contacts_suggested, drafts + draft_versions, sequences, watchlists + watchlist_items, integrations (encrypted tokens), audit_log, eval_runs, usage records.

### REST API
- Prefix `/api/v1`, as in PRD §10, plus: logout and session endpoints, personal API token management, Account "mark contacted", and data deletion. Account state endpoints are keyed by Company but scoped to the current user.

### Limits and privacy
- Per user: ≤ 2 concurrent Searches, ≤ 100 Companies per Search, monthly estimated-cost cap (default $20) blocking new Searches; caps never interrupt a running Search. All configurable via env.
- "Delete my data" removes all user-owned rows; shared Company research remains.
- No personal email storage by default; suggested contacts only from the Company's own pages.

### Delivery
- Built milestone by milestone (M0–M7 per PRD §14); each milestone stops at its "done when" check for user review before the next begins.

## Testing Decisions

- Good tests exercise external behaviour through the seam a user or client would use and assert on observable outcomes (responses, persisted state visible through the API, events emitted). They do not assert on internal calls, private functions or table layouts.
- **Primary seam: the REST API**, called in-process, against real Postgres and Redis in Docker, with arq jobs executed inline so a Search completes within the test. This covers auth and session persistence, Exclusions, research reuse, Fact states as surfaced, Match scoring and explanations, dismissal penalties, Draft versioning, Variant/Sequence Approval rules, Account status transitions, usage caps, data deletion and CRM sync behaviour.
- **Fakes at the external ports**: `SearchProvider`, `Fetcher`, `LlmClient`, `CrmConnector` and the clock are replaced with deterministic fakes in tests.
- **Second seam: evidence matching**, tested directly with a table of cases (normalization, Unicode, whitespace, quote characters, short-quote exact-match rule, threshold boundaries).
- MCP: a small smoke suite confirming each tool maps to the right service behaviour and that no tool can approve, mark contacted or sync to CRM.
- Frontend: Vitest for component logic where needed; a single Playwright end-to-end run of search → Approval.
- No live external APIs in the default test run; real-network tests are opt-in behind a marker.
- Test-first for the high-risk logic: evidence matching, freshness, scoring, claim-to-Fact mapping, Exclusions, Approval rules.
- Evaluation (M4) is separate from correctness tests: a human-verified labelled set of 20–30 Companies with snapshotted pages, run offline and reproducibly, reporting fact precision, hallucination rate, freshness accuracy and claim-check pass rate.
- Prior art: none — greenfield repo.

## Out of Scope

- Sending email or automating LinkedIn; Scout only drafts.
- Verified email addresses or phone numbers; purchased contact data; LinkedIn scraping.
- Team workspaces and roles, billing, multi-tenant SaaS hosting.
- Google login.
- Salesforce, Zoho and Pipedrive connectors; CRM webhooks; Slack.
- Indian company registry enrichment.
- Custom user-defined Signals.
- Templates/snippets for Drafts.
- Daily or real-time alerts.
- Admin view of jobs and errors.

## Further Notes

- Domain vocabulary is defined in GLOSSARY.md; ADR 0001 records the shared-research decision.
- Deferred design questions to raise at the relevant milestone: scoring formula (M2), claim-checker design (M3), HubSpot mapping details (M6).
- Success criteria follow PRD §17.
