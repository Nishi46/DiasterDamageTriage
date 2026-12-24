"""The sheet template and importer (Feature 9 task 7)."""

import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from app.domain.enums import DamageType, LocationSource
from app.domain.geo import BBox, LonLat
from app.evals.dataset import (
    HardCase,
    Split,
    distance_m,
    load_reports,
    parse_licences,
)
from app.evals.sheet import (
    INCIDENT_COLUMNS,
    PHOTO_COLUMNS,
    REPORT_COLUMNS,
    SheetError,
    import_sheet,
    parse_offset,
    write_import,
    write_template,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
README = REPO_ROOT / "evals" / "dataset" / "README.md"
BBOX = BBox(min_lon=-121.95, min_lat=37.61, max_lon=-121.80, max_lat=37.71)
CENTER = LonLat(lon=-121.8747, lat=37.6624)
TYPES = list(DamageType)


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def _incident(number: int, **overrides: str) -> dict[str, str]:
    row = {
        "incident_id": f"inc-{number:03d}",
        "damage_type": TYPES[number % 4].value,
        "severity": "medium",
        "urgent": "yes" if number % 3 == 0 else "no",
        "true_lat": f"{CENTER.lat + number * 0.0005:.6f}",
        "true_lon": f"{CENTER.lon + number * 0.0005:.6f}",
    }
    row.update(overrides)
    return row


def _report(number: int, incident: int, **overrides: str) -> dict[str, str]:
    row = {
        "eval_id": f"r{number:03d}",
        "incident_id": f"inc-{incident:03d}",
        "text": f"Report {number}",
        "location_source": "gps",
        "offset": str(number * 60),
    }
    row.update(overrides)
    return row


def _photo(file: str, **overrides: str) -> dict[str, str]:
    row = {
        "file": file,
        "source": "own photo",
        "licence": "own",
        "no_faces_or_plates": "yes",
    }
    row.update(overrides)
    return row


def _sheet(
    root: Path,
    incidents: list[dict[str, str]],
    reports: list[dict[str, str]],
    photos: list[dict[str, str]] | None = None,
) -> Path:
    sheet = root / "sheet"
    _write_csv(sheet / "incidents.csv", INCIDENT_COLUMNS, incidents)
    _write_csv(sheet / "reports.csv", REPORT_COLUMNS, reports)
    _write_csv(sheet / "photos.csv", PHOTO_COLUMNS, photos or [])
    return sheet


def _big_sheet(root: Path) -> Path:
    """40 incidents (10 per type, a third urgent), two reports each, no splits given."""
    incidents = [_incident(n) for n in range(40)]
    reports = [_report(2 * n + i, n) for n in range(40) for i in range(2)]
    return _sheet(root, incidents, reports)


def _documented_columns(heading: str) -> list[str]:
    text = README.read_text(encoding="utf-8")
    section = text.split(f"### `{heading}`", 1)[1]
    # The first table under the heading is the column reference.
    table = section[section.index("\n|") :].split("\n\n", 1)[0]
    return re.findall(r"^\| `([a-z_]+)`", table, flags=re.MULTILINE)


def test_the_template_headers_equal_the_documented_columns(tmp_path: Path) -> None:
    written = write_template(tmp_path / "sheet")

    headers = {}
    for path in written:
        with path.open(encoding="utf-8") as handle:
            headers[path.name] = next(csv.reader(handle))
    assert headers == {
        "incidents.csv": list(INCIDENT_COLUMNS),
        "reports.csv": list(REPORT_COLUMNS),
        "photos.csv": list(PHOTO_COLUMNS),
    }
    assert _documented_columns("incidents.csv") == list(INCIDENT_COLUMNS)
    assert _documented_columns("reports.csv") == list(REPORT_COLUMNS)
    assert _documented_columns("photos.csv") == list(PHOTO_COLUMNS)


def test_the_template_never_overwrites_a_filled_sheet(tmp_path: Path) -> None:
    sheet = tmp_path / "sheet"
    write_template(sheet)
    (sheet / "reports.csv").write_text("eval_id\nr001\n")

    with pytest.raises(FileExistsError, match=r"reports\.csv"):
        write_template(sheet)
    assert (sheet / "reports.csv").read_text() == "eval_id\nr001\n"


def test_a_generated_position_is_5_to_80_m_from_the_truth_and_inside_the_town(
    tmp_path: Path,
) -> None:
    result = import_sheet(_big_sheet(tmp_path), bbox=BBOX)

    for report in result.reports:
        assert report.lat is not None and report.lon is not None
        gap = distance_m(report.lat, report.lon, report.label.true_lat, report.label.true_lon)
        assert 5 <= gap <= 80
        assert BBOX.contains(LonLat(lon=report.lon, lat=report.lat))
        assert report.accuracy_m is not None and 5 <= report.accuracy_m <= 50


def test_typed_positions_and_accuracies_win(tmp_path: Path) -> None:
    sheet = _sheet(
        tmp_path,
        [_incident(1)],
        [_report(1, 1, lat="37.6631", lon="-121.8741", accuracy_m="7")],
    )

    [report] = import_sheet(sheet, bbox=BBOX).reports

    assert (report.lat, report.lon, report.accuracy_m) == (37.6631, -121.8741, 7.0)


def test_only_gps_gets_an_accuracy_and_none_gets_no_position(tmp_path: Path) -> None:
    sheet = _sheet(
        tmp_path,
        [_incident(1)],
        [
            _report(1, 1, location_source="manual"),
            _report(2, 1, location_source="none"),
            _report(3, 1, location_source="landmark", landmark_text="near the school on Maple"),
        ],
    )

    manual, none, landmark = import_sheet(sheet, bbox=BBOX).reports

    assert manual.lat is not None and manual.accuracy_m is None
    assert none.lat is None and none.location_source is LocationSource.NONE
    assert landmark.lat is None and landmark.landmark_text == "near the school on Maple"


def test_the_same_seed_gives_the_same_output(tmp_path: Path) -> None:
    sheet = _big_sheet(tmp_path)

    first = import_sheet(sheet, bbox=BBOX, seed=7)
    again = import_sheet(sheet, bbox=BBOX, seed=7)
    other = import_sheet(sheet, bbox=BBOX, seed=8)

    assert first == again
    assert [r.lat for r in first.reports] != [r.lat for r in other.reports]


def test_splits_keep_each_incident_whole_and_come_near_60_40_per_type(tmp_path: Path) -> None:
    reports = import_sheet(_big_sheet(tmp_path), bbox=BBOX).reports

    splits_per_incident: dict[str, set[Split]] = defaultdict(set)
    for report in reports:
        splits_per_incident[report.label.true_incident_id].add(report.split)
    assert all(len(splits) == 1 for splits in splits_per_incident.values())

    for damage_type in TYPES:
        incidents = {
            r.label.true_incident_id: r.split for r in reports if r.label.damage_type is damage_type
        }
        dev = sum(1 for split in incidents.values() if split is Split.DEV)
        assert abs(dev - 0.6 * len(incidents)) <= 1, damage_type

    urgent = {r.label.true_incident_id: r.split for r in reports if r.label.urgent}
    assert set(Counter(urgent.values())) == {Split.DEV, Split.TEST}


def test_a_typed_split_wins(tmp_path: Path) -> None:
    sheet = _sheet(tmp_path, [_incident(1, split="test")], [_report(1, 1)])

    [report] = import_sheet(sheet, bbox=BBOX).reports

    assert report.split is Split.TEST


def test_incident_labels_are_copied_onto_every_report(tmp_path: Path) -> None:
    sheet = _sheet(
        tmp_path,
        [
            _incident(
                3,
                urgent="yes",
                road_blocked="yes",
                live_wire="no",
                water_depth="shallow",
                hard_case="cross_type",
                notes="called a tree, really a line",
            )
        ],
        [_report(1, 3), _report(2, 3, offset="1:30")],
    )

    reports = import_sheet(sheet, bbox=BBOX).reports

    assert [r.label.urgent for r in reports] == [True, True]
    for report in reports:
        assert report.label.hazards.road_blocked is True
        assert report.label.hazards.live_wire is False
        assert report.label.hazards.structure_hit is None
        assert report.label.hard_case is HardCase.CROSS_TYPE
        assert report.label.notes == "called a tree, really a line"
    assert reports[1].submitted_offset_s == 90 * 60


def test_a_no_damage_incident_imports_with_a_null_type(tmp_path: Path) -> None:
    sheet = _sheet(tmp_path, [_incident(1, damage_type="none", severity="")], [_report(1, 1)])

    [report] = import_sheet(sheet, bbox=BBOX).reports

    assert report.label.damage_type is None and report.label.severity is None


@pytest.mark.parametrize(
    ("raw", "seconds"), [("0", 0), ("3600", 3600), ("1:30", 5400), ("17:05", 61500)]
)
def test_offsets_parse_as_h_mm_or_seconds(raw: str, seconds: int) -> None:
    assert parse_offset(raw) == seconds


@pytest.mark.parametrize("raw", ["", "1:75", "-5", "1h", "1:3"])
def test_bad_offsets_are_rejected(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_offset(raw)


def test_an_unknown_incident_id_is_an_error_naming_the_row(tmp_path: Path) -> None:
    sheet = _sheet(tmp_path, [_incident(1)], [_report(1, 1), _report(2, 99)])

    with pytest.raises(SheetError, match=r"reports\.csv row 3 \(r002\).*inc-099"):
        import_sheet(sheet, bbox=BBOX)


def test_a_photo_missing_from_photos_csv_is_an_error_naming_the_row(tmp_path: Path) -> None:
    sheet = _sheet(
        tmp_path,
        [_incident(1)],
        [_report(1, 1, photo="oak.jpg"), _report(2, 1, photo="IMG_0042.HEIC")],
        [_photo("oak.jpg")],
    )

    with pytest.raises(SheetError, match=r"reports\.csv row 3 \(r002\).*img-0042\.jpg"):
        import_sheet(sheet, bbox=BBOX)


def test_every_problem_is_listed_at_once(tmp_path: Path) -> None:
    sheet = _sheet(
        tmp_path,
        [_incident(1, damage_type="earthquake"), _incident(2, urgent="maybe")],
        [_report(1, 1, location_source="satellite"), _report(2, 2, offset="soon")],
    )

    with pytest.raises(SheetError) as caught:
        import_sheet(sheet, bbox=BBOX)

    message = str(caught.value)
    for fragment in (
        "incidents.csv row 2",
        "incidents.csv row 3",
        "reports.csv row 2",
        "reports.csv row 3",
    ):
        assert fragment in message


def test_unknown_and_missing_columns_are_errors(tmp_path: Path) -> None:
    sheet = _sheet(tmp_path, [_incident(1)], [_report(1, 1)])
    (sheet / "reports.csv").write_text("eval_id,incident_id,txet\nr001,inc-001,hi\n")

    with pytest.raises(SheetError, match=r"reports\.csv.*txet"):
        import_sheet(sheet, bbox=BBOX)


def test_photo_names_are_prepared_names_and_licences_come_from_photos_csv(tmp_path: Path) -> None:
    sheet = _sheet(
        tmp_path,
        [_incident(1)],
        [_report(1, 1, photo="IMG_0042.HEIC", text="")],
        [
            _photo(
                "IMG_0042.HEIC",
                source="https://commons.wikimedia.org/wiki/File:X.jpg",
                author="Jo",
                licence="CC-BY-4.0",
                attribution="Photo by Jo, CC BY 4.0",
            )
        ],
    )

    result = import_sheet(sheet, bbox=BBOX)

    [report] = result.reports
    assert report.photo == "img-0042.jpg" and report.text is None
    [row] = parse_licences(result.licences_markdown)
    assert (row.file, row.author, row.licence) == ("img-0042.jpg", "Jo", "CC-BY-4.0")


def test_write_import_writes_files_the_loader_reads(tmp_path: Path) -> None:
    result = import_sheet(_big_sheet(tmp_path), bbox=BBOX)
    dataset = tmp_path / "dataset"

    write_import(dataset, result)

    assert load_reports(dataset / "reports.jsonl") == sorted(
        result.reports, key=lambda r: r.eval_id
    )
    assert (dataset / "LICENSES.md").read_text() == result.licences_markdown
