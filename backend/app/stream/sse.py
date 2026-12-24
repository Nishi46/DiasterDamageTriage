"""Server-sent events framing (https://html.spec.whatwg.org/multipage/server-sent-events.html).

Every field is written one line at a time, so a newline inside a value can never end a
frame early. Objects are compact JSON; strings are sent as they are.
"""

import json
from typing import Any


def format_event(name: str, data: Any, id: str | None = None) -> bytes:
    lines = [f"event: {name}"]
    if id is not None:
        lines.append(f"id: {id}")
    text = data if isinstance(data, str) else _json(data)
    lines.extend(f"data: {line}" for line in text.splitlines() or [""])
    return _frame(lines)


def _json(data: Any) -> str:
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def format_comment(text: str) -> bytes:
    return _frame(f": {line}" for line in text.splitlines() or [""])


def format_retry(ms: int) -> bytes:
    return _frame([f"retry: {ms}"])


def _frame(lines: Any) -> bytes:
    return ("\n".join(lines) + "\n\n").encode()
