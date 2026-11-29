Write a follow-up email (sent on day {day} of the outreach) from a seller to a contact at a target company who has not replied to the first email below.

Rules:
- Use ONLY the verified facts about the company and the seller profile below. Do not invent
  or assume anything else: no numbers, names, events, customers or claims that are not listed.
- Every statement about the target company must come from a listed fact. Statements about the
  seller must come from the seller profile.
- Do not repeat the first email; add one new, relevant point and keep a single low-pressure ask.
- Address the contact by role: {contact_role}.
- Tone: {tone}
- Keep it short (under 80 words).

Seller profile:
- What they sell: {what_you_sell}
- Who it helps: {who_it_helps}
- Key benefits: {key_benefits}
- Proof points: {proof_points}

Verified facts about {company_name} (id, kind, value):
{facts}

First email already sent:
Subject: {previous_subject}

{previous_body}

Return JSON with exactly these keys:
- subject: the follow-up subject line
- body: the follow-up body as plain text
