"""A fixture dataset, its recorded cache and runner settings for the storm runner tests."""

import os
from pathlib import Path
from typing import Any

from app.config import Settings
from app.evals.results import GitState
from tests.evals.cache_helpers import write_cache
from tests.evals.helpers import BuiltDataset, build_dataset

GIT = GitState(sha="abcdef0123456789abcdef0123456789abcdef01", dirty=False)
# Only what a child needs to find the venv's python and its packages, plus the proxy settings,
# so CI's dead proxy (.github/workflows/ci.yml) also blocks model hosts in the children.
PROXY_ENV_KEYS = frozenset(
    {"HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy"}
)
PARENT_ENV_KEYS = frozenset({"PATH", "HOME", "VIRTUAL_ENV"}) | PROXY_ENV_KEYS


def storm_dataset(root: Path) -> BuiltDataset:
    """The eval fixture dataset with distinct texts, so every item has its own content hash
    (one removed cache line then misses for one content only)."""
    built = build_dataset(root)
    built.rewrite(
        reports=[
            r if r.text is None else r.model_copy(update={"text": f"{r.text} ({r.eval_id})"})
            for r in built.reports
        ]
    )
    return built


def storm_settings(tmp_path: Path, **overrides: Any) -> Settings:
    fields: dict[str, Any] = {
        "replay_cache_dir": tmp_path / "cache",
        "evals_dir": tmp_path / "evals",
        "intake_passcode": None,
    }
    fields.update(overrides)
    return Settings(_env_file=None, **fields)


def recorded(tmp_path: Path, **overrides: Any) -> tuple[BuiltDataset, Settings]:
    dataset = storm_dataset(tmp_path / "dataset")
    settings = storm_settings(tmp_path, **overrides)
    write_cache(dataset.root, dataset.reports, settings)
    return dataset, settings


def parent_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k in PARENT_ENV_KEYS}
