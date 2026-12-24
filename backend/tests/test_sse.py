"""Exact bytes for each server-sent events frame."""

from app.stream.sse import format_comment, format_event, format_retry


def test_retry_frame() -> None:
    assert format_retry(3000) == b"retry: 3000\n\n"


def test_ping_comment() -> None:
    assert format_comment("ping") == b": ping\n\n"


def test_event_with_id_matches_the_spec_example() -> None:
    frame = format_event(
        "incident.updated",
        {"incident_id": "6f1"},
        id="2026-12-22T14:09:40.123456Z|9b2",
    )

    assert frame == (
        b"event: incident.updated\n"
        b"id: 2026-12-22T14:09:40.123456Z|9b2\n"
        b'data: {"incident_id":"6f1"}\n'
        b"\n"
    )


def test_event_without_id_has_no_id_line() -> None:
    frame = format_event("queue.stats", {"pending": 3, "reason": None})

    assert frame == b'event: queue.stats\ndata: {"pending":3,"reason":null}\n\n'


def test_data_is_utf8_not_escaped() -> None:
    assert format_event("x", {"name": "Café"}) == 'event: x\ndata: {"name":"Café"}\n\n'.encode()


def test_newlines_in_values_never_break_framing() -> None:
    frame = format_event("x", {"text": "one\ntwo\r\nthree"})

    lines = frame.decode().split("\n")
    assert lines == ["event: x", 'data: {"text":"one\\ntwo\\r\\nthree"}', "", ""]


def test_a_multi_line_string_payload_gets_one_data_line_per_line() -> None:
    assert format_event("x", "a\nb\r\nc") == b"event: x\ndata: a\ndata: b\ndata: c\n\n"


def test_comment_with_a_newline_stays_one_frame() -> None:
    assert format_comment("a\nb") == b": a\n: b\n\n"
