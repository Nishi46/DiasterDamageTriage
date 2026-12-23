"""The multipart form for POST /reports, and the receipt sent back.

The router parses the body itself (so the passcode and size checks run first), then calls
`ReportForm.parse`. Cross-field rules are checked there so every error names its field.
"""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError

from app.domain.enums import LocationSource, SourceType
from app.domain.geo import LonLat
from app.domain.intake import MAX_TEXT_LENGTH, ReportReceipt, SubmitReportCommand
from app.domain.location import ClientLocation

SIMULATOR_SUBMISSION_ID_MAX = 200
SIMULATOR_SOURCES = (SourceType.SIMULATOR, SourceType.EVAL)


def _as_utc(value: datetime) -> datetime:
    # The contract says UTC; a timestamp without an offset is read as UTC rather than rejected.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class ReportForm(BaseModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False, frozen=True)

    client_submission_id: str
    text: str | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0)
    location_source: Literal["gps", "manual", "none"]
    exif_latitude: float | None = Field(default=None, ge=-90, le=90)
    exif_longitude: float | None = Field(default=None, ge=-180, le=180)
    exif_taken_at: datetime | None = None
    submitted_at: datetime
    source: SourceType | None = None
    simulated_received_at: datetime | None = None

    @field_validator("client_submission_id")
    @classmethod
    def _submission_id_format(cls, value: str, info: ValidationInfo) -> str:
        simulator = bool((info.context or {}).get("simulator"))
        if simulator:
            # Feature 9 sends IDs like "sim:<run_id>:<n>".
            if not value.strip() or len(value) > SIMULATOR_SUBMISSION_ID_MAX:
                raise ValueError(f"must be between 1 and {SIMULATOR_SUBMISSION_ID_MAX} characters")
            return value
        try:
            return str(uuid.UUID(value))
        except ValueError:
            raise ValueError("must be a UUID") from None

    @field_validator("text")
    @classmethod
    def _trim_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            return None
        if len(trimmed) > MAX_TEXT_LENGTH:
            raise ValueError(f"must be at most {MAX_TEXT_LENGTH:,} characters")
        return trimmed

    @field_validator("exif_taken_at", "submitted_at", "simulated_received_at")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _as_utc(value)

    @field_validator("source")
    @classmethod
    def _simulator_source(cls, value: SourceType | None) -> SourceType | None:
        if value is not None and value not in SIMULATOR_SOURCES:
            raise ValueError("must be simulator or eval")
        return value

    @classmethod
    def parse(cls, data: dict[str, Any], *, simulator: bool, has_photo: bool) -> Self:
        """Validate the form. Raises ValidationError whose every error names a field."""
        form = cls.model_validate(data, context={"simulator": simulator})
        problems = form._cross_field_problems(simulator=simulator, has_photo=has_photo)
        if problems:
            raise ValidationError.from_exception_data(
                cls.__name__,
                [
                    InitErrorDetails(
                        type=PydanticCustomError("value_error", message),
                        loc=(field,),
                        input=data.get(field),
                    )
                    for field, message in problems
                ],
            )
        return form

    def _cross_field_problems(self, *, simulator: bool, has_photo: bool) -> list[tuple[str, str]]:
        problems: list[tuple[str, str]] = []
        if self.text is None and not has_photo:
            problems.append(("text", "Add a photo or a description."))
        has_lat, has_lon = self.latitude is not None, self.longitude is not None
        if has_lat != has_lon:
            missing = "longitude" if has_lat else "latitude"
            problems.append((missing, "latitude and longitude must be sent together"))
        if self.location_source == "none" and (has_lat or has_lon):
            problems.append(("location_source", "none can't be sent with coordinates"))
        if self.location_source != "none" and not (has_lat or has_lon):
            problems.append(
                ("latitude", f"required when location_source is {self.location_source}")
            )
        if self.location_source == "gps" and self.accuracy_m is None:
            problems.append(("accuracy_m", "required when location_source is gps"))
        if (self.exif_latitude is None) != (self.exif_longitude is None):
            missing = "exif_longitude" if self.exif_latitude is not None else "exif_latitude"
            problems.append((missing, "exif_latitude and exif_longitude must be sent together"))
        if not simulator:
            if self.source is not None:
                problems.append(("source", "not allowed"))
            if self.simulated_received_at is not None:
                problems.append(("simulated_received_at", "not allowed"))
        return problems

    def to_command(
        self, *, photo: bytes | None, client_ip: str, simulator: bool
    ) -> SubmitReportCommand:
        point = (
            LonLat(lon=self.longitude, lat=self.latitude)
            if self.latitude is not None and self.longitude is not None
            else None
        )
        exif_point = (
            LonLat(lon=self.exif_longitude, lat=self.exif_latitude)
            if self.exif_latitude is not None and self.exif_longitude is not None
            else None
        )
        return SubmitReportCommand(
            client_submission_id=self.client_submission_id,
            text=self.text,
            photo=photo,
            location=ClientLocation(
                source=LocationSource(self.location_source),
                point=point,
                accuracy_m=self.accuracy_m,
            ),
            submitted_at=self.submitted_at,
            client_ip=client_ip,
            exif_point=exif_point,
            exif_taken_at=self.exif_taken_at,
            simulator=simulator,
            source=self.source or (SourceType.SIMULATOR if simulator else SourceType.RESIDENT),
            simulated_received_at=self.simulated_received_at,
        )


class ReportReceiptResponse(BaseModel):
    report_id: uuid.UUID
    client_submission_id: str
    status: str
    location_source: LocationSource
    created_at: datetime

    @classmethod
    def from_receipt(cls, receipt: ReportReceipt) -> Self:
        return cls(
            report_id=receipt.report_id,
            client_submission_id=receipt.client_submission_id,
            status=receipt.status,
            location_source=receipt.location_source,
            created_at=_as_utc(receipt.created_at),
        )
