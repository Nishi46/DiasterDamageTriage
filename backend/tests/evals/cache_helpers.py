"""A recorded replay cache for a fixture dataset, written in tmp_path (never committed).

Every report of one group (by default its true incident) gets the same embedding, and
different groups get unrelated random unit vectors, so only same-incident reports can
pass the similarity check. A "no damage" label is recorded as a low-confidence answer,
so it is placed unclassified (D9).
"""

import zlib
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import Settings
from app.evals.dataset import DatasetReport
from app.evals.validate import report_content_hash
from app.extraction.replay_cache import CacheLine, cache_file_name
from tests.factories import default_raw_output
from tests.merge.helpers import unit_vector

RECORDED_AT = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
CONFIDENT = 0.9
NO_DAMAGE_CONFIDENCE = 0.2

Group = Callable[[DatasetReport], str]


def by_incident(report: DatasetReport) -> str:
    return report.label.true_incident_id


def recorded_output(report: DatasetReport) -> dict[str, Any]:
    damage = report.label.damage_type
    if damage is None:
        return default_raw_output(damage_type="fallen_tree", confidence=NO_DAMAGE_CONFIDENCE)
    return default_raw_output(damage_type=damage.value, confidence=CONFIDENT)


def cache_line(
    dataset_dir: Path, report: DatasetReport, settings: Settings, *, group: Group = by_incident
) -> CacheLine:
    return CacheLine.model_validate(
        {
            "content_hash": report_content_hash(dataset_dir, report),
            "model": settings.replay_model,
            "prompt_version": settings.prompt_version,
            "output": recorded_output(report),
            "embedding": unit_vector(zlib.crc32(group(report).encode())),
            "embedding_model": settings.embedding_model,
            "latency_ms": 900,
            "recorded_at": RECORDED_AT,
        }
    )


def write_cache(
    dataset_dir: Path,
    reports: list[DatasetReport],
    settings: Settings,
    *,
    leave_out: Collection[str] = (),
    group: Group = by_incident,
) -> Path:
    """Writes one line per distinct content hash, except the eval_ids in `leave_out`."""
    directory = settings.replay_cache_dir
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / cache_file_name(settings.replay_model, settings.prompt_version)
    lines: dict[str, str] = {}
    for report in reports:
        if report.eval_id in leave_out:
            continue
        line = cache_line(dataset_dir, report, settings, group=group)
        lines.setdefault(line.content_hash, line.model_dump_json())
    path.write_text("".join(f"{text}\n" for text in lines.values()), encoding="utf-8")
    return path
