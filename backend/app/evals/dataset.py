"""The labelled dataset's files: `reports.jsonl`, `LICENSES.md`, `photos/` and `dataset_version`.

Pure plus file I/O, no database. One line of `reports.jsonl` is a `DatasetReport`; the incident
labels are copied onto every report of the incident (the validator checks the copies agree), so
each line stands alone.
"""

import hashlib
import math
import re
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.domain.enums import DamageType, LocationSource, Severity, WaterDepth

REPORTS_FILE = "reports.jsonl"
LICENCES_FILE = "LICENSES.md"
PHOTOS_DIR = "photos"
VERSION_FILE = "dataset_version"

ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]*$"
# Prepared photos only: lowercase slug, always .jpg (see `photo_file_name`).
PHOTO_NAME_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*\.jpg$"
_SLUG_SEPARATORS = re.compile(r"[^a-z0-9]+")

EARTH_RADIUS_M = 6_371_008.8

# Photo limits: `prepare-photos` meets them and the validator enforces them. They are part of
# the committed dataset's format, so they are constants, not deploy-time settings.
MAX_PHOTO_SIDE_PX = 1280
MAX_PHOTO_BYTES = 500 * 1024
MAX_PHOTOS_TOTAL_BYTES = 40 * 1024 * 1024

# Spec "Allowed licences": own photos, CC0, public domain, CC BY and CC BY-SA. No NC or ND.
ALLOWED_LICENCES = frozenset(
    {
        "own",
        "CC0-1.0",
        "PD",
        "CC-BY-2.0",
        "CC-BY-3.0",
        "CC-BY-4.0",
        "CC-BY-SA-2.0",
        "CC-BY-SA-3.0",
        "CC-BY-SA-4.0",
    }
)
OWN_PHOTO_SOURCE = "own photo"
OWN_LICENCE = "own"


class DatasetError(ValueError):
    """A dataset file can't be read. The message names the file and line."""


class Split(StrEnum):
    DEV = "dev"
    TEST = "test"


class HardCase(StrEnum):
    """The deliberate hard cases; the validator wants at least one true incident per tag."""

    NEAR_BUT_SEPARATE = "near_but_separate"
    BOTH_SIDES = "both_sides"
    CROSS_TYPE = "cross_type"
    VAGUE_NO_PHOTO = "vague_no_photo"
    LANDMARK_ONLY = "landmark_only"
    TIME_WINDOW = "time_window"


_STRICT = ConfigDict(extra="forbid", strict=True, frozen=True)
# Enums arrive as JSON strings, so they alone are validated in lax mode.
_Lax = Field(strict=False)


class LabelHazards(BaseModel):
    """The extraction contract's hazard keys; each one is optional (None = not labelled)."""

    model_config = _STRICT

    road_blocked: bool | None = None
    live_wire: bool | None = None
    structure_hit: bool | None = None
    vehicle_involved: bool | None = None
    water_depth: Annotated[WaterDepth | None, _Lax] = None


class Label(BaseModel):
    model_config = _STRICT

    true_incident_id: Annotated[str, Field(pattern=ID_PATTERN)]
    # None is a "no damage" report (contracts R14): correct only when it ends up unclassified.
    damage_type: Annotated[DamageType | None, _Lax]
    severity: Annotated[Severity | None, _Lax]
    urgent: bool
    true_lat: float
    true_lon: float
    hazards: LabelHazards = LabelHazards()
    hard_case: Annotated[HardCase | None, _Lax] = None
    description: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _severity_goes_with_damage(self) -> Self:
        if self.damage_type is not None and self.severity is None:
            raise ValueError("a label with a damage_type needs a severity")
        return self


class DatasetReport(BaseModel):
    model_config = _STRICT

    eval_id: Annotated[str, Field(pattern=ID_PATTERN)]
    split: Annotated[Split, _Lax]
    text: str | None
    photo: Annotated[str | None, Field(pattern=PHOTO_NAME_PATTERN)]
    # Feature 12 (voice notes) is cut, so audio must stay null.
    audio: None = None
    lat: float | None
    lon: float | None
    accuracy_m: Annotated[float | None, Field(gt=0)]
    location_source: Annotated[LocationSource, _Lax]
    landmark_text: str | None = None
    submitted_offset_s: Annotated[int, Field(ge=0)]
    label: Label
    notes: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not (self.text and self.text.strip()) and self.photo is None:
            raise ValueError("a report needs text or a photo")
        if (self.lat is None) != (self.lon is None):
            raise ValueError("set both lat and lon, or neither")
        source = self.location_source
        if source in {LocationSource.GPS, LocationSource.EXIF, LocationSource.MANUAL}:
            if self.lat is None:
                raise ValueError(f"location_source {source} needs lat and lon")
        elif self.lat is not None:
            raise ValueError(f"location_source {source} takes no lat or lon")
        if source is LocationSource.GPS and self.accuracy_m is None:
            raise ValueError("location_source gps needs accuracy_m")
        if source is LocationSource.LANDMARK and not self.landmark_text:
            raise ValueError("location_source landmark needs landmark_text")
        return self


