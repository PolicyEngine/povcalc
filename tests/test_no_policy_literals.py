"""Catch hand-entered policy values and track the literals still being migrated."""

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON_DIRECTORIES = ("povcalc", "scripts")
# A literal this close to any year's AK or HI ratio counts as a copy of it.
RATIO_TOLERANCE = 5e-4
PE_PARAMETERS = "povcalc/data/pe_parameters.json"
HIPM_BENCHMARKS = "povcalc/data/hipm_benchmarks.json"
PAPER = "paper/us-poverty-measurement.qmd"
APP = "web/src/App.jsx"
WIZARD = "web/src/components/Wizard.jsx"
MODULE = "<module>"

CENSUS_AGE = "Census OPM threshold cell."
REPORTING_AGE = "Poverty reporting age group."
MEDICAID = "PE-US has no national Medicaid income limit yet."
HIPM = "Package C4 will migrate HIPM policy inputs."
HIPM_PAPER = "Package C6 will rebuild the paper after the HIPM migration."
OVERLAY = "Package C2 will replace the Social Security age split."
FPL_MEDICAID = "fpl_138pct_medicaid"


class Literal(NamedTuple):
    file: str
    scope: str
    value: int | float | str
    source: str
    line: int


class ExceptionSite(NamedTuple):
    file: str
    scope: str
    value: int | float | str
    source_fragment: str
    reason: str
    count: int = 1

    def matches(self, literal: Literal) -> bool:
        return (self.file, self.scope, self.value) == literal[
            :3
        ] and self.source_fragment in literal.source


ALLOWLIST = [
    ExceptionSite(
        "povcalc/reference.py",
        "lookup_opm_thresholds",
        65,
        "elderly =",
        CENSUS_AGE,
    ),
    ExceptionSite(
        "povcalc/export.py",
        "generate_stata_do",
        65,
        "gen byte _eld_c",
        CENSUS_AGE,
    ),
    ExceptionSite(
        "web/src/engine/povEngine.js",
        "evaluateBundle",
        65,
        "const eld =",
        CENSUS_AGE,
    ),
    ExceptionSite(
        "povcalc/engine.py",
        "summarize_poverty_flags",
        65,
        "working =",
        REPORTING_AGE,
    ),
    ExceptionSite(
        "povcalc/engine.py",
        "summarize_poverty_flags",
        65,
        "older =",
        REPORTING_AGE,
    ),
    ExceptionSite(
        "povcalc/decompose.py", "_group_masks", 65, "age < 65", REPORTING_AGE
    ),
    ExceptionSite(
        "povcalc/decompose.py", "_group_masks", 65, "age >= 65", REPORTING_AGE
    ),
    ExceptionSite(
        "povcalc/export.py",
        "generate_stata_do",
        65,
        "& A_AGE >= 65",
        REPORTING_AGE,
    ),
    ExceptionSite(
        "povcalc/export.py",
        "generate_stata_do",
        65,
        'display "Older',
        REPORTING_AGE,
    ),
    ExceptionSite(
        "povcalc/export.py",
        "build_web_unit_bundle._agg_weights",
        65,
        '"w_work"',
        REPORTING_AGE,
    ),
    ExceptionSite(
        "povcalc/export.py",
        "build_web_unit_bundle._agg_weights",
        65,
        '"w_old"',
        REPORTING_AGE,
    ),
    ExceptionSite(
        "scripts/build_microcosm_bundles.py",
        "extract_year_bundle",
        65,
        '"w_work"',
        REPORTING_AGE,
    ),
    ExceptionSite(
        "scripts/build_microcosm_bundles.py",
        "extract_year_bundle",
        65,
        '"w_old"',
        REPORTING_AGE,
    ),
    *[
        ExceptionSite(
            file, component, value, label, "NAS other-needs option.", count=2
        )
        for file, component in ((APP, "App"), (WIZARD, "Wizard"))
        for value, label in ((1.15, "(NAS low)"), (1.25, "(NAS high)"))
    ],
    *[
        ExceptionSite(APP, "App", 65, fragment, REPORTING_AGE)
        for fragment in (
            'name: "Older adults (65+)"',
            'liveResult.older_adult_pct, "#d97706"',
            "liveResult.older_adult_pct, null",
            'value: "older_adult", label: "Older adults',
            '"Older adults (65+)", "older_adult_pct"',
            "2025 OPM (Older adults",
            "2025 SPM (Older adults",
        )
    ],
    *[
        ExceptionSite(
            PAPER,
            "External validation vs. published Census Bureau reports",
            65,
            fragment,
            REPORTING_AGE,
        )
        for fragment in ("| 2025 OPM (All / <18", "| 2025 SPM (All / <18")
    ],
]

