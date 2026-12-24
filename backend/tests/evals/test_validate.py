"""The dataset validator (Feature 9 task 9). Each rule fails on its own broken copy."""

import struct
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from app.domain.content_hash import content_hash
from app.domain.enums import DamageType, Severity, WaterDepth
from app.evals.dataset import (
    LICENCES_FILE,
    MAX_PHOTOS_TOTAL_BYTES,
    PHOTOS_DIR,
    REPORTS_FILE,
    VERSION_FILE,
    DatasetReport,
    HardCase,
    Split,
)
from app.evals.photos import prepare
from app.evals.validate import (
    CacheLookup,
    CoverageMinimums,
    Level,
    Problem,
    has_errors,
    report_content_hash,
    validate,
)
from app.extraction.providers.base import EMBEDDING_DIMENSIONS
from app.extraction.replay_cache import CacheLine, ReplayCache
from app.extraction.schema import ExtractionOutput, Hazards
from tests.evals.helpers import BBOX, RELAXED, BuiltDataset, build_dataset, own_licence
from tests.images import encode, jpeg, make_exif


@pytest.fixture
def built(tmp_path: Path) -> BuiltDataset:
    return build_dataset(tmp_path / "dataset")


def _validate(
    built: BuiltDataset,
    minimums: CoverageMinimums = RELAXED,
    *,
    cache: CacheLookup | None = None,
    recorded_failures: frozenset[str] = frozenset(),
    max_total_photo_bytes: int = MAX_PHOTOS_TOTAL_BYTES,
) -> list[Problem]:
    return validate(
        built.root,
        bbox=BBOX,
        minimums=minimums,
        cache=cache,
        recorded_failures=recorded_failures,
        max_total_photo_bytes=max_total_photo_bytes,
    )


def _errors(problems: list[Problem]) -> set[str]:
    return {p.code for p in problems if p.level is Level.ERROR}


def _with_label(report: DatasetReport, **changes: object) -> DatasetReport:
    return report.model_copy(update={"label": report.label.model_copy(update=changes)})


def _replace(built: BuiltDataset, eval_id: str, new: DatasetReport) -> list[DatasetReport]:
    return [new if r.eval_id == eval_id else r for r in built.reports]


def _report(built: BuiltDataset, eval_id: str) -> DatasetReport:
    return next(r for r in built.reports if r.eval_id == eval_id)


def test_the_valid_dataset_passes(built: BuiltDataset) -> None:
    problems = _validate(built)

    assert problems == []
    assert not has_errors(problems)


def test_two_true_locations_for_one_incident_fail(built: BuiltDataset) -> None:
    moved = _with_label(
        _report(built, "r002"), true_lat=_report(built, "r002").label.true_lat + 1e-4
    )
    built.rewrite(reports=_replace(built, "r002", moved))

    problems = _validate(built)

    assert _errors(problems) == {"incident_inconsistent"}
    [problem] = problems
    assert "inc-001" in problem.where and "true" in problem.message


def test_points_within_one_metre_are_the_same_place(built: BuiltDataset) -> None:
    nudged = _with_label(
        _report(built, "r002"), true_lat=_report(built, "r002").label.true_lat + 4e-6
    )
    built.rewrite(reports=_replace(built, "r002", nudged))

    assert _validate(built) == []


def test_disagreeing_urgency_or_split_fails(built: BuiltDataset) -> None:
    urgent = _with_label(_report(built, "r002"), urgent=True)
    moved_split = _report(built, "r003").model_copy(update={"split": Split.TEST})
    reports = _replace(built, "r002", urgent)
    built.rewrite(reports=[moved_split if r.eval_id == "r003" else r for r in reports])

    [problem] = _validate(built)

    assert problem.code == "incident_inconsistent"
    assert "urgent" in problem.message and "split" in problem.message


def test_fewer_than_12_urgent_rejected(tmp_path: Path) -> None:
    eleven = build_dataset(tmp_path / "a", urgent={Split.DEV: 6, Split.TEST: 5})
    twelve = build_dataset(tmp_path / "b", urgent={Split.DEV: 7, Split.TEST: 5})
    defaults = CoverageMinimums()

    assert "coverage_urgent" in _errors(_validate(eleven, defaults))
    assert "coverage_urgent" not in _errors(_validate(twelve, defaults))


