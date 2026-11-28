# PRD: Scout — AI sales research agent

> Working name: `Scout` (rename freely).
> This document is the build spec to hand to Claude Code.

---

## 1. Summary

Scout finds companies that match a seller's ideal customer, researches each one from public sources, extracts **verified** facts and buying signals (funding, hiring, launches…), ranks the companies by fit and timing, and drafts personalized outreach that only uses facts it can prove. A human approves everything before it leaves the system.

Users interact through:
1. **Web app** (React) — search, review, draft, approve, monitor.
2. **MCP server** — use Scout from Claude, Cursor and other agents.
3. **Optional CRM sync** — HubSpot as the first connector; the product works fully without it.

**Core principles**
- Every fact carries its source URL and exact quote, from extraction to email.
- Nothing is sent or synced without human approval.
- Public sources only; no LinkedIn scraping, no bulk sending, no purchased contact data.

---

## 2. Problem

Good outreach requires researching each company (what they do, what changed recently, who to contact), which takes 15–30 minutes per company across websites, careers pages and news. People either skip it and send generic emails that get ignored, or research only a handful of companies.

Asking a chatbot is a one-off: no verification, no memory of who was already contacted, no monitoring for new signals, no workflow.

**Goal:** turn "research 20 companies and write tailored emails" from a day of work into a few minutes, with every claim backed by a source.

---

## 3. Users

- **Founders doing their own sales** — little time, no budget for expensive tools.
- **Small sales teams (1–5 people)** at startups.
- **Agencies, freelancers and recruiters** looking for companies that are growing or hiring.

### Core user stories
1. As a user, I describe my ideal customer in plain English and get a ranked list of matching companies with reasons.
2. As a user, I open a company and see recent buying signals, each with a source link.
3. As a user, I get a personalized email draft that only mentions verified facts, edit it and approve it.
4. As a user, I never see companies I've already contacted or dismissed.
5. As a user, I add companies to a watchlist and get a weekly digest of new signals.
6. As a user, I ask Claude "find 20 companies like X and draft intros" and it uses Scout via MCP.
7. As a user, I optionally connect HubSpot so approved accounts appear there.

---

## 4. Goals and non-goals

### Goals (v1)
- Plain-English ICP → ranked list of matching companies.
- Research 20 companies in ≤ 5 minutes with live progress.
- ≥ 95% of displayed facts verifiably present in their saved source.
- Email drafts where every factual claim maps to a verified fact.
- Full workflow without any CRM; HubSpot sync optional.
- MCP server exposing core actions.
- Runs locally on macOS/Linux via Docker Compose.

### Non-goals (v1)
- Verified email addresses or phone numbers (contact *roles* and public names only).
- Sending emails or automating LinkedIn.
- Large proprietary contact database.
- Team workspaces, billing, multi-tenant SaaS hosting.
- Salesforce/Zoho/Pipedrive connectors (designed for, built later).

---

## 5. Product flow (what users do and what happens internally)

| # | Step | User does / sees | Internally |
|---|---|---|---|
| 1 | Setup | Describes what they sell and their ideal customer; optionally connects HubSpot | Store seller profile; LLM converts ICP text into structured filters; store OAuth token encrypted |
| 2 | Search | Types a query, uses a saved ICP, uploads a CSV, or pastes a company for "more like this" | Query planner (LLM) generates 10–20 search queries; discovery workers query search API, funding-news feeds, job boards; dedupe by domain; filter out contacted/dismissed/CRM companies; enqueue research jobs |
| 3 | Research | Watches companies appear and fill in live | Workers (parallel) fetch website, careers, blog, news, GitHub (cache first, robots.txt respected); save raw text + URL + date; LLM extracts structured facts with exact quotes; progress via SSE |
| 4 | Verify and rank | Sees a ranked list with fit/timing reasons and verified badges | Evidence check (quote must exist in saved text), freshness check, cross-source confidence; fit score + timing score with explanations |
| 5 | Review | Opens an account; can "dig deeper" or dismiss with a reason | Load from DB; "dig deeper" queues extra pages; dismissal reasons stored and used in scoring |
| 6 | Draft | Picks a contact role; gets a draft; edits, changes tone, generates variants or a sequence | LLM receives only verified facts + seller profile; claim checker maps every factual statement to a verified fact, rewrites or flags otherwise; version history saved |
| 7 | Approve | Approves (and sends to HubSpot if connected) or copies/export | Status → approved; if CRM connected: find-or-create company, add contact role and note with draft + sources; audit log entry |
| 8 | Monitor | Adds to watchlist; receives weekly digest; clicks to updated draft | Scheduler re-researches watchlisted companies weekly; diff against stored facts; only new signals alert; email digest |
| — | Via MCP | Uses Scout from Claude | MCP tools call the same backend; CRM sync still requires approval in the app |

