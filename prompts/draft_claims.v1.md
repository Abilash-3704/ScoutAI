Extract every factual claim in this outreach email, and map each to its support.

A claim is any statement that could be true or false about the target company (what it does,
size, location, funding, hiring, technology, news) or about the seller (what it sells, results,
customers). Greetings, questions and requests are not claims.

For each claim return:
- text: the exact words of the claim, copied verbatim from the email
- source: "fact" if a verified company fact below supports it, "profile" if the seller profile
  supports it, or "none" if neither does
- fact_id: the id of the supporting company fact when source is "fact", otherwise null

Only map a claim to a fact that really says the same thing. If unsure, use "none".

Seller profile:
- What they sell: {what_you_sell}
- Who it helps: {who_it_helps}
- Key benefits: {key_benefits}
- Proof points: {proof_points}

Verified facts about the company (id, kind, value):
{facts}

Email:
{body}

Return JSON: {"claims": [{"text": "...", "source": "fact|profile|none", "fact_id": 1}]}
