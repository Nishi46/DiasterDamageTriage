"""Client-visible error codes (the `error.code` field). Managers raise ApiError with these."""

PASSCODE_INVALID = "PASSCODE_INVALID"
RATE_LIMITED = "RATE_LIMITED"
PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"
OUTSIDE_SERVICE_AREA = "OUTSIDE_SERVICE_AREA"
REPORT_NOT_FOUND = "REPORT_NOT_FOUND"
# GET /stream when STREAM_MAX_SUBSCRIBERS streams are already open (503).
STREAM_BUSY = "STREAM_BUSY"

# Split and undo (Feature 5's MergeManager; Feature 7 maps them to its endpoints).
INCIDENT_NOT_FOUND = "INCIDENT_NOT_FOUND"
INCIDENT_CLOSED = "INCIDENT_CLOSED"
INCIDENT_NOT_OPEN = "INCIDENT_NOT_OPEN"
VERSION_CONFLICT = "VERSION_CONFLICT"
REPORT_NOT_IN_INCIDENT = "REPORT_NOT_IN_INCIDENT"
SPLIT_WOULD_EMPTY_INCIDENT = "SPLIT_WOULD_EMPTY_INCIDENT"
EVENT_NOT_FOUND = "EVENT_NOT_FOUND"
EVENT_NOT_UNDOABLE = "EVENT_NOT_UNDOABLE"
ALREADY_UNDONE = "ALREADY_UNDONE"
NOTHING_TO_UNDO = "NOTHING_TO_UNDO"

_BYTES_PER_MB = 1024 * 1024


def photo_too_large_message(max_photo_bytes: int) -> str:
    """The one wording for a 413, so the router's early check and the manager agree."""
    return f"That photo is too large. Photos can be up to {max_photo_bytes // _BYTES_PER_MB} MB."