---

## 6. Features

Items marked **(later)** are post-v1.

### 6.1 Account setup and profile
- Sign up / log in (email + password; Google **(later)**)
- Seller profile: what you sell, who it helps, key benefits, proof points
- ICP in plain English → structured filters (location, industry, size, stage, tech, desired signals), editable
- Multiple saved ICPs
- Exclusion lists (companies, domains, industries)
- Team workspaces and roles **(later)**

### 6.2 Discovery
- Plain-English search; one-click search from saved ICP
- "Find more like this" from a company URL
- CSV upload of a company list (name and/or domain) for enrichment and scoring
- Sources: web search API, funding-news RSS, public job boards, company sites
- Dedupe by normalized domain
- Auto-exclude contacted, dismissed, excluded and (if connected) CRM companies
- Configurable result count (default 20, max 100)

### 6.3 Research and enrichment
- Company profile: description, products, target customers, location, size estimate, founding year
- Funding history from public announcements/news
- Hiring data from careers pages and public job-board APIs (Greenhouse, Lever, Ashby)
- Launches/announcements from blog, changelog, press pages
- Tech stack detection from website HTML/scripts and GitHub
- Leadership/team info from the company's own pages
- Indian company registry details where available **(later)**
- Raw pages saved with URL and fetch time
- Parallel workers; page cache; robots.txt and per-domain rate limits
- "Dig deeper" on a single company

### 6.4 Buying signals
- Types: `funding`, `hiring`, `launch`, `leadership_change`, `expansion`, `partnership`, `tech_change`, `award_event`
- Each signal: type, summary, date, source URL, exact quote, confidence
- Strength and recency labels
- Custom user-defined signals in plain English **(later)**

### 6.5 Verification and trust
- Evidence check: quote must be found (exact or near-exact match) in saved source text, else fact is rejected
- Freshness rules per signal type (e.g. funding "recent" ≤ 9 months, hiring ≤ 60 days)
- Cross-source confirmation raises confidence
- Fact states: `verified`, `unverified`, `rejected`; UI hides unverified by default
- "Facts verified" metric per search and overall
- "Report wrong fact" button

### 6.6 Scoring and ranking
- Fit score (0–100) vs. ICP filters
- Timing score (0–100) from signal strength and recency
- Overall score with plain-language explanation
- Adjustable weights per ICP
- Dismissal reasons influence future ranking (simple rule-based penalties in v1)
- Sort/filter by score, signal type, location, size, stage

### 6.7 Account detail
- Overview, why it matched, score breakdown
- Signals timeline with sources
- Suggested contact roles; public names/profile links only if found on the company's own pages
- Notes, status (`new`, `reviewing`, `approved`, `contacted`, `dismissed`), activity history

### 6.8 Outreach drafting
- First email from verified facts + seller profile
- Claim checker on every draft
- Tones: friendly, formal, short, direct
- 2–3 variants; subject line suggestions
- Follow-up sequence (e.g. day 1, 4, 10)
- LinkedIn connection note text (user sends manually)
- Inline edit, regenerate, version history
- Templates/snippets **(later)**

### 6.9 Review and approval
- Drafts queue
- Approve / edit / reject with reason
- Bulk approve for high-confidence accounts
- Copy to clipboard; CSV export
- Audit log (who, what, when, which version)

### 6.10 CRM integration (optional)
- Settings → Integrations: connect/disconnect HubSpot via OAuth
- `CrmConnector` interface; HubSpot implementation first
- On approve: find-or-create company by domain (duplicate check), add contact role, add note with draft + sources
- Read CRM companies to exclude from discovery
- App fully functional with no connector
- Zoho, Salesforce, Pipedrive connectors **(later)**; webhooks **(later)**; Slack **(later)**

### 6.11 Watchlists and monitoring
- Add/remove companies to watchlists
- Weekly re-research job
- Diff detection; only new signals alert
- Weekly email digest with links to accounts and refreshed drafts
- Daily/real-time alerts for priority accounts **(later)**

### 6.12 MCP server
- Tools: `search_accounts`, `get_account`, `list_signals`, `draft_email`, `add_to_watchlist`, `export_accounts`
- Same backend, verification and scoring
- No tool can sync to CRM or mark as contacted without in-app approval
- Clear, agent-friendly descriptions and error messages

