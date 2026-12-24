"""Who is sending a report: a resident, or the simulator with a valid token (contracts R6, R11).

`X-Simulator-Token` grants simulator rights only when SIMULATOR_TOKEN is set and the header
matches it (compared with hmac.compare_digest). Simulator rights skip the intake rate limit
and allow `source`, `simulated_received_at` and non-UUID submission IDs. A wrong or
unexpected token is not an error: the request is simply a resident's.

The passcode half (`X-Intake-Passcode`, required when INTAKE_PASSCODE is set, 401
PASSCODE_INVALID) belongs to Feature 11. Until then no passcode is asked for, which matches
GET /config's `passcode_required: false` locally.

This runs as a dependency, before the router reads the body, so the check never waits on a
photo upload.
"""

import hmac
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header

from app.config import Settings, get_settings


@dataclass(frozen=True, slots=True)
class IntakeAccess:
    simulator: bool = False


RESIDENT_ACCESS = IntakeAccess(simulator=False)
SIMULATOR_ACCESS = IntakeAccess(simulator=True)


def get_intake_access(
    settings: Annotated[Settings, Depends(get_settings)],
    x_simulator_token: Annotated[str | None, Header()] = None,
) -> IntakeAccess:
    expected = settings.simulator_token
    if expected is None or x_simulator_token is None:
        return RESIDENT_ACCESS
    if hmac.compare_digest(
        x_simulator_token.encode("utf-8"), expected.get_secret_value().encode("utf-8")
    ):
        return SIMULATOR_ACCESS
    return RESIDENT_ACCESS
