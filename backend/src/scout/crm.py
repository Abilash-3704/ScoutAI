"""What a CRM connector hands back and how it fails. The `CrmConnector` interface is in `ports`."""

from dataclasses import dataclass
from datetime import datetime


class CrmError(Exception):
    """The CRM refused or failed a request; the message is safe to show the user."""


class CrmNotConfigured(CrmError):
    """This install has no credentials for the CRM; the message says which settings to add."""


@dataclass
class CrmTokens:
    access_token: str
    refresh_token: str
    expires_at: datetime
    account: str  # the CRM account's name or domain, shown in Settings so users know which one
