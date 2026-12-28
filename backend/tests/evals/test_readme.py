"""The README results table (Feature 11 task 4.1). Pure: no database, no files."""

import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from app.evals.metrics import LocationError, Ratio
from app.evals.readme import (
    EMPTY,
    END_MARKER,
    NOT_MEASURED,
    START_MARKER,
    STORM_FAILED,
    TARGETS,
    MarkerError,
    ResultLinks,
    StormSummary,
    render_results,
    replace_between_markers,
)
from app.storm.runner import StormResults
from tests.evals.readme_helpers import eval_results, storm_results

LINKS = ResultLinks(
    baseline="evals/results/2026-12-24-0123456-test-replay.json",
    all_split="evals/results/2026-12-24-0123456-all-replay.json",
    storm="evals/results/2026-12-24-0123456-storm-replay.json",
)


def _rows(table: str) -> dict[str, list[str]]:
    """Table rows by their first cell, with the cells stripped."""
    rows: dict[str, list[str]] = {}
    for line in table.splitlines():
        if not line.startswith("|") or set(line) <= set("|-: "):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        rows[cells[0]] = cells
    return rows


def _header(table: str) -> list[str]:
    first = next(line for line in table.splitlines() if line.startswith("|"))
    return [cell.strip() for cell in first.strip("|").split("|")]


def _storm(reports: int = 500, lost: int = 0) -> StormSummary:
    return StormSummary.model_validate_json(
        storm_results(reports=reports, lost=lost).model_dump_json()
    )


def _value_cells(table: str) -> list[str]:
    """Every cell except the measure name and the target column."""
    header = _header(table)
    target = header.index("Target")
    cells: list[str] = []
    for name, row in _rows(table).items():
        if name == header[0]:
            continue
        cells += [cell for i, cell in enumerate(row) if i not in (0, target)]
    return cells


def test_the_target_has_its_own_column_labelled_as_a_target() -> None:
    table = render_results(None, None, links=ResultLinks())

    assert "Target" in _header(table)
    assert "not a result" in table.lower()


def test_no_measurements_reads_not_measured_in_every_row() -> None:
    table = render_results(None, None, links=ResultLinks())
    rows = _rows(table)
    result = _header(table).index("Result")

    measures = [row for name, row in rows.items() if name != _header(table)[0]]
    assert len(measures) == len(TARGETS)
    assert all(row[result] == NOT_MEASURED for row in measures)


def test_no_target_string_appears_in_a_value_cell() -> None:
    for table in (
        render_results(None, None, links=ResultLinks()),
        render_results(eval_results(), _storm(), all_split=eval_results(split="all"), links=LINKS),
    ):
        values = " ".join(_value_cells(table))
        for target in TARGETS.values():
            assert target not in values


def test_each_row_shows_the_baseline_numbers_and_date() -> None:
    baseline = eval_results(
        precision=Ratio(46, 50),
        recall=Ratio(40, 50),
        accuracy=Ratio(85, 100),
        urgent=Ratio(5, 6),
        location=LocationError(median_m=40.25, p90_m=80.0, n=12),
        reports=100,
    )
    table = render_results(baseline, None, links=LINKS)
    rows = _rows(table)
    header = _header(table)
    col = {name: header.index(name) for name in header}

    precision = rows["Merge precision (pairwise)"]
    assert precision[col["Result"]] == "92.0%"
    assert precision[col["Count"]] == "46/50"
    assert precision[col["Reports"]] == "100"
    assert precision[col["Split"]] == "test"
    assert precision[col["Date"]] == "2026-12-24"
    assert LINKS.baseline is not None and LINKS.baseline in precision[col["File"]]
    assert rows["Merge recall (pairwise)"][col["Count"]] == "40/50"
    assert rows["Damage type accuracy"][col["Result"]] == "85.0%"
    assert rows["Damage type accuracy"][col["Count"]] == "85/100"
    urgent = rows["Urgent incidents in the top 10"]
    assert urgent[col["Count"]] == "5/6"
    assert urgent[col["Result"]] == "83.3%"
    location = next(row for name, row in rows.items() if name.startswith("Median location error"))
    assert location[col["Result"]] == "40.2 m"
    assert location[col["Count"]] == "12 incidents"


def test_the_date_is_the_runs_utc_date() -> None:
    # 23:30 at UTC-8 is 07:30 the next day in UTC, the date in the results file's name.
    late = datetime(2026, 12, 24, 23, 30, tzinfo=timezone(timedelta(hours=-8)))
    table = render_results(eval_results(run_at=late), None, links=LINKS)

    row = _rows(table)["Merge precision (pairwise)"]
    assert row[_header(table).index("Date")] == "2026-12-25"


