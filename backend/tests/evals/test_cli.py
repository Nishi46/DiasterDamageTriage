"""The `python -m app.evals` command line (Feature 9 task 14)."""

import csv
import io
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.evals import __main__ as cli
from app.evals.dataset import (
    LICENCES_FILE,
    PHOTOS_DIR,
    REPORTS_FILE,
    VERSION_FILE,
    dataset_version,
    load_reports,
)
from app.evals.exit_codes import ExitCode
from app.evals.metrics import Ratio
from app.evals.readme import END_MARKER, NOT_MEASURED, START_MARKER
from app.evals.results import EvalResults, results_path
from app.evals.sheet import INCIDENT_COLUMNS, PHOTO_COLUMNS, REPORT_COLUMNS
from app.evals.validate import report_content_hash
from tests.evals.helpers import RELAXED, build_dataset
from tests.evals.readme_helpers import OTHER_SHA, RUN_AT, eval_results, storm_results
from tests.images import jpeg

SAFE_EVAL_URL = "postgresql+psycopg://u:p@nowhere.invalid:1/cli_eval"
SAFE_RECORD_URL = "postgresql+psycopg://u:p@nowhere.invalid:1/cli_record_eval"


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, Any] = {
        "database_url": "postgresql+psycopg://u:p@nowhere.invalid:1/triage",
        "test_database_url": "postgresql+psycopg://u:p@nowhere.invalid:1/triage_test",
        "eval_database_url": SAFE_EVAL_URL,
        "record_database_url": SAFE_RECORD_URL,
        "evals_dir": tmp_path / "evals",
        "replay_cache_dir": tmp_path / "evals" / "cache",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


class Run:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.code, self.out, self.err = code, out, err


def _run(settings: Settings, *argv: str) -> Run:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), settings=settings, out=out, err=err)
    return Run(code, out.getvalue(), err.getvalue())


@pytest.fixture
def relaxed(monkeypatch: pytest.MonkeyPatch) -> None:
    # The fixture dataset meets the scaled-down minimums, not the real ones.
    monkeypatch.setattr(cli, "COVERAGE_MINIMUMS", RELAXED)


# --- parsing ---


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["import-sheet"], {"command": "import-sheet", "sheet_dir": None, "write_template": False}),
        (
            ["import-sheet", "--write-template", "s"],
            {"sheet_dir": Path("s"), "write_template": True},
        ),
        (["prepare-photos", "~/p", "--force"], {"originals": Path("~/p"), "force": True}),
        (["version", "--dataset", "d"], {"command": "version", "dataset": Path("d")}),
        (["validate"], {"command": "validate", "cache": False, "dataset": None}),
        (["validate", "--cache"], {"cache": True}),
        (["record", "--max-calls", "20"], {"max_calls": 20, "retry_failures": False}),
        (
            ["run", "--split", "test", "--orders", "3"],
            {"split": "test", "orders": 3, "mode": "replay", "single_report_cap": 60},
        ),
        (["tune", "--grid", "small"], {"split": "dev", "grid": "small"}),
    ],
)
def test_parses_each_subcommand(argv: list[str], expected: dict[str, object]) -> None:
    args = cli.build_parser().parse_args(argv)

    for name, value in expected.items():
        assert getattr(args, name) == value


def test_no_subcommand_is_a_usage_error(tmp_path: Path) -> None:
    result = _run(_settings(tmp_path))

    assert result.code == ExitCode.USAGE


def test_exit_codes() -> None:
    assert [int(code) for code in ExitCode] == [0, 1, 2, 3]


# --- the stubs and their guards ---


def test_run_live_is_refused_naming_record(tmp_path: Path) -> None:
    result = _run(_settings(tmp_path), "run", "--split", "dev", "--mode", "live")

    assert result.code == ExitCode.USAGE
    assert "record" in result.err


@pytest.mark.parametrize(
    ("argv", "url_setting"),
    [
        (["run", "--split", "dev"], "eval_database_url"),
        (["tune"], "eval_database_url"),
        (["record"], "record_database_url"),
    ],
)
def test_an_eval_database_equal_to_database_url_exits_2_before_connecting(
    tmp_path: Path, argv: list[str], url_setting: str
) -> None:
    same = "postgresql+psycopg://u:p@nowhere.invalid:1/shared_eval"
    settings = _settings(tmp_path, database_url=same, **{url_setting: same})

    result = _run(settings, *argv)

    assert result.code == ExitCode.USAGE
    assert "DATABASE_URL" in result.err
    assert "not built yet" not in result.err