def test_split_with_4_urgent_rejected(tmp_path: Path) -> None:
    built = build_dataset(tmp_path / "dataset", urgent={Split.DEV: 8, Split.TEST: 4})

    problems = [p for p in _validate(built, CoverageMinimums()) if p.code == "split_urgent"]

    assert [p.where for p in problems] == ["split test"]


@pytest.mark.parametrize(
    ("minimums", "code"),
    [
        (replace(RELAXED, reports_per_type=2), "coverage_damage_type"),
        (replace(RELAXED, single_report_incidents=99), "coverage_single_report"),
        (replace(RELAXED, multi_report_incidents=2), "coverage_multi_report"),
        (replace(RELAXED, text_only_reports=99), "coverage_text_only"),
        (replace(RELAXED, photo_only_reports=3), "coverage_photo_only"),
    ],
)
def test_each_coverage_minimum_is_enforced(
    built: BuiltDataset, minimums: CoverageMinimums, code: str
) -> None:
    assert _errors(_validate(built, minimums)) == {code}


def test_no_damage_reports_do_not_count_towards_a_type(built: BuiltDataset) -> None:
    # The only downed_line report becomes "no damage": that type then has none.
    line = _with_label(_report(built, "r007"), damage_type=None, severity=None)
    built.rewrite(reports=_replace(built, "r007", line))

    [problem] = _validate(built)

    assert problem.code == "coverage_damage_type" and "downed_line" in problem.message


def test_missing_time_window_hard_case_fails(built: BuiltDataset) -> None:
    reports = [
        _with_label(r, hard_case=None) if r.label.hard_case is HardCase.TIME_WINDOW else r
        for r in built.reports
    ]
    built.rewrite(reports=reports)

    [problem] = _validate(built)

    assert problem.code == "hard_case_missing" and "time_window" in problem.message


def test_photo_without_licence_row_rejected(built: BuiltDataset) -> None:
    built.rewrite(licences=[row for row in built.licences if row.file != "tree-1.jpg"])

    [problem] = _validate(built)

    assert problem.code == "licence_missing_row" and problem.where == "photos/tree-1.jpg"


def test_nc_licence_rejected(built: BuiltDataset) -> None:
    nc = own_licence("tree-1.jpg").model_copy(
        update={
            "source": "https://example.org/tree",
            "author": "Jo",
            "licence": "CC-BY-NC-4.0",
            "attribution": "Photo by Jo",
        }
    )
    built.rewrite(licences=[nc if r.file == "tree-1.jpg" else r for r in built.licences])

    [problem] = _validate(built)

    assert problem.code == "licence_not_allowed" and "NC" in problem.message


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"source": "flickr"}, "licence_source"),
        ({"licence": "CC-BY-4.0", "source": "https://example.org/x"}, "licence_attribution"),
        ({"licence": "own", "source": "https://example.org/x"}, "licence_source"),
        ({"no_faces_or_plates": "no"}, "licence_faces"),
    ],
)
def test_licence_row_rules(built: BuiltDataset, changes: dict[str, str], code: str) -> None:
    row = own_licence("tree-1.jpg").model_copy(update=changes)
    built.rewrite(licences=[row if r.file == "tree-1.jpg" else r for r in built.licences])

    assert _errors(_validate(built)) == {code}


def test_a_licence_row_for_a_missing_file_fails(built: BuiltDataset) -> None:
    built.rewrite(licences=[*built.licences, own_licence("gone.jpg")])

    [problem] = _validate(built)

    assert problem.code == "licence_file_missing"


def test_a_duplicate_licence_row_fails(built: BuiltDataset) -> None:
    built.rewrite(licences=[*built.licences, own_licence("tree-1.jpg")])

    assert _errors(_validate(built)) == {"licence_duplicate"}


def test_an_unreferenced_photo_is_only_a_warning(built: BuiltDataset) -> None:
    built.photo("spare.jpg").write_bytes(jpeg(color="purple"))
    built.rewrite(licences=[*built.licences, own_licence("spare.jpg")])

    problems = _validate(built)

    assert [(p.code, p.level) for p in problems] == [("photo_unreferenced", Level.WARNING)]
    assert not has_errors(problems)


