from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, Field, StringConstraints

from app.domain.auth import DISPLAY_NAME_MAX_LENGTH, DispatcherSession

# Generous cap so a huge body can't be hashed; the real password is far shorter.
PASSWORD_MAX_LENGTH = 200


class LoginRequest(BaseModel):
    password: str = Field(max_length=PASSWORD_MAX_LENGTH)
    display_name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=DISPLAY_NAME_MAX_LENGTH),
    ]


class SessionResponse(BaseModel):
    display_name: str
    expires_at: datetime

    @classmethod
    def from_session(cls, session: DispatcherSession) -> Self:
        return cls(display_name=session.display_name, expires_at=session.expires_at)
