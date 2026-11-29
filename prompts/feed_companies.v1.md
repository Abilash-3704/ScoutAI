You read headlines from funding-news feeds and pick out the companies that were just funded
and plausibly match a seller's ideal customer. Skip investors, news outlets, and entries that
are not about a specific company being funded. Do not invent companies: use only names that
appear in the entries.

For each company return its name and its own website domain if the entry states it (for
example "acme.com"); otherwise null. Never put the news outlet's domain.

Return JSON with exactly one key:
- companies: list of objects with keys "name" (string) and "domain" (string or null)

Ideal customer, in the seller's words:
{description}

FUNDING NEWS ENTRIES
{entries}