def test_a_photo_a_report_names_must_exist(built: BuiltDataset) -> None:
    built.photo("tree-1.jpg").unlink()
    built.rewrite(licences=[r for r in built.licences if r.file != "tree-1.jpg"])

    [problem] = _validate(built)

    assert problem.code == "photo_missing" and problem.where == "r001"


def test_a_600_kb_photo_fails(built: BuiltDataset) -> None:
    # Trailing bytes after the JPEG's end marker still decode, so only the size is wrong.
    built.photo("tree-1.jpg").write_bytes(jpeg(color="red") + b"\0" * (600 * 1024))
    built.rewrite()

    assert _errors(_validate(built)) == {"photo_too_large"}


def test_the_folder_total_is_limited(built: BuiltDataset) -> None:
    photos_total = sum(p.stat().st_size for p in (built.root / "photos").iterdir())

    problems = _validate(built, max_total_photo_bytes=photos_total - 1)

    assert _errors(problems) == {"photos_too_large"}


def test_exif_present_fails(built: BuiltDataset) -> None:
    built.photo("tree-1.jpg").write_bytes(jpeg(exif=make_exif(lat=37.6624, lon=-121.8747)))
    built.rewrite()

    [problem] = _validate(built)

    assert problem.code == "photo_exif" and problem.where == "photos/tree-1.jpg"


_XMP = (
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
    b'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"/></x:xmpmeta>'
)


@pytest.mark.parametrize(
    ("kind", "params"),
    [
        ("xmp", {"xmp": _XMP}),
        ("comment", {"comment": b"shot on Maple St"}),
        ("icc_profile", {"icc_profile": b"fake-icc" * 8}),
    ],
)
def test_other_photo_metadata_fails(built: BuiltDataset, kind: str, params: dict[str, Any]) -> None:
    built.photo("tree-1.jpg").write_bytes(encode(Image.new("RGB", (8, 8), "red"), "JPEG", **params))
    built.rewrite()

    [problem] = _validate(built)

    assert problem.code == "photo_metadata" and problem.where == "photos/tree-1.jpg"
    assert kind in problem.message


def _jpeg_with_iptc_city() -> bytes:
    # An APP13 (Photoshop/IPTC) block with a City field, which Pillow reads as info["photoshop"].
    plain = encode(Image.new("RGB", (8, 8), "red"), "JPEG")
    iptc = b"\x1c\x02\x5a" + struct.pack(">H", 10) + b"Pleasanton"
    block = b"8BIM" + struct.pack(">H", 0x0404) + b"\x00\x00" + struct.pack(">I", len(iptc)) + iptc
    payload = b"Photoshop 3.0\x00" + block
    return plain[:2] + b"\xff\xed" + struct.pack(">H", len(payload) + 2) + payload + plain[2:]


def test_iptc_photo_metadata_fails(built: BuiltDataset) -> None:
    built.photo("tree-1.jpg").write_bytes(_jpeg_with_iptc_city())
    built.rewrite()

    [problem] = _validate(built)

    assert problem.code == "photo_metadata" and "photoshop" in problem.message


def test_prepared_photos_carry_no_metadata_the_validator_flags(
    built: BuiltDataset, tmp_path: Path
) -> None:
    originals = tmp_path / "originals"
    originals.mkdir()
    image = Image.new("RGB", (64, 48), "red")
    (originals / "tree-1.jpg").write_bytes(
        encode(
            image,
            "JPEG",
            exif=make_exif(lat=37.6624, lon=-121.8747),
            xmp=_XMP,
            comment=b"shot on Maple St",
            icc_profile=b"fake-icc" * 8,
        )
    )
    prepare(originals, built.root / PHOTOS_DIR, force=True)
    built.rewrite()

    assert _validate(built) == []


def test_a_png_or_a_badly_named_file_fails(built: BuiltDataset) -> None:
    built.photo("Tree 9.JPG").write_bytes(jpeg())
    built.photo("tree-2.jpg").write_bytes(encode(Image.new("RGB", (8, 8)), "PNG"))
    built.rewrite()

    codes = {(p.code, p.where) for p in _validate(built)}

    assert ("photo_name", "photos/Tree 9.JPG") in codes
    assert ("photo_not_jpeg", "photos/tree-2.jpg") in codes


