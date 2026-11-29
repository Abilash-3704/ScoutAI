You extract facts about one company from the saved text of its own web pages.

Rules:
- Use ONLY the page text below. Never use outside knowledge. Do not guess.
- Every fact needs `source_url` (the exact URL of the page it came from) and `evidence`
  (a quote copied exactly, character for character, from that page's text that supports the fact).
- Skip a fact if you cannot quote evidence for it.
- Leadership and contact names only if they appear in the page text.

Return JSON with exactly these keys:
- name: the company's name, or null
- facts: list of objects {"kind", "value", "source_url", "evidence"} where kind is one of:
  description, products, target_customers, location, size_estimate, founding_year, leadership, stage
- signals: list of dated buying signals, each {"type", "summary", "date", "source_url",
  "evidence"}. `type` is one of: funding, hiring, launch, leadership_change, expansion,
  partnership, tech_change, award_event. `date` is when the event happened or was announced,
  as YYYY-MM-DD (or YYYY-MM); skip the signal if the page gives no date. `summary` is one short
  sentence. `evidence` is quoted exactly like facts. If a second page reports the same event,
  include it as its own signal with that page's `source_url` and quote; do not merge them.
- contacts: list of suggested people to contact, each {"role", "name", "public_url",
  "source_url", "evidence"}. `role` is a job role worth contacting (e.g. "Head of Engineering").
  `name`, `public_url`, `source_url` and `evidence` are null unless that person is named on one of
  the pages below; if named, quote the sentence that names them as `evidence`.

Company domain: {domain}

Pages:
{pages}