KNOWN_FAILURES = [
    ExceptionSite(
        "povcalc/spec.py",
        FPL_MEDICAID,
        1.38,
        "threshold_multiplier=",
        MEDICAID,
    ),
    ExceptionSite(
        "povcalc/spec.py",
        FPL_MEDICAID,
        1.38,
        "FPL (ACA Medicaid Guideline)",
        MEDICAID,
    ),
    ExceptionSite(
        "scripts/build_pe_parameters.py",
        "build",
        1.38,
        "Medicaid 138% FPL",
        MEDICAID,
    ),
    ExceptionSite(APP, "App", 1.38, "138% (Medicaid)", MEDICAID, count=2),
    ExceptionSite(
        WIZARD, "Wizard", 1.38, "138% (Medicaid)", MEDICAID, count=2
    ),
    ExceptionSite(
        "povcalc/asec.py", MODULE, 21, "ACA_CHILD_AGE_LIMIT =", HIPM
    ),
    ExceptionSite(
        "povcalc/asec.py", MODULE, 3, "ACA_RATED_CHILDREN_CAP =", HIPM
    ),
    *[
        ExceptionSite(
            "povcalc/reference.py",
            "lookup_state_aca_silver_annual",
            value,
            fragment,
            HIPM,
        )
        for value, fragment in (
            (21, "age_ratio = np.where(ny,"),
            (0.412, "age_ratio = np.where(ny,"),
            (1.0, "age_ratio = np.where(ny,"),
            (1.0, "age_ratio = np.where(vt,"),
        )
    ],
    ExceptionSite(
        "scripts/build_microcosm_bundles.py",
        "extract_year_bundle._cap_3child",
        21,
        "is_aca_kid =",
        HIPM,
    ),
    ExceptionSite(
        "scripts/build_microcosm_bundles.py",
        "extract_year_bundle._cap_3child",
        3,
        "g_starts) >=",
        HIPM,
    ),
    *[
        ExceptionSite(
            "scripts/build_policyengine_overlays.py",
            "_write_pe_h5",
            62,
            fragment,
            OVERLAY,
        )
        for fragment in (
            'pp["A_AGE"].to_numpy() >=',
            'pp["A_AGE"].to_numpy() <',
        )
    ],
    ExceptionSite(APP, "App", 65, "CMS MA MOOP cap for", HIPM),
    ExceptionSite(
        APP, "App", 65, "for people under 65 without Medicare", HIPM, count=2
    ),
    ExceptionSite(WIZARD, MODULE, 65, "statutory CMS Medicare Part B+D", HIPM),
    ExceptionSite(
        WIZARD, "Wizard", 65, "statutory CMS Medicare Part B+D", HIPM
    ),
    *[
        ExceptionSite(
            PAPER,
            "Atomic specification (`PovertyMeasure`)",
            value,
            fragment,
            HIPM_PAPER,
        )
        for value, fragment in (
            (65, "beneficiary premium for people aged"),
            (65, "MOOP cap for people aged"),
            (0.412, "child-only factor or VT's full adult rate"),
        )
    ],
    ExceptionSite(
        PAPER, "Limitations and future work", 0.412, "New York's", HIPM_PAPER
    ),
    ExceptionSite(
        PAPER,
        "Limitations and future work",
        2512.8,
        "Part D base beneficiary premium",
        HIPM_PAPER,
    ),
    *[
        ExceptionSite(HIPM_BENCHMARKS, "years", key, key, HIPM)
        for key in (
            "aca_silver_40_monthly",
            "aca_oop_max_individual",
            "medicare_part_b_monthly",
            "medicare_part_d_base_monthly",
            "medicare_benchmark_annual",
            "medicare_ma_moop_cap_individual",
        )
    ],
    *[
        ExceptionSite(HIPM_BENCHMARKS, "schedules", key, key, HIPM)
        for key in (
            "state_aca_silver_40_monthly",
            "aca_age_curves_to_40",
            "community_rating_fips",
        )
    ],
]

