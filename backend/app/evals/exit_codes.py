"""Exit codes shared by every `python -m app.evals` subcommand."""

from enum import IntEnum


class ExitCode(IntEnum):
    OK = 0
    # The command ran and found problems: validator errors, sheet problems, a photo conflict,
    # a regression, or a tune grid with no point reaching the precision floor.
    FAILED = 1
    # The command can't run as asked: bad arguments, an unsafe database URL, missing files,
    # a refused mode (`run --mode live`), a rejected API key, or a command not built yet.
    USAGE = 2
    # `record` stopped cleanly at the daily model budget; run it again after the reset.
    PAUSED = 3
