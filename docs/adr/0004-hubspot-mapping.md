# How Scout maps onto HubSpot

Decided at the start of the HubSpot tickets (M6). Connection is T24; sync on Approval and CRM Exclusions are T25 (`scout.crm_sync`): one `crm_syncs` row per approved Draft version records the CRM ids already obtained, so a retry resumes rather than repeats, and failures stay on the row (visible and retryable in Settings) without affecting the Approval.

- **Company identity**: a Scout Company matches a HubSpot company by its `domain` property, compared in normalized form (lower-case, no scheme, no `www.`). Sync is find-or-create on that value, so repeated Approvals never create duplicates.
- **Contact role**: Scout rarely knows a person's email, and HubSpot de-duplicates contacts by email. So the suggested role (name and title) goes into the note body, not into a HubSpot Contact record. No Contacts are created.
- **Note**: each Approval adds one HubSpot Note associated with the company: the approved Draft text plus the source URLs of the Facts it used. Approval of a specific Draft version is the idempotency key, so re-syncing does not add a second note.
- **Exclusions**: Companies are read from HubSpot by domain (paged search on the `domain` property) and held for discovery to skip; Scout stores no copy of the CRM beyond that.
- **Scopes**: `oauth`, `crm.objects.companies.read`, `crm.objects.companies.write`. Notes are created through the companies write scope; add `crm.objects.contacts.*` only if Contacts are ever created.
- **Tokens**: HubSpot access tokens last 30 minutes. Both tokens and the expiry are stored sealed with `SCOUT_SECRET_KEY` (Fernet) in `integrations.encrypted_tokens`; the connector refreshes on use. The portal's domain is stored in clear for display in Settings.
- **One connection per user**, scoped like every other user-owned row. Disconnecting deletes the row; it does not revoke the token at HubSpot, and records already written stay in the CRM.
