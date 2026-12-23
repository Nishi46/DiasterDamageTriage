"""Prompt files, pinned by hash, and rendering a report into a model request.

A prompt's text is part of the replay-cache key through PROMPT_VERSION. Editing a file
without bumping the version would silently serve answers produced by the old text, so
each file's SHA-256 is registered here and checked at load (and by a test).
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from string import Template

from app.domain.enums import DamageType, Severity, WaterDepth
from app.extraction.inputs import ReportInput
from app.extraction.providers.base import ModelRequest
from app.extraction.schema import provider_json_schema

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

PROMPT_SHA256: dict[str, str] = {
    "v1": "e019ca008764bdf188cf388a6f30d26308e907a79f3478e49da18ab09786cb64",
}


class UnknownPromptVersion(ValueError):
    pass


class PromptHashMismatch(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Prompt:
    version: str
    template: str


def load_prompt(version: str) -> Prompt:
    expected = PROMPT_SHA256.get(version)
    if expected is None:
        raise UnknownPromptVersion(
            f"PROMPT_VERSION={version!r} has no prompt file; known versions: "
            f"{', '.join(sorted(PROMPT_SHA256))}"
        )
    data = (PROMPTS_DIR / f"{version}.md").read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise PromptHashMismatch(
            f"prompts/{version}.md changed but its registered hash didn't. Bump PROMPT_VERSION "
            "with a new file, or update PROMPT_SHA256 if the change is deliberate."
        )
    return Prompt(version=version, template=data.decode("utf-8"))


def _values(enum_values: list[str]) -> str:
    return ", ".join(f"`{value}`" for value in enum_values)


def render(prompt: Prompt, report: ReportInput) -> ModelRequest:
    system = Template(prompt.template).substitute(
        damage_types=_values([t.value for t in DamageType]),
        severities=_values([s.value for s in Severity]),
        water_depths=_values([d.value for d in WaterDepth]),
    )
    parts = [
        f"Report text: {report.text.strip()}"
        if report.text and report.text.strip()
        else "Report text: (no text)",
    ]
    if report.transcript:
        parts.append(f"Voice note transcript: {report.transcript.strip()}")
    parts.append("A photo is attached." if report.photo is not None else "No photo was sent.")
    return ModelRequest(
        system=system,
        user="\n".join(parts),
        response_schema=provider_json_schema(),
        photo=report.photo,
        photo_mime_type=report.photo_mime_type if report.photo is not None else None,
    )
