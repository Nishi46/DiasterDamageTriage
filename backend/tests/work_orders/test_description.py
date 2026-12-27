import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.domain.enums import (
    DamageType,
    DescriptionSource,
    ExtractionPauseReason,
    IncidentStatus,
    LlmCallOutcome,
    LocationSource,
)
from app.domain.extraction_pause import NOT_PAUSED, ExtractionPause
from app.domain.incidents import LatLon
from app.domain.work_orders import LLM_MAX_SUMMARIES, IncidentSnapshot, StructuredFields
from app.extraction.budget import GeminiUsage
from app.extraction.providers.base import ModelRateLimited, ModelUnavailable
from app.extraction.schema import ExtractionOutput
from app.priority.facts import MemberFacts
from app.work_orders import description
from app.work_orders.build import build_structured, template_description
from app.work_orders.description import (
    WORK_ORDER_PROMPT_SHA256,
    DescriptionWriter,
    WorkOrderPromptHashMismatch,
    check_output,
    llm_allowed,
    load_work_order_prompt,
    render_request,
    work_order_guard,
)
from app.work_orders.rules import DEFAULT_RULES_PATH, load_work_order_rules
from tests.extraction.fakes import FakeVisionModel
from tests.factories import default_raw_output

GOOD = "A large oak is down across Maple St near the school. Three residents reported it."
SUMMARY = "Large oak across both lanes of Maple St near the school."
INCIDENT_ID = uuid.uuid4()