def test_tune_refuses_the_test_split(tmp_path: Path) -> None:
    result = _run(_settings(tmp_path), "tune", "--split", "test")

    assert result.code == ExitCode.USAGE
    assert "dev" in result.err


# --- validate ---


def test_validate_on_the_fixture_dataset_exits_0(tmp_path: Path, relaxed: None) -> None:
    built = build_dataset(tmp_path / "evals" / "dataset")

    result = _run(_settings(tmp_path), "validate")

    assert result.code == ExitCode.OK, result.out + result.err
    assert "ok" in result.out
    assert str(len(built.reports)) in result.out


def test_validate_a_broken_dataset_exits_1_listing_the_problems(
    tmp_path: Path, relaxed: None
) -> None:
    built = build_dataset(tmp_path / "evals" / "dataset")
    built.photo("deer.jpg").unlink()

    result = _run(_settings(tmp_path), "validate")

    assert result.code == ExitCode.FAILED
    assert "error photo_missing" in result.out
    assert "deer.jpg" in result.out


def test_validate_takes_another_dataset_dir(tmp_path: Path, relaxed: None) -> None:
    build_dataset(tmp_path / "elsewhere")

    result = _run(_settings(tmp_path), "validate", "--dataset", str(tmp_path / "elsewhere"))

    assert result.code == ExitCode.OK


def test_validate_uses_the_real_minimums_by_default(tmp_path: Path) -> None:
    build_dataset(tmp_path / "evals" / "dataset")

    result = _run(_settings(tmp_path), "validate")

    assert result.code == ExitCode.FAILED
    assert "coverage" in result.out


def test_validate_cache_without_a_cache_dir_exits_2(tmp_path: Path, relaxed: None) -> None:
    build_dataset(tmp_path / "evals" / "dataset")

    result = _run(_settings(tmp_path), "validate", "--cache")

    assert result.code == ExitCode.USAGE
    assert "REPLAY_CACHE_DIR" in result.err


def test_validate_cache_lists_every_uncached_report(tmp_path: Path, relaxed: None) -> None:
    built = build_dataset(tmp_path / "evals" / "dataset")
    (tmp_path / "evals" / "cache").mkdir()

    result = _run(_settings(tmp_path), "validate", "--cache")

    assert result.code == ExitCode.FAILED
    assert result.out.count("cache_uncovered") == len(built.reports)


# --- version ---


def test_version_stamps_the_dataset(tmp_path: Path) -> None:
    built = build_dataset(tmp_path / "evals" / "dataset")
    (built.root / VERSION_FILE).unlink()

    result = _run(_settings(tmp_path), "version")

    assert result.code == ExitCode.OK
    expected = dataset_version(built.root)
    assert (built.root / VERSION_FILE).read_text().strip() == expected
    assert expected in result.out


def test_version_without_reports_exits_2(tmp_path: Path) -> None:
    (tmp_path / "evals" / "dataset").mkdir(parents=True)

    result = _run(_settings(tmp_path), "version")

    assert result.code == ExitCode.USAGE
    assert REPORTS_FILE in result.err


# --- import-sheet ---


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def _write_sheet(sheet: Path, settings: Settings, *, incident_id: str = "inc-001") -> None:
    center = settings.town_center
    _write_csv(
        sheet / "incidents.csv",
        INCIDENT_COLUMNS,
        [
            {
                "incident_id": incident_id,
                "damage_type": "fallen_tree",
                "severity": "high",
                "urgent": "yes",
                "true_lat": f"{center.lat:.6f}",
                "true_lon": f"{center.lon:.6f}",
            }
        ],
    )
    _write_csv(
        sheet / "reports.csv",
        REPORT_COLUMNS,
        [
            {
                "eval_id": "r001",
                "incident_id": "inc-001",
                "text": "Big oak down",
                "location_source": "gps",
                "offset": "0:05",
            }
        ],
    )
    _write_csv(sheet / "photos.csv", PHOTO_COLUMNS, [])


