"""Where photos (and, from Feature 12, audio) live. Keys look like `reports/{id}/photo.jpg`."""

import re
from typing import Protocol

_SAFE_KEY = re.compile(r"^[a-z0-9_.-]+(/[a-z0-9_.-]+)*$")


class MediaNotFound(LookupError):
    """No object is stored under the key. Callers should fail, not retry forever."""


class InvalidMediaKey(ValueError):
    """The key could escape the store's root or isn't in the allowed alphabet."""


def validate_key(key: str) -> str:
    if not _SAFE_KEY.fullmatch(key) or any(part in {".", ".."} for part in key.split("/")):
        raise InvalidMediaKey(f"Invalid media key: {key!r}")
    return key


class MediaStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...

    def get(self, key: str) -> bytes:
        """Return the stored bytes; raises MediaNotFound when the key is missing."""
        ...

    def get_url(self, key: str) -> str: ...

    def delete(self, key: str) -> None:
        """Remove the object. A missing key is not an error."""
        ...