def _fields(summaries: list[str] | None = None) -> StructuredFields:
    snapshot = IncidentSnapshot(
        id=INCIDENT_ID,
        status=IncidentStatus.OPEN,
        version=1,
        merged_into_id=None,
        report_count=1,
        damage_type=DamageType.FALLEN_TREE,
        priority=82,
        priority_reasons=({"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 25},),
        location=LatLon(lat=37.66, lon=-121.87),
        radius_m=30.0,
        location_source=LocationSource.GPS,
    )
    members = [
        MemberFacts(
            report_id=uuid.uuid4(),
            output=ExtractionOutput.model_validate(
                default_raw_output(summary=summary, location_hint="near the school on Maple")
            ),
        )
        for summary in (summaries or [SUMMARY])
    ]
    return build_structured(snapshot, members, load_work_order_rules(DEFAULT_RULES_PATH), 0.4)


def _writer(script: list[Any] | None = None) -> tuple[DescriptionWriter, FakeVisionModel]:
    model = FakeVisionModel(script if script is not None else [{"description": GOOD}])
    return DescriptionWriter(model, load_work_order_prompt("wo-v1")), model


def test_a_valid_reply_is_used() -> None:
    writer, model = _writer()

    result = writer.write(_fields(), incident_id=INCIDENT_ID, allowed=True)

    assert result.source is DescriptionSource.LLM
    assert result.text == GOOD
    assert result.model == "fake-vision"
    assert result.prompt_version == "wo-v1"
    assert result.call is not None
    assert result.call.outcome is LlmCallOutcome.SUCCEEDED
    assert len(model.calls) == 1


INVALID = {
    "markdown-heading": json.dumps({"description": "# Tree down\nOn Maple."}),
    "bold": json.dumps({"description": "A **large** oak is down."}),
    "bullet": json.dumps({"description": "Tree down.\n- bring a saw"}),
    "numbered": json.dumps({"description": "1. Tree down."}),
    "quote": json.dumps({"description": "> Tree down."}),
    "pipe": json.dumps({"description": "| a | b |"}),
    "backtick": json.dumps({"description": "Bring a `saw`."}),
    "underscores": json.dumps({"description": "A __large__ oak."}),
    "link": json.dumps({"description": "See [map](https://example.com)."}),
    "801-chars": json.dumps({"description": "a" * 801}),
    "empty": json.dumps({"description": "   "}),
    "two-paragraphs": json.dumps({"description": "Tree down.\n\nBring a saw."}),
    "bad-json": "Tree down on Maple.",
    "missing-key": json.dumps({"text": GOOD}),
    "not-a-string": json.dumps({"description": 5}),
}


@pytest.mark.parametrize("reply", INVALID.values(), ids=INVALID.keys())
def test_invalid_output_falls_back(reply: str, caplog: pytest.LogCaptureFixture) -> None:
    writer, _ = _writer([reply])
    fields = _fields()

    with caplog.at_level(logging.WARNING, logger=description.__name__):
        result = writer.write(fields, incident_id=INCIDENT_ID, allowed=True)

    assert result.source is DescriptionSource.TEMPLATE
    assert result.text == template_description(fields)
    assert result.model is None
    assert result.prompt_version is None
    assert result.call is not None
    assert result.call.outcome is LlmCallOutcome.INVALID_OUTPUT
    assert result.call.model == "fake-vision"
    assert result.call.error is not None
    assert result.call.error.startswith("INVALID_OUTPUT")
    assert "wo-v1" in caplog.text
    assert str(INCIDENT_ID) in caplog.text
    # Model text is never logged.
    assert "Tree down" not in caplog.text
    assert "aaaa" not in caplog.text


def test_exactly_800_characters_is_accepted() -> None:
    assert check_output(json.dumps({"description": "a" * 800})) == "a" * 800


def test_a_single_newline_is_allowed() -> None:
    assert check_output(json.dumps({"description": "Tree down.\nBring a saw."}))


@pytest.mark.parametrize(
    "error",
    [
        ModelUnavailable("timed out", model="fake-vision"),
        ModelRateLimited("429", model="fake-vision"),
    ],
    ids=["timeout", "rate-limited"],
)
def test_rate_limited_and_timeout_use_template(error: Exception) -> None:
    """Edge 1."""
    writer, _ = _writer([error])
    fields = _fields()

    result = writer.write(fields, incident_id=INCIDENT_ID, allowed=True)

    assert result.source is DescriptionSource.TEMPLATE
    assert result.text == template_description(fields)
    assert result.call is not None
    assert result.call.outcome is LlmCallOutcome.MODEL_ERROR
    assert result.call.error == "NO_MODEL_AVAILABLE"


def test_not_allowed_uses_the_template_without_calling() -> None:
    writer, model = _writer()

    result = writer.write(_fields(), incident_id=INCIDENT_ID, allowed=False)

    assert result.source is DescriptionSource.TEMPLATE
    assert result.call is None
    assert model.calls == []


def test_no_model_uses_the_template() -> None:
    writer = DescriptionWriter(None, load_work_order_prompt("wo-v1"))

    result = writer.write(_fields(), incident_id=INCIDENT_ID, allowed=True)

    assert result.source is DescriptionSource.TEMPLATE
    assert result.call is None
    assert writer.has_model is False


def test_request_contains_only_structured_fields_and_summaries() -> None:
    """Edge 14: the model sees the rule-made fields and the summaries, never report text."""
    fields = _fields()
    request = render_request(load_work_order_prompt("wo-v1"), fields)
    payload = json.loads(request.user)

    assert payload["summaries"] == [SUMMARY]
    assert payload["location_note"] == "near the school on Maple"
    assert payload["crew_type"] == "tree_crew"
    assert payload["report_count"] == 1
    assert payload["hazards"] == ["road blocked"]
    assert "Tree down across Maple St" not in request.user  # the factory's report text
    assert request.photo is None
    assert request.response_schema["required"] == ["description"]
    assert "Use only facts" in request.system


def test_the_model_gets_at_most_ten_summaries_oldest_first() -> None:
    """A big incident mustn't send every summary: the first ten (oldest) go to the model."""
    summaries = [f"Report {n} says a tree is down." for n in range(LLM_MAX_SUMMARIES + 5)]

    request = render_request(load_work_order_prompt("wo-v1"), _fields(summaries))
    payload = json.loads(request.user)

    assert LLM_MAX_SUMMARIES == 10
    assert payload["summaries"] == summaries[:LLM_MAX_SUMMARIES]
    assert payload["report_count"] == len(summaries)


def test_every_prompt_file_is_registered_and_pinned() -> None:
    prompts_dir = description.PROMPTS_DIR
    assert {p.stem for p in prompts_dir.glob("*.md")} == set(WORK_ORDER_PROMPT_SHA256)
    for version, digest in WORK_ORDER_PROMPT_SHA256.items():
        assert hashlib.sha256((prompts_dir / f"{version}.md").read_bytes()).hexdigest() == digest


def test_a_changed_prompt_file_raises_at_load(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(WORK_ORDER_PROMPT_SHA256, "wo-v1", "0" * 64)

    with pytest.raises(WorkOrderPromptHashMismatch, match="wo-v1"):
        load_work_order_prompt("wo-v1")


def test_an_unknown_prompt_version_raises() -> None:
    with pytest.raises(ValueError, match="wo-v99"):
        load_work_order_prompt("wo-v99")


BUDGET = 200
RESERVE = 20
RPM = 8


def _usage(calls_today: int = 0, calls_last_minute: int = 0) -> GeminiUsage:
    now = datetime.now(UTC)
    return GeminiUsage(
        calls_today=calls_today,
        calls_last_minute=calls_last_minute,
        oldest_call_in_last_minute=now if calls_last_minute else None,
        next_utc_midnight=now + timedelta(hours=5),
        now=now,
    )


def _allowed(**overrides: Any) -> bool:
    values: dict[str, Any] = {
        "use_llm": True,
        "has_model": True,
        "pause": NOT_PAUSED,
        "usage": _usage(),
        "guard": work_order_guard(daily_budget=BUDGET, reserve=RESERVE, rpm=RPM),
    }
    values.update(overrides)
    return llm_allowed(**values)


def test_llm_allowed_when_everything_holds() -> None:
    assert _allowed() is True
    assert _allowed(usage=_usage(calls_today=BUDGET - RESERVE - 1)) is True


@pytest.mark.parametrize(
    "overrides",
    [
        {"use_llm": False},
        {"has_model": False},
        {
            "pause": ExtractionPause(
                paused=True,
                reason=ExtractionPauseReason.DAILY_BUDGET,
                resumes_at=datetime.now(UTC),
            )
        },
        {
            "pause": ExtractionPause(
                paused=True,
                reason=ExtractionPauseReason.RATE_LIMIT,
                resumes_at=datetime.now(UTC),
            )
        },
        {"usage": _usage(calls_today=BUDGET - RESERVE)},
        {"usage": _usage(calls_last_minute=RPM)},
    ],
    ids=["use-llm-off", "no-model", "paused-daily", "paused-rate", "reserve-reached", "rpm"],
)
def test_llm_not_allowed(overrides: dict[str, Any]) -> None:
    assert _allowed(**overrides) is False
