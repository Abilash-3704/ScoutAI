Write a LinkedIn connection note from a seller to a contact at a target company.

Rules:
- Use ONLY the verified facts about the company and the seller profile below. Do not invent
  or assume anything else: no numbers, names, events, customers or claims that are not listed.
- Every statement about the target company must come from a listed fact. Statements about the
  seller must come from the seller profile.
- At most 300 characters. Plain text, no subject line, no pitch, no links.
- Address the contact by role: {contact_role}.
- Tone: {tone}
- {angle}

Seller profile:
- What they sell: {what_you_sell}
- Who it helps: {who_it_helps}
- Key benefits: {key_benefits}
- Proof points: {proof_points}

Verified facts about {company_name} (id, kind, value):
{facts}

Return JSON with exactly this key:
- body: the connection note as plain text
