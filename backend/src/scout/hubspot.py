"""The HubSpot adapter for `CrmConnector`: OAuth, company find-or-create, notes and the company list.

Mapping decisions are in docs/adr/0004-hubspot-mapping.md."""

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx

from scout.companies import normalize_domain
from scout.crm import CrmError, CrmNotConfigured, CrmTokens

AUTHORIZE_URL = "https://app.hubspot.com/oauth/authorize"
API = "https://api.hubapi.com"
SCOPES = ("oauth", "crm.objects.companies.read", "crm.objects.companies.write")
NOTE_TO_COMPANY = 190  # HubSpot's built-in association type id
PAGE = 100


class HttpHubSpot:
    def __init__(
        self,
        client: httpx.AsyncClient,
        client_id: str | None,
        client_secret: str | None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client
        self._client_id = client_id
        self._client_secret = client_secret
        self._now = now

    def _require_credentials(self) -> None:
        if not (self._client_id and self._client_secret):
            raise CrmNotConfigured(
                "HubSpot is not set up on this install. Create a HubSpot app and set "
                "SCOUT_HUBSPOT_CLIENT_ID and SCOUT_HUBSPOT_CLIENT_SECRET."
            )

    def authorize_url(self, state: str, redirect_uri: str) -> str:
        self._require_credentials()
        query = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": redirect_uri,
                "scope": " ".join(SCOPES),
                "state": state,
            }
        )
        return f"{AUTHORIZE_URL}?{query}"

    async def exchange_code(self, code: str, redirect_uri: str) -> CrmTokens:
        self._require_credentials()
        try:
            response = await self._client.post(
                f"{API}/oauth/v1/token",
                data={
                    "grant_type": "authorization_code",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "redirect_uri": redirect_uri,
                    "code": code,
                },
            )
            if response.status_code >= 400:
                raise CrmError("HubSpot rejected the authorisation. Try connecting again.")
            body = response.json()
            access = body["access_token"]
            info = await self._client.get(f"{API}/oauth/v1/access-tokens/{access}")
            portal = info.json() if info.status_code < 400 else {}
            return CrmTokens(
                access_token=access,
                refresh_token=body["refresh_token"],
                expires_at=self._now() + timedelta(seconds=int(body["expires_in"])),
                account=portal.get("hub_domain") or str(portal.get("hub_id") or "HubSpot"),
            )
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise CrmError("Could not reach HubSpot. Try connecting again.") from exc

    async def refresh_tokens(self, refresh_token: str) -> CrmTokens:
        self._require_credentials()
        try:
            response = await self._client.post(
                f"{API}/oauth/v1/token",
                data={
                    "grant_type": "refresh_token",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": refresh_token,
                },
            )
            if response.status_code >= 400:
                raise CrmError("HubSpot no longer accepts this connection. Reconnect HubSpot.")
            body = response.json()
            return CrmTokens(
                access_token=body["access_token"],
                refresh_token=body["refresh_token"],
                expires_at=self._now() + timedelta(seconds=int(body["expires_in"])),
                account="",
            )
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise CrmError("Could not reach HubSpot to renew the connection.") from exc

    async def _call(self, access_token: str, method: str, path: str, body: dict) -> dict:
        try:
            response = await self._client.request(
                method,
                f"{API}{path}",
                json=body,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if response.status_code in (401, 403):
                raise CrmError("HubSpot refused the request. Reconnect HubSpot in Settings.")
            if response.status_code == 429:
                raise CrmError("HubSpot is rate limiting Scout; retry in a minute.")
            if response.status_code >= 400:
                raise CrmError(f"HubSpot returned an error ({response.status_code}).")
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise CrmError("Could not reach HubSpot.") from exc

    async def _search(self, access_token: str, filters: list[dict]) -> AsyncIterator[dict]:
        after: str | None = None
        while True:
            body: dict = {
                "filterGroups": [{"filters": filters}],
                "properties": ["domain"],
                "limit": PAGE,
            }
            if after:
                body["after"] = after
            page = await self._call(access_token, "POST", "/crm/v3/objects/companies/search", body)
            for row in page.get("results", []):
                yield row
            after = ((page.get("paging") or {}).get("next") or {}).get("after")
            if not after:
                return

    async def find_or_create_company(
        self, access_token: str, domain: str, name: str | None = None
    ) -> str:
        async for row in self._search(
            access_token, [{"propertyName": "domain", "operator": "EQ", "value": domain}]
        ):
            return str(row["id"])
        properties = {"domain": domain} | ({"name": name} if name else {})
        created = await self._call(
            access_token, "POST", "/crm/v3/objects/companies", {"properties": properties}
        )
        return str(created["id"])

    async def add_note(self, access_token: str, company_id: str, text: str) -> str:
        created = await self._call(
            access_token,
            "POST",
            "/crm/v3/objects/notes",
            {
                "properties": {"hs_note_body": text, "hs_timestamp": self._now().isoformat()},
                "associations": [
                    {
                        "to": {"id": company_id},
                        "types": [
                            {
                                "associationCategory": "HUBSPOT_DEFINED",
                                "associationTypeId": NOTE_TO_COMPANY,
                            }
                        ],
                    }
                ],
            },
        )
        return str(created["id"])

    async def company_domains(self, access_token: str) -> set[str]:
        domains: set[str] = set()
        async for row in self._search(
            access_token, [{"propertyName": "domain", "operator": "HAS_PROPERTY"}]
        ):
            domain = normalize_domain(str((row.get("properties") or {}).get("domain") or ""))
            if domain:
                domains.add(domain)
        return domains