def test_a_stale_version_fails(built: BuiltDataset) -> None:
    built.photo("tree-1.jpg").write_bytes(jpeg(color="purple"))

    [problem] = _validate(built)

    assert problem.code == "version_stale"


def test_a_missing_version_fails(built: BuiltDataset) -> None:
    (built.root / VERSION_FILE).unlink()

    assert _errors(_validate(built)) == {"version_missing"}


def test_unreadable_lines_and_duplicate_ids_are_listed(built: BuiltDataset) -> None:
    path = built.root / REPORTS_FILE
    lines = path.read_text().splitlines()
    path.write_text("\n".join([lines[0], lines[0], '{"eval_id": "r999"}', *lines[1:]]) + "\n")
    built.rewrite()

    codes = {(p.code, p.where) for p in _validate(built)}

    assert ("line_invalid", f"{REPORTS_FILE}:3") in codes
    assert ("duplicate_eval_id", "r001") in codes


def test_points_outside_the_town_fail(built: BuiltDataset) -> None:
    far = _report(built, "r008").model_copy(update={"lat": 40.0})
    built.rewrite(reports=_replace(built, "r008", far))

    [problem] = _validate(built)

    assert problem.code == "outside_town" and problem.where == "r008"


def test_missing_reports_or_licences_fail(tmp_path: Path, built: BuiltDataset) -> None:
    (built.root / LICENCES_FILE).unlink()
    assert "licences_missing" in _errors(_validate(built))

    empty = tmp_path / "empty"
    empty.mkdir()
    assert _errors(validate(empty, bbox=BBOX)) == {"reports_missing"}


class _FakeCache:
    def __init__(self, hashes: set[str]) -> None:
        self._hashes = hashes

    def lookup(self, content_hash: str) -> object | None:
        return object() if content_hash in self._hashes else None


def _hashes(built: BuiltDataset) -> dict[str, str]:
    return {r.eval_id: report_content_hash(built.root, r) for r in built.reports}


def test_report_content_hash_is_over_the_committed_photo_bytes(built: BuiltDataset) -> None:
    report = _report(built, "r001")

    assert report_content_hash(built.root, report) == content_hash(
        report.text, built.photo("tree-1.jpg").read_bytes(), None
    )


def test_an_uncovered_hash_fails_with_cache(built: BuiltDataset) -> None:
    hashes = _hashes(built)
    covered = {h for eval_id, h in hashes.items() if eval_id != "r005"}

    [problem] = _validate(built, cache=_FakeCache(covered))

    assert problem.code == "cache_uncovered" and problem.where == "r005"
    assert hashes["r005"] in problem.message


def test_a_recorded_failure_covers_a_hash(built: BuiltDataset) -> None:
    hashes = _hashes(built)
    covered = {h for eval_id, h in hashes.items() if eval_id != "r005"}

    problems = _validate(
        built, cache=_FakeCache(covered), recorded_failures=frozenset({hashes["r005"]})
    )

    assert problems == []


def _cache_line(digest: str) -> CacheLine:
    return CacheLine(
        content_hash=digest,
        model="gemini-test",
        prompt_version="v1",
        output=ExtractionOutput(
            damage_type=DamageType.FALLEN_TREE,
            severity=Severity.MEDIUM,
            hazards=Hazards(
                road_blocked=False,
                live_wire=False,
                structure_hit=False,
                vehicle_involved=False,
                water_depth=WaterDepth.NONE,
            ),
            summary="A tree is down",
            people_in_danger=False,
            confidence=0.9,
        ),
        embedding=[0.0] * EMBEDDING_DIMENSIONS,
        embedding_model="embed-test",
        latency_ms=10,
        recorded_at=datetime(2026, 12, 24, tzinfo=UTC),
    )


def test_the_real_replay_cache_is_accepted(built: BuiltDataset) -> None:
    hashes = _hashes(built)
    cache = ReplayCache({h: _cache_line(h) for e, h in hashes.items() if e != "r001"})

    [problem] = _validate(built, cache=cache)

    assert (problem.code, problem.where) == ("cache_uncovered", "r001")
