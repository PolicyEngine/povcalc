"""UK literal guard: no UK policy or statistical value typed into code.

UK values (equivalence weights, median shares, lines, medians, targets,
budgets, method constants) live in ``povcalc/uk/data/*.json``. This test
builds its deny list from those files, so the guard holds no value itself,
then scans the numeric literals of ``povcalc/uk/**.py``,
``scripts/uk/**.py`` and ``web/src/uk/**`` browser code. A match fails
unless the allowlist below names the file, the value and a reason, as the
US guard (tests/test_no_policy_literals.py) does.

Numbers too common in code to tell apart from a policy value (0, 1, 2, a
half, ten, a hundred, ...) are not denied; they are listed in
``GENERIC`` with the reason. Runs offline on bare Python.
"""

from __future__ import annotations

import ast
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "povcalc" / "uk" / "data"
PYTHON_DIRS = ("povcalc/uk", "scripts/uk")
WEB_DIR = "web/src/uk"
WEB_SUFFIXES = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")

# Integers and fractions that are everyday code (indexing, halving, unit
# conversions, percent scaling, ages used as small counts, array sizes).
# They collide with some UK values (a 50% line, the age-14 split, the
# per-capita weight 1), so the guard cannot tell them apart by value.
GENERIC = frozenset(
    {
        0,
        1,
        2,
        3,
        4,
        5,
        6,
        7,
        8,
        9,
        10,
        12,
        14,
        16,
        20,
        24,
        30,
        50,
        60,
        100,
        1000,
        0.5,
        0.25,
        0.75,
        0.1,
        0.2,
        1.0,
        2.0,
    }
)
# (relative path, value, reason)
FIXTURE = "scripts/uk/make_uk_fixture.py"
SYNTHETIC = (
    "Synthetic fixture draw parameter or deliberately fake reference value "
    "(Amendment A2.2); equal to a UK value by coincidence."
)
UI_STEP = "Number-field step and minimum in the controls, not a policy value."
ALLOWLIST: list[tuple[str, float, str]] = [
    (FIXTURE, 0.07, SYNTHETIC),
    ("povcalc/uk/spec.py", 40, "Character limit when quoting a bad value."),
    (FIXTURE, 0.05, SYNTHETIC),
    (FIXTURE, 0.08, SYNTHETIC),
    (FIXTURE, 0.18, SYNTHETIC),
    (FIXTURE, 67, SYNTHETIC),
    (FIXTURE, 230, SYNTHETIC),
    ("web/src/uk/components/UkControls.jsx", 0.05, UI_STEP),
]

REL_TOL = 1e-9


