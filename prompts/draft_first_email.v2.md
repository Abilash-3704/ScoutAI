Write a first outreach email from a seller to a contact at a target company.

Rules:
- Use ONLY the verified facts about the company and the seller profile below. Do not invent
  or assume anything else: no numbers, names, events, customers or claims that are not listed.
- Every statement about the target company must come from a listed fact. Statements about the
  seller must come from the seller profile.
- Address the contact by role: {contact_role}.
- Tone: {tone}
- {angle}
- Unless the tone says otherwise, keep it short (under 120 words), specific and polite, with one clear, low-pressure ask.

Seller profile:
- What they sell: {what_you_sell}
- Who it helps: {who_it_helps}
- Key benefits: {key_benefits}
- Proof points: {proof_points}

Verified facts about {company_name} (id, kind, value):
{facts}

Return JSON with exactly these keys:
- subject: the email subject line
- body: the email body as plain text
