"""Recognising the integrity errors that callers expect and recover from."""

from psycopg.errors import UniqueViolation
from sqlalchemy.exc import IntegrityError


def is_unique_violation(err: IntegrityError, *index_names: str) -> bool:
    """True only for a unique violation on one of the named indexes.

    Anything else (a CHECK, NOT NULL or another index) is a real failure, not a race.
    """
    orig = err.orig
    return isinstance(orig, UniqueViolation) and orig.diag.constraint_name in index_names
