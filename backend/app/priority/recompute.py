"""Rescore every open incident after a rules change: `python -m app.priority.recompute`.

The rules are loaded once per run, so every event records the version the scores used.
Exit codes: 0 done, 1 stopped at PRIORITY_RECOMPUTE_MAX_CHUNKS with incidents left,
2 the rules file is invalid (nothing is written).
"""

import sys
from typing import Final, TextIO

from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.session import get_session_factory
from app.managers.priority_manager import DefaultPriorityManager
from app.priority.rules import PriorityRulesError, load_rules

EXIT_OK: Final = 0
EXIT_INCOMPLETE: Final = 1
EXIT_RULES_ERROR: Final = 2


def run(
    settings: Settings,
    session_factory: sessionmaker[Session],
    *,
    out: TextIO = sys.stdout,
    err: TextIO = sys.stderr,
) -> int:
    try:
        rules = load_rules(settings.priority_rules_path)
    except PriorityRulesError as error:
        print(f"Invalid priority rules: {error}", file=err)
        return EXIT_RULES_ERROR
    manager = DefaultPriorityManager(rules, settings.extraction_min_confidence)
    result = manager.recompute_all(
        session_factory,
        chunk_size=settings.priority_recompute_chunk_size,
        max_chunks=settings.priority_recompute_max_chunks,
    )
    print(
        f"rules {result.rules_version}: {result.open_incidents} open incidents, "
        f"{result.changed} changed",
        file=out,
    )
    if not result.complete:
        print(
            "Stopped early: more open incidents remain. Raise PRIORITY_RECOMPUTE_MAX_CHUNKS "
            "or run the command again.",
            file=err,
        )
        return EXIT_INCOMPLETE
    return EXIT_OK


def main() -> None:
    raise SystemExit(run(get_settings(), get_session_factory()))


if __name__ == "__main__":
    main()
