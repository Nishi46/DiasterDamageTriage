"""Signs and checks the dispatcher session cookie.

The signature comes from itsdangerous; expiry is checked here against an injected
`now` (rather than itsdangerous's own clock) so tests can move time precisely.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from itsdangerous import BadSignature, URLSafeSerializer

from app.domain.auth import DispatcherSession

# Separates these signatures from anything else that might ever share the secret.
_SALT = "dispatch-session"


def _require_aware(moment: datetime) -> None:
    if moment.tzinfo is None:
        raise ValueError("session timestamps need a timezone (use UTC)")


class SessionTokens:
    def __init__(self, *, secret: str, ttl: timedelta) -> None:
        self._serializer = URLSafeSerializer(secret, salt=_SALT)
        self._ttl = ttl

    def sign(self, display_name: str, now: datetime) -> str:
        _require_aware(now)
        payload = {"display_name": display_name, "issued_at": now.timestamp()}
        return self._serializer.dumps(payload)

    def verify(self, token: str, now: datetime) -> DispatcherSession | None:
        """The session, or None for a tampered, malformed, expired or foreign token."""
        _require_aware(now)
        try:
            payload: Any = self._serializer.loads(token)
        except BadSignature:
            return None
        session = self._session_from(payload)
        if session is None or not session.issued_at <= now <= session.expires_at:
            return None
        return session

    def _session_from(self, payload: Any) -> DispatcherSession | None:
        if not isinstance(payload, dict):
            return None
        name = payload.get("display_name")
        issued = payload.get("issued_at")
        if not isinstance(name, str) or not isinstance(issued, int | float):
            return None
        issued_at = datetime.fromtimestamp(issued, tz=UTC)
        return DispatcherSession(
            display_name=name, issued_at=issued_at, expires_at=issued_at + self._ttl
        )