def _first_error(err: ValidationError) -> str:
    parts = []
    for item in err.errors():
        where = ".".join(str(part) for part in item["loc"])
        parts.append(f"{where}: {item['msg']}" if where else item["msg"])
    return "; ".join(parts)


def parse_reports(path: Path) -> tuple[list[DatasetReport], list[str]]:
    """Every readable line, plus one `file:line: reason` message per unreadable one."""
    reports: list[DatasetReport] = []
    errors: list[str] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            reports.append(DatasetReport.model_validate_json(raw))
        except ValidationError as err:
            errors.append(f"{path.name}:{number}: {_first_error(err)}")
    return reports, errors


def load_reports(path: Path) -> list[DatasetReport]:
    reports, errors = parse_reports(path)
    if errors:
        raise DatasetError("\n".join(errors))
    return reports


def dump_reports(path: Path, reports: list[DatasetReport]) -> None:
    path.write_text("".join(report.model_dump_json() + "\n" for report in reports), "utf-8")


class LicenceRow(BaseModel):
    """One row of `LICENSES.md`, copied from `sheet/photos.csv`. The validator judges it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    file: str
    source: str
    author: str
    licence: str
    attribution: str
    no_faces_or_plates: str


LICENCE_COLUMNS = ("file", "source", "author", "licence", "attribution", "no faces or plates")
LICENCES_HEADER = (
    "<!-- Generated by import-sheet from sheet/photos.csv. Do not edit by hand: "
    "edit the sheet and import again. -->"
)
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")


def _cell(value: str) -> str:
    return value.replace("\n", " ").replace("|", "\\|").strip()


def render_licences(rows: list[LicenceRow]) -> str:
    lines = [
        LICENCES_HEADER,
        "",
        "# Photo licences",
        "",
        "| " + " | ".join(LICENCE_COLUMNS) + " |",
        "|" + "---|" * len(LICENCE_COLUMNS),
    ]
    for row in sorted(rows, key=lambda r: r.file):
        cells = (row.file, row.source, row.author, row.licence, row.attribution)
        lines.append("| " + " | ".join(_cell(c) for c in (*cells, row.no_faces_or_plates)) + " |")
    return "\n".join(lines) + "\n"


def parse_licences(text: str) -> list[LicenceRow]:
    rows: list[LicenceRow] = []
    table = [line.strip() for line in text.splitlines() if line.strip().startswith("|")]
    for line in table[2:]:  # the header row and the separator
        cells = [c.strip().replace("\\|", "|") for c in _UNESCAPED_PIPE.split(line)[1:-1]]
        if len(cells) != len(LICENCE_COLUMNS):
            raise DatasetError(f"{LICENCES_FILE}: a row needs {len(LICENCE_COLUMNS)} cells: {line}")
        rows.append(LicenceRow(**dict(zip(LicenceRow.model_fields, cells, strict=True))))
    return rows


def photo_file_name(original: str) -> str:
    """The name `prepare-photos` gives an original: a lowercase slug of its stem, plus .jpg.

    The importer applies it to the sheet's `photo` and `file` columns too, so the sheet may
    name either the original or the prepared file.
    """
    stem = Path(original).stem.lower()
    return _SLUG_SEPARATORS.sub("-", stem).strip("-") + ".jpg"


def _versioned_files(dataset_dir: Path) -> list[Path]:
    files = [dataset_dir / name for name in (REPORTS_FILE, LICENCES_FILE)]
    photos = dataset_dir / PHOTOS_DIR
    if photos.is_dir():
        files.extend(p for p in photos.iterdir() if p.is_file() and not p.name.startswith("."))
    return [f for f in files if f.is_file()]


def dataset_version(dataset_dir: Path) -> str:
    """SHA-256 over the sorted (relative path, file SHA-256) pairs of the measured files."""
    entries = sorted(
        (path.relative_to(dataset_dir).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest())
        for path in _versioned_files(dataset_dir)
    )
    material = "".join(f"{name}\t{digest}\n" for name, digest in entries)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def write_dataset_version(dataset_dir: Path) -> str:
    version = dataset_version(dataset_dir)
    (dataset_dir / VERSION_FILE).write_text(version + "\n", encoding="utf-8")
    return version


def read_dataset_version(dataset_dir: Path) -> str | None:
    path = dataset_dir / VERSION_FILE
    return path.read_text(encoding="utf-8").strip() if path.is_file() else None


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle (haversine) distance in metres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def destination(lat: float, lon: float, bearing_deg: float, distance: float) -> tuple[float, float]:
    """The point `distance` metres from (lat, lon) on the given bearing, as (lat, lon)."""
    delta = distance / EARTH_RADIUS_M
    theta = math.radians(bearing_deg)
    phi1, lambda1 = math.radians(lat), math.radians(lon)
    phi2 = math.asin(
        math.sin(phi1) * math.cos(delta) + math.cos(phi1) * math.sin(delta) * math.cos(theta)
    )
    lambda2 = lambda1 + math.atan2(
        math.sin(theta) * math.sin(delta) * math.cos(phi1),
        math.cos(delta) - math.sin(phi1) * math.sin(phi2),
    )
    return math.degrees(phi2), math.degrees(lambda2)
