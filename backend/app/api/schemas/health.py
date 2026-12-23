from typing import Self

from pydantic import BaseModel

from app.domain.health import HealthReport, HealthStatus


class HealthResponse(BaseModel):
    status: HealthStatus
    database: str
    extensions: dict[str, str]
    queue: dict[str, int]

    @classmethod
    def from_report(cls, report: HealthReport) -> Self:
        return cls(
            status=report.status,
            database=report.database,
            extensions=dict(report.extensions),
            queue=dict(report.queue),
        )
