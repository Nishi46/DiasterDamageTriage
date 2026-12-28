"""`uv run python -m app.evals <command>` (run from `backend/`). `make help` lists shortcuts.

Each subcommand is a `_add_<name>(subparsers)` function in `REGISTRARS`: it adds its parser and
sets `handler`, a `(args, ctx) -> int` returning an `ExitCode`. The handlers call the plain
functions in `app/evals/*`; this file only parses, prints and maps errors to exit codes.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, TextIO

from pydantic import ValidationError

from app.config import Settings, WorkerSettingsError
from app.evals.dataset import (
    PHOTOS_DIR,
    REPORTS_FILE,
    Split,
    write_dataset_version,
)
from app.evals.exit_codes import ExitCode
from app.evals.photos import PhotoConflictError, prepare
from app.evals.readme import MarkerError
from app.evals.record import FailuresFileError, RecordOptions, read_failures, record_command
from app.evals.report import ResultsFileError, readme_update, write_readme
from app.evals.run import DEFAULT_SINGLE_REPORT_CAP, RunOptions, run_command
from app.evals.sheet import SheetError, import_sheet, write_import, write_template
from app.evals.tune import GRIDS, tune_command
from app.evals.validate import CoverageMinimums, Level, has_errors, validate
from app.extraction.replay_cache import ReplayCache, ReplayCacheError

DATASET_DIR_NAME: Final = "dataset"
RESULTS_DIR_NAME: Final = "results"
README_NAME: Final = "README.md"  # in the repo root, beside EVALS_DIR
SHEET_DIR_NAME: Final = "sheet"
SPLITS: Final = ("dev", "test", "all")
TUNE_SPLITS: Final = ("dev", "test")
TUNE_GRIDS: Final = ("full", "small")
# The committed dataset's format; tests swap in smaller minimums (lead decision: not a setting).
COVERAGE_MINIMUMS = CoverageMinimums()

LIVE_REFUSED: Final = (
    "evals run only replays the recorded cache. Only `evals record` calls a model; "
    "run that first to fill the cache."
)


@dataclass(frozen=True)
class Context:
    settings: Settings
    out: TextIO
    err: TextIO

    def say(self, *lines: str) -> None:
        for line in lines:
            print(line, file=self.out)

    def complain(self, *lines: str) -> None:
        for line in lines:
            print(line, file=self.err)


Handler = Callable[[argparse.Namespace, Context], int]
SubParsers = Any  # argparse's `_SubParsersAction` is private


def _dataset_dir(args: argparse.Namespace, ctx: Context) -> Path:
    given: Path | None = args.dataset
    return given if given is not None else ctx.settings.evals_dir / DATASET_DIR_NAME


def _add_dataset_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--dataset",
        type=Path,
        default=None,
        help="the dataset folder (default: EVALS_DIR/dataset)",
    )


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


# --- import-sheet ---


def _import_sheet(args: argparse.Namespace, ctx: Context) -> int:
    dataset = _dataset_dir(args, ctx)
    sheet_dir: Path = args.sheet_dir if args.sheet_dir is not None else dataset / SHEET_DIR_NAME
    if args.write_template:
        try:
            paths = write_template(sheet_dir)
        except FileExistsError as err:
            ctx.complain(str(err))
            return ExitCode.USAGE
        ctx.say(*(f"wrote {path}" for path in paths))
        ctx.say("Import the three files into one spreadsheet as three tabs, and fill them in.")
        return ExitCode.OK
    if not sheet_dir.is_dir():
        ctx.complain(f"No sheet folder at {sheet_dir}; export the three tabs as CSV there.")
        return ExitCode.USAGE
    try:
        result = import_sheet(sheet_dir, bbox=ctx.settings.town_bbox)
    except SheetError as err:
        ctx.complain(str(err))
        return ExitCode.FAILED
    write_import(dataset, result)
    ctx.say(
        f"{_count(len(result.reports), 'report')} written to {dataset / REPORTS_FILE}, "
        "with LICENSES.md"
    )
    ctx.say(*(f"warning: {warning}" for warning in result.warnings))
    ctx.say("Next: `python -m app.evals version`, then `python -m app.evals validate`.")
    return ExitCode.OK


def _add_import_sheet(sub: SubParsers) -> None:
    parser = sub.add_parser(
        "import-sheet",
        help="turn the sheet's CSV tabs into reports.jsonl and LICENSES.md",
    )
    parser.add_argument(
        "sheet_dir",
        nargs="?",
        type=Path,
        default=None,
        help="the folder with incidents.csv, reports.csv and photos.csv (default: DATASET/sheet)",
    )
    parser.add_argument(
        "--write-template",
        action="store_true",
        help="write the three empty tabs (headers only) instead; never overwrites rows",
    )
    _add_dataset_option(parser)
    parser.set_defaults(handler=_import_sheet)


# --- prepare-photos ---


def _prepare_photos(args: argparse.Namespace, ctx: Context) -> int:
    originals: Path = args.originals.expanduser()
    dest = _dataset_dir(args, ctx) / PHOTOS_DIR
    try:
        result = prepare(originals, dest, force=args.force)
    except FileNotFoundError as err:
        ctx.complain(str(err))
        return ExitCode.USAGE
    except PhotoConflictError as err:
        ctx.complain(str(err))
        return ExitCode.FAILED
    ctx.say(*(f"wrote {name}" for name in result.written))
    ctx.say(*(f"unchanged {name}" for name in result.unchanged))
    ctx.say(*(f"skipped {name} (not a photo)" for name in result.skipped))
    ctx.say(
        f"{len(result.written)} written, {len(result.unchanged)} unchanged, "
        f"{len(result.skipped)} skipped, in {dest}"
    )
    return ExitCode.OK


def _add_prepare_photos(sub: SubParsers) -> None:
    parser = sub.add_parser(
        "prepare-photos",
        help="copy originals into DATASET/photos: upright, no metadata, ≤ 1280 px, ≤ 500 KB",
    )
    parser.add_argument("originals", type=Path, help="your originals folder, outside the repo")
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace prepared photos whose bytes would change (they must be re-recorded)",
    )
    _add_dataset_option(parser)
    parser.set_defaults(handler=_prepare_photos)


# --- version ---


def _version(args: argparse.Namespace, ctx: Context) -> int:
    dataset = _dataset_dir(args, ctx)
    if not (dataset / REPORTS_FILE).is_file():
        ctx.complain(f"No {REPORTS_FILE} in {dataset}; run import-sheet first.")
        return ExitCode.USAGE
    ctx.say(write_dataset_version(dataset))
    return ExitCode.OK


def _add_version(sub: SubParsers) -> None:
    parser = sub.add_parser("version", help="stamp DATASET/dataset_version after any change")
    _add_dataset_option(parser)
    parser.set_defaults(handler=_version)


# --- validate ---


def _load_cache(ctx: Context) -> ReplayCache | None:
    settings = ctx.settings
    try:
        return ReplayCache.load(
            settings.replay_cache_dir,
            prompt_version=settings.prompt_version,
            model=settings.replay_model,
            embedding_model=settings.embedding_model,
        )
    except (ReplayCacheError, WorkerSettingsError) as err:
        ctx.complain(str(err))
        return None


def _recorded_failures(ctx: Context) -> frozenset[str]:
    """Content hashes `record` gave up on (the committed failures-*.jsonl), which count as
    covered. A broken file is reported, and then nothing counts as covered by it."""
    settings = ctx.settings
    try:
        return read_failures(
            settings.replay_cache_dir,
            model=settings.replay_model,
            prompt_version=settings.prompt_version,
        )
    except FailuresFileError as err:
        ctx.complain(str(err))
        return frozenset()


def _validate(args: argparse.Namespace, ctx: Context) -> int:
    dataset = _dataset_dir(args, ctx)
    cache = None
    recorded_failures: frozenset[str] = frozenset()
    if args.cache:
        cache = _load_cache(ctx)
        if cache is None:
            return ExitCode.USAGE
        recorded_failures = _recorded_failures(ctx)
    problems = validate(
        dataset,
        bbox=ctx.settings.town_bbox,
        minimums=COVERAGE_MINIMUMS,
        cache=cache,
        recorded_failures=recorded_failures,
    )
    ctx.say(*(f"{p.level} {p.code} {p.where} {p.message}" for p in problems))
    errors = sum(1 for p in problems if p.level is Level.ERROR)
    warnings = _count(len(problems) - errors, "warning")
    if has_errors(problems):
        ctx.say(f"{_count(errors, 'error')}, {warnings} in {dataset}")
        return ExitCode.FAILED
    reports = dataset / REPORTS_FILE
    count = sum(1 for line in reports.read_text(encoding="utf-8").splitlines() if line.strip())
    ctx.say(f"ok: {_count(count, 'report')}, {warnings}, in {dataset}")
    return ExitCode.OK


def _add_validate(sub: SubParsers) -> None:
    parser = sub.add_parser("validate", help="check the dataset; exit 1 on any error")
    parser.add_argument(
        "--cache",
        action="store_true",
        help="also require a recorded extraction for every report (REPLAY_CACHE_DIR)",
    )
    _add_dataset_option(parser)
    parser.set_defaults(handler=_validate)


# --- record, run, tune (stubs until tasks 15 to 17) ---


def _record(args: argparse.Namespace, ctx: Context) -> int:
    # record_command runs the URL guard and the key check before touching any database.
    options = RecordOptions(
        split=None if args.split == "all" else Split(args.split),
        max_calls=args.max_calls,
        retry_failures=args.retry_failures,
    )
    return record_command(
        ctx.settings, options, dataset_dir=_dataset_dir(args, ctx), out=ctx.out, err=ctx.err
    )


def _positive_int(raw: str) -> int:
    value = int(raw)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def _add_record(sub: SubParsers) -> None:
    parser = sub.add_parser(
        "record",
        help="fill the replay cache with live model calls (the only command that calls a model)",
    )
    parser.add_argument("--split", choices=SPLITS, default="all")
    parser.add_argument(
        "--max-calls",
        type=_positive_int,
        default=None,
        help=(
            "stop before the next report once this run has made this many Gemini calls; "
            "approximate, since one report's repair calls can go past it"
        ),
    )
    parser.add_argument("--retry-failures", action="store_true", help="try recorded failures again")
    _add_dataset_option(parser)
    parser.set_defaults(handler=_record)


def _run(args: argparse.Namespace, ctx: Context) -> int:
    if args.mode == "live":
        ctx.complain(LIVE_REFUSED)
        return ExitCode.USAGE
    # run_command guards the URL first, then validates before touching any database.
    options = RunOptions(
        split=None if args.split == "all" else Split(args.split),
        orders=args.orders,
        single_report_cap=args.single_report_cap,
    )
    return run_command(
        ctx.settings,
        options,
        dataset_dir=_dataset_dir(args, ctx),
        minimums=COVERAGE_MINIMUMS,
        out=ctx.out,
        err=ctx.err,
    )


def _non_negative_int(raw: str) -> int:
    value = int(raw)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def _add_run(sub: SubParsers) -> None:
    parser = sub.add_parser("run", help="replay a split and write evals/results")
    parser.add_argument(
        "--split",
        choices=SPLITS,
        required=True,
        help=(
            "the split to replay; every report in the dataset still needs a recorded "
            "answer or failure, so a dev-split miss also stops a test-split run"
        ),
    )
    parser.add_argument(
        "--mode",
        choices=("replay", "live"),
        default="replay",
        help="always replay; live is refused (only record calls a model)",
    )
    parser.add_argument(
        "--orders",
        type=_non_negative_int,
        default=0,
        help="also run N seeded shuffles of the order",
    )
    parser.add_argument(
        "--single-report-cap",
        type=_positive_int,
        default=DEFAULT_SINGLE_REPORT_CAP,
        help="the D11 cap the top-10 result is also measured with",
    )
    _add_dataset_option(parser)
    parser.set_defaults(handler=_run)


def _tune(args: argparse.Namespace, ctx: Context) -> int:
    if args.split != "dev":
        ctx.complain("evals tune runs on the dev split only; the test split stays unseen.")
        return ExitCode.USAGE
    # tune_command guards the URL first, then validates before touching any database.
    return tune_command(
        ctx.settings,
        GRIDS[args.grid],
        dataset_dir=_dataset_dir(args, ctx),
        minimums=COVERAGE_MINIMUMS,
        out=ctx.out,
        err=ctx.err,
    )


def _add_tune(sub: SubParsers) -> None:
    parser = sub.add_parser("tune", help="search the merge thresholds on the dev split")
    parser.add_argument(
        "--split",
        choices=TUNE_SPLITS,
        default="dev",
        help=(
            "dev only; every report in the dataset still needs a recorded answer or "
            "failure, so a test-split miss also stops tuning"
        ),
    )
    parser.add_argument("--grid", choices=TUNE_GRIDS, default="full")
    _add_dataset_option(parser)
    parser.set_defaults(handler=_tune)


# --- report ---


def _report(args: argparse.Namespace, ctx: Context) -> int:
    if not args.readme:
        ctx.complain("evals report only writes the README's results table; pass --readme.")
        return ExitCode.USAGE
    evals_dir = ctx.settings.evals_dir
    given: Path | None = args.readme_path
    readme = given if given is not None else evals_dir.parent / README_NAME
    if not readme.is_file():
        ctx.complain(f"No README at {readme}; pass --readme-path.")
        return ExitCode.USAGE
    try:
        update = readme_update(evals_dir / RESULTS_DIR_NAME, readme)
    except MarkerError as err:
        ctx.complain(str(err))
        return ExitCode.USAGE
    except ResultsFileError as err:
        ctx.complain(str(err))
        return ExitCode.FAILED
    if args.check:
        if update.changed:
            ctx.say(update.diff(readme.name))
            ctx.complain(
                f"{readme} doesn't match the results files; run `make evals-report` and commit it."
            )
            return ExitCode.FAILED
        ctx.say(f"{readme} matches the results files.")
        return ExitCode.OK
    if update.changed:
        write_readme(readme, update)
        ctx.say(f"updated the results table in {readme}")
    else:
        ctx.say(f"{readme} already matches the results files.")
    return ExitCode.OK


def _add_report(sub: SubParsers) -> None:
    parser = sub.add_parser(
        "report", help="write the README's results table from the committed results files"
    )
    parser.add_argument(
        "--readme", action="store_true", help="rewrite the table between the results markers"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 with a diff if the README's table differs",
    )
    parser.add_argument(
        "--readme-path",
        type=Path,
        default=None,
        help="the README to update (default: README.md beside EVALS_DIR)",
    )
    parser.set_defaults(handler=_report)


REGISTRARS: list[Callable[[SubParsers], None]] = [
    _add_import_sheet,
    _add_prepare_photos,
    _add_version,
    _add_validate,
    _add_record,
    _add_run,
    _add_tune,
    _add_report,
]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.evals",
        description="The Feature 9 eval tools. Run from backend/.",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")
    for register in REGISTRARS:
        register(sub)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    out: TextIO = sys.stdout,
    err: TextIO = sys.stderr,
) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        # argparse exits 0 for --help and 2 for bad arguments.
        return ExitCode.OK if exit_.code == 0 else ExitCode.USAGE
    if settings is None:
        try:
            settings = Settings()
        except ValidationError as error:
            print(f"Invalid settings: {error}", file=err)
            return ExitCode.USAGE
    handler: Handler = args.handler
    return handler(args, Context(settings=settings, out=out, err=err))


if __name__ == "__main__":
    raise SystemExit(main())
