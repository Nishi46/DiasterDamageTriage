"""Check the dataset before anything measures it: `validate(dir, bbox=...) -> list[Problem]`.

Pure plus file reads, no database. Errors fail the dataset and warnings don't. With `cache=`,
every report's content hash must have a recorded extraction (a cache line) or a recorded
failure, so a replay can't hit a miss.
"""

import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Protocol

from PIL import Image, UnidentifiedImageError

from app.domain.content_hash import content_hash
from app.domain.enums import DamageType
from app.domain.geo import BBox, LonLat
from app.evals.dataset import (
    ALLOWED_LICENCES,
    LICENCES_FILE,
    MAX_PHOTO_BYTES,
    MAX_PHOTOS_TOTAL_BYTES,
    OWN_LICENCE,
    OWN_PHOTO_SOURCE,
    PHOTO_NAME_PATTERN,
    PHOTOS_DIR,
    REPORTS_FILE,
    DatasetError,
    DatasetReport,
    HardCase,
    LicenceRow,
    Split,
    dataset_version,
    distance_m,
    parse_licences,
    parse_reports,
    read_dataset_version,
)

# Every report of one true incident carries the same true point, give or take rounding.
TRUE_POINT_TOLERANCE_M = 1.0
MULTI_REPORT_SIZE = 3
_URL_PREFIX = "https://"
_FACES_CHECKED = "yes"
# Licences that forbid commercial use or derivatives, named in the error so the fix is clear.
_RESTRICTED_LICENCE = re.compile(r"(^|[-_ ])(NC|ND)([-_ ]|$)", re.IGNORECASE)


