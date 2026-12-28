"""Layering guards: the domain stays free of the database, and the
`report_effective_locations` view stub is defined once (review Q6, Q7)."""

import ast
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parent.parent / "app"
DOMAIN_MODULES = sorted((APP_DIR / "domain").glob("*.py"))
DATABASE_PACKAGES = ("sqlalchemy", "geoalchemy2", "psycopg", "app.models", "app.repositories")


def _imported_modules(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            modules.add(node.module)
    return modules


def _is_database_module(module: str) -> bool:
    return any(module == p or module.startswith(f"{p}.") for p in DATABASE_PACKAGES)


@pytest.mark.parametrize("path", DOMAIN_MODULES, ids=lambda p: p.name)
def test_domain_module_does_not_import_the_database(path: Path) -> None:
    offending = {m for m in _imported_modules(path) if _is_database_module(m)}
    assert offending == set()


def test_the_effective_locations_view_is_declared_once() -> None:
    declaring = sorted(
        path.relative_to(APP_DIR).as_posix()
        for path in APP_DIR.rglob("*.py")
        if '"report_effective_locations"' in path.read_text()
    )
    assert declaring == ["repositories/shared_sql.py"]


# The scoring modules are pure; only the commands (composition roots) touch the database.
PRIORITY_COMMANDS = frozenset({"recompute.py", "explain.py"})
PURE_PRIORITY_MODULES = sorted(
    p for p in (APP_DIR / "priority").glob("*.py") if p.name not in PRIORITY_COMMANDS
)


@pytest.mark.parametrize("path", PURE_PRIORITY_MODULES, ids=lambda p: p.name)
def test_priority_scoring_does_not_import_the_database(path: Path) -> None:
    offending = {
        m
        for m in _imported_modules(path)
        if _is_database_module(m) or m in {"app.config", "app.db.session"}
    }
    assert offending == set()


# Feature 9: the eval (and later storm) modules that reach no database. Only the composition
# roots (`__main__`, `record`, `run`, `harness`, `tune`) and the repositories they call do.
EVALS_DIR = APP_DIR / "evals"
PURE_EVAL_MODULES = [
    EVALS_DIR / name
    for name in (
        "dataset.py",
        "metrics.py",
        "results.py",
        "photos.py",
        "validate.py",
        "sheet.py",
        "readme.py",  # Feature 11: the README results table
        "report.py",  # reads the results files, never a database
    )
]
# The storm's pure modules: the plan generator, the checks and the result types they share.
PURE_STORM_MODULES = [APP_DIR / "storm" / name for name in ("generate.py", "checks.py", "types.py")]
EVAL_FORBIDDEN = (*DATABASE_PACKAGES, "app.db")


@pytest.mark.parametrize(
    "path", PURE_EVAL_MODULES + PURE_STORM_MODULES, ids=lambda p: p.relative_to(APP_DIR).as_posix()
)
def test_pure_eval_modules_do_not_import_the_database(path: Path) -> None:
    offending = {
        m
        for m in _imported_modules(path)
        if any(m == p or m.startswith(f"{p}.") for p in EVAL_FORBIDDEN)
    }
    assert offending == set()


# Feature 8: everything in app/work_orders/ is pure (rules, builders, staleness, the
# description writer); the manager reads rows and owns the transactions.
PURE_WORK_ORDER_MODULES = sorted((APP_DIR / "work_orders").glob("*.py"))


@pytest.mark.parametrize("path", PURE_WORK_ORDER_MODULES, ids=lambda p: p.name)
def test_work_order_modules_do_not_import_the_database(path: Path) -> None:
    offending = {
        m
        for m in _imported_modules(path)
        if any(m == p or m.startswith(f"{p}.") for p in (*EVAL_FORBIDDEN, "app.config"))
    }
    assert offending == set()


def test_there_are_pure_work_order_modules() -> None:
    names = {p.name for p in PURE_WORK_ORDER_MODULES}
    assert {"build.py", "stale.py", "rules.py", "description.py"} <= names