### 6.13 Dashboard and analytics
- Home: accounts found, hot signals, drafts waiting, facts verified
- Search history with saved results
- Approval rates by signal type and email tone; dismissal reasons
- Usage and cost: search calls, LLM tokens, estimated cost per search

### 6.14 Quality and evaluation
- Hand-labeled test set (20–30 companies with known facts)
- Metrics: fact precision, hallucination rate, signal freshness accuracy, claim-check pass rate
- Eval runner script; results shown on an Evaluation page
- Regression run when prompts or models change

### 6.15 Platform, safety and admin
- Encrypted OAuth tokens and secrets
- Per-user rate and usage limits
- Job retries; one failed page never fails a whole search
- Live progress over SSE
- Data deletion; no personal email storage by default
- Built-in collection rules: robots.txt, per-domain delays, no LinkedIn
- Admin view of jobs and errors **(later)**

---

## 7. Architecture

```
 React web app        Claude / agents (MCP)
        \                   /
         \                 /
          FastAPI backend ─── MCP server (same services)
           |      |      \
           |      |       └── CRM connector (optional: HubSpot)
           |      |
           |   SSE progress
           |
      Job queue (Redis + arq)
           |
   ┌───────┴─────────────────────────────┐
   | Workers                              |
   |  discovery → fetch → extract →       |
   |  verify → score → (draft on demand)  |
   └───────┬─────────────────────────────┘
           |
   Postgres (accounts, pages, facts, signals, drafts, audit)
   Scheduler (weekly watchlist refresh, digests)
```

### Pipeline stages
1. **Plan**: ICP filters → search queries (LLM).
2. **Discover**: search API, RSS, job boards → candidate domains (dedupe, exclude).
3. **Fetch**: per company, fetch up to ~8 pages (home, about, pricing/product, careers, blog/press, news results, GitHub). Cache by URL; respect robots.txt; ≥ 2 s between requests to the same domain.
4. **Extract**: LLM returns JSON (strict schema) with facts and signals, each with `source_url` and `evidence` quote.
5. **Verify**: normalize text; fuzzy-match evidence in saved page text (threshold e.g. ≥ 0.9 similarity); apply freshness rules; cross-source confidence.
6. **Score**: fit + timing, explanations generated from the matched rules.
7. **Draft** (on demand): LLM with verified facts + seller profile → email; **claim checker** LLM pass extracts claims from the draft and maps each to a fact ID; unmapped claims → rewrite once, then flag.

---

## 8. Tech stack

| Area | Choice |
|---|---|
| Backend | Python 3.11+, FastAPI, Pydantic |
| Jobs | Redis + arq (async workers), scheduler via arq cron |
| Database | Postgres (SQLAlchemy/SQLModel + Alembic migrations) |
| Fetching | httpx, readability-style HTML→text (e.g. trafilatura), robots.txt parser |
| LLM | Claude API via the Anthropic Python SDK (model configurable), structured JSON outputs |
| Search | Pluggable `SearchProvider` interface (e.g. Tavily, Exa, Brave Search or SerpAPI; check current free tiers) |
| Job boards | Greenhouse, Lever, Ashby public posting APIs |
| Tech detection | Simple rules over HTML/scripts/headers (Wappalyzer-style) + GitHub REST API |
| Frontend | React + TypeScript + Vite, Tailwind CSS + shadcn/ui, TanStack Query, Motion for subtle animations |
| Real-time | Server-Sent Events |
| MCP | Official MCP Python SDK |
| CRM | `CrmConnector` interface; HubSpot API (OAuth) |
| Email digest | SMTP (e.g. a dev SMTP like Mailpit locally) |
| Testing | pytest (backend), Vitest + Playwright (frontend) |
| Packaging | Docker Compose (api, worker, postgres, redis, web) |

Runs on macOS (Docker Desktop or OrbStack) and Linux.

---

## 9. Data model (main tables)

