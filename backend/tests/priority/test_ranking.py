import uuid
from datetime import UTC, datetime, timedelta

from app.priority.ranking import RankKey, rank, urgent_in_top_k

T0 = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)


def key(priority: int | None, minutes: int = 0, incident_id: uuid.UUID | None = None) -> RankKey:
    return RankKey(
        incident_id=incident_id or uuid.uuid4(),
        priority=priority,
        oldest_received_at=T0 + timedelta(minutes=minutes),
    )


def test_higher_priority_first() -> None:
    low, high = key(20), key(80)

    assert rank([low, high]) == [high.incident_id, low.incident_id]


def test_ties_at_max_go_to_oldest() -> None:
    newer, older = key(100, minutes=10), key(100, minutes=0)

    assert rank([newer, older]) == [older.incident_id, newer.incident_id]


def test_equal_priority_falls_back_to_received_then_id() -> None:
    a, b = sorted([uuid.uuid4(), uuid.uuid4()])

    assert rank([key(50, incident_id=b), key(50, incident_id=a)]) == [a, b]


def test_null_priority_is_last() -> None:
    unranked, ranked = key(None, minutes=-60), key(0)

    assert rank([unranked, ranked]) == [ranked.incident_id, unranked.incident_id]


def test_missing_received_at_sorts_after_known() -> None:
    known = key(50)
    unknown = RankKey(incident_id=uuid.uuid4(), priority=50, oldest_received_at=None)

    assert rank([unknown, known]) == [known.incident_id, unknown.incident_id]


def test_urgent_in_top_k() -> None:
    urgent = [key(90 - i) for i in range(9)] + [key(5)]
    others = [key(50 - i) for i in range(10)]
    ranked = rank(urgent + others)

    assert urgent_in_top_k(ranked, {k.incident_id for k in urgent}, k=10) == 9
    assert urgent_in_top_k(ranked, {k.incident_id for k in urgent}) == 9
