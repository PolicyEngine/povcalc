"""Catch hand-entered policy values and track the literals still being migrated."""

import ast
import json
import re
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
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
    ExceptionSite(
        "povcalc/asec.py", "assemble_asec_microdata", 65, "is_medicare =", HIPM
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
        "extract_year_bundle",
        65,
        "else (p_age",
        HIPM,
    ),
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


def _read_source(file: str) -> str:
    path = ROOT / file
    assert path.stat().st_size <= 1_000_000, f"Source file too large: {file}"
    return path.read_text(encoding="utf-8")


def _deny_set() -> set[int | float]:
    parameters = json.loads(_read_source(PE_PARAMETERS))
    return {
        1.38,
        *(
            value
            for years in parameters["values"].values()
            for value in years.values()
        ),
        *(
            round(ratio, 2)
            for regions in parameters["derived"]["ak_hi_ratio_4p"].values()
            for ratio in regions.values()
        ),
    }


def _numbers_in_text(source: str):
    for match in NUMBER.finditer(source):
        number = match["number"].replace(",", "")
        value = float(number + (match["exponent"] or ""))
        yield value / 100 if match["percent"] else value


class PythonLiterals(ast.NodeVisitor):
    def __init__(self, file: str, source: str, deny: set[int | float]):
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
    file: str, deny: set[int | float], heading: re.Pattern[str]
):
    scope = MODULE
    for line_number, line in enumerate(_read_source(file).splitlines(), 1):
        match = heading.match(line)
        if match:
            scope = match[1]
        for value in _numbers_in_text(line):
            if value in deny:
                yield Literal(file, scope, value, line.strip(), line_number)
        if heading == JS_FUNCTION and line.rstrip() == "}":
            scope = MODULE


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


def test_no_hand_typed_policy_values():
    deny = _deny_set()
    literals = []
    for directory in ("povcalc", "scripts"):
        for path in sorted((ROOT / directory).glob("*.py")):
            file = path.relative_to(ROOT).as_posix()
            source = _read_source(file)
            visitor = PythonLiterals(file, source, deny)
            visitor.visit(ast.parse(source, filename=file))
            literals.extend(visitor.literals)
    for extension in ("js", "jsx"):
        for path in sorted((ROOT / "web" / "src").rglob(f"*.{extension}")):
            literals.extend(
                _text_literals(
                    path.relative_to(ROOT).as_posix(), deny, JS_FUNCTION
                )
            )
    literals.extend(_text_literals(PAPER, deny | {0.412, 2512.8}, MD_HEADING))
    literals.extend(_hipm_schedules())

    problems = []
    for site in ALLOWLIST + KNOWN_FAILURES:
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

    assert not problems, "\n".join(problems)
