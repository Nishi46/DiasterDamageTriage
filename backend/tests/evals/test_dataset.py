"""The dataset line model, the reports.jsonl loader and `dataset_version` (Feature 9 task 6)."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.domain.enums import DamageType, LocationSource
from app.evals.dataset import (
    DatasetError,
    HardCase,
    LicenceRow,
    dataset_version,
    distance_m,
    dump_reports,
    load_reports,
    parse_licences,
    photo_file_name,
    render_licences,
    write_dataset_version,
)


def _line(**overrides: Any) -> dict[str, Any]:
    line: dict[str, Any] = {
        "eval_id": "r001",
        "split": "dev",
        "text": "Big oak down across Maple",
        "photo": "oak-1.jpg",
        "audio": None,
        "lat": 37.6625,
        "lon": -121.8748,
        "accuracy_m": 12.5,
        "location_source": "gps",
        "landmark_text": None,
        "submitted_offset_s": 3600,
        "label": {
            "true_incident_id": "inc-001",
            "damage_type": "fallen_tree",
            "severity": "high",
            "urgent": True,
            "true_lat": 37.6624,
            "true_lon": -121.8747,
            "hazards": {"road_blocked": True, "water_depth": None},
            "hard_case": "near_but_separate",
            "description": "Oak across Maple",
            "notes": "A second tree 90 m east",
        },
    }
    line.update(overrides)
    return line


def _write_lines(path: Path, lines: list[dict[str, Any]]) -> Path:
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    return path


def test_a_good_line_round_trips(tmp_path: Path) -> None:
    path = _write_lines(tmp_path / "reports.jsonl", [_line()])

    [report] = load_reports(path)

    assert report.label.damage_type is DamageType.FALLEN_TREE
    assert report.label.hard_case is HardCase.NEAR_BUT_SEPARATE
    assert report.location_source is LocationSource.GPS
    assert report.label.hazards.road_blocked is True
    assert report.label.hazards.live_wire is None
    out = tmp_path / "out.jsonl"
    dump_reports(out, [report])
    assert load_reports(out) == [report]
    assert json.loads(out.read_text()) == json.loads(report.model_dump_json())


def test_an_unknown_damage_type_names_its_line(tmp_path: Path) -> None:
    bad = _line(eval_id="r002")
    bad["label"] = {**bad["label"], "damage_type": "earthquake"}
    path = _write_lines(tmp_path / "reports.jsonl", [_line(), bad])

    with pytest.raises(DatasetError, match=r"reports\.jsonl:2.*damage_type"):
        load_reports(path)


def test_audio_set_is_rejected(tmp_path: Path) -> None:
    path = _write_lines(tmp_path / "reports.jsonl", [_line(audio="note.m4a")])

    with pytest.raises(DatasetError, match=r"reports\.jsonl:1.*audio"):
        load_reports(path)


def test_a_line_that_is_not_json_names_its_line(tmp_path: Path) -> None:
    path = tmp_path / "reports.jsonl"
    path.write_text(json.dumps(_line()) + "\n{not json\n")

    with pytest.raises(DatasetError, match=r"reports\.jsonl:2"):
        load_reports(path)


def test_blank_lines_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "reports.jsonl"
    path.write_text("\n" + json.dumps(_line()) + "\n\n")

    assert len(load_reports(path)) == 1


def test_a_no_damage_label_needs_no_severity(tmp_path: Path) -> None:
    line = _line()
    line["label"] = {**line["label"], "damage_type": None, "severity": None}
    [report] = load_reports(_write_lines(tmp_path / "reports.jsonl", [line]))

    assert report.label.damage_type is None


def test_a_damage_type_without_severity_is_rejected(tmp_path: Path) -> None:
    line = _line()
    line["label"] = {**line["label"], "severity": None}

    with pytest.raises(DatasetError, match="severity"):
        load_reports(_write_lines(tmp_path / "reports.jsonl", [line]))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"text": None, "photo": None}, "text or a photo"),
        ({"location_source": "gps", "accuracy_m": None}, "accuracy_m"),
        ({"location_source": "manual", "lat": None, "lon": None}, "lat and lon"),
        ({"location_source": "none"}, "no lat"),
        ({"location_source": "landmark", "lat": None, "lon": None}, "landmark_text"),
        ({"lat": 37.66, "lon": None}, "lat and lon"),
        ({"submitted_offset_s": -1}, "submitted_offset_s"),
        ({"photo": "Oak 1.JPG"}, "photo"),
    ],
)
def test_inconsistent_lines_are_rejected(
    tmp_path: Path, overrides: dict[str, Any], message: str
) -> None:
    path = _write_lines(tmp_path / "reports.jsonl", [_line(**overrides)])

    with pytest.raises(DatasetError, match=message):
        load_reports(path)


def _dataset(tmp_path: Path) -> Path:
    root = tmp_path / "dataset"
    (root / "photos").mkdir(parents=True)
    _write_lines(root / "reports.jsonl", [_line()])
    (root / "LICENSES.md").write_text("table\n")
    (root / "photos" / "oak-1.jpg").write_bytes(b"\xff\xd8one")
    (root / "photos" / "oak-2.jpg").write_bytes(b"\xff\xd8two")
    return root


def test_dataset_version_changes_when_one_photo_byte_changes(tmp_path: Path) -> None:
    root = _dataset(tmp_path)
    before = dataset_version(root)

    (root / "photos" / "oak-2.jpg").write_bytes(b"\xff\xd8twO")

    assert dataset_version(root) != before


def test_dataset_version_does_not_depend_on_listing_order(tmp_path: Path) -> None:
    first = _dataset(tmp_path / "a")
    second = tmp_path / "b" / "dataset"
    (second / "photos").mkdir(parents=True)
    # Same files, created in the opposite order.
    (second / "photos" / "oak-2.jpg").write_bytes(b"\xff\xd8two")
    (second / "photos" / "oak-1.jpg").write_bytes(b"\xff\xd8one")
    (second / "LICENSES.md").write_text("table\n")
    (second / "reports.jsonl").write_bytes((first / "reports.jsonl").read_bytes())

    assert dataset_version(first) == dataset_version(second)


def test_dataset_version_ignores_its_own_file_and_the_sheet(tmp_path: Path) -> None:
    root = _dataset(tmp_path)
    before = write_dataset_version(root)

    (root / "sheet").mkdir()
    (root / "sheet" / "reports.csv").write_text("eval_id\n")
    (root / "README.md").write_text("guide\n")

    assert (root / "dataset_version").read_text().strip() == before
    assert dataset_version(root) == before


def test_licences_render_and_parse_back() -> None:
    rows = [
        LicenceRow(
            file="oak-1.jpg",
            source="own photo",
            author="",
            licence="own",
            attribution="",
            no_faces_or_plates="yes",
        ),
        LicenceRow(
            file="flood-1.jpg",
            source="https://commons.wikimedia.org/wiki/File:Flood.jpg",
            author="A | B",
            licence="CC-BY-SA-4.0",
            attribution="Photo by A | B, CC BY-SA 4.0",
            no_faces_or_plates="yes",
        ),
    ]

    # Rendered sorted by file, so a re-import of the same sheet gives the same bytes.
    assert parse_licences(render_licences(rows)) == sorted(rows, key=lambda r: r.file)


@pytest.mark.parametrize(
    ("original", "prepared"),
    [
        ("IMG_1234.HEIC", "img-1234.jpg"),
        ("Fallen oak (Maple St).jpeg", "fallen-oak-maple-st.jpg"),
        ("pothole-3.jpg", "pothole-3.jpg"),
    ],
)
def test_photo_file_name_matches_what_prepare_writes(original: str, prepared: str) -> None:
    assert photo_file_name(original) == prepared


def test_distance_m_is_close_to_known_values() -> None:
    # One thousandth of a degree of latitude is about 111 m.
    assert distance_m(37.0, -121.0, 37.001, -121.0) == pytest.approx(111.2, abs=0.5)
    assert distance_m(37.0, -121.0, 37.0, -121.0) == 0
