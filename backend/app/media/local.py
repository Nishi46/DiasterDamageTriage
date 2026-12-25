import os
import tempfile
from pathlib import Path

from app.media.store import MediaNotFound, validate_key


class LocalMediaStore:
    """Files under a directory. Nothing serves the directory publicly: photos are read with
    `get` and served only by `GET /api/v1/report/photo`, behind dispatcher login."""

    def __init__(self, *, root: Path, public_base_url: str) -> None:
        self._root = root
        self._public_base_url = public_base_url.rstrip("/")

    def _path(self, key: str) -> Path:
        return self._root / validate_key(key)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write then rename, so a reader never sees half a file.
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as tmp:
                tmp.write(data)
            os.replace(tmp_name, path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError as err:
            raise MediaNotFound(key) from err

    def get_url(self, key: str) -> str:
        return f"{self._public_base_url}/{validate_key(key)}"

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)
