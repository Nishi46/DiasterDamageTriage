"""`uv run python -m app.storm run [options]` (run from `backend/`); `make storm` is the
planned 500-report storm with chaos.

This file only parses, prints and maps errors to exit codes; `app.storm.runner` does the work.
"""

import argparse
import math
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final, TextIO

from pydantic import ValidationError

from app.config import Settings
from app.evals.exit_codes import ExitCode
from app.storm.runner import (
    DEFAULT_CHAOS_AT,
    DEFAULT_CHAOS_DOWN_S,
    DEFAULT_CONCURRENCY,
    DEFAULT_DURATION_S,
    DEFAULT_REPORTS,
    DEFAULT_RESUBMIT_RATE,
    DEFAULT_SEED,
    DEFAULT_TIME_SCALE,
    DEFAULT_WORKERS,
    ChaosMode,
    StormOptions,
    run_command,
)

DATASET_DIR_NAME: Final = "dataset"
_DURATION = re.compile(r"(?P<value>\d+(?:\.\d+)?)(?P<unit>[smh]?)")
_UNIT_SECONDS: Final = {"": 1, "s": 1, "m": 60, "h": 3600}


def parse_duration(raw: str) -> float:
    """`600`, `2s`, `10m`, `1.5m` or `1h`, as positive seconds."""
    match = _DURATION.fullmatch(raw.strip())
    if match is None:
        raise ValueError(f"Not a duration: {raw!r} (use seconds, or a number with s, m or h)")
    seconds = float(match["value"]) * _UNIT_SECONDS[match["unit"]]
    if not (math.isfinite(seconds) and seconds > 0):
        raise ValueError(f"A duration must be positive, not {raw!r}")
    return seconds


def _duration(raw: str) -> float:
    try:
        return parse_duration(raw)
    except ValueError as err:
        raise argparse.ArgumentTypeError(str(err)) from err


def _positive_int(raw: str) -> int:
    value = int(raw)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, not {value}")
    return value


def _positive_float(raw: str) -> float:
    value = float(raw)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError(f"must be positive, not {raw}")
    return value


def _fraction(raw: str) -> float:
    value = float(raw)
    if not 0 <= value <= 1:
        raise argparse.ArgumentTypeError(f"must be between 0 and 1, not {raw}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.storm", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")
    run = sub.add_parser("run", help="replay a storm on a fresh STORM_DATABASE_URL")
    run.add_argument("--reports", type=_positive_int, default=DEFAULT_REPORTS)
    run.add_argument(
        "--duration",
        type=_duration,
        default=DEFAULT_DURATION_S,
        help="real-time span of the first sends, e.g. 10m (default 10m)",
    )
    run.add_argument("--seed", type=int, default=DEFAULT_SEED)
    run.add_argument(
        "--speed", type=_positive_float, default=1.0, help="divides the real-time schedule"
    )
    run.add_argument(
        "--concurrency", type=_positive_int, default=DEFAULT_CONCURRENCY, help="sender threads"
    )
    run.add_argument(
        "--workers", type=_positive_int, default=DEFAULT_WORKERS, help="worker processes"
    )
    run.add_argument(
        "--time-scale",
        type=_positive_float,
        default=DEFAULT_TIME_SCALE,
        help="storm seconds per real second for received_at (default 36: 10 min = 6 h)",
    )
    run.add_argument("--chaos", choices=[m.value for m in ChaosMode], default=None)
    run.add_argument(
        "--chaos-at",
        type=_fraction,
        default=DEFAULT_CHAOS_AT,
        help="share of the first sends answered before the chaos",
    )
    run.add_argument(
        "--chaos-down",
        type=_duration,
        default=DEFAULT_CHAOS_DOWN_S,
        help="how long the killed worker stays down (default 10s)",
    )
    run.add_argument("--resubmit-rate", type=_fraction, default=DEFAULT_RESUBMIT_RATE)
    run.add_argument(
        "--dataset",
        type=Path,
        default=None,
        help="the dataset folder (default: EVALS_DIR/dataset)",
    )
    return parser


def _options(args: argparse.Namespace) -> StormOptions:
    return StormOptions(
        reports=args.reports,
        duration_s=args.duration,
        seed=args.seed,
        speed=args.speed,
        concurrency=args.concurrency,
        workers=args.workers,
        time_scale=args.time_scale,
        resubmit_rate=args.resubmit_rate,
        chaos=None if args.chaos is None else ChaosMode(args.chaos),
        chaos_at=args.chaos_at,
        chaos_down_s=args.chaos_down,
    )


def parse_options(argv: Sequence[str]) -> StormOptions:
    return _options(build_parser().parse_args(argv))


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
    given: Path | None = args.dataset
    dataset_dir = given if given is not None else settings.evals_dir / DATASET_DIR_NAME
    return run_command(settings, _options(args), dataset_dir=dataset_dir, out=out, err=err)


if __name__ == "__main__":
    raise SystemExit(main())
