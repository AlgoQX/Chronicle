"""Isolation guarantee: the investigator can never reach the fault injectors."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
INVESTIGATOR = REPO_ROOT / "investigator"
FAULTS = "chronicle_platform.faults"


def _pop_faults() -> dict:
    saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == FAULTS or k.startswith(FAULTS + ".")}
    pkg = sys.modules.get("chronicle_platform")
    if pkg is not None and hasattr(pkg, "faults"):
        saved["__attr__"] = pkg.faults
        delattr(pkg, "faults")
    return saved


def _restore_faults(saved: dict) -> None:
    for k in [k for k in sys.modules if k == FAULTS or k.startswith(FAULTS + ".")]:
        del sys.modules[k]
    attr = saved.pop("__attr__", None)
    sys.modules.update(saved)
    pkg = sys.modules.get("chronicle_platform")
    if pkg is not None:
        if attr is not None:
            pkg.faults = attr
        elif hasattr(pkg, "faults") and FAULTS not in sys.modules:
            delattr(pkg, "faults")


@pytest.fixture()
def no_cached_faults():
    import investigator  # noqa: F401  (installs the import guard)
    saved = _pop_faults()
    try:
        yield
    finally:
        _restore_faults(saved)


def test_investigator_module_cannot_import_faults(no_cached_faults):
    with pytest.raises(ImportError, match="isolation"):
        exec("import chronicle_platform.faults", {"__name__": "investigator.fake"})
    assert FAULTS not in sys.modules


def test_investigator_module_cannot_from_import_faults(no_cached_faults):
    with pytest.raises(ImportError):
        exec("from chronicle_platform import faults", {"__name__": "investigator.tools.fake"})


def test_guard_only_applies_to_investigator(no_cached_faults):
    # control: the same import from the platform side works, so the refusal above is the guard
    ns = {"__name__": "bench.fake"}
    exec("import chronicle_platform.faults", ns)
    assert hasattr(ns["chronicle_platform"], "faults")


def _forbidden_assignment_strings(tree: ast.AST) -> set[int]:
    """ids of string constants inside the guard's own `_FORBIDDEN = (...)` list."""
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_FORBIDDEN" for t in node.targets):
            ids.update(id(c) for c in ast.walk(node.value) if isinstance(c, ast.Constant))
    return ids


def test_investigator_source_never_references_platform():
    files = sorted(INVESTIGATOR.rglob("*.py"))
    assert files, "no investigator sources found"
    problems = []
    for f in files:
        rel = f.relative_to(REPO_ROOT)
        tree = ast.parse(f.read_text(), filename=str(f))
        # the import guard in investigator/__init__.py has to name the forbidden module; nothing else may
        allowed = _forbidden_assignment_strings(tree) if f == INVESTIGATOR / "__init__.py" else set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name == "chronicle_platform" or a.name.startswith("chronicle_platform."):
                        problems.append(f"{rel}:{node.lineno} import {a.name}")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if node.module == "chronicle_platform" or node.module.startswith("chronicle_platform."):
                    problems.append(f"{rel}:{node.lineno} from {node.module} import ...")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in allowed:
                if FAULTS in node.value or node.value.startswith("chronicle_platform"):
                    problems.append(f"{rel}:{node.lineno} string {node.value!r}")
    assert not problems, "\n".join(problems)


def test_guard_lists_faults():
    import investigator
    assert FAULTS in investigator._FORBIDDEN
