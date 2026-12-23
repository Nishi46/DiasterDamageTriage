"""Who is sending a report: a resident, or the simulator with a valid token (contracts R6, R11).

W1 seam: plan task 10 (deferred to F9/F11) replaces `get_intake_access` with the real check:
`X-Simulator-Token` grants simulator rights, and `X-Intake-Passcode` is required when
INTAKE_PASSCODE is set (401 PASSCODE_INVALID, compared with hmac.compare_digest). Until then
every request is a resident and no passcode is asked for, which matches GET /config's
`passcode_required: false` locally.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class IntakeAccess:
    simulator: bool = False


RESIDENT_ACCESS = IntakeAccess(simulator=False)


def get_intake_access() -> IntakeAccess:
    return RESIDENT_ACCESS
