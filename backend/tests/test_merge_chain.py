"""Following `merged_into_id` from a merged incident to the one that survived."""

import itertools
import uuid

import pytest

from app.domain.enums import IncidentStatus
from app.domain.incident_detail import (
    MAX_MERGE_CHAIN_STEPS,
    ChainStep,
    MergeChainInvalid,
    follow_merge_chain,
)


def _chain(
    *ids: uuid.UUID, last: IncidentStatus = IncidentStatus.OPEN
) -> dict[uuid.UUID, ChainStep]:
    """Each ID merged into the next; the last one has status `last`."""
    steps = {a: ChainStep(IncidentStatus.MERGED, b) for a, b in itertools.pairwise(ids)}
    steps[ids[-1]] = ChainStep(last, None)
    return steps


def test_open_incident_resolves_to_itself() -> None:
    a = uuid.uuid4()

    assert follow_merge_chain(a, _chain(a).get) == (a, None)


def test_chain_resolves_to_survivor() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    assert follow_merge_chain(a, _chain(a, b, c).get) == (c, a)


def test_closed_survivor_is_returned() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()

    assert follow_merge_chain(a, _chain(a, b, last=IncidentStatus.CLOSED).get) == (b, a)


def test_loop_is_invalid() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    steps = {a: ChainStep(IncidentStatus.MERGED, b), b: ChainStep(IncidentStatus.MERGED, a)}

    with pytest.raises(MergeChainInvalid) as raised:
        follow_merge_chain(a, steps.get)

    assert raised.value.chain == [a, b, a]


def test_ten_steps_is_fine() -> None:
    ids = [uuid.uuid4() for _ in range(MAX_MERGE_CHAIN_STEPS + 1)]

    assert follow_merge_chain(ids[0], _chain(*ids).get) == (ids[-1], ids[0])


def test_eleven_steps_is_invalid() -> None:
    ids = [uuid.uuid4() for _ in range(MAX_MERGE_CHAIN_STEPS + 2)]

    with pytest.raises(MergeChainInvalid):
        follow_merge_chain(ids[0], _chain(*ids).get)


def test_missing_start_is_a_lookup_error() -> None:
    nothing: dict[uuid.UUID, ChainStep] = {}

    with pytest.raises(LookupError):
        follow_merge_chain(uuid.uuid4(), nothing.get)


def test_missing_hop_is_a_lookup_error() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    steps = {a: ChainStep(IncidentStatus.MERGED, b)}

    with pytest.raises(LookupError):
        follow_merge_chain(a, steps.get)
