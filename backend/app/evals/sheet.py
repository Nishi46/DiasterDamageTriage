"""The labelling sheet: three CSV tabs in, `reports.jsonl` and `LICENSES.md` out.

`write_template(dir)` writes the empty tabs; `import_sheet(dir, bbox=...)` checks and joins them.
Blank resident positions, GPS accuracies and splits are filled in from a fixed seed, so the same
sheet always imports to the same bytes; anything typed in the sheet wins. The column reference
is `evals/dataset/README.md`, and a test keeps it equal to the column tuples below.
"""

import csv
import math
import random
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.domain.enums import DamageType, LocationSource, Severity, WaterDepth
from app.domain.geo import BBox, LonLat
from app.evals.dataset import (
    LICENCES_FILE,
    REPORTS_FILE,
    DatasetReport,
    HardCase,
    Label,
    LabelHazards,
    LicenceRow,
    Split,
    destination,
    dump_reports,
    photo_file_name,
    render_licences,
)

INCIDENTS_CSV = "incidents.csv"
REPORTS_CSV = "reports.csv"
PHOTOS_CSV = "photos.csv"

INCIDENT_COLUMNS = (
    "incident_id",
    "damage_type",
    "severity",
    "urgent",
    "true_lat",
    "true_lon",
    "road_blocked",
    "live_wire",
    "structure_hit",
    "vehicle_involved",
    "water_depth",
    "hard_case",
    "split",
    "description",
    "notes",
)
REPORT_COLUMNS = (
    "eval_id",
    "incident_id",
    "text",
    "photo",
    "location_source",
    "lat",
    "lon",
    "accuracy_m",
    "landmark_text",
    "offset",
    "notes",
)
PHOTO_COLUMNS = ("file", "source", "author", "licence", "attribution", "no_faces_or_plates")

_REQUIRED = {
    INCIDENTS_CSV: ("incident_id", "damage_type", "urgent", "true_lat", "true_lon"),
    REPORTS_CSV: ("eval_id", "incident_id", "location_source", "offset"),
    PHOTOS_CSV: ("file",),
}
_COLUMNS = {INCIDENTS_CSV: INCIDENT_COLUMNS, REPORTS_CSV: REPORT_COLUMNS, PHOTOS_CSV: PHOTO_COLUMNS}

DEFAULT_SEED = 20260115
# Where a resident stands when the sheet leaves lat/lon blank, and the GPS accuracy they get.
RESIDENT_MIN_DISTANCE_M = 5.0
RESIDENT_MAX_DISTANCE_M = 80.0
GPS_MIN_ACCURACY_M = 5.0
GPS_MAX_ACCURACY_M = 50.0
# A random bearing can land outside the town near its edge; try again this many times.
MAX_PLACEMENT_TRIES = 50
DEV_SHARE = 0.6
NO_DAMAGE = "none"
_COORDINATE_DECIMALS = 6
_ACCURACY_DECIMALS = 1
_SECONDS_PER_HOUR = 3600
_SECONDS_PER_MINUTE = 60
_MINUTES_PER_HOUR = 60
_OFFSET_H_MM = re.compile(r"^(\d+):(\d{2})$")
_OFFSET_SECONDS = re.compile(r"^\d+$")
_YES, _NO = "yes", "no"
_POSITIONED = frozenset({LocationSource.GPS, LocationSource.EXIF, LocationSource.MANUAL})


