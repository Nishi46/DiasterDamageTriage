from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.orm import Session


class SystemReader(Protocol):
    def ping(self) -> None: ...

    def installed_extension_versions(self, names: Sequence[str]) -> dict[str, str]: ...


class SystemRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def ping(self) -> None:
        self._session.execute(text("SELECT 1"))

    def installed_extension_versions(self, names: Sequence[str]) -> dict[str, str]:
        rows = self._session.execute(
            text("SELECT extname, extversion FROM pg_extension WHERE extname = ANY(:names)"),
            {"names": list(names)},
        )
        return {str(name): str(version) for name, version in rows}