- **users**: id, email, password_hash, created_at
- **seller_profiles**: id, user_id, product_description, audience, benefits, proof_points
- **icps**: id, user_id, name, raw_text, filters_json, weights_json
- **searches**: id, user_id, icp_id, query_text, status, requested_count, created_at, cost_json
- **companies**: id, domain (unique), name, description, location, size_estimate, founded_year, tech_stack_json, last_researched_at
- **search_results**: id, search_id, company_id, fit_score, timing_score, score, explanation
- **pages**: id, company_id, url, kind (home/careers/blog/news/github/…), fetched_at, text, content_hash
- **facts**: id, company_id, page_id, kind, value_json, evidence, state (verified/unverified/rejected), confidence, extracted_at
- **signals**: id, company_id, fact_id, type, summary, date, strength
- **account_states**: id, user_id, company_id, status, notes, dismiss_reason, updated_at
- **contacts_suggested**: id, company_id, role, name (nullable), public_url (nullable), source_page_id
- **drafts**: id, user_id, company_id, contact_role, tone, subject, body, version, fact_ids_json, claim_check_json, status
- **watchlists** / **watchlist_items**
- **integrations**: id, user_id, provider, encrypted_tokens, connected_at
- **audit_log**: id, user_id, action, entity, entity_id, details_json, created_at
- **eval_runs**: id, created_at, model, prompt_version, metrics_json

---