def test_the_location_row_says_what_it_measures() -> None:
    table = render_results(None, None, links=ResultLinks())

    location = next(name for name in _rows(table) if name.startswith("Median location error"))
    assert "centroid" in location.lower() and "gps" in location.lower()


def test_the_all_split_urgent_row_is_not_measured_until_given() -> None:
    table = render_results(eval_results(), None, links=LINKS)
    rows = _rows(table)
    result = _header(table).index("Result")

    assert rows["Urgent incidents in the top 10, all split"][result] == NOT_MEASURED

    table = render_results(
        eval_results(), None, all_split=eval_results(split="all", urgent=Ratio(9, 10)), links=LINKS
    )
    row = _rows(table)["Urgent incidents in the top 10, all split"]
    assert row[result] == "90.0%"
    assert "9/10" in row
    assert "all" in row


def test_a_storm_of_500_fills_the_lost_row() -> None:
    table = render_results(None, _storm(reports=500, lost=0), links=LINKS)
    header = _header(table)
    row = _rows(table)["Lost reports in a 500-report replay"]

    assert row[header.index("Result")] == "0"
    assert row[header.index("Count")] == "0/500"
    assert row[header.index("Reports")] == "500"
    assert LINKS.storm is not None and LINKS.storm in row[header.index("File")]


@pytest.mark.parametrize(
    "storm",
    [
        storm_results(lost=3),  # the "0 lost" check failed
        storm_results(lost=0, passed=False),  # another check failed
    ],
    ids=["lost-reports", "other-check"],
)
def test_a_failed_storm_run_reads_failed_never_a_lost_count(storm: StormResults) -> None:
    summary = StormSummary.model_validate_json(storm.model_dump_json())
    table = render_results(None, summary, links=LINKS)
    header = _header(table)
    row = _rows(table)["Lost reports in a 500-report replay"]

    assert row[header.index("Result")] == STORM_FAILED
    assert row[header.index("Count")] == EMPTY
    assert LINKS.storm is not None and LINKS.storm in row[header.index("File")]


def test_a_storm_file_without_passed_counts_as_failed() -> None:
    raw = json.loads(storm_results(lost=0).model_dump_json())
    del raw["passed"]
    summary = StormSummary.model_validate(raw)

    assert summary.passed is False
    table = render_results(None, summary, links=LINKS)
    row = _rows(table)["Lost reports in a 500-report replay"]
    assert row[_header(table).index("Result")] == STORM_FAILED


def test_the_table_says_storm_counts_are_planned_reports() -> None:
    table = render_results(None, _storm(), links=LINKS)

    assert "planned" in table.split("|", 1)[0].lower()


def test_a_storm_of_300_does_not_fill_the_500_report_row() -> None:
    table = render_results(None, _storm(reports=300), links=LINKS)
    row = _rows(table)["Lost reports in a 500-report replay"]

    assert row[_header(table).index("Result")] == NOT_MEASURED


def test_a_rate_with_no_denominator_is_not_a_number() -> None:
    table = render_results(eval_results(precision=Ratio(0, 0)), None, links=LINKS)
    row = _rows(table)["Merge precision (pairwise)"]

    assert row[_header(table).index("Result")] == "n/a"
    assert row[_header(table).index("Count")] == "0/0"


def test_rendering_is_deterministic() -> None:
    args = (eval_results(), _storm())
    assert render_results(*args, links=LINKS) == render_results(*args, links=LINKS)


# --- replace_between_markers ---


def test_text_outside_the_markers_is_byte_identical() -> None:
    before = "# Title\r\n\nintro  \n"
    after = "\n## Next\n\ttabbed\n"
    readme = f"{before}{START_MARKER}\nold table\n{END_MARKER}{after}"

    updated = replace_between_markers(readme, "new table\n")

    assert updated == f"{before}{START_MARKER}\nnew table\n{END_MARKER}{after}"


def test_replacing_twice_changes_nothing() -> None:
    readme = f"a\n{START_MARKER}\nold\n{END_MARKER}\nb\n"
    once = replace_between_markers(readme, "new\n")
    assert replace_between_markers(once, "new\n") == once


@pytest.mark.parametrize(
    "readme",
    [
        "no markers at all\n",
        f"only the start {START_MARKER}\n",
        f"only the end {END_MARKER}\n",
        f"{END_MARKER}\nreversed\n{START_MARKER}\n",
        f"{START_MARKER}\n{START_MARKER}\n{END_MARKER}\n",
        f"{START_MARKER}\n{END_MARKER}\n{END_MARKER}\n",
    ],
)
def test_missing_repeated_or_reversed_markers_raise_naming_them(readme: str) -> None:
    with pytest.raises(MarkerError, match=re.escape(START_MARKER)) as err:
        replace_between_markers(readme, "x\n")
    assert END_MARKER in str(err.value)
