import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.api.schemas.reports import ReportForm
from app.domain.enums import LocationSource, SourceType
from app.domain.geo import LonLat

SUBMISSION_ID = str(uuid.uuid4())


def form(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "client_submission_id": SUBMISSION_ID,
        "text": "Tree down",
        "latitude": "37.6624",
        "longitude": "-121.8747",
        "accuracy_m": "12",
        "location_source": "gps",
        "submitted_at": "2026-12-22T18:04:11Z",
    }
    data.update(overrides)
    return {k: v for k, v in data.items() if v is not None}


def parse(data: dict[str, Any], *, simulator: bool = False, has_photo: bool = False) -> ReportForm:
    return ReportForm.parse(data, simulator=simulator, has_photo=has_photo)


def error_fields(err: pytest.ExceptionInfo[ValidationError]) -> set[str]:
    return {".".join(str(p) for p in e["loc"]) for e in err.value.errors()}


def test_a_valid_gps_form() -> None:
    parsed = parse(form())
    assert parsed.client_submission_id == SUBMISSION_ID
    assert parsed.submitted_at == datetime(2026, 12, 22, 18, 4, 11, tzinfo=UTC)
    command = parsed.to_command(photo=None, client_ip="1.2.3.4", simulator=False)
    assert command.location.source is LocationSource.GPS
    assert command.location.point == LonLat(lon=-121.8747, lat=37.6624)
    assert command.location.accuracy_m == 12
    assert command.source is SourceType.RESIDENT
    assert command.simulator is False


def test_text_is_trimmed() -> None:
    assert parse(form(text="  Tree down \n")).text == "Tree down"


def test_only_spaces_and_no_photo_is_an_error_on_text() -> None:
    # Edge case 13.
    with pytest.raises(ValidationError) as err:
        parse(form(text="     "))
    assert error_fields(err) == {"text"}


def test_only_spaces_with_a_photo_is_fine() -> None:
    assert parse(form(text="   "), has_photo=True).text is None


def test_text_over_2000_characters() -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(text="x" * 2001))
    assert error_fields(err) == {"text"}
    assert parse(form(text="x" * 2000)).text == "x" * 2000


def test_submission_id_must_be_a_uuid_for_residents() -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(client_submission_id="sim:run:1"))
    assert error_fields(err) == {"client_submission_id"}


def test_simulator_may_send_any_id_up_to_200_characters() -> None:
    assert parse(form(client_submission_id="sim:run:1"), simulator=True).client_submission_id
    with pytest.raises(ValidationError):
        parse(form(client_submission_id="x" * 201), simulator=True)


def test_latitude_without_longitude() -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(longitude=None))
    assert "longitude" in error_fields(err)


def test_gps_needs_accuracy() -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(accuracy_m=None))
    assert error_fields(err) == {"accuracy_m"}


def test_manual_does_not_need_accuracy() -> None:
    parsed = parse(form(location_source="manual", accuracy_m=None))
    assert parsed.location_source == "manual"


def test_none_with_coordinates_is_an_error() -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(location_source="none"))
    assert error_fields(err) == {"location_source"}


def test_none_without_coordinates() -> None:
    parsed = parse(form(location_source="none", latitude=None, longitude=None, accuracy_m=None))
    command = parsed.to_command(photo=None, client_ip="ip", simulator=False)
    assert command.location.point is None


def test_gps_without_coordinates_is_an_error() -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(latitude=None, longitude=None))
    assert "latitude" in error_fields(err)


@pytest.mark.parametrize("source", ["exif", "landmark", "banana"])
def test_client_cannot_send_other_location_sources(source: str) -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(location_source=source))
    assert error_fields(err) == {"location_source"}


@pytest.mark.parametrize(
    ("field", "value"),
    [("latitude", "91"), ("longitude", "-181"), ("accuracy_m", "-1"), ("latitude", "nan")],
)
def test_out_of_range_numbers(field: str, value: str) -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(**{field: value}))
    assert field in error_fields(err)


def test_exif_coordinates_together() -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(exif_latitude="37.66"))
    assert error_fields(err) == {"exif_longitude"}
    parsed = parse(
        form(exif_latitude="37.66", exif_longitude="-121.87", exif_taken_at="2026-12-22T09:30:00")
    )
    command = parsed.to_command(photo=None, client_ip="ip", simulator=False)
    assert command.exif_point == LonLat(lon=-121.87, lat=37.66)
    # No offset: read as UTC.
    assert command.exif_taken_at == datetime(2026, 12, 22, 9, 30, tzinfo=UTC)


def test_missing_required_fields_are_named() -> None:
    with pytest.raises(ValidationError) as err:
        parse({"text": "x"})
    assert {"client_submission_id", "location_source", "submitted_at"} <= error_fields(err)


def test_bad_submitted_at() -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(submitted_at="yesterday"))
    assert error_fields(err) == {"submitted_at"}


def test_offsets_are_converted_to_utc() -> None:
    parsed = parse(form(submitted_at="2026-12-22T10:04:11-08:00"))
    assert parsed.submitted_at == datetime(2026, 12, 22, 18, 4, 11, tzinfo=UTC)


def test_source_and_simulated_received_at_need_simulator_access() -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(source="simulator", simulated_received_at="2026-12-01T00:00:00Z"))
    assert error_fields(err) == {"source", "simulated_received_at"}


def test_simulator_may_send_source_and_received_at() -> None:
    parsed = parse(
        form(source="eval", simulated_received_at="2026-12-01T00:00:00Z"), simulator=True
    )
    command = parsed.to_command(photo=None, client_ip="ip", simulator=True)
    assert command.source is SourceType.EVAL
    assert command.simulated_received_at == datetime(2026, 12, 1, tzinfo=UTC)


def test_simulator_source_defaults_to_simulator() -> None:
    command = parse(form(), simulator=True).to_command(photo=None, client_ip="ip", simulator=True)
    assert command.source is SourceType.SIMULATOR


def test_simulator_cannot_claim_resident_source() -> None:
    with pytest.raises(ValidationError) as err:
        parse(form(source="resident"), simulator=True)
    assert error_fields(err) == {"source"}