def _numbers(obj):
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _numbers(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _numbers(v)


def _json(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def deny_values() -> set[float]:
    """Distinctive UK values, read from the reference data."""
    values: set[float] = set()
    pe = _json("pe_uk_parameters.json")
    for path, series in pe["values"].items():
        if path.startswith("household."):
            values.update(series.values())
    values.add(pe["constants"]["weeks_in_year"]["value"])
    methods = _json("methods.json")["methods"]
    for entry in methods.values():
        if isinstance(entry.get("value"), (int, float)):
            values.add(entry["value"])
    for scale in _json("equivalence_scales.json")["scales"].values():
        values.update(_numbers(scale.get("any", {})))
        if "exponent" in scale:
            values.add(scale["exponent"])
    lines = _json("hbai_medians_and_lines.json")
    for variant in lines["published_median_week"].values():
        for v in variant.values():
            values.update({v, round(v, 2), round(v)})
    for anchor in lines["absolute_line_week"].values():
        for variant in anchor.values():
            values.update(round(v, 2) for v in variant.values())
    for key in ("cpa2010", "scotland2017"):
        statutory = _json("statutory_targets.json")[key]
        for k, v in statutory.items():
            if k in ("targets",):
                for t in v.values():
                    values.update(
                        x
                        for kk, x in t.items()
                        if kk not in ("year", "row", "column")
                        and isinstance(x, float)
                    )
            elif isinstance(v, dict):
                for kk in ("line_median_share", "target_share"):
                    if isinstance(v.get(kk), float):
                        values.add(v[kk])
    for name, key in (
        ("mis_budgets.json", "budgets"),
        ("destitution_thresholds.json", "thresholds"),
    ):
        for table in _json(name)[key].values():
            values.update(e["value"] for e in table.values())
    shares = {v for v in values if isinstance(v, float) and 0 < v < 1}
    values.update(round(v * 100, 6) for v in shares)
    return {
        float(v)
        for v in values
        if not any(math.isclose(v, g, rel_tol=REL_TOL) for g in GENERIC)
    }


def _python_literals(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(
            node,
            (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef),
        ):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool)
            and id(node) not in docstrings
        ):
            yield node.lineno, float(node.value)


_JS_TOKEN = re.compile(
    r"""
    (?P<comment>//[^\n]*|/\*.*?\*/)
  | (?P<string>'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*")
  | (?P<template>`(?:\\.|[^`\\])*`)
  | (?P<number>(?<![\w.$])(?:\d[\d_]*\.?\d*(?:[eE][+-]?\d+)?|\.\d+)(?![\w$]))
    """,
    re.S | re.X,
)


def _js_literals(path: Path):
    """Numeric literals outside comments and string literals; numbers in
    ``${...}`` template expressions are scanned too."""
    text = path.read_text(encoding="utf-8")
    for m in _JS_TOKEN.finditer(text):
        if m.group("number"):
            yield (
                text.count("\n", 0, m.start()) + 1,
                float(m.group("number").replace("_", "")),
            )
        elif m.group("template"):
            body = m.group("template")
            base = text.count("\n", 0, m.start()) + 1
            for expr in re.finditer(r"\$\{([^}]*)\}", body):
                for n in re.finditer(
                    r"(?<![\w.$])(\d+\.?\d*|\.\d+)(?![\w$])", expr.group(1)
                ):
                    line = base + body.count("\n", 0, expr.start())
                    yield line, float(n.group(1))


def _files():
    for d in PYTHON_DIRS:
        for path in sorted((ROOT / d).rglob("*.py")):
            yield path, _python_literals
    for path in sorted((ROOT / WEB_DIR).rglob("*")):
        if path.suffix in WEB_SUFFIXES and path.is_file():
            if ".test." in path.name:
                continue
            yield path, _js_literals


def _allowed(rel: str, value: float) -> bool:
    return any(
        rel == f and math.isclose(value, v, rel_tol=REL_TOL)
        for f, v, _ in ALLOWLIST
    )


def find_violations() -> list[str]:
    deny = deny_values()
    out = []
    for path, reader in _files():
        rel = path.relative_to(ROOT).as_posix()
        for line, value in reader(path):
            if any(math.isclose(value, d, rel_tol=REL_TOL) for d in deny):
                if not _allowed(rel, value):
                    out.append(f"{rel}:{line}: {value:g}")
    return out


def test_deny_list_is_built_from_the_data():
    deny = deny_values()
    methods = _json("methods.json")["methods"]
    assert float(methods["smc_median_share"]["value"]) in deny
    assert float(methods["weeks_per_year"]["value"]) in deny
    assert len(deny) > 50


def test_no_uk_policy_literals_in_code():
    violations = find_violations()
    assert not violations, (
        "UK policy or statistical values typed into code; read them from "
        "povcalc/uk/data (Python) or data/uk/reference.json (browser), or "
        "allowlist with a reason:\n" + "\n".join(violations)
    )


def test_allowlist_entries_are_used_and_explained():
    deny = deny_values()
    for rel, value, reason in ALLOWLIST:
        assert reason.strip(), rel
        assert (ROOT / rel).exists(), rel
        assert any(math.isclose(value, d, rel_tol=REL_TOL) for d in deny)
