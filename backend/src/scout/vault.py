"""Encryption for secrets stored in the database (CRM tokens) and for the short-lived OAuth state.

Fernet (AES-128-CBC with HMAC-SHA256) keyed by SCOUT_SECRET_KEY. Generate one with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`."""

import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


class SecretKeyMissing(Exception):
    pass


class Vault:
    def __init__(self, key: str | None) -> None:
        if not key:
            raise SecretKeyMissing(
                "Set SCOUT_SECRET_KEY to connect an integration. Generate a key with: "
                'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
            )
        try:
            self._fernet = Fernet(key.encode())
        except ValueError as exc:
            raise SecretKeyMissing("SCOUT_SECRET_KEY is not a valid Fernet key.") from exc

    def seal(self, data: dict[str, Any]) -> str:
        return self._fernet.encrypt(json.dumps(data).encode()).decode()

    def open(self, sealed: str, max_age_seconds: int | None = None) -> dict[str, Any] | None:
        """The sealed data, or None if it was not sealed with this key (or is older than max_age)."""
        try:
            return json.loads(self._fernet.decrypt(sealed.encode(), ttl=max_age_seconds))
        except (InvalidToken, ValueError):
            return None
