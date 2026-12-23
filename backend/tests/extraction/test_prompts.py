import hashlib
import uuid
from pathlib import Path

import pytest

from app.domain.enums import DamageType, Severity, WaterDepth
from app.extraction import prompts
from app.extraction.inputs import ReportInput
from app.extraction.prompts import (
    PROMPT_SHA256,
    PromptHashMismatch,
    UnknownPromptVersion,
    load_prompt,
    render,
)
from app.extraction.schema import provider_json_schema

PROMPTS_DIR = Path(prompts.__file__).resolve().parent / "prompts"


def _input(
    *,
    text: str | None = "Tree down across Maple St",
    transcript: str | None = None,
    photo: bytes | None = None,
    photo_mime_type: str | None = None,
) -> ReportInput:
    return ReportInput(
        report_id=uuid.uuid4(),
        text=text,
        transcript=transcript,
        photo=photo,
        photo_mime_type=photo_mime_type,
    )


@pytest.mark.parametrize("version", sorted(PROMPT_SHA256))
def test_prompt_file_matches_registry(version: str) -> None:
    # Editing a prompt without bumping PROMPT_VERSION would serve stale cached answers.
    # Bump the version (new file) or, if the change is deliberate, update the hash.
    digest = hashlib.sha256((PROMPTS_DIR / f"{version}.md").read_bytes()).hexdigest()

    assert PROMPT_SHA256[version] == digest


def test_every_prompt_file_is_registered() -> None:
    assert {p.stem for p in PROMPTS_DIR.glob("*.md")} == set(PROMPT_SHA256)


def test_unknown_version_fails_naming_it() -> None:
    with pytest.raises(UnknownPromptVersion, match="v99"):
        load_prompt("v99")


def test_changed_file_fails_at_load(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PROMPT_SHA256, "v1", "0" * 64)

    with pytest.raises(PromptHashMismatch, match="v1"):
        load_prompt("v1")


def test_load_returns_version_and_text() -> None:
    prompt = load_prompt("v1")

    assert prompt.version == "v1"
    assert "fallen" in prompt.template.lower()


def test_every_enum_value_appears_in_the_rendered_prompt() -> None:
    request = render(load_prompt("v1"), _input())

    for value in [*DamageType, *Severity, *WaterDepth]:
        assert value.value in request.system, value


def test_no_placeholder_is_left_unrendered() -> None:
    request = render(load_prompt("v1"), _input())

    assert "$" not in request.system


def test_prompt_asks_for_low_confidence_on_non_damage() -> None:
    system = render(load_prompt("v1"), _input()).system.lower()

    assert "low confidence" in system


def test_prompt_says_people_in_danger_is_not_ranked() -> None:
    system = render(load_prompt("v1"), _input()).system.lower()

    assert "people_in_danger" in system
    assert "does not change" in system


def test_text_only_render() -> None:
    request = render(load_prompt("v1"), _input(text="Flooded underpass on Hopyard"))

    assert "Flooded underpass on Hopyard" in request.user
    assert request.photo is None
    assert request.photo_mime_type is None
    assert "no photo" in request.user.lower()


def test_photo_only_render() -> None:
    request = render(
        load_prompt("v1"), _input(text=None, photo=b"\xff\xd8jpeg", photo_mime_type="image/jpeg")
    )

    assert request.photo == b"\xff\xd8jpeg"
    assert request.photo_mime_type == "image/jpeg"
    assert "no text" in request.user.lower()


def test_transcript_is_included_when_present() -> None:
    request = render(load_prompt("v1"), _input(transcript="water up to the curb"))

    assert "water up to the curb" in request.user


def test_request_carries_the_provider_schema() -> None:
    assert render(load_prompt("v1"), _input()).response_schema == provider_json_schema()
