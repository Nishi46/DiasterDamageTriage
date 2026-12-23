"""Client-visible error codes (the `error.code` field). Managers raise ApiError with these."""

PASSCODE_INVALID = "PASSCODE_INVALID"
RATE_LIMITED = "RATE_LIMITED"
PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"
OUTSIDE_SERVICE_AREA = "OUTSIDE_SERVICE_AREA"
REPORT_NOT_FOUND = "REPORT_NOT_FOUND"

_BYTES_PER_MB = 1024 * 1024


def photo_too_large_message(max_photo_bytes: int) -> str:
    """The one wording for a 413, so the router's early check and the manager agree."""
    return f"That photo is too large. Photos can be up to {max_photo_bytes // _BYTES_PER_MB} MB."