def test_write_template_writes_three_tabs_and_never_overwrites_rows(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    sheet = tmp_path / "evals" / "dataset" / "sheet"

    first = _run(settings, "import-sheet", "--write-template")
    assert first.code == ExitCode.OK
    assert sorted(p.name for p in sheet.iterdir()) == ["incidents.csv", "photos.csv", "reports.csv"]

    _write_sheet(sheet, settings)
    second = _run(settings, "import-sheet", "--write-template")
    assert second.code == ExitCode.USAGE
    assert "already has rows" in second.err


def test_import_sheet_writes_reports_and_licences(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    dataset = tmp_path / "evals" / "dataset"
    _write_sheet(dataset / "sheet", settings)

    result = _run(settings, "import-sheet")

    assert result.code == ExitCode.OK, result.err
    assert [r.eval_id for r in load_reports(dataset / REPORTS_FILE)] == ["r001"]
    assert (dataset / LICENCES_FILE).is_file()
    assert "1 report" in result.out
    assert "version" in result.out  # the next step


def test_import_sheet_with_problems_exits_1_listing_them(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    dataset = tmp_path / "evals" / "dataset"
    _write_sheet(dataset / "sheet", settings, incident_id="inc-999")

    result = _run(settings, "import-sheet")

    assert result.code == ExitCode.FAILED
    assert "inc-001" in result.err
    assert not (dataset / REPORTS_FILE).exists()


def test_import_sheet_without_a_sheet_exits_2(tmp_path: Path) -> None:
    result = _run(_settings(tmp_path), "import-sheet", str(tmp_path / "missing"))

    assert result.code == ExitCode.USAGE


# --- prepare-photos ---


def test_prepare_photos_writes_into_the_dataset(tmp_path: Path) -> None:
    originals = tmp_path / "originals"
    originals.mkdir()
    (originals / "IMG_0042.jpg").write_bytes(jpeg(color="red"))
    (originals / "notes.txt").write_text("not a photo")

    result = _run(_settings(tmp_path), "prepare-photos", str(originals))

    assert result.code == ExitCode.OK, result.err
    assert (tmp_path / "evals" / "dataset" / PHOTOS_DIR / "img-0042.jpg").is_file()
    assert "img-0042.jpg" in result.out
    assert "notes.txt" in result.out


def test_prepare_photos_conflict_exits_1_and_force_replaces(tmp_path: Path) -> None:
    originals = tmp_path / "originals"
    originals.mkdir()
    (originals / "tree.jpg").write_bytes(jpeg(color="red"))
    photos = tmp_path / "evals" / "dataset" / PHOTOS_DIR
    photos.mkdir(parents=True)
    (photos / "tree.jpg").write_bytes(b"older bytes")
    settings = _settings(tmp_path)

    refused = _run(settings, "prepare-photos", str(originals))
    assert refused.code == ExitCode.FAILED
    assert "--force" in refused.err
    assert (photos / "tree.jpg").read_bytes() == b"older bytes"

    forced = _run(settings, "prepare-photos", str(originals), "--force")
    assert forced.code == ExitCode.OK
    assert (photos / "tree.jpg").read_bytes() != b"older bytes"


def test_prepare_photos_without_the_originals_folder_exits_2(tmp_path: Path) -> None:
    result = _run(_settings(tmp_path), "prepare-photos", str(tmp_path / "missing"))

    assert result.code == ExitCode.USAGE


def test_validate_cache_counts_recorded_failures_as_covered(
    tmp_path: Path, relaxed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = build_dataset(tmp_path / "evals" / "dataset")
    (tmp_path / "evals" / "cache").mkdir()
    hashes = frozenset(report_content_hash(built.root, r) for r in built.reports)
    monkeypatch.setattr(cli, "_recorded_failures", lambda ctx: hashes)

    result = _run(_settings(tmp_path), "validate", "--cache")

    assert result.code == ExitCode.OK, result.out
    assert "cache_uncovered" not in result.out


# --- report --readme (Feature 11 task 4.2) ---


def _readme_settings(tmp_path: Path) -> Settings:
    return _settings(tmp_path)


def _results_dir(tmp_path: Path) -> Path:
    path = tmp_path / "evals" / "results"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_readme(tmp_path: Path, body: str = "old\n") -> Path:
    readme = tmp_path / "README.md"
    readme.write_text(
        f"# Title\n\nIntro.\n\n{START_MARKER}\n{body}{END_MARKER}\n\n## After\n", encoding="utf-8"
    )
    return readme


def _commit_baseline(tmp_path: Path, results: EvalResults | None = None) -> EvalResults:
    results = results if results is not None else eval_results()
    (_results_dir(tmp_path) / "baseline.json").write_text(
        results.model_dump_json(indent=2), encoding="utf-8"
    )
    return results


def _write_storm(tmp_path: Path, name: str, **changes: Any) -> None:
    (_results_dir(tmp_path) / name).write_text(
        storm_results(**changes).model_dump_json(indent=2), encoding="utf-8"
    )


def _table(readme: Path) -> str:
    text = readme.read_text(encoding="utf-8")
    return text[text.index(START_MARKER) : text.index(END_MARKER)]


def test_report_needs_readme(tmp_path: Path) -> None:
    _write_readme(tmp_path)
    assert _run(_readme_settings(tmp_path), "report").code == ExitCode.USAGE


def test_report_writes_only_the_marked_section(tmp_path: Path) -> None:
    readme = _write_readme(tmp_path)

    run = _run(_readme_settings(tmp_path), "report", "--readme")

    assert run.code == ExitCode.OK, run.err
    text = readme.read_text(encoding="utf-8")
    assert text.startswith(f"# Title\n\nIntro.\n\n{START_MARKER}\n")
    assert text.endswith(f"{END_MARKER}\n\n## After\n")
    assert NOT_MEASURED in _table(readme)


def test_report_check_passes_with_no_baseline_and_a_not_measured_readme(tmp_path: Path) -> None:
    readme = _write_readme(tmp_path)
    assert _run(_readme_settings(tmp_path), "report", "--readme").code == ExitCode.OK
    before = readme.read_text(encoding="utf-8")

    run = _run(_readme_settings(tmp_path), "report", "--readme", "--check")

    assert run.code == ExitCode.OK, run.out + run.err
    assert readme.read_text(encoding="utf-8") == before


def test_report_check_on_a_matching_readme_exits_0(tmp_path: Path) -> None:
    _commit_baseline(tmp_path)
    readme = _write_readme(tmp_path)
    assert _run(_readme_settings(tmp_path), "report", "--readme").code == ExitCode.OK

    assert _run(_readme_settings(tmp_path), "report", "--readme", "--check").code == ExitCode.OK
    assert "92.0%" in _table(readme)


def test_check_fails_when_the_readme_differs(tmp_path: Path) -> None:
    _commit_baseline(tmp_path)
    readme = _write_readme(tmp_path)
    assert _run(_readme_settings(tmp_path), "report", "--readme").code == ExitCode.OK
    _commit_baseline(tmp_path, eval_results(precision=Ratio(45, 50)))
    before = readme.read_text(encoding="utf-8")

    run = _run(_readme_settings(tmp_path), "report", "--readme", "--check")

    assert run.code == ExitCode.FAILED
    assert "-| Merge precision (pairwise) | 92.0%" in run.out
    assert "+| Merge precision (pairwise) | 90.0%" in run.out
    assert readme.read_text(encoding="utf-8") == before  # check mode writes nothing


def test_report_without_markers_exits_2_naming_them(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("# No markers\n", encoding="utf-8")

    run = _run(_readme_settings(tmp_path), "report", "--readme")

    assert run.code == ExitCode.USAGE
    assert START_MARKER in run.err and END_MARKER in run.err
    assert readme.read_text(encoding="utf-8") == "# No markers\n"


def test_report_without_a_readme_exits_2(tmp_path: Path) -> None:
    run = _run(_readme_settings(tmp_path), "report", "--readme")

    assert run.code == ExitCode.USAGE
    assert "README.md" in run.err


def test_report_takes_another_readme_path(tmp_path: Path) -> None:
    other = tmp_path / "docs" / "OTHER.md"
    other.parent.mkdir()
    other.write_text(f"{START_MARKER}\n{END_MARKER}\n", encoding="utf-8")

    run = _run(_readme_settings(tmp_path), "report", "--readme", "--readme-path", str(other))

    assert run.code == ExitCode.OK, run.err
    assert NOT_MEASURED in other.read_text(encoding="utf-8")


def test_report_links_the_run_file_matching_the_baseline(tmp_path: Path) -> None:
    baseline = _commit_baseline(tmp_path)
    readme = _write_readme(tmp_path)
    assert _run(_readme_settings(tmp_path), "report", "--readme").code == ExitCode.OK
    assert "(evals/results/baseline.json)" in _table(readme)

    run_file = results_path(
        _results_dir(tmp_path), baseline.run.run_at.date(), baseline.run.git_sha, "test"
    )
    run_file.write_text(baseline.model_dump_json(), encoding="utf-8")
    assert _run(_readme_settings(tmp_path), "report", "--readme").code == ExitCode.OK

    assert f"(evals/results/{run_file.name})" in _table(readme)
    assert "(evals/results/baseline.json)" not in _table(readme)


def test_report_uses_the_all_split_only_from_the_baselines_commit(tmp_path: Path) -> None:
    _commit_baseline(tmp_path)
    readme = _write_readme(tmp_path)
    other = eval_results(split="all", git_sha=OTHER_SHA, urgent=Ratio(7, 10))
    (_results_dir(tmp_path) / "2026-12-24-fedcba9-all-replay.json").write_text(
        other.model_dump_json(), encoding="utf-8"
    )
    assert _run(_readme_settings(tmp_path), "report", "--readme").code == ExitCode.OK
    assert "70.0%" not in _table(readme)

    same = eval_results(split="all", urgent=Ratio(9, 10))
    (_results_dir(tmp_path) / "2026-12-24-0123456-all-replay.json").write_text(
        same.model_dump_json(), encoding="utf-8"
    )
    assert _run(_readme_settings(tmp_path), "report", "--readme").code == ExitCode.OK
    assert "| 90.0% | 9/10 |" in _table(readme)
    assert "(evals/results/2026-12-24-0123456-all-replay.json)" in _table(readme)


def test_report_takes_the_newest_storm_of_at_least_500_reports(tmp_path: Path) -> None:
    readme = _write_readme(tmp_path)
    _write_storm(
        tmp_path, "2026-12-20-0123456-storm-replay.json", lost=2, run_at=RUN_AT - timedelta(days=4)
    )
    _write_storm(tmp_path, "2026-12-24-0123456-storm-replay.json", lost=0)
    _write_storm(
        tmp_path,
        "2026-12-26-0123456-storm-replay.json",
        reports=300,
        run_at=RUN_AT + timedelta(days=2),
    )

    assert _run(_readme_settings(tmp_path), "report", "--readme").code == ExitCode.OK

    table = _table(readme)
    assert "| 0 | 0/500 | 500 | storm | 2026-12-24 |" in table
    assert "(evals/results/2026-12-24-0123456-storm-replay.json)" in table


def test_report_with_a_broken_results_file_exits_1_naming_it(tmp_path: Path) -> None:
    _write_readme(tmp_path)
    (_results_dir(tmp_path) / "baseline.json").write_text("{not json", encoding="utf-8")

    run = _run(_readme_settings(tmp_path), "report", "--readme")

    assert run.code == ExitCode.FAILED
    assert "baseline.json" in run.err


@pytest.mark.parametrize(
    ("change", "named"),
    [({"split": "dev"}, "'dev'"), ({"mode": "live"}, "'live'")],
    ids=["dev-split", "live-mode"],
)
def test_report_refuses_a_baseline_that_is_not_a_test_split_replay(
    tmp_path: Path, change: dict[str, str], named: str
) -> None:
    results = eval_results()
    _commit_baseline(
        tmp_path, results.model_copy(update={"run": results.run.model_copy(update=change)})
    )
    readme = _write_readme(tmp_path)
    before = readme.read_text(encoding="utf-8")

    run = _run(_readme_settings(tmp_path), "report", "--readme")

    assert run.code == ExitCode.FAILED
    assert "baseline.json" in run.err and named in run.err
    assert readme.read_text(encoding="utf-8") == before
