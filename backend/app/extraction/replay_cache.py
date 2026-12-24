"""The committed JSONL replay cache (contracts R5): recorded model answers, keyed by content.

`evals record` (Feature 9) is the only writer: one `CacheLine` per line in
`<REPLAY_CACHE_DIR>/extractions-<model>-<prompt_version>.jsonl`. Replay mode reads them
after the database: `ReplayCache.load` keeps the lines for one prompt version, recorded
model and embedding model, and `lookup(content_hash)` finds one. Live mode never reads
them, so recording always gets fresh answers.

Every line in a matching file is validated, whichever model it is for, so a broken file
fails at startup (naming `file:line`) instead of turning into cache misses mid-run. That
includes a torn last line from a recording killed mid-write: only the recorder repairs one
(it cuts the line and records that report again); replay never guesses.
"""

import glob
import re
from pathlib import Path
from typing import Annotated, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from pydantic import ValidationError as PydanticValidationError

from app.extraction.providers.base import EMBEDDING_DIMENSIONS
from app.extraction.schema import ExtractionOutput

CACHE_FILE_PREFIX = "extractions-"
CACHE_FILE_SUFFIX = ".jsonl"
# The model name becomes part of a file name in REPLAY_CACHE_DIR.
_SAFE_MODEL_NAME = re.compile(r"[A-Za-z0-9._-]+")

ContentHash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
NonEmpty = Annotated[str, StringConstraints(min_length=1)]


class CacheLine(BaseModel):
    """One recorded success. `output` is the row's `raw_output`; `latency_ms` the model's."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    content_hash: ContentHash
    model: NonEmpty
    prompt_version: NonEmpty
    output: ExtractionOutput
    embedding: Annotated[
        list[float], Field(min_length=EMBEDDING_DIMENSIONS, max_length=EMBEDDING_DIMENSIONS)
    ]
    embedding_model: NonEmpty
    latency_ms: Annotated[int, Field(ge=0)] | None
    recorded_at: AwareDatetime

    def same_answer(self, other: "CacheLine") -> bool:
        """Two recordings agree when the answer and the vector do; timings may differ."""
        return self.output == other.output and self.embedding == other.embedding


class ReplayCacheError(ValueError):
    """The replay cache can't be used as configured."""


class ReplayCacheMissing(ReplayCacheError):
    """REPLAY_CACHE_DIR doesn't exist (or isn't a directory)."""


class ReplayCacheInvalid(ReplayCacheError):
    """A line that isn't a valid `CacheLine`, or two lines that disagree."""


class UnsafeModelName(ReplayCacheError):
    """A model name that can't be put in a file name safely."""


def _check_file_name_part(value: str, what: str) -> str:
    """Refuse a value that could point a cache or failures file outside its folder."""
    if not _SAFE_MODEL_NAME.fullmatch(value) or value in {".", ".."}:
        raise UnsafeModelName(
            f"The {what} {value!r} can't be used in a cache file name: use only letters, "
            "digits, '.', '_' and '-'."
        )
    return value


def check_model_name(model: str) -> str:
    return _check_file_name_part(model, "model name")


def check_prompt_version(prompt_version: str) -> str:
    return _check_file_name_part(prompt_version, "prompt version")


def cache_file_name(model: str, prompt_version: str) -> str:
    return (
        f"{CACHE_FILE_PREFIX}{check_model_name(model)}-"
        f"{check_prompt_version(prompt_version)}{CACHE_FILE_SUFFIX}"
    )


class ReplayCache:
    def __init__(self, lines: dict[str, CacheLine]) -> None:
        self._lines = dict(lines)

    @classmethod
    def load(
        cls, directory: Path, *, prompt_version: str, model: str, embedding_model: str
    ) -> Self:
        if not directory.is_dir():
            raise ReplayCacheMissing(
                f"REPLAY_CACHE_DIR {str(directory)!r} is not a directory. Point it at the "
                "recorded cache (evals/cache), or run `evals record` first."
            )
        pattern = f"{CACHE_FILE_PREFIX}*-{glob.escape(prompt_version)}{CACHE_FILE_SUFFIX}"
        lines: dict[str, CacheLine] = {}
        for path in sorted(directory.glob(pattern)):
            for line in _read(path):
                if (
                    line.prompt_version != prompt_version
                    or line.model != model
                    or line.embedding_model != embedding_model
                ):
                    continue
                kept = lines.setdefault(line.content_hash, line)
                if not kept.same_answer(line):
                    raise ReplayCacheInvalid(
                        f"Two recorded answers disagree for content_hash {line.content_hash} "
                        f"(model {model}, prompt {prompt_version}); the second is in "
                        f"{path.name}. Keep one of them."
                    )
        return cls(lines)

    def lookup(self, content_hash: str) -> CacheLine | None:
        return self._lines.get(content_hash)

    def __len__(self) -> int:
        return len(self._lines)


def _read(path: Path) -> list[CacheLine]:
    lines: list[CacheLine] = []
    with path.open(encoding="utf-8") as handle:
        for number, raw in enumerate(handle, start=1):
            if not raw.strip():
                continue
            try:
                lines.append(CacheLine.model_validate_json(raw))
            except PydanticValidationError as err:
                problems = "; ".join(
                    f"{'.'.join(str(part) for part in e['loc']) or 'line'}: {e['msg']}"
                    for e in err.errors(include_url=False)[:3]
                )
                raise ReplayCacheInvalid(f"{path.name}:{number}: {problems}") from None
    return lines
