"""The HubSpot adapter for `CrmConnector` (OAuth only so far; record sync arrives with Approval).

Mapping decisions are in docs/adr/0004-hubspot-mapping.md."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx

from scout.crm import CrmError, CrmNotConfigured, CrmTokens

AUTHORIZE_URL = "https://app.hubspot.com/oauth/authorize"
API = "https://api.hubapi.com"
SCOPES = ("oauth", "crm.objects.companies.read", "crm.objects.companies.write")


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
