"""The work order description: Gemini when allowed, otherwise the template.

The model gets only the rule-made fields and the confident extraction summaries, never
the residents' report text, and is told not to add facts. Its reply is checked (plain
text, one paragraph, at most 800 characters); any failure uses the template. The prompt
file is pinned by SHA-256, as `app.extraction.prompts` pins the extraction prompts.

Pure: the manager reads the pause and usage, decides `allowed` with `llm_allowed`, and
calls the writer outside any transaction.
"""

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from app.domain.enums import DescriptionSource, LlmCallOutcome
from app.domain.extraction_pause import ExtractionPause
from app.domain.work_orders import (
    LLM_DESCRIPTION_MAX_LENGTH,
    DescriptionResult,
    LlmCall,
    StructuredFields,
)
from app.extraction.budget import BudgetGuard, GeminiUsage
from app.extraction.providers.base import ModelError, ModelRequest, VisionModel
from app.work_orders.build import hazard_words, template_description, type_label

logger = logging.getLogger(__name__)

PROMPTS_DIR: Final = Path(__file__).resolve().parent / "prompts"

WORK_ORDER_PROMPT_SHA256: dict[str, str] = {
    "wo-v1": "bb792eac0fa4e47413bd6df6d1e53dcb022d80e0762be0f516e8d15ab6a55d26",
}

DESCRIPTION_KEY: Final = "description"
RESPONSE_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "properties": {DESCRIPTION_KEY: {"type": "string"}},
    "required": [DESCRIPTION_KEY],
}
INVALID_OUTPUT: Final = "INVALID_OUTPUT"

# A line that starts like markdown: a heading, bullet, quote, numbered item or table row.
_MARKDOWN_LINE: Final = re.compile(r"^\s*(#|-|\*|>|\d+\.|\|)")
_MARKDOWN_MARKS: Final = ("**", "__", "`")
_MARKDOWN_LINK: Final = re.compile(r"\[[^\]]*\]\([^)]*\)")
_BLANK_LINE: Final = re.compile(r"\n\s*\n")


class UnknownWorkOrderPrompt(ValueError):
    pass


class WorkOrderPromptHashMismatch(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class WorkOrderPrompt:
    version: str
    text: str


def load_work_order_prompt(version: str) -> WorkOrderPrompt:
    expected = WORK_ORDER_PROMPT_SHA256.get(version)
    if expected is None:
        raise UnknownWorkOrderPrompt(
            f"WORK_ORDER_PROMPT_VERSION={version!r} has no prompt file; known versions: "
            f"{', '.join(sorted(WORK_ORDER_PROMPT_SHA256))}"
        )
    data = (PROMPTS_DIR / f"{version}.md").read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise WorkOrderPromptHashMismatch(
            f"work_orders/prompts/{version}.md changed but its registered hash didn't. Add a "
            "new version file, or update WORK_ORDER_PROMPT_SHA256 if the change is deliberate."
        )
    return WorkOrderPrompt(version=version, text=data.decode("utf-8"))


def render_request(prompt: WorkOrderPrompt, fields: StructuredFields) -> ModelRequest:
    payload = {
        "damage_type": type_label(fields.damage_type),
        "priority": fields.priority,
        "priority_reasons": [r.get("label") for r in fields.priority_reasons],
        "hazards": hazard_words(fields.hazards),
        "location_note": fields.location_note,
        "crew_type": fields.crew_type,
        "equipment": list(fields.equipment),
        "safety_notes": list(fields.safety_notes),
        "report_count": fields.report_count,
        "summaries": list(fields.summaries),
    }
    return ModelRequest(
        system=prompt.text,
        user=json.dumps(payload, ensure_ascii=False, indent=2),
        response_schema=RESPONSE_SCHEMA,
    )


class InvalidDescription(ValueError):
    """`reason` is a fixed word, safe to log and store; never the model's text."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason

    @property
    def code(self) -> str:
        return f"{INVALID_OUTPUT}:{self.reason}"


def check_output(reply: str) -> str:
    """The checked description, or `InvalidDescription`."""
    try:
        data = json.loads(reply)
    except ValueError as err:
        raise InvalidDescription("bad_json") from err
    if not isinstance(data, dict) or not isinstance(data.get(DESCRIPTION_KEY), str):
        raise InvalidDescription("missing_key")
    text = str(data[DESCRIPTION_KEY]).strip()
    if not text:
        raise InvalidDescription("empty")
    if len(text) > LLM_DESCRIPTION_MAX_LENGTH:
        raise InvalidDescription("too_long")
    if _BLANK_LINE.search(text):
        raise InvalidDescription("paragraphs")
    if (
        any(_MARKDOWN_LINE.match(line) for line in text.splitlines())
        or any(mark in text for mark in _MARKDOWN_MARKS)
        or _MARKDOWN_LINK.search(text)
    ):
        raise InvalidDescription("markdown")
    return text


def work_order_guard(*, daily_budget: int, reserve: int, rpm: int) -> BudgetGuard:
    """The extraction guard with the reserve held back, so a work order never spends the
    last calls reports need."""
    return BudgetGuard(daily_budget=daily_budget - reserve, rpm=rpm)


def llm_allowed(
    *,
    use_llm: bool,
    has_model: bool,
    pause: ExtractionPause,
    usage: GeminiUsage,
    guard: BudgetGuard,
) -> bool:
    """Any extraction pause, either reason, means the template: the worker is waiting on the
    same quota."""
    return use_llm and has_model and not pause.paused and guard.check(usage).allowed


class DescriptionWriter:
    """`model` is None when there is no key or `WORK_ORDER_USE_LLM=false`."""

    def __init__(self, model: VisionModel | None, prompt: WorkOrderPrompt) -> None:
        self._model = model
        self._prompt = prompt

    @property
    def has_model(self) -> bool:
        return self._model is not None

    def write(
        self, fields: StructuredFields, *, incident_id: uuid.UUID, allowed: bool
    ) -> DescriptionResult:
        """Never raises: every failure becomes the template, with the call recorded."""
        template = DescriptionResult(
            text=template_description(fields), source=DescriptionSource.TEMPLATE
        )
        if not allowed or self._model is None:
            return template
        model_name = self._model.model_name
        try:
            reply = self._model.generate(render_request(self._prompt, fields))
            text = check_output(reply.text)
        except ModelError as err:
            return self._fallback(
                template, model_name, LlmCallOutcome.MODEL_ERROR, err.code, incident_id
            )
        except InvalidDescription as err:
            return self._fallback(
                template, model_name, LlmCallOutcome.INVALID_OUTPUT, err.code, incident_id
            )
        return DescriptionResult(
            text=text,
            source=DescriptionSource.LLM,
            model=reply.model,
            prompt_version=self._prompt.version,
            call=LlmCall(
                model=reply.model,
                prompt_version=self._prompt.version,
                outcome=LlmCallOutcome.SUCCEEDED,
            ),
        )

    def _fallback(
        self,
        template: DescriptionResult,
        model_name: str,
        outcome: LlmCallOutcome,
        error: str,
        incident_id: uuid.UUID,
    ) -> DescriptionResult:
        logger.warning(
            "Work order description fell back to the template: prompt %s, incident %s, %s",
            self._prompt.version,
            incident_id,
            error,
        )
        call = LlmCall(
            model=model_name, prompt_version=self._prompt.version, outcome=outcome, error=error
        )
        return DescriptionResult(text=template.text, source=template.source, call=call)