class SheetError(ValueError):
    """The sheet can't be imported. Lists every problem, each naming its CSV row."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("The sheet has problems:\n" + "\n".join(f"- {p}" for p in problems))
        self.problems = problems


@dataclass(frozen=True)
class SheetImport:
    reports: list[DatasetReport]
    licences: list[LicenceRow]
    licences_markdown: str
    warnings: list[str] = field(default_factory=list)


def write_template(sheet_dir: Path) -> list[Path]:
    """Write the three empty tabs (headers only). Never overwrites a file with rows in it."""
    sheet_dir.mkdir(parents=True, exist_ok=True)
    paths = [sheet_dir / name for name in (INCIDENTS_CSV, REPORTS_CSV, PHOTOS_CSV)]
    for path in paths:
        if path.exists() and len(path.read_text(encoding="utf-8-sig").splitlines()) > 1:
            raise FileExistsError(f"{path} already has rows; not overwriting it")
    for path in paths:
        with path.open("w", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerow(_COLUMNS[path.name])
    return paths


def write_import(dataset_dir: Path, result: SheetImport) -> None:
    dataset_dir.mkdir(parents=True, exist_ok=True)
    dump_reports(dataset_dir / REPORTS_FILE, sorted(result.reports, key=lambda r: r.eval_id))
    (dataset_dir / LICENCES_FILE).write_text(result.licences_markdown, encoding="utf-8")


def parse_offset(raw: str) -> int:
    """`h:mm` (minutes as two digits) or a whole number of seconds after the storm starts."""
    value = raw.strip()
    if match := _OFFSET_H_MM.match(value):
        hours, minutes = int(match[1]), int(match[2])
        if minutes >= _MINUTES_PER_HOUR:
            raise ValueError(f"offset {raw!r}: minutes must be under 60")
        return hours * _SECONDS_PER_HOUR + minutes * _SECONDS_PER_MINUTE
    if _OFFSET_SECONDS.match(value):
        return int(value)
    raise ValueError(f"offset {raw!r} must be h:mm or a whole number of seconds")


Row = dict[str, str]


class _Problems:
    def __init__(self) -> None:
        self.items: list[str] = []

    def add(self, where: str, message: str) -> None:
        self.items.append(f"{where}: {message}")


def _read_tab(sheet_dir: Path, name: str, problems: _Problems) -> list[tuple[str, Row]]:
    path = sheet_dir / name
    if not path.is_file():
        problems.add(name, f"missing; run write_template({sheet_dir}) first")
        return []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        header = [column.strip() for column in reader.fieldnames or []]
        unknown = [c for c in header if c not in _COLUMNS[name]]
        missing = [c for c in _REQUIRED[name] if c not in header]
        if unknown:
            problems.add(name, f"unknown columns {unknown}; allowed: {list(_COLUMNS[name])}")
        if missing:
            problems.add(name, f"missing required columns {missing}")
        if unknown or missing:
            return []
        rows: list[tuple[str, Row]] = []
        # Row numbers match the spreadsheet: the header is row 1.
        for number, raw in enumerate(reader, start=2):
            row = {k.strip(): (v or "").strip() for k, v in raw.items() if k is not None}
            if any(row.values()):
                rows.append((f"{name} row {number}", row))
        return rows


def _parse(where: str, problems: _Problems, parse: Callable[[], Any]) -> Any:
    try:
        return parse()
    except ValueError as err:
        problems.add(where, str(err))
        return None


def _yes_no(column: str, raw: str, *, required: bool = False) -> bool | None:
    value = raw.lower()
    if value == _YES:
        return True
    if value == _NO:
        return False
    if not value and not required:
        return None
    blank = "" if required else " or blank"
    raise ValueError(f"{column} must be yes or no{blank}, got {raw!r}")


def _choice[E: (DamageType, Severity, WaterDepth, HardCase, Split, LocationSource)](
    column: str, raw: str, enum: type[E]
) -> E | None:
    if not raw:
        return None
    try:
        return enum(raw.lower())
    except ValueError:
        allowed = ", ".join(member.value for member in enum)
        raise ValueError(f"{column} {raw!r} is not one of: {allowed}") from None


def _number(column: str, raw: str) -> float | None:
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{column} must be a number, got {raw!r}") from None
    if not math.isfinite(value):
        raise ValueError(f"{column} must be a finite number")
    return value


@dataclass(frozen=True)
class _Incident:
    label: Label
    split: Split | None


def _incident_label(row: Row, where: str, problems: _Problems) -> _Incident | None:
    before = len(problems.items)
    raw_type = row.get("damage_type", "")
    no_damage = raw_type.lower() == NO_DAMAGE
    damage_type = (
        None
        if no_damage
        else _parse(
            where,
            problems,
            lambda: _need("damage_type", _choice("damage_type", raw_type, DamageType)),
        )
    )
    severity = _parse(
        where, problems, lambda: _choice("severity", row.get("severity", ""), Severity)
    )
    if severity is None and not no_damage and len(problems.items) == before:
        problems.add(where, "severity is required (low, medium or high)")
    urgent = _parse(where, problems, lambda: _yes_no("urgent", row["urgent"], required=True))
    true_lat = _parse(
        where, problems, lambda: _need("true_lat", _number("true_lat", row["true_lat"]))
    )
    true_lon = _parse(
        where, problems, lambda: _need("true_lon", _number("true_lon", row["true_lon"]))
    )
    hazards = {
        key: _parse(where, problems, partial(_yes_no, key, row.get(key, "")))
        for key in ("road_blocked", "live_wire", "structure_hit", "vehicle_involved")
    }
    water = _parse(
        where, problems, lambda: _choice("water_depth", row.get("water_depth", ""), WaterDepth)
    )
    hard_case = _parse(
        where, problems, lambda: _choice("hard_case", row.get("hard_case", ""), HardCase)
    )
    split = _parse(where, problems, lambda: _choice("split", row.get("split", ""), Split))
    if len(problems.items) > before:
        return None
    try:
        label = Label(
            true_incident_id=row["incident_id"],
            damage_type=damage_type,
            severity=severity,
            urgent=urgent,
            true_lat=true_lat,
            true_lon=true_lon,
            hazards=LabelHazards(**hazards, water_depth=water),
            hard_case=hard_case,
            description=row.get("description") or None,
            notes=row.get("notes") or None,
        )
    except ValidationError as err:
        problems.add(where, _validation_message(err))
        return None
    return _Incident(label=label, split=split)


def _need[T](column: str, value: T | None) -> T:
    if value is None:
        raise ValueError(f"{column} is required")
    return value


def _validation_message(err: ValidationError) -> str:
    return "; ".join(
        (".".join(str(p) for p in item["loc"]) + ": " if item["loc"] else "") + item["msg"]
        for item in err.errors()
    )


def _resident_position(label: Label, rng: random.Random, bbox: BBox) -> tuple[float, float] | None:
    for _ in range(MAX_PLACEMENT_TRIES):
        gap = rng.uniform(RESIDENT_MIN_DISTANCE_M, RESIDENT_MAX_DISTANCE_M)
        lat, lon = destination(label.true_lat, label.true_lon, rng.uniform(0, 360), gap)
        lat, lon = round(lat, _COORDINATE_DECIMALS), round(lon, _COORDINATE_DECIMALS)
        if bbox.contains(LonLat(lon=lon, lat=lat)):
            return lat, lon
    return None


def _assign_splits(incidents: dict[str, _Incident], seed: int) -> dict[str, Split]:
    """Blank splits: about DEV_SHARE dev per damage type, spread evenly over urgent and not."""
    splits = {iid: inc.split for iid, inc in incidents.items() if inc.split is not None}
    by_type: dict[str, list[str]] = defaultdict(list)
    for iid in sorted(incidents):
        by_type[str(incidents[iid].label.damage_type)].append(iid)
    for type_key, ids in sorted(by_type.items()):
        rng = random.Random(f"{seed}:split:{type_key}")
        open_ids = [iid for iid in ids if iid not in splits]
        urgent = [iid for iid in open_ids if incidents[iid].label.urgent]
        calm = [iid for iid in open_ids if not incidents[iid].label.urgent]
        rng.shuffle(urgent)
        rng.shuffle(calm)
        ordered = urgent + calm
        typed_dev = sum(1 for iid in ids if splits.get(iid) is Split.DEV)
        target = math.floor(DEV_SHARE * len(ids) + 0.5) - typed_dev
        dev_count = min(max(target, 0), len(ordered))
        for index, iid in enumerate(ordered):
            # Spread the dev slots evenly through the urgent-then-calm order (stratified).
            is_dev = (index + 1) * dev_count // len(ordered) > index * dev_count // len(ordered)
            splits[iid] = Split.DEV if is_dev else Split.TEST
    return {iid: split for iid, split in splits.items() if split is not None}


def import_sheet(sheet_dir: Path, *, bbox: BBox, seed: int = DEFAULT_SEED) -> SheetImport:
    problems = _Problems()
    incident_rows = _read_tab(sheet_dir, INCIDENTS_CSV, problems)
    report_rows = _read_tab(sheet_dir, REPORTS_CSV, problems)
    photo_rows = _read_tab(sheet_dir, PHOTOS_CSV, problems)

    incidents: dict[str, _Incident] = {}
    for where, row in incident_rows:
        iid = row["incident_id"]
        if iid in incidents:
            problems.add(where, f"incident_id {iid!r} appears twice")
            continue
        incident = _incident_label(row, where, problems)
        if incident is None:
            continue
        if not bbox.contains(LonLat(lon=incident.label.true_lon, lat=incident.label.true_lat)):
            problems.add(where, f"true_lat/true_lon is outside the town {bbox.as_list()}")
            continue
        incidents[iid] = incident

    licences: dict[str, LicenceRow] = {}
    for where, row in photo_rows:
        name = photo_file_name(row["file"])
        if name in licences:
            problems.add(where, f"photo {name!r} appears twice")
            continue
        licences[name] = LicenceRow(
            file=name,
            source=row.get("source", ""),
            author=row.get("author", ""),
            licence=row.get("licence", ""),
            attribution=row.get("attribution", ""),
            no_faces_or_plates=row.get("no_faces_or_plates", "").lower(),
        )

    splits = _assign_splits(incidents, seed)
    reports: list[DatasetReport] = []
    seen_ids: set[str] = set()
    used_incidents: set[str] = set()
    for where, row in report_rows:
        eval_id = row["eval_id"]
        where = f"{where} ({eval_id})"
        if eval_id in seen_ids:
            problems.add(where, f"eval_id {eval_id!r} appears twice")
            continue
        seen_ids.add(eval_id)
        report = _report(row, where, problems, incidents, splits, licences, bbox, seed)
        if report is not None:
            reports.append(report)
            used_incidents.add(report.label.true_incident_id)

    if problems.items:
        raise SheetError(problems.items)
    warnings = [
        f"{INCIDENTS_CSV}: incident {iid!r} has no reports"
        for iid in sorted(set(incidents) - used_incidents)
    ]
    rows = sorted(licences.values(), key=lambda r: r.file)
    return SheetImport(
        reports=reports,
        licences=rows,
        licences_markdown=render_licences(rows),
        warnings=warnings,
    )


def _report(
    row: Row,
    where: str,
    problems: _Problems,
    incidents: dict[str, _Incident],
    splits: dict[str, Split],
    licences: dict[str, LicenceRow],
    bbox: BBox,
    seed: int,
) -> DatasetReport | None:
    before = len(problems.items)
    iid = row["incident_id"]
    incident = incidents.get(iid)
    if incident is None:
        problems.add(where, f"incident_id {iid!r} is not a row of {INCIDENTS_CSV}")
    photo = photo_file_name(row["photo"]) if row.get("photo") else None
    if photo is not None and photo not in licences:
        problems.add(where, f"photo {photo!r} has no row in {PHOTOS_CSV}")
    source = _parse(
        where,
        problems,
        lambda: _need(
            "location_source",
            _choice("location_source", row["location_source"], LocationSource),
        ),
    )
    offset = _parse(where, problems, lambda: parse_offset(row["offset"]))
    lat = _parse(where, problems, lambda: _number("lat", row.get("lat", "")))
    lon = _parse(where, problems, lambda: _number("lon", row.get("lon", "")))
    accuracy = _parse(where, problems, lambda: _number("accuracy_m", row.get("accuracy_m", "")))
    if len(problems.items) > before or incident is None:
        return None

    # One generator per report, so adding a row never moves anyone else.
    rng = random.Random(f"{seed}:{row['eval_id']}")
    if source in _POSITIONED and lat is None and lon is None:
        position = _resident_position(incident.label, rng, bbox)
        if position is None:
            problems.add(where, "couldn't place the resident inside the town; type lat and lon")
            return None
        lat, lon = position
    if source is LocationSource.GPS and accuracy is None:
        accuracy = round(rng.uniform(GPS_MIN_ACCURACY_M, GPS_MAX_ACCURACY_M), _ACCURACY_DECIMALS)
    try:
        return DatasetReport(
            eval_id=row["eval_id"],
            split=splits[iid],
            text=row.get("text") or None,
            photo=photo,
            lat=lat,
            lon=lon,
            accuracy_m=accuracy,
            location_source=source,
            landmark_text=row.get("landmark_text") or None,
            submitted_offset_s=offset,
            label=incident.label,
            notes=row.get("notes") or None,
        )
    except ValidationError as err:
        problems.add(where, _validation_message(err))
        return None
