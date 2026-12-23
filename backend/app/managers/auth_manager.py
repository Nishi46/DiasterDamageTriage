"""Dispatcher sign-in: one shared password, a display name, and a signed session cookie."""

import hmac
from collections.abc import Callable
from datetime import datetime

from app.domain.auth import (
    DISPLAY_NAME_MAX_LENGTH,
    DispatcherSession,
    LoginFailure,
    LoginRejected,
    LoginResult,
    LoginSucceeded,
)
from app.rate_limit import RateLimiter
from app.security.session_token import SessionTokens

DISPATCHER_LOGIN_BUCKET = "dispatcher_login"


class AuthManager:
    def __init__(
        self,
        *,
        password: str | None,
        tokens: SessionTokens | None,
        limiter: RateLimiter,
        clock: Callable[[], datetime],
    ) -> None:
        # An empty password counts as unset: it must never let a blank form sign in.
        self._password = password.encode() if password else None
        self._tokens = tokens
        self._limiter = limiter
        self._clock = clock

    def login(self, password: str, display_name: str, client_ip: str) -> LoginResult:
        if self._password is None or self._tokens is None:
            return LoginRejected(LoginFailure.LOGIN_DISABLED)
        # Every attempt counts, right or wrong, so the limit is checked before anything else.
        decision = self._limiter.hit(DISPATCHER_LOGIN_BUCKET, client_ip)
        if not decision.allowed:
            return LoginRejected(LoginFailure.RATE_LIMITED, retry_after_s=decision.retry_after_s)
        name = display_name.strip()
        if not 1 <= len(name) <= DISPLAY_NAME_MAX_LENGTH:
            return LoginRejected(LoginFailure.INVALID_DISPLAY_NAME)
        if not hmac.compare_digest(password.encode(), self._password):
            return LoginRejected(LoginFailure.INVALID_PASSWORD)
        now = self._clock()
        token = self._tokens.sign(name, now)
        session = self._tokens.verify(token, now)
        assert session is not None, "a token signed just now must verify"
        return LoginSucceeded(session=session, token=token)

    def read(self, token: str | None) -> DispatcherSession | None:
        # Unsetting the password signs everyone out, not just new logins.
        if not token or self._tokens is None or self._password is None:
            return None
        return self._tokens.verify(token, self._clock())
