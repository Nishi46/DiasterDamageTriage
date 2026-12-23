"""Dispatcher sign-in results. The session lives only in a signed cookie, never in the database."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

DISPLAY_NAME_MAX_LENGTH = 40


@dataclass(frozen=True, slots=True)
class DispatcherSession:
    display_name: str
    issued_at: datetime
    expires_at: datetime


class LoginFailure(StrEnum):
    INVALID_PASSWORD = "INVALID_PASSWORD"
    RATE_LIMITED = "RATE_LIMITED"
    LOGIN_DISABLED = "LOGIN_DISABLED"
    INVALID_DISPLAY_NAME = "INVALID_DISPLAY_NAME"


@dataclass(frozen=True, slots=True)
class LoginSucceeded:
    session: DispatcherSession
    token: str


@dataclass(frozen=True, slots=True)
class LoginRejected:
    reason: LoginFailure
    retry_after_s: int | None = None


LoginResult = LoginSucceeded | LoginRejected