# These ACA values also occur in fixtures, family-size rules, and array logic.
# Restrict their extra checks to the policy expressions pending package C4.
HIPM_PYTHON_EXPRESSIONS = {
    ("povcalc/asec.py", MODULE): (
        "ACA_CHILD_AGE_LIMIT =",
        "ACA_RATED_CHILDREN_CAP =",
    ),
    ("povcalc/reference.py", "lookup_state_aca_silver_annual"): (
        "age_ratio = np.where(ny,",
        "age_ratio = np.where(vt,",
    ),
    (
        "scripts/build_microcosm_bundles.py",
        "extract_year_bundle._cap_3child",
    ): (
        "is_aca_kid =",
        "g_starts) >=",
    ),
}

NUMBER = re.compile(
    r"(?<![\w.])(?P<number>"
    r"(?:\d{1,3}(?:,\d{3})+|\d[\d_]*)(?:\.[\d_]+)?|\.[\d_]+"
    r")(?P<exponent>[eE][+-]?[\d_]+)?(?!\w|\.\d)(?P<percent>\\?%)?"
)
JS_FUNCTION = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+(\w+)\s*\("
)
MD_HEADING = re.compile(r"^#{1,6}\s+(.+)")


@dataclass(frozen=True)
class DenyRule:
    """Deny exact PE values and anything near a PE-derived AK/HI ratio."""

    values: frozenset[int | float]
    ratios: tuple[float, ...]

    def __contains__(self, value: int | float) -> bool:
        return value in self.values or any(
            abs(value - ratio) < RATIO_TOLERANCE for ratio in self.ratios
        )

    def with_values(self, extra: set[int | float]) -> "DenyRule":
        return DenyRule(self.values | frozenset(extra), self.ratios)


def _read_source(file: str, root: Path = ROOT) -> str:
    path = root / file
    assert path.stat().st_size <= 1_000_000, f"Source file too large: {file}"
    return path.read_text(encoding="utf-8")


def _deny_rule() -> DenyRule:
    parameters = json.loads(_read_source(PE_PARAMETERS))
    return DenyRule(
        values=frozenset(
            {
                1.38,
                *(
                    value
                    for years in parameters["values"].values()
                    for value in years.values()
                ),
            }
        ),
        ratios=tuple(
            sorted(
                {
                    ratio
                    for regions in parameters["derived"][
                        "ak_hi_ratio_4p"
                    ].values()
                    for ratio in regions.values()
                }
            )
        ),
    )


def _numbers_in_text(source: str):
    for match in NUMBER.finditer(source):
        number = match["number"].replace(",", "")
        value = float(number + (match["exponent"] or ""))
        yield value / 100 if match["percent"] else value


