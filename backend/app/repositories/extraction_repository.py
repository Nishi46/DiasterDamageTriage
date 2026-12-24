"""`report_extractions` access for the extraction worker. Never commits; never writes `reports`.

Rows are insert-only. A "cache hit" is a succeeded row for the same prompt version and
embedding model, either for this report or for any report with the same content hash.
"""

import logging
import uuid
from collections.abc import Iterable
from typing import Any, Final

from pydantic import ValidationError
from sqlalchemy import Select, func, insert, or_, select
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from app.domain.enums import ExtractionErrorCode, ExtractionStatus
from app.domain.extraction_records import (
    EMBEDDING_RATE_LIMITED_KEY,
    SAVED_GENERATION_KEY,
    NewFailedExtraction,
    NewSucceededExtraction,
    SavedGeneration,
    StoredExtraction,
    StoredReport,
)
from app.extraction.schema import ExtractionOutput
from app.models.reports import Report, ReportExtraction
from app.repositories.shared_sql import CURRENT_EXTRACTION_ORDER

logger = logging.getLogger(__name__)

# Failed rows whose answer was valid and only the embedding was stopped; only these may
# carry a generation worth reusing.
_EMBEDDING_STOPPED_CODES: Final = (
    ExtractionErrorCode.DEFERRED,
    ExtractionErrorCode.EMBEDDING_FAILED,
)

_STORED_COLUMNS = (
    ReportExtraction.id,
    func.coalesce(ReportExtraction.source_extraction_id, ReportExtraction.id).label("root_id"),
    ReportExtraction.report_id,
    ReportExtraction.model,
    ReportExtraction.prompt_version,
    ReportExtraction.raw_output,
    ReportExtraction.embedding,
    ReportExtraction.embedding_model,
    ReportExtraction.latency_ms,
)


def _succeeded() -> Select[*tuple[Any, ...]]:
    return select(*_STORED_COLUMNS).where(ReportExtraction.status == ExtractionStatus.SUCCEEDED)


def _floats(values: Iterable[Any]) -> list[float]:
    return [float(v) for v in values]


def _stored(row: Row[Any]) -> StoredExtraction:
    return StoredExtraction(
        id=row.id,
        root_id=row.root_id,
        report_id=row.report_id,
        model=row.model,
        prompt_version=row.prompt_version,
        output=ExtractionOutput.model_validate(row.raw_output),
        embedding=_floats(row.embedding),
        embedding_model=row.embedding_model,
        latency_ms=row.latency_ms,
    )


class ExtractionRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def load_report(self, report_id: uuid.UUID) -> StoredReport | None:
        row = self._session.execute(
            select(
                Report.id,
                Report.text,
                Report.photo_key,
                Report.audio_key,
                Report.content_hash,
                Report.deleted_at,
            ).where(Report.id == report_id)
        ).one_or_none()
        if row is None:
            return None
        return StoredReport(
            report_id=row.id,
            text=row.text,
            photo_key=row.photo_key,
            audio_key=row.audio_key,
            content_hash=row.content_hash,
            deleted=row.deleted_at is not None,
        )

    def succeeded_for_report(
        self, report_id: uuid.UUID, prompt_version: str, embedding_model: str
    ) -> StoredExtraction | None:
        row = self._session.execute(
            _succeeded()
            .where(
                ReportExtraction.report_id == report_id,
                ReportExtraction.prompt_version == prompt_version,
                ReportExtraction.embedding_model == embedding_model,
            )
            .order_by(ReportExtraction.created_at.desc())
            .limit(1)
        ).one_or_none()
        return None if row is None else _stored(row)

    def succeeded_for_content(
        self, content_hash: str, prompt_version: str, embedding_model: str
    ) -> StoredExtraction | None:
        row = self._session.execute(
            _succeeded()
            .join(Report, Report.id == ReportExtraction.report_id)
            .where(
                Report.content_hash == content_hash,
                ReportExtraction.prompt_version == prompt_version,
                ReportExtraction.embedding_model == embedding_model,
            )
            .order_by(*CURRENT_EXTRACTION_ORDER)
            .limit(1)
        ).one_or_none()
        return None if row is None else _stored(row)

    def current_for_report(self, report_id: uuid.UUID) -> StoredExtraction | None:
        """The report's current extraction: its newest succeeded row, whatever its version."""
        row = self._session.execute(
            _succeeded()
            .where(ReportExtraction.report_id == report_id)
            .order_by(*CURRENT_EXTRACTION_ORDER)
            .limit(1)
        ).one_or_none()
        return None if row is None else _stored(row)

    def by_id(self, extraction_id: uuid.UUID) -> StoredExtraction | None:
        row = self._session.execute(
            _succeeded().where(ReportExtraction.id == extraction_id)
        ).one_or_none()
        return None if row is None else _stored(row)

    def embedding_rate_limit_deferrals(self, report_id: uuid.UUID, prompt_version: str) -> int:
        """How many runs of this report Gemini's embedding 429s have deferred. Counted from
        the rows, so it survives worker restarts."""
        count: int = (
            self._session.scalar(
                select(func.count())
                .select_from(ReportExtraction)
                .where(
                    ReportExtraction.report_id == report_id,
                    ReportExtraction.prompt_version == prompt_version,
                    ReportExtraction.status == ExtractionStatus.FAILED,
                    ReportExtraction.error.startswith(f"{ExtractionErrorCode.DEFERRED}: "),
                    ReportExtraction.raw_output[EMBEDDING_RATE_LIMITED_KEY].as_boolean().is_(True),
                )
            )
            or 0
        )
        return count

    def saved_generation(self, report_id: uuid.UUID, prompt_version: str) -> SavedGeneration | None:
        """The newest valid answer an earlier run of this report kept because its embedding
        was stopped."""
        row = self._session.execute(
            select(ReportExtraction.raw_output, ReportExtraction.model, ReportExtraction.latency_ms)
            .where(
                ReportExtraction.report_id == report_id,
                ReportExtraction.prompt_version == prompt_version,
                ReportExtraction.status == ExtractionStatus.FAILED,
                ReportExtraction.raw_output.has_key(SAVED_GENERATION_KEY),
                or_(
                    *(
                        ReportExtraction.error.startswith(f"{code}: ", autoescape=True)
                        for code in _EMBEDDING_STOPPED_CODES
                    )
                ),
            )
            .order_by(ReportExtraction.created_at.desc(), ReportExtraction.id.desc())
            .limit(1)
        ).one_or_none()
        if row is None:
            return None
        try:
            output = ExtractionOutput.model_validate(row.raw_output[SAVED_GENERATION_KEY])
        except ValidationError:
            # Saved under an older schema: generating again is the safe fallback.
            logger.warning(
                "Saved generation for report %s no longer validates; generating again",
                report_id,
                exc_info=True,
            )
            return None
        return SavedGeneration(output=output, model=row.model, latency_ms=row.latency_ms)

    def insert_succeeded(self, new: NewSucceededExtraction) -> uuid.UUID:
        """Raises IntegrityError when the report already has a succeeded row for this
        prompt version and embedding model (`idx_report_extractions_succeeded_unique`)."""
        output = new.output.model_dump(mode="json")
        extraction_id: uuid.UUID = self._session.execute(
            insert(ReportExtraction)
            .values(
                report_id=new.report_id,
                status=ExtractionStatus.SUCCEEDED.value,
                model=new.model,
                prompt_version=new.prompt_version,
                damage_type=new.output.damage_type.value,
                severity=new.output.severity.value,
                hazards=output["hazards"],
                raw_output=output,
                embedding=new.embedding,
                embedding_model=new.embedding_model,
                latency_ms=new.latency_ms,
                gemini_calls=new.gemini_calls,
                source_extraction_id=new.source_extraction_id,
            )
            .returning(ReportExtraction.id)
        ).scalar_one()
        return extraction_id

    def insert_failed(self, new: NewFailedExtraction) -> uuid.UUID:
        extraction_id: uuid.UUID = self._session.execute(
            insert(ReportExtraction)
            .values(
                report_id=new.report_id,
                status=ExtractionStatus.FAILED.value,
                model=new.model,
                prompt_version=new.prompt_version,
                error=new.error,
                latency_ms=new.latency_ms,
                gemini_calls=new.gemini_calls,
                raw_output=new.raw_output,
            )
            .returning(ReportExtraction.id)
        ).scalar_one()
        return extraction_id
