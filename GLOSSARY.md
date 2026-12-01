# Scout

Scout finds companies that match a seller's ideal customer, researches them from public sources, and drafts outreach that only uses facts it can prove.

## Companies and accounts

**Company**:
A real business, identified by its normalized domain. Shared research subject, owned by no user.
_Avoid_: Account (when meaning the business itself), lead, prospect

**Account**:
One user's relationship with one Company: its status, notes, dismissal reason and drafts.
_Avoid_: Company, lead, account state

**Account status**:
Where an Account stands in the user's workflow: `new`, `reviewing`, `approved`, `contacted`, `dismissed`. `approved` means a draft was approved; `contacted` means the user has confirmed they actually reached out.
_Avoid_: Stage, lifecycle

## Discovery and ranking

**Search**:
One request to find Companies, started from a plain-English query, a saved ICP, a CSV upload or a seed Company ("find more like this").
_Avoid_: Query, run, job

**Match**:
A Company's appearance in one Search, with its fit score, timing score, overall score and explanation. Scores belong to Matches, never to Companies or Accounts.
_Avoid_: Result, hit, ranking

**Exclusion**:
A rule that keeps a Company out of discovery: contacted, dismissed, on an exclusion list, or already in the connected CRM. Applies silently to discovery; explicitly requested Companies are shown with a badge instead.
_Avoid_: Filter, blocklist

## Evidence

**Fact**:
A single claim about a Company, carrying the exact evidence quote and the source page it came from.
_Avoid_: Data point, insight, attribute

**Signal**:
A dated Fact that indicates buying timing (funding, hiring, launch, leadership change, expansion, partnership, tech change, award/event). Always backed by one primary Fact.
_Avoid_: Trigger, event, intent

**Corroborating Fact**:
A Fact from a different source that supports the same claim as a Signal's primary Fact, raising its confidence.
_Avoid_: Duplicate, confirmation

**Fact state**:
Whether a Fact's evidence was found in its saved source: `verified` (found), `unverified` (near miss, hidden by default), `rejected` (not found). Freshness never changes Fact state.
_Avoid_: Status, validity

**Fact report**:
A user's claim that a displayed Fact is wrong. Recorded alongside the Fact; does not change Fact state by itself.
_Avoid_: Flag, correction

## Outreach

**Draft**:
One piece of outreach text for one Account and contact role, such as a first email, a follow-up or a LinkedIn note. Has a version history; every edit or regeneration is a new version.
_Avoid_: Email, message, template

**Claim**:
A factual statement inside a Draft (about the Company or the seller). Each Claim is mapped to a verified Fact (or to the seller profile) or is unmapped.
_Avoid_: Statement, assertion

**Claim check**:
The pass over a Draft that extracts its Claims and maps each to a verified Fact. Unmapped Claims are rewritten once, then flagged. See `docs/adr/0003-claim-checker.md`.
_Avoid_: Fact check, validation

**Variant**:
An alternative Draft for the same slot. Approving one closes its siblings.
_Avoid_: Option, alternative

**Sequence**:
An ordered set of Drafts (first email plus follow-ups) approved as a whole.
_Avoid_: Cadence, campaign, drip

**Approval**:
A user's sign-off on a specific Draft version (or Sequence), which moves the Account to `approved` and is recorded in the audit log.
_Avoid_: Send, publish

## Agent access

**API token**:
A personal secret a user creates in Settings so an agent can use Scout over MCP as that user. Shown once, stored only as a hash, revocable. Gives the agent the read tools plus three narrow writes: `draft_email` (saves a pending Draft), `add_to_watchlist` and `export_accounts`. It can never approve a Draft, mark an Account contacted or sync to a CRM.
_Avoid_: Key, password, session

## CRM

**Integration**:
A user's connection to an outside service; today only HubSpot. Connected by OAuth in Settings -> Integrations, with its tokens stored encrypted. Optional: disconnecting deletes the tokens and nothing else in Scout depends on it. See ADR 0004 for how Scout maps to HubSpot.
_Avoid_: Plugin, sync (sync is what Approval does with a connected one)

**CrmSync**:
The record of sending one approved Draft version to the connected CRM: pending, running, synced or failed, with the error and the CRM ids it already got so a retry resumes instead of repeating. A failed one is shown in Settings -> Integrations and can be retried; a synced one is never sent again. Its CRM ids are forgotten if the HubSpot connection ends or moves to another portal.
_Avoid_: Export, push

## Monitoring

**Watchlist**:
A named list of Companies one user wants to be told about. Holds Companies (not Accounts); adding one needs a Company the user already knows (they have an Account for it or one of their Searches matched it). Adding a Company counts every Signal it already has as seen.
_Avoid_: Favorites, tracking list

**Signal alert**:
A Signal on a watched Company that the user has not seen before, found when the Company is re-researched. Each alert is emailed once, in a Digest. A Signal is "the same one" across re-researches by a stable key, not by id.
_Avoid_: Notification, trigger

**Digest**:
The one email per user that lists their new Signal alerts, grouped by Company, with a link to each Account and its latest Drafts. Sent after the weekly refresh or a manual refresh; an alert is marked delivered only after the email was accepted.
_Avoid_: Newsletter, summary email

**Dig deeper**:
Re-researching one Company now with fresh page fetches and a few extra pages, ignoring the research reuse window. Only for a Company the user knows.
_Avoid_: Refresh (that is the weekly watchlist re-research), deep research

**Research reuse window**:
How long (default 7 days) a finished research of a Company is returned as is instead of being fetched again, for whichever user asks. A thin research (low data) is never reused, so it is retried. Dig deeper and the weekly watchlist refresh ignore the window.
_Avoid_: Cache, TTL