class PythonLiterals(ast.NodeVisitor):
    def __init__(self, file: str, source: str, deny: DenyRule):
        self.file = file
        self.lines = source.splitlines()
        self.deny = deny
        self.scope: list[str] = []
        self.literals: list[Literal] = []

    def visit_FunctionDef(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Dict(self, node):
        if self.scope:
            self.generic_visit(node)
            return
        for key, value in zip(node.keys, node.values):
            if key is not None:
                self.visit(key)
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                self.scope.append(key.value)
                self.visit(value)
                self.scope.pop()
            else:
                self.visit(value)

    def visit_Expr(self, node):
        if isinstance(node.value, ast.Constant) and isinstance(
            node.value.value, str
        ):
            return
        self.generic_visit(node)

    def visit_Constant(self, node):
        scope = ".".join(self.scope) or MODULE
        line = self.lines[node.lineno - 1].strip()
        if type(node.value) in (int, float):
            hipm_expression = any(
                fragment in line
                for fragment in HIPM_PYTHON_EXPRESSIONS.get(
                    (self.file, scope), ()
                )
            )
            if node.value in self.deny or (
                hipm_expression and node.value in {1.0, 3, 21, 0.412}
            ):
                self.literals.append(
                    Literal(self.file, scope, node.value, line, node.lineno)
                )
        elif isinstance(node.value, str):
            for value in _numbers_in_text(node.value):
                if value in self.deny:
                    source = "\n".join(
                        self.lines[node.lineno - 1 : node.end_lineno]
                    ).strip()
                    self.literals.append(
                        Literal(self.file, scope, value, source, node.lineno)
                    )


def _text_literals(
    file: str, source: str, deny: DenyRule, heading: re.Pattern[str]
):
    scope = MODULE
    for line_number, line in enumerate(source.splitlines(), 1):
        match = heading.match(line)
        if match:
            scope = match[1]
        for value in _numbers_in_text(line):
            if value in deny:
                yield Literal(file, scope, value, line.strip(), line_number)
        if heading == JS_FUNCTION and line.rstrip() == "}":
            scope = MODULE


def _python_literals(file: str, source: str, deny: DenyRule) -> list[Literal]:
    visitor = PythonLiterals(file, source, deny)
    visitor.visit(ast.parse(source, filename=file))
    return visitor.literals


def _python_files(root: Path) -> list[str]:
    """List Python files under povcalc/ and scripts/ at any depth.

    The scan skips __pycache__ folders.
    """
    files = []
    for directory in PYTHON_DIRECTORIES:
        for path in sorted((root / directory).rglob("*.py")):
            relative = path.relative_to(root)
            if "__pycache__" not in relative.parts:
                files.append(relative.as_posix())
    return files


def _python_tree_literals(deny: DenyRule, root: Path = ROOT) -> list[Literal]:
    return [
        literal
        for file in _python_files(root)
        for literal in _python_literals(file, _read_source(file, root), deny)
    ]


def _hipm_schedules():
    if not (ROOT / HIPM_BENCHMARKS).is_file():
        return
    config = json.loads(_read_source(HIPM_BENCHMARKS))
    if config.get("generated_by") == "scripts/build_hipm_benchmarks.py":
        return
    year_fields = {
        key for year in config.get("years", {}).values() for key in year
    }
    for key in sorted(year_fields):
        yield Literal(HIPM_BENCHMARKS, "years", key, key, 0)
    for key in sorted(config.keys() - {"source", "notes", "years"}):
        yield Literal(HIPM_BENCHMARKS, "schedules", key, key, 0)


def _repository_literals() -> list[Literal]:
    deny = _deny_rule()
    literals = _python_tree_literals(deny)
    for extension in ("js", "jsx"):
        for path in sorted((ROOT / "web" / "src").rglob(f"*.{extension}")):
            file = path.relative_to(ROOT).as_posix()
            literals.extend(
                _text_literals(file, _read_source(file), deny, JS_FUNCTION)
            )
    paper_deny = deny.with_values({0.412, 2512.8})
    literals.extend(
        _text_literals(PAPER, _read_source(PAPER), paper_deny, MD_HEADING)
    )
    literals.extend(_hipm_schedules())
    return literals


def _problems(
    literals: list[Literal], sites: list[ExceptionSite]
) -> list[str]:
    """Report sites with the wrong match count and literals no site covers."""
    problems = []
    for site in sites:
        matches = [literal for literal in literals if site.matches(literal)]
        if len(matches) != site.count:
            problems.append(
                f"{site.file} ({site.scope}) {site.source_fragment!r}: "
                f"expected {site.count} occurrence(s) of {site.value}, "
                f"found {len(matches)}. {site.reason}"
            )
        literals = [
            literal for literal in literals if not site.matches(literal)
        ]
    for file, scope, value, source, line in literals:
        problems.append(f"{file}:{line} ({scope}): {value} in {source}")
    return problems


def test_no_hand_typed_policy_values():
    problems = _problems(_repository_literals(), ALLOWLIST + KNOWN_FAILURES)
    assert not problems, "\n".join(problems)


def test_python_scan_reaches_nested_files_and_skips_caches(tmp_path):
    source = "GROSS_LIMIT = 1.3\n"
    (tmp_path / "povcalc").mkdir()
    for directory in ("scripts/rules", "scripts/__pycache__"):
        (tmp_path / directory).mkdir(parents=True)
        (tmp_path / directory / "snap.py").write_text(source, encoding="utf-8")

    assert _python_tree_literals(_deny_rule(), tmp_path) == [
        Literal("scripts/rules/snap.py", MODULE, 1.3, "GROSS_LIMIT = 1.3", 1)
    ]


@pytest.mark.parametrize("copy", ["1.2502", "1.250199203187251", "1.1502"])
def test_scanners_flag_copies_of_ak_hi_ratios(copy):
    deny = _deny_rule()
    python = _python_literals(
        "scripts/rules/geo.py",
        f'AK_RATIO = {copy}\nNOTE = "Alaska uses {copy} times"\n',
        deny,
    )
    jsx = _text_literals(
        "web/src/components/Geo.jsx",
        f"export function Geo() {{\n  const akRatio = {copy};\n}}\n",
        deny,
        JS_FUNCTION,
    )
    paper = _text_literals(
        PAPER,
        f"Alaska thresholds rise by a factor of {copy}\n",
        deny,
        MD_HEADING,
    )
    value = float(copy)
    assert [literal.value for literal in python] == [value, value]
    assert [(literal.scope, literal.value) for literal in jsx] == [
        ("Geo", value)
    ]
    assert [literal.value for literal in paper] == [value]


@pytest.mark.parametrize("near_miss", ["1.249", "1.2508", "1.149", "1.26"])
def test_scanners_ignore_values_outside_the_ratio_tolerance(near_miss):
    deny = _deny_rule()
    source = f"FACTOR = {near_miss}\n"
    assert _python_literals("povcalc/engine.py", source, deny) == []
    assert list(_text_literals(APP, source, deny, JS_FUNCTION)) == []


def test_exception_site_matches_exactly_its_count():
    site = next(
        site
        for site in ALLOWLIST
        if (site.file, site.value, site.source_fragment)
        == (APP, 1.25, "(NAS high)")
    )
    deny = _deny_rule()

    def problems(*labels: str) -> list[str]:
        body = "".join(f'  label: "{label}",\n' for label in labels)
        source = f"function App() {{\n{body}}}\n"
        literals = list(_text_literals(APP, source, deny, JS_FUNCTION))
        return _problems(literals, [site])

    nas_high = "1.25 (NAS high)"
    assert problems(nas_high, nas_high) == []
    for labels in ((nas_high,), (nas_high,) * 3):
        assert problems(*labels) == [
            f"{APP} (App) '(NAS high)': expected 2 occurrence(s) of 1.25, "
            f"found {len(labels)}. NAS other-needs option."
        ]
    # Sites match by value, so a ratio copy on an allowlisted line still fails.
    assert problems(nas_high, nas_high, "1.2502 (NAS high)") == [
        f'{APP}:4 (App): 1.2502 in label: "1.2502 (NAS high)",'
    ]
