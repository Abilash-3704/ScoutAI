# Company research is shared; Accounts and Matches are per user

Companies, their fetched pages, Facts and Signals form a single global research cache with no owning user, while everything that reflects a user's judgement or context (Accounts, Matches, Drafts, ICPs, Fact reports) carries a `user_id`. We chose this so a Company researched once can be reused by any later Search (within a freshness window) instead of re-fetching and re-extracting per user, which cuts cost and keeps us polite to target sites; the price is that a Fact report or correction cannot silently mutate shared Facts, and splitting research per user later would require a data migration.

Known limitation: an industry Exclusion is matched against the verified `description` Fact of a Company that has already been researched. A candidate Company nobody has researched yet has no description, so industry Exclusions cannot hide it before it is researched; domain and company Exclusions always apply.