## 10. REST API (prefix `/api/v1`)

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/signup`, `/auth/login` | Auth |
| GET/PUT | `/profile` | Seller profile |
| GET/POST/PUT/DELETE | `/icps` | Manage ICPs (POST parses raw text to filters) |
| POST | `/searches` | Start search `{query?, icp_id?, count, seed_domain?}` |
| POST | `/searches/upload` | CSV upload |
| GET | `/searches/{id}` | Status + ranked results |
| GET | `/searches/{id}/events` | SSE progress stream |
| GET | `/companies/{id}` | Account detail (profile, signals, facts, contacts, state) |
| POST | `/companies/{id}/dig-deeper` | Extra research |
| PUT | `/companies/{id}/state` | Status, notes, dismiss reason |
| POST | `/facts/{id}/report` | Report wrong fact |
| POST | `/drafts` | Generate `{company_id, contact_role, tone, variants?, sequence?}` |
| PUT | `/drafts/{id}` | Edit (new version) |
| POST | `/drafts/{id}/approve` | Approve (+ CRM sync if connected) |
| POST | `/drafts/{id}/reject` | Reject with reason |
| GET | `/drafts?status=pending` | Drafts queue |
| GET/POST/DELETE | `/watchlists`, `/watchlists/{id}/items` | Watchlists |
| GET | `/export?search_id=` | CSV export |
| GET/POST/DELETE | `/integrations/hubspot` | Connect (OAuth), status, disconnect |
| GET | `/dashboard`, `/analytics` | Stats |
| GET | `/eval/runs` | Evaluation results |

---

## 11. MCP tools

| Tool | Input | Output |
|---|---|---|
| `search_accounts` | `query` or `icp_name`, `count` | ranked companies with scores and top signals (waits or returns a search id + partial results) |
| `get_account` | `domain` or `company_id` | profile, verified signals with sources, suggested roles |
| `list_signals` | `domain`, `types?`, `since?` | verified signals |
| `draft_email` | `domain`, `contact_role`, `tone?` | draft + list of facts used + claim-check result; saved as pending in app |
| `add_to_watchlist` | `domain`, `watchlist?` | confirmation |
| `export_accounts` | `search_id` | CSV text or download link |

Rules: no tool approves drafts or syncs to CRM; errors are actionable ("No search found with id X. Recent searches: …").

---

## 12. Screens

1. **Onboarding**: seller profile → ICP (shows parsed filters for confirmation) → optional HubSpot connect.
2. **Search & results**: query bar, stat cards, ranked account list filling in live, filters/sort.
3. **Account detail**: overview, score breakdown, signals timeline with sources, suggested contacts, notes/status, "dig deeper", "draft email".
4. **Draft editor**: draft with highlighted claims linked to source facts, tone/variants, sequence tab, approve/reject.
5. **Drafts queue**: all pending drafts, bulk approve.
6. **Watchlists & alerts**: watched companies, latest new signals.
7. **Dashboard**: key stats, search history, approval analytics, usage/cost.
8. **Evaluation**: latest metrics, history per prompt/model version.
9. **Settings**: profile, ICPs, exclusions, integrations, data deletion.

UI: clean developer-tool look, light and dark mode, subtle animations (rows sliding in during research, score count-up, claim highlights), `prefers-reduced-motion` respected.

---

## 13. Non-functional requirements

| Area | Requirement |
|---|---|
| Speed | 20 companies researched in ≤ 5 min; first results visible in ≤ 30 s |
| Accuracy | ≥ 95% fact precision on test set; ≤ 2% of drafts with unmapped claims after rewrite |
| Cost | Track per search; target a low cost per 20-company search with caching |
| Reliability | Retries with backoff; partial results shown if some companies fail |
| Politeness | robots.txt respected; ≥ 2 s per-domain delay; identifiable user agent |
| Privacy | No personal email storage by default; data deletion endpoint |
| Security | Hashed passwords; encrypted OAuth tokens; secrets via env vars |
| Observability | Structured logs; per-stage timings; LLM token usage per call |

---

## 14. Milestones

Each ends with something runnable.

### M0 — Skeleton (1–2 days)
Docker Compose (api, worker, postgres, redis, web), auth, seller profile, ICP parsing endpoint, empty React shell.
**Done when:** a user can sign up, save a profile and see their ICP parsed into filters.

### M1 — Single-company research (3–4 days)
Fetcher with cache and robots.txt, page storage, LLM extraction with evidence, verification, account detail page.
**Done when:** entering one domain produces a verified profile and signals with sources.

### M2 — Discovery and ranking (3–4 days)
Query planner, search provider, job boards, funding feeds, dedupe/exclusions, parallel workers, scoring with explanations, SSE live results page.
**Done when:** a plain-English query returns 20 ranked companies with live progress.

### M3 — Drafting and approval (3–4 days)
Draft generation, claim checker, tones/variants/sequence, draft editor with claim highlights, drafts queue, approve/reject, statuses, CSV export, audit log.
**Done when:** a user goes from search to an approved, claim-checked email without a CRM.

### M4 — Evaluation (2 days)
Labeled test set, eval runner, Evaluation page, "report wrong fact".
**Done when:** metrics are computed and shown for the current prompt/model.

### M5 — Watchlists and MCP (3 days)
Watchlists, weekly refresh, diffing, email digest; MCP server with all tools.
**Done when:** Claude can search and draft via MCP, and a re-run detects a new signal and sends a digest.

### M6 — Optional HubSpot connector (2–3 days)
`CrmConnector` interface, HubSpot OAuth, find-or-create by domain, notes, CRM-based exclusions, Settings → Integrations.
**Done when:** approving with HubSpot connected creates/updates records with no duplicates; disconnecting leaves the app fully working.

### M7 — Dashboard, polish and demo (3–4 days)
Dashboard and analytics, UI polish and animations, README with setup and GIFs, demo recording.

**Estimated total:** ~4–6 weeks part-time.

---

## 15. Demo plan

1. Type: "B2B SaaS startups in Bengaluru that raised in the last 6 months and are hiring backend engineers."
2. Show companies streaming in with progress and verified-facts counter.
3. Open the top account: why it matched, signals with source links.
4. Generate a draft; hover a sentence to show the fact and source it came from; switch tone; approve.
5. In Claude (MCP): "Find 10 companies like this one and draft intros for the top 3."
6. Show the Evaluation page: fact precision and hallucination rate.
7. Optional: connect HubSpot and show the approved account appearing there without duplicates.

Target: 2–3 minute video plus README GIFs.

---

## 16. Risks and mitigations

| Risk | Mitigation |
|---|---|
| LLM hallucinates facts | Evidence check against saved text; claim checker on drafts; eval metrics |
| Thin public data for some companies | Show "low data" label; rank lower; allow CSV/manual notes |
| Search API limits/costs | Pluggable providers; caching; per-user limits |
| Sites blocking or slow | Timeouts, retries, partial results; respect robots.txt |
| Legal/privacy concerns | Public company data only; no LinkedIn scraping; no personal email storage; no sending |
| Stale data | Freshness rules; `last_researched_at`; watchlist refresh |
| CRM duplicates | Find-or-create by normalized domain; idempotent sync |

---

## 17. Success criteria (v1)

- [ ] Plain-English query → 20 ranked, explained companies in ≤ 5 min.
- [ ] ≥ 95% fact precision on the labeled test set.
- [ ] Every approved draft passes the claim checker.
- [ ] Full flow works with no CRM; HubSpot sync works when connected, with no duplicates.
- [ ] MCP tools usable from Claude for search and drafting.
- [ ] Watchlist refresh detects a new signal and sends a digest.
- [ ] Fresh setup works from the README with Docker Compose.

---

## 18. Notes for Claude Code

- Build milestone by milestone; don't start the next until the "done when" check passes.
- Keep external services behind interfaces (`SearchProvider`, `Fetcher`, `LlmClient`, `CrmConnector`) so they can be mocked in tests.
- Every fact must keep `source_url` and `evidence`; never display or use a fact without them.
- Prompts live in versioned files (`prompts/extract_v1.md` etc.) and their version is recorded with outputs and eval runs.
- Prefer clear, explicit code; this is a learning project.
- Ask before changing the tech stack, data model or the approval rules.
