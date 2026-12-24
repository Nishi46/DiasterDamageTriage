"""A small valid dataset on disk, with tiny generated photos (Feature 9 validator tests).

`build_dataset` meets `RELAXED` (the coverage minimums scaled down) and has one incident per
hard-case tag. Tests break one rule on a copy and check that rule alone fails.
"""

from dataclasses import dataclass
from pathlib import Path

from app.domain.enums import DamageType, LocationSource, Severity
from app.domain.geo import BBox
from app.evals.dataset import (
    LICENCES_FILE,
    PHOTOS_DIR,
    REPORTS_FILE,
    DatasetReport,
    HardCase,
    Label,
    LicenceRow,
    Split,
    dump_reports,
    render_licences,
    write_dataset_version,
)
from app.evals.validate import CoverageMinimums
from tests.images import jpeg

BBOX = BBox(min_lon=-121.95, min_lat=37.61, max_lon=-121.80, max_lat=37.71)
BASE_LAT, BASE_LON = 37.6624, -121.8747
# One step apart is about 110 m, so no two incidents share a point by accident.
STEP_DEG = 0.001
PHOTO_COLORS = ("red", "green", "blue", "yellow", "white", "black", "gray", "orange")

RELAXED = CoverageMinimums(
    reports_per_type=1,
    urgent_incidents=2,
    urgent_per_split=1,
    single_report_incidents=1,
    multi_report_incidents=1,
    text_only_reports=1,
    photo_only_reports=1,
)


@dataclass
class BuiltDataset:
    root: Path
    reports: list[DatasetReport]
    licences: list[LicenceRow]

    def photo(self, name: str) -> Path:
        return self.root / PHOTOS_DIR / name

    def rewrite(
        self,
        *,
        reports: list[DatasetReport] | None = None,
        licences: list[LicenceRow] | None = None,
        stamp: bool = True,
    ) -> None:
        """Write the given reports or licences; re-stamp the version unless `stamp=False`."""
        if reports is not None:
            self.reports = reports
            dump_reports(self.root / REPORTS_FILE, reports)
        if licences is not None:
            self.licences = licences
            (self.root / LICENCES_FILE).write_text(render_licences(licences))
        if stamp:
            write_dataset_version(self.root)


def own_licence(file: str) -> LicenceRow:
    return LicenceRow(
        file=file,
        source="own photo",
        author="",
        licence="own",
        attribution="",
        no_faces_or_plates="yes",
    )


def _label(
    number: int,
    damage_type: DamageType | None,
    *,
    urgent: bool = False,
    hard_case: HardCase | None = None,
    same_point_as: int | None = None,
) -> Label:
    point = number if same_point_as is None else same_point_as
    return Label(
        true_incident_id=f"inc-{number:03d}",
        damage_type=damage_type,
        severity=None if damage_type is None else Severity.MEDIUM,
        urgent=urgent,
        true_lat=BASE_LAT + point * STEP_DEG,
        true_lon=BASE_LON,
        hard_case=hard_case,
    )


def _report(
    eval_id: str,
    label: Label,
    split: Split,
    offset_s: int,
    *,
    text: str | None = "Something is wrong here",
    photo: str | None = None,
    source: LocationSource = LocationSource.GPS,
    landmark_text: str | None = None,
) -> DatasetReport:
    positioned = source in {LocationSource.GPS, LocationSource.EXIF, LocationSource.MANUAL}
    return DatasetReport(
        eval_id=eval_id,
        split=split,
        text=text,
        photo=photo,
        lat=label.true_lat + 0.0002 if positioned else None,
        lon=label.true_lon if positioned else None,
        accuracy_m=10.0 if source is LocationSource.GPS else None,
        location_source=source,
        landmark_text=landmark_text,
        submitted_offset_s=offset_s,
        label=label,
    )


def build_reports(urgent: dict[Split, int] | None = None) -> list[DatasetReport]:
    """The hard-case incidents (none urgent), plus `urgent[split]` single-report urgent ones."""
    dev, test = Split.DEV, Split.TEST
    tree_a = _label(1, DamageType.FALLEN_TREE, hard_case=HardCase.NEAR_BUT_SEPARATE)
    tree_b = _label(2, DamageType.FALLEN_TREE, hard_case=HardCase.NEAR_BUT_SEPARATE)
    underpass = _label(3, DamageType.FLOODING, hard_case=HardCase.BOTH_SIDES)
    line = _label(4, DamageType.DOWNED_LINE, hard_case=HardCase.CROSS_TYPE)
    vague = _label(5, DamageType.ROAD_DAMAGE, hard_case=HardCase.VAGUE_NO_PHOTO)
    landmark = _label(6, DamageType.ROAD_DAMAGE, hard_case=HardCase.LANDMARK_ONLY)
    night_1 = _label(7, DamageType.FLOODING, hard_case=HardCase.TIME_WINDOW)
    night_2 = _label(8, DamageType.FLOODING, hard_case=HardCase.TIME_WINDOW, same_point_as=7)
    no_damage = _label(9, None)
    reports = [
        _report("r001", tree_a, dev, 600, photo="tree-1.jpg"),
        _report("r002", tree_a, dev, 700, text=None, photo="tree-2.jpg"),
        _report("r003", tree_a, dev, 800),
        _report("r004", tree_b, test, 900, photo="tree-3.jpg"),
        _report("r005", underpass, dev, 1000, photo="flood-1.jpg"),
        _report("r006", underpass, dev, 1100, source=LocationSource.MANUAL),
        _report("r007", line, test, 1200, text="A tree fell on the wires"),
        _report("r008", vague, dev, 1300, text="Something's wrong on my street"),
        _report(
            "r009",
            landmark,
            test,
            1400,
            source=LocationSource.LANDMARK,
            landmark_text="near the school on Maple",
        ),
        _report("r010", night_1, dev, 3600, photo="flood-2.jpg", source=LocationSource.EXIF),
        _report("r011", night_2, test, 3600 + 13 * 3600, source=LocationSource.NONE),
        _report("r012", no_damage, dev, 1500, text=None, photo="deer.jpg"),
    ]
    number = 20
    for split, count in (urgent or {dev: 1, test: 1}).items():
        for _ in range(count):
            label = _label(number, DamageType.FALLEN_TREE, urgent=True)
            reports.append(_report(f"r{number:03d}", label, split, 2000 + number))
            number += 1
    return reports


def build_dataset(root: Path, *, urgent: dict[Split, int] | None = None) -> BuiltDataset:
    root.mkdir(parents=True, exist_ok=True)
    reports = build_reports(urgent)
    photos = sorted({r.photo for r in reports if r.photo is not None})
    (root / PHOTOS_DIR).mkdir(exist_ok=True)
    for index, name in enumerate(photos):
        (root / PHOTOS_DIR / name).write_bytes(jpeg(color=PHOTO_COLORS[index]))
    built = BuiltDataset(root=root, reports=reports, licences=[])
    built.rewrite(reports=reports, licences=[own_licence(name) for name in photos])
    return built
