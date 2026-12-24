"""ReplayCache: the committed JSONL extractions that replay mode reads (contracts R5)."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.domain.content_hash import content_hash
from app.extraction.providers.base import EMBEDDING_DIMENSIONS
from app.extraction.replay_cache import (
    CacheLine,
    ReplayCache,
    ReplayCacheInvalid,
    ReplayCacheMissing,
    UnsafeModelName,
    cache_file_name,
)
from tests.extraction.fakes import deterministic_vector

MODEL = "gemini-recorded"
PROMPT = "v1"
EMBEDDING_MODEL = "gemini-embedding-001"
HASH_A = content_hash("Oak down across Main St", None, None)
HASH_B = content_hash("Water over the road at the underpass", None, None)


def output(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "damage_type": "fallen_tree",
        "severity": "high",
        "hazards": {
            "road_blocked": True,
            "live_wire": False,
            "structure_hit": False,
            "vehicle_involved": False,
            "water_depth": "none",
        },
        "summary": "A large oak is down across Main St.",
        "location_hint": "Main St",
        "people_in_danger": False,
        "confidence": 0.9,
    }
    data.update(overrides)
    return data


def line(content: str = HASH_A, **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "content_hash": content,
        "model": MODEL,
        "prompt_version": PROMPT,
        "output": output(),
        "embedding": deterministic_vector(content),
        "embedding_model": EMBEDDING_MODEL,
        "latency_ms": 812,
        "recorded_at": "2026-12-20T10:00:00Z",
    }
    data.update(overrides)
    return data


def write(directory: Path, name: str, *lines: dict[str, Any] | str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    text = "".join((item if isinstance(item, str) else json.dumps(item)) + "\n" for item in lines)
    path.write_text(text, encoding="utf-8")
    return path


def load(directory: Path, **overrides: str) -> ReplayCache:
    args = {"prompt_version": PROMPT, "model": MODEL, "embedding_model": EMBEDDING_MODEL}
    args.update(overrides)
    return ReplayCache.load(directory, **args)


def test_a_recorded_hash_is_a_hit_and_another_is_a_miss(tmp_path: Path) -> None:
    write(tmp_path, f"extractions-{MODEL}-{PROMPT}.jsonl", line(HASH_A))

    cache = load(tmp_path)

    hit = cache.lookup(HASH_A)
    assert isinstance(hit, CacheLine)
    assert hit.output.damage_type == "fallen_tree"
    assert hit.model == MODEL
    assert hit.latency_ms == 812
    assert hit.embedding == deterministic_vector(HASH_A)
    assert cache.lookup(HASH_B) is None
    assert len(cache) == 1


def test_lines_for_another_model_prompt_or_embedding_model_are_ignored(tmp_path: Path) -> None:
    write(
        tmp_path,
        f"extractions-{MODEL}-{PROMPT}.jsonl",
        line(HASH_A, model="gemini-other"),
        line(HASH_B, embedding_model="ollama/nomic-embed-text"),
        line(HASH_B, prompt_version="v2"),
    )
    write(tmp_path, f"extractions-{MODEL}-v2.jsonl", line(HASH_A, prompt_version="v2"))

    cache = load(tmp_path)

    assert cache.lookup(HASH_A) is None
    assert cache.lookup(HASH_B) is None
    assert len(cache) == 0


def test_every_matching_file_is_read(tmp_path: Path) -> None:
    write(tmp_path, f"extractions-{MODEL}-{PROMPT}.jsonl", line(HASH_A))
    write(tmp_path, f"extractions-renamed-{PROMPT}.jsonl", line(HASH_B))
    write(tmp_path, f"failures-{MODEL}-{PROMPT}.jsonl", '{"not": "a cache line"}')

    cache = load(tmp_path)

    assert cache.lookup(HASH_A) is not None
    assert cache.lookup(HASH_B) is not None


def test_blank_lines_are_skipped(tmp_path: Path) -> None:
    write(tmp_path, f"extractions-{MODEL}-{PROMPT}.jsonl", line(HASH_A), "", "   ")
    assert len(load(tmp_path)) == 1


@pytest.mark.parametrize(
    "bad",
    [
        "{not json",
        json.dumps(line(HASH_B, output=output(damage_type="volcano"))),
        json.dumps(line(HASH_B, unexpected="field")),
        json.dumps(line("not-a-hash")),
        json.dumps({k: v for k, v in line(HASH_B).items() if k != "embedding"}),
    ],
)
def test_a_malformed_line_fails_naming_its_file_and_line(tmp_path: Path, bad: str) -> None:
    path = write(tmp_path, f"extractions-{MODEL}-{PROMPT}.jsonl", line(HASH_A), bad)

    with pytest.raises(ReplayCacheInvalid, match=f"{path.name}:2"):
        load(tmp_path)


def test_a_767_long_embedding_is_rejected(tmp_path: Path) -> None:
    short = deterministic_vector(HASH_A)[: EMBEDDING_DIMENSIONS - 1]
    write(tmp_path, f"extractions-{MODEL}-{PROMPT}.jsonl", line(HASH_A, embedding=short))

    with pytest.raises(ReplayCacheInvalid, match=":1"):
        load(tmp_path)


def test_a_conflicting_duplicate_fails(tmp_path: Path) -> None:
    write(
        tmp_path,
        f"extractions-{MODEL}-{PROMPT}.jsonl",
        line(HASH_A),
        line(HASH_A, output=output(severity="low")),
    )

    with pytest.raises(ReplayCacheInvalid, match=HASH_A):
        load(tmp_path)


def test_an_identical_duplicate_is_tolerated(tmp_path: Path) -> None:
    write(
        tmp_path,
        f"extractions-{MODEL}-{PROMPT}.jsonl",
        line(HASH_A),
        line(HASH_A, recorded_at="2026-12-21T09:00:00Z", latency_ms=900),
    )

    cache = load(tmp_path)

    assert len(cache) == 1
    hit = cache.lookup(HASH_A)
    assert hit is not None
    assert hit.latency_ms == 812  # the first line wins


def test_a_missing_directory_raises_replay_cache_missing(tmp_path: Path) -> None:
    with pytest.raises(ReplayCacheMissing, match="REPLAY_CACHE_DIR"):
        load(tmp_path / "nowhere")


def test_a_file_in_place_of_the_directory_raises_replay_cache_missing(tmp_path: Path) -> None:
    file = tmp_path / "cache"
    file.write_text("", encoding="utf-8")
    with pytest.raises(ReplayCacheMissing):
        load(file)


def test_an_empty_directory_is_an_empty_cache(tmp_path: Path) -> None:
    assert len(load(tmp_path)) == 0


def test_a_cache_line_round_trips_through_json(tmp_path: Path) -> None:
    original = CacheLine.model_validate(line(HASH_A))
    write(tmp_path, f"extractions-{MODEL}-{PROMPT}.jsonl", original.model_dump_json())

    assert load(tmp_path).lookup(HASH_A) == original


def test_a_torn_last_line_still_fails_a_replay_load(tmp_path: Path) -> None:
    # A recording killed mid-write leaves a partial final line. Only the recorder repairs
    # that; replay stays strict so a half-written cache never turns into silent misses.
    path = write(tmp_path, f"extractions-{MODEL}-{PROMPT}.jsonl", line(HASH_A))
    torn = json.dumps(line(HASH_B))
    with path.open("a", encoding="utf-8") as handle:
        handle.write(torn[: len(torn) // 2])

    with pytest.raises(ReplayCacheInvalid, match=f"{path.name}:2"):
        load(tmp_path)


def test_cache_file_name_takes_a_plain_model_name() -> None:
    assert cache_file_name("gemini-2.5-flash_lite", PROMPT) == (
        f"extractions-gemini-2.5-flash_lite-{PROMPT}.jsonl"
    )


@pytest.mark.parametrize(
    "model", ["", ".", "..", "../escape", "a/b", "a\\b", "has space", "star*", "nul\x00"]
)
def test_cache_file_name_refuses_a_model_name_that_could_leave_the_folder(model: str) -> None:
    with pytest.raises(UnsafeModelName, match="model name"):
        cache_file_name(model, PROMPT)


@pytest.mark.parametrize("prompt_version", ["", ".", "..", "../escape", "a/b", "has space"])
def test_cache_file_name_refuses_a_prompt_version_that_could_leave_the_folder(
    prompt_version: str,
) -> None:
    with pytest.raises(UnsafeModelName, match="prompt version"):
        cache_file_name("gemini-model", prompt_version)
