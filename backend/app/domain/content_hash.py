"""The replay-cache key (contracts R5, R12). The one implementation: never re-implement it.

content_hash = sha256_hex(normalized_text + photo_sha256_hex + audio_sha256_hex), where
- normalized_text is Unicode NFC, trimmed, with every whitespace run collapsed to one space
  ("" when there is no text);
- photo_sha256_hex is the SHA-256 hex digest of the photo bytes exactly as uploaded (before the
  server re-encodes them, so a Pillow upgrade never changes the hash), or "" with no photo;
- audio_sha256_hex is the same for audio ("" until Feature 12).
"""

import hashlib
import re
import unicodedata

_WHITESPACE_RUN = re.compile(r"\s+")


def normalize_text(text: str | None) -> str:
    if text is None:
        return ""
    return _WHITESPACE_RUN.sub(" ", unicodedata.normalize("NFC", text).strip())


def _sha256_hex_or_empty(data: bytes | None) -> str:
    return "" if data is None else hashlib.sha256(data).hexdigest()


def content_hash(text: str | None, photo: bytes | None, audio: bytes | None) -> str:
    material = normalize_text(text) + _sha256_hex_or_empty(photo) + _sha256_hex_or_empty(audio)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()
