"""Fixtures shared by the eval command tests."""

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import make_url

from app.db.maintenance import EVAL_DATABASE_SUFFIX, drop_database


@pytest.fixture
def scratch_eval_url(test_database_url: str) -> Iterator[str]:
    """A unique `_eval` database on the test server for a command to create; dropped after."""
    url = make_url(test_database_url)
    name = f"{url.database}_cmd_{uuid.uuid4().hex[:8]}_eval"
    scratch = url.set(database=name).render_as_string(hide_password=False)
    yield scratch
    drop_database(scratch, allowed_suffix=EVAL_DATABASE_SUFFIX)