class Level(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class Problem:
    code: str
    where: str
    message: str
    level: Level = Level.ERROR


@dataclass(frozen=True, slots=True)
class CoverageMinimums:
    """The spec's coverage minimums, plus Q1's urgent-per-split rule. Tests pass smaller ones."""

    reports_per_type: int = 20
    urgent_incidents: int = 12
    urgent_per_split: int = 5
    single_report_incidents: int = 15
    multi_report_incidents: int = 10
    text_only_reports: int = 10
    photo_only_reports: int = 10
    # Contracts R14: 3 to 5 "no damage" reports. More is allowed, with a warning.
    max_no_damage_reports: int = 5


class CacheLookup(Protocol):
    """`app.extraction.replay_cache.ReplayCache` fits this."""

    def lookup(self, content_hash: str) -> object | None: ...


def has_errors(problems: list[Problem]) -> bool:
    return any(problem.level is Level.ERROR for problem in problems)


def report_content_hash(dataset_dir: Path, report: DatasetReport) -> str:
    """The replay-cache key for a report: its text plus the committed photo's bytes (R12)."""
    photo = (dataset_dir / PHOTOS_DIR / report.photo).read_bytes() if report.photo else None
    return content_hash(report.text, photo, None)


def validate(
    dataset_dir: Path,
    *,
    bbox: BBox,
    minimums: CoverageMinimums = CoverageMinimums(),
    cache: CacheLookup | None = None,
    recorded_failures: frozenset[str] = frozenset(),
    max_photo_bytes: int = MAX_PHOTO_BYTES,
    max_total_photo_bytes: int = MAX_PHOTOS_TOTAL_BYTES,
) -> list[Problem]:
    reports_path = dataset_dir / REPORTS_FILE
    if not reports_path.is_file():
        return [Problem("reports_missing", REPORTS_FILE, f"No {REPORTS_FILE}; run import-sheet")]
    problems: list[Problem] = []
    reports, line_errors = parse_reports(reports_path)
    for message in line_errors:
        where, _, reason = message.partition(": ")
        problems.append(Problem("line_invalid", where, reason))

    problems += _check_ids(reports)
    photo_files = _photo_files(dataset_dir)
    problems += _check_photo_files(photo_files, max_photo_bytes, max_total_photo_bytes)
    problems += _check_photo_references(reports, photo_files)
    problems += _check_licences(dataset_dir, reports, photo_files)
    problems += _check_incidents(reports)
    problems += _check_town(reports, bbox)
    problems += _check_coverage(reports, minimums)
    problems += _check_version(dataset_dir)
    if cache is not None:
        problems += _check_cache(dataset_dir, reports, photo_files, cache, recorded_failures)
    return problems


def _check_ids(reports: list[DatasetReport]) -> list[Problem]:
    counts = Counter(report.eval_id for report in reports)
    return [
        Problem("duplicate_eval_id", eval_id, f"eval_id {eval_id} is used {count} times")
        for eval_id, count in sorted(counts.items())
        if count > 1
    ]


def _photo_files(dataset_dir: Path) -> dict[str, Path]:
    folder = dataset_dir / PHOTOS_DIR
    if not folder.is_dir():
        return {}
    return {
        path.name: path
        for path in sorted(folder.iterdir())
        if path.is_file() and not path.name.startswith(".")
    }


# Metadata beside EXIF that can name a place, a person or a device; prepare-photos strips it.
# "photoshop" is the APP13 block, where IPTC keeps fields such as City and By-line.
PHOTO_METADATA_KINDS: Final = ("xmp", "comment", "icc_profile", "photoshop")


def _photo_problem(path: Path, max_bytes: int) -> list[Problem]:
    where = f"{PHOTOS_DIR}/{path.name}"
    problems = []
    if not re.match(PHOTO_NAME_PATTERN, path.name):
        problems.append(
            Problem("photo_name", where, "Name it like oak-maple-1.jpg (a-z, 0-9 and -, .jpg)")
        )
    size = path.stat().st_size
    if size > max_bytes:
        problems.append(
            Problem("photo_too_large", where, f"{size} bytes; the limit is {max_bytes}")
        )
    try:
        with Image.open(io.BytesIO(path.read_bytes())) as image:
            if image.format != "JPEG":
                problems.append(Problem("photo_not_jpeg", where, f"A {image.format}, not a JPEG"))
            else:
                if len(image.getexif()) > 0 or "exif" in image.info:
                    problems.append(
                        Problem("photo_exif", where, "Has an EXIF block; run prepare-photos on it")
                    )
                extra = [kind for kind in PHOTO_METADATA_KINDS if image.info.get(kind)]
                if extra:
                    problems.append(
                        Problem(
                            "photo_metadata",
                            where,
                            f"Carries {', '.join(extra)}; run prepare-photos on it",
                        )
                    )
    except (UnidentifiedImageError, OSError) as err:
        problems.append(Problem("photo_not_jpeg", where, f"Doesn't open as an image: {err}"))
    return problems


def _check_photo_files(
    photo_files: dict[str, Path], max_bytes: int, max_total_bytes: int
) -> list[Problem]:
    problems = [p for path in photo_files.values() for p in _photo_problem(path, max_bytes)]
    total = sum(path.stat().st_size for path in photo_files.values())
    if total > max_total_bytes:
        problems.append(
            Problem(
                "photos_too_large",
                PHOTOS_DIR,
                f"The folder holds {total} bytes; the limit is {max_total_bytes}",
            )
        )
    return problems


def _check_photo_references(
    reports: list[DatasetReport], photo_files: dict[str, Path]
) -> list[Problem]:
    return [
        Problem("photo_missing", report.eval_id, f"Names photo {report.photo}, which isn't there")
        for report in reports
        if report.photo is not None and report.photo not in photo_files
    ]


def _licence_row_problems(row: LicenceRow) -> list[Problem]:
    where = f"{LICENCES_FILE}: {row.file}"
    problems = []
    if row.licence not in ALLOWED_LICENCES:
        restricted = (
            " NC and ND licences aren't allowed." if _RESTRICTED_LICENCE.search(row.licence) else ""
        )
        allowed = ", ".join(sorted(ALLOWED_LICENCES))
        problems.append(
            Problem(
                "licence_not_allowed",
                where,
                f"Licence {row.licence!r} isn't allowed.{restricted} Allowed: {allowed}",
            )
        )
    own = row.licence == OWN_LICENCE
    if own and row.source != OWN_PHOTO_SOURCE:
        problems.append(
            Problem("licence_source", where, f"Licence own needs source {OWN_PHOTO_SOURCE!r}")
        )
    elif not own and not row.source.startswith(_URL_PREFIX):
        problems.append(
            Problem(
                "licence_source",
                where,
                f"Source must be {OWN_PHOTO_SOURCE!r} (with licence own) or an https:// URL",
            )
        )
    if not own and not (row.author and row.attribution):
        problems.append(
            Problem(
                "licence_attribution",
                where,
                "A photo that isn't yours needs an author and an attribution",
            )
        )
    if row.no_faces_or_plates != _FACES_CHECKED:
        problems.append(
            Problem(
                "licence_faces",
                where,
                "no_faces_or_plates must be yes: check there is no identifiable face and no "
                "readable plate",
            )
        )
    return problems


def _check_licences(
    dataset_dir: Path, reports: list[DatasetReport], photo_files: dict[str, Path]
) -> list[Problem]:
    path = dataset_dir / LICENCES_FILE
    if not path.is_file():
        return [Problem("licences_missing", LICENCES_FILE, "Missing; run import-sheet")]
    try:
        rows = parse_licences(path.read_text(encoding="utf-8"))
    except DatasetError as err:
        return [Problem("licence_invalid", LICENCES_FILE, str(err))]
    problems: list[Problem] = []
    counts = Counter(row.file for row in rows)
    for file, count in sorted(counts.items()):
        if count > 1:
            problems.append(
                Problem("licence_duplicate", f"{LICENCES_FILE}: {file}", f"{count} rows")
            )
    for row in rows:
        problems += _licence_row_problems(row)
        if row.file not in photo_files:
            problems.append(
                Problem(
                    "licence_file_missing",
                    f"{LICENCES_FILE}: {row.file}",
                    f"No such file in {PHOTOS_DIR}/",
                )
            )
    referenced = {report.photo for report in reports if report.photo is not None}
    for name in photo_files:
        where = f"{PHOTOS_DIR}/{name}"
        if name not in referenced:
            problems.append(
                Problem("photo_unreferenced", where, "No report uses it", Level.WARNING)
            )
        elif name not in counts:
            problems.append(
                Problem("licence_missing_row", where, "No licence row; add it to photos.csv")
            )
    return problems


def _label_fields(report: DatasetReport) -> dict[str, Any]:
    fields = report.label.model_dump(exclude={"true_lat", "true_lon"})
    fields["split"] = report.split
    return fields


def _check_incidents(reports: list[DatasetReport]) -> list[Problem]:
    by_incident: dict[str, list[DatasetReport]] = defaultdict(list)
    for report in reports:
        by_incident[report.label.true_incident_id].append(report)
    problems = []
    for iid, members in sorted(by_incident.items()):
        first = members[0]
        reference = _label_fields(first)
        differing = sorted(
            {
                key
                for other in members[1:]
                for key, value in _label_fields(other).items()
                if reference[key] != value
            }
        )
        reasons = []
        if differing:
            reasons.append(f"its reports disagree on {', '.join(differing)}")
        far = max(
            distance_m(
                first.label.true_lat, first.label.true_lon, r.label.true_lat, r.label.true_lon
            )
            for r in members
        )
        if far > TRUE_POINT_TOLERANCE_M:
            reasons.append(f"it has two true locations, {far:.1f} m apart")
        if reasons:
            ids = ", ".join(r.eval_id for r in members)
            problems.append(
                Problem("incident_inconsistent", f"incident {iid}", f"{'; '.join(reasons)} ({ids})")
            )
    return problems


def _check_town(reports: list[DatasetReport], bbox: BBox) -> list[Problem]:
    problems = []
    for report in reports:
        points = [("true point", report.label.true_lat, report.label.true_lon)]
        if report.lat is not None and report.lon is not None:
            points.append(("resident position", report.lat, report.lon))
        for what, lat, lon in points:
            if not bbox.contains(LonLat(lon=lon, lat=lat)):
                problems.append(
                    Problem(
                        "outside_town",
                        report.eval_id,
                        f"The {what} ({lat}, {lon}) is outside the town {bbox.as_list()}",
                    )
                )
    return problems


def _shortfall(code: str, where: str, what: str, have: int, need: int) -> list[Problem]:
    if have >= need:
        return []
    return [Problem(code, where, f"{have} {what}; at least {need} needed")]


def _check_coverage(reports: list[DatasetReport], minimums: CoverageMinimums) -> list[Problem]:
    incidents: dict[str, list[DatasetReport]] = defaultdict(list)
    for report in reports:
        incidents[report.label.true_incident_id].append(report)
    urgent = {iid: members[0] for iid, members in incidents.items() if members[0].label.urgent}
    per_type = Counter(r.label.damage_type for r in reports if r.label.damage_type is not None)
    problems: list[Problem] = []
    for damage_type in DamageType:
        problems += _shortfall(
            "coverage_damage_type",
            f"damage type {damage_type}",
            f"{damage_type} reports",
            per_type[damage_type],
            minimums.reports_per_type,
        )
    problems += _shortfall(
        "coverage_urgent", "incidents", "urgent incidents", len(urgent), minimums.urgent_incidents
    )
    for split in Split:
        count = sum(1 for report in urgent.values() if report.split is split)
        problems += _shortfall(
            "split_urgent",
            f"split {split}",
            f"urgent incidents in {split}",
            count,
            minimums.urgent_per_split,
        )
    sizes = Counter(len(members) for members in incidents.values())
    multi = sum(count for size, count in sizes.items() if size >= MULTI_REPORT_SIZE)
    problems += _shortfall(
        "coverage_single_report",
        "incidents",
        "single-report incidents",
        sizes[1],
        minimums.single_report_incidents,
    )
    problems += _shortfall(
        "coverage_multi_report",
        "incidents",
        f"incidents with {MULTI_REPORT_SIZE} or more reports",
        multi,
        minimums.multi_report_incidents,
    )
    text_only = sum(1 for r in reports if r.text and r.photo is None)
    photo_only = sum(1 for r in reports if r.photo is not None and not r.text)
    problems += _shortfall(
        "coverage_text_only", "reports", "text-only reports", text_only, minimums.text_only_reports
    )
    problems += _shortfall(
        "coverage_photo_only",
        "reports",
        "photo-only reports",
        photo_only,
        minimums.photo_only_reports,
    )
    tags = {r.label.hard_case for r in reports if r.label.hard_case is not None}
    problems += [
        Problem("hard_case_missing", "incidents", f"No incident is tagged hard_case {tag}")
        for tag in HardCase
        if tag not in tags
    ]
    no_damage = sum(1 for r in reports if r.label.damage_type is None)
    if no_damage > minimums.max_no_damage_reports:
        problems.append(
            Problem(
                "no_damage_count",
                "reports",
                f"{no_damage} no-damage reports; {minimums.max_no_damage_reports} is plenty",
                Level.WARNING,
            )
        )
    return problems


def _check_version(dataset_dir: Path) -> list[Problem]:
    recorded = read_dataset_version(dataset_dir)
    if recorded is None:
        return [Problem("version_missing", "dataset_version", "Missing; run version")]
    if recorded != dataset_version(dataset_dir):
        return [
            Problem(
                "version_stale",
                "dataset_version",
                "Doesn't match the files; run version after every change",
            )
        ]
    return []


def _check_cache(
    dataset_dir: Path,
    reports: list[DatasetReport],
    photo_files: dict[str, Path],
    cache: CacheLookup,
    recorded_failures: frozenset[str],
) -> list[Problem]:
    problems = []
    for report in reports:
        if report.photo is not None and report.photo not in photo_files:
            continue  # already a photo_missing error; it has no hash
        digest = report_content_hash(dataset_dir, report)
        if cache.lookup(digest) is None and digest not in recorded_failures:
            problems.append(
                Problem(
                    "cache_uncovered",
                    report.eval_id,
                    f"Content hash {digest} has no recorded extraction or failure; run record",
                )
            )
    return problems
