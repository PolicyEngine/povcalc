"""Catch hand-entered policy values and track the literals still being migrated."""

import ast
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON_DIRECTORIES = ("povcalc", "scripts")
WEB_CODE_EXTENSIONS = ("js", "jsx", "mjs", "cjs", "ts", "tsx")
# A literal this close to any year's AK or HI ratio counts as a copy of it.
RATIO_TOLERANCE = 5e-4
# PE stores income limits as multiples of the guideline, all below this.
MULTIPLIER_CEILING = 10
# Deny the HHS guideline for every unit size up to this one.
LARGEST_GUIDELINE_UNIT = 10
FIRST_PERSON = "gov.hhs.fpg.first_person."
ADDITIONAL_PERSON = "gov.hhs.fpg.additional_person."
PE_GENERATOR = "scripts/build_pe_parameters.py"
DATA_DIRECTORY = "povcalc/data"
PE_PARAMETERS = "povcalc/data/pe_parameters.json"
HIPM_BENCHMARKS = "povcalc/data/hipm_benchmarks.json"
METHODS = "povcalc/data/methods.json"
# Statistical method choices reviewed as such; a new key needs the same
# review, so that a policy value cannot hide among them.
METHOD_KEYS = {
    "ce_other_needs_multiplier",
    "ce_reference_share",
    "linear_per_person_increment",
}
# Data files the value scan skips, with the reason.
DATA_SKIPS = {
    HIPM_BENCHMARKS: "Checked key by key until package C4 migrates it.",
    "povcalc/data/receipt_2021_2025.json": (
        "Model output that scripts/build_all_artifacts.py writes; over 1 MB."
    ),
}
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
COINCIDENCE = "Published poverty threshold equal to an HHS guideline amount."
OPM_THRESHOLDS = "povcalc/data/opm_thresholds_2021_2025.json"
SPM_THRESHOLDS = "povcalc/data/spm_base_thresholds.json"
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
    # Census and BLS publish these thresholds; each equals a guideline
    # amount for some unit size and year only by chance.
    *[
        ExceptionSite(file, scope, value, str(value), COINCIDENCE)
        for file, scope, value in (
            (OPM_THRESHOLDS, "years.2019.8|2|0", 46630),
            (OPM_THRESHOLDS, "years.2021.6|3|0", 37350),
            (OPM_THRESHOLDS, "years.2025.2|0|1", 19460),
            (SPM_THRESHOLDS, "years.2019.owner_without_mortgage", 24980.0),
        )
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

# A number ends at a percent sign or word, an "x" multiplier suffix, or a
# character that cannot continue it.
NUMBER = re.compile(
    r"(?<![\w.])(?P<number>"
    r"(?:\d{1,3}(?:,\d{3})+|\d[\d_]*)(?:\.[\d_]+)?|\.[\d_]+"
    r")(?P<exponent>[eE][+-]?[\d_]+)?"
    r"(?:(?P<percent>\\?%|(?i:\s*per\s*cent)\b)|[xX](?!\w)|(?!\w|\.\d))"
)
# A wrapped line can leave "percent" at the start of the next line.
LINE_STARTS_WITH_PERCENT = re.compile(r"\s*(?i:per\s*cent)\b")
JS_FUNCTION = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+(\w+)\s*\("
)
MD_HEADING = re.compile(r"^#{1,6}\s+(.+)")


@dataclass(frozen=True)
class DenyRule:
    """Deny exact PE values and anything near a PE-derived AK/HI ratio.

    With ``percent_points`` set, the rule also denies the multipliers and
    ratios written as percentage points, such as 130 for 1.3 or 125 for an
    AK ratio. Code scans set it; prose and data scans read percentages only
    where a percent sign or word marks them.
    """

    values: frozenset[int | float]
    ratios: tuple[float, ...]
    multipliers: frozenset[int | float] = frozenset()
    percent_points: bool = False

    def _near_ratio(self, value: int | float) -> bool:
        return any(
            abs(value - ratio) < RATIO_TOLERANCE for ratio in self.ratios
        )

    def __contains__(self, value: int | float) -> bool:
        if value in self.values or self._near_ratio(value):
            return True
        if not self.percent_points:
            return False
        fraction = value / 100
        return fraction in self.multipliers or self._near_ratio(fraction)

    def with_values(self, extra: set[int | float]) -> "DenyRule":
        return replace(self, values=self.values | frozenset(extra))

    def in_percent_points(self) -> "DenyRule":
        return replace(self, percent_points=True)


def _read_source(file: str, root: Path = ROOT) -> str:
    path = root / file
    assert path.stat().st_size <= 1_000_000, f"Source file too large: {file}"
    return path.read_text(encoding="utf-8")


def _guideline_totals(values: dict) -> set[int | float]:
    """Return the HHS guideline for each unit size, region and year.

    HHS publishes the guideline as one amount per household size, so a
    typed four-person amount is as much a copy as a typed base.
    """
    regions = [
        path.removeprefix(FIRST_PERSON)
        for path in values
        if path.startswith(FIRST_PERSON)
    ]
    assert regions, f"{PE_PARAMETERS} has no HHS guideline schedule"
    return {
        base + values[ADDITIONAL_PERSON + region][year] * (size - 1)
        for region in regions
        for year, base in values[FIRST_PERSON + region].items()
        for size in range(2, LARGEST_GUIDELINE_UNIT + 1)
    }


def _deny_rule() -> DenyRule:
    parameters = json.loads(_read_source(PE_PARAMETERS))
    values = {
        1.38,
        *(
            value
            for years in parameters["values"].values()
            for value in years.values()
        ),
    }
    return DenyRule(
        values=frozenset(values | _guideline_totals(parameters["values"])),
        multipliers=frozenset(
            value for value in values if value < MULTIPLIER_CEILING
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


def _code_deny(deny: DenyRule) -> DenyRule:
    """Return the rule for Python and JavaScript sources."""
    return deny.in_percent_points()


def _paper_deny(deny: DenyRule) -> DenyRule:
    """Return the rule for the paper, which also denies HIPM inputs."""
    return deny.with_values({0.412, 2512.8})


def _text_literals(
    file: str, source: str, deny: DenyRule, heading: re.Pattern[str]
):
    scope = MODULE
    lines = source.splitlines()
    for line_number, line in enumerate(lines, 1):
        match = heading.match(line)
        if match:
            scope = match[1]
        following = lines[line_number] if line_number < len(lines) else ""
        scanned = line
        if LINE_STARTS_WITH_PERCENT.match(following):
            scanned += " percent"
        for value in _numbers_in_text(scanned):
            if value in deny:
                yield Literal(file, scope, value, line.strip(), line_number)
        if heading == JS_FUNCTION and line.rstrip() == "}":
            scope = MODULE


def _json_literals(file: str, data, deny: DenyRule, path: tuple = ()):
    """Yield denied numbers in a JSON value, scoped by their key path."""
    if isinstance(data, dict):
        for key, value in data.items():
            yield from _json_literals(file, value, deny, (*path, str(key)))
        return
    if isinstance(data, list):
        for value in data:
            yield from _json_literals(file, value, deny, path)
        return
    scope = ".".join(path) or MODULE
    if type(data) in (int, float):
        found = [data] if data in deny else []
    elif isinstance(data, str):
        found = [value for value in _numbers_in_text(data) if value in deny]
    else:
        found = []
    for value in found:
        yield Literal(file, scope, value, json.dumps(data), 0)


def _data_files(root: Path = ROOT) -> list[str]:
    """List the povcalc/data JSON files the value scan reads.

    The scan skips PE output, which is the source of the denied values, and
    the files in DATA_SKIPS.
    """
    files = []
    for path in sorted((root / DATA_DIRECTORY).glob("*.json")):
        file = path.relative_to(root).as_posix()
        if file in DATA_SKIPS:
            continue
        data = json.loads(_read_source(file, root))
        if isinstance(data, dict) and data.get("generated_by") == PE_GENERATOR:
            continue
        files.append(file)
    return files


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
    code_deny = _code_deny(deny)
    return [
        literal
        for file in _python_files(root)
        for literal in _python_literals(
            file, _read_source(file, root), code_deny
        )
    ]


def _web_literals(deny: DenyRule, root: Path = ROOT) -> list[Literal]:
    """Scan browser code as text and any JSON under web/src by value."""
    web = root / "web" / "src"
    code_deny = _code_deny(deny)
    literals = []
    for extension in WEB_CODE_EXTENSIONS:
        for path in sorted(web.rglob(f"*.{extension}")):
            file = path.relative_to(root).as_posix()
            literals.extend(
                _text_literals(
                    file, _read_source(file, root), code_deny, JS_FUNCTION
                )
            )
    for path in sorted(web.rglob("*.json")):
        file = path.relative_to(root).as_posix()
        data = json.loads(_read_source(file, root))
        literals.extend(_json_literals(file, data, deny))
    return literals


def _data_literals(deny: DenyRule, root: Path = ROOT) -> list[Literal]:
    return [
        literal
        for file in _data_files(root)
        for literal in _json_literals(
            file, json.loads(_read_source(file, root)), deny
        )
    ]


def _paper_literals(deny: DenyRule, root: Path = ROOT) -> list[Literal]:
    return list(
        _text_literals(
            PAPER, _read_source(PAPER, root), _paper_deny(deny), MD_HEADING
        )
    )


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
    return [
        *_python_tree_literals(deny),
        *_web_literals(deny),
        *_data_literals(deny),
        *_paper_literals(deny),
        *_hipm_schedules(),
    ]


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


def _write(root: Path, file: str, text: str) -> None:
    """Write a synthetic source under a temporary root."""
    path = root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _tree(root: Path, files: dict[str, str]) -> Path:
    """Lay out synthetic sources in the folders the scanners read."""
    for directory in (*PYTHON_DIRECTORIES, DATA_DIRECTORY, "web/src"):
        (root / directory).mkdir(parents=True, exist_ok=True)
    for file, text in files.items():
        _write(root, file, text)
    return root


def test_python_scan_reaches_nested_files_and_skips_caches(tmp_path):
    source = "GROSS_LIMIT = 1.3\n"
    root = _tree(
        tmp_path,
        {
            "scripts/rules/snap.py": source,
            "scripts/__pycache__/snap.py": source,
        },
    )

    assert _python_tree_literals(_deny_rule(), root) == [
        Literal("scripts/rules/snap.py", MODULE, 1.3, "GROSS_LIMIT = 1.3", 1)
    ]


@pytest.mark.parametrize("copy", ["1.2502", "1.250199203187251", "1.1502"])
def test_scanners_flag_copies_of_ak_hi_ratios(tmp_path, copy):
    # Each scan runs through the same entry point and rule as production.
    root = _tree(
        tmp_path,
        {
            "scripts/rules/geo.py": (
                f'AK_RATIO = {copy}\nNOTE = "Alaska uses {copy} times"\n'
            ),
            "web/src/components/Geo.jsx": (
                f"export function Geo() {{\n  const akRatio = {copy};\n}}\n"
            ),
            PAPER: f"Alaska thresholds rise by a factor of {copy}\n",
        },
    )
    deny = _deny_rule()
    value = float(copy)
    python = _python_tree_literals(deny, root)
    assert [literal.value for literal in python] == [value, value]
    jsx = _web_literals(deny, root)
    assert [(literal.scope, literal.value) for literal in jsx] == [
        ("Geo", value)
    ]
    paper = _paper_literals(deny, root)
    assert [literal.value for literal in paper] == [value]


@pytest.mark.parametrize(
    "near_miss", ["1.249", "1.2508", "1.149", "1.26", "124", "131", "184"]
)
def test_scanners_ignore_values_outside_the_ratio_tolerance(near_miss):
    deny = _code_deny(_deny_rule())
    source = f"FACTOR = {near_miss}\n"
    assert _python_literals("povcalc/engine.py", source, deny) == []
    assert list(_text_literals(APP, source, deny, JS_FUNCTION)) == []


def test_scanners_flag_hhs_guideline_amounts_by_unit_size(tmp_path):
    values = json.loads(_read_source(PE_PARAMETERS))["values"]

    def guideline(region: str, size: int) -> int:
        base = values[FIRST_PERSON + region]["2025"]
        return base + values[ADDITIONAL_PERSON + region]["2025"] * (size - 1)

    four, two, alaska_four = (
        guideline("CONTIGUOUS_US", 4),
        guideline("CONTIGUOUS_US", 2),
        guideline("AK", 4),
    )
    # The 2025 HHS poverty guidelines for these households.
    assert (four, two, alaska_four) == (32150, 21150, 40190)
    root = _tree(
        tmp_path,
        {
            "povcalc/engine.py": (
                f'FOUR_PERSON_FPL = {four}\nNOTE = "${two:,} for two"\n'
            ),
            "web/src/components/Fpl.jsx": (
                f"export function Fpl() {{\n  const fpg4 = {alaska_four};\n}}\n"
            ),
            PAPER: f"The 2025 guideline for a family of four is ${four:,}.\n",
        },
    )
    deny = _deny_rule()
    python = _python_tree_literals(deny, root)
    assert [literal.value for literal in python] == [four, two]
    jsx = _web_literals(deny, root)
    assert [literal.value for literal in jsx] == [alaska_four]
    paper = _paper_literals(deny, root)
    assert [literal.value for literal in paper] == [four]


def test_scanners_flag_percent_and_multiplier_notation(tmp_path):
    python_source = (
        "SNAP_GROSS_PCT = 130\n"
        "REDUCED_PRICE_PCT = 185\n"
        "MEDICAID_PCT = 138\n"
        "AK_PCT = 125.02\n"
        'NOTE = "130 percent of FPL"\n'
        'LABEL = "SNAP gross (1.3x FPL)"\n'
    )
    jsx_source = (
        "export function Limits() {\n"
        "  const pct = 130;\n"
        '  const meals = { value: 185, label: "School meals" };\n'
        '  const note = "1.3x FPL";\n'
        "}\n"
    )
    paper_source = (
        "SNAP uses 130 percent of the guideline.\n"
        "School meals use 185 per cent of it.\n"
        "SNAP's gross limit of 130\n"
        "percent of the guideline wraps onto this line.\n"
        "SNAP's gross limit is 1.3x the guideline.\n"
        "Table 130 lists sample sizes.\n"
    )
    root = _tree(
        tmp_path,
        {
            "scripts/rules/limits.py": python_source,
            "web/src/components/Limits.jsx": jsx_source,
            PAPER: paper_source,
        },
    )
    deny = _deny_rule()
    python = _python_tree_literals(deny, root)
    assert [literal.value for literal in python] == [
        130,
        185,
        138,
        125.02,
        1.3,
        1.3,
    ]
    jsx = _web_literals(deny, root)
    assert [literal.value for literal in jsx] == [130, 185, 1.3]
    # Prose reads a percentage only where a sign or word marks it, so the
    # bare table number on the last line passes.
    paper = _paper_literals(deny, root)
    assert [(literal.line, literal.value) for literal in paper] == [
        (1, 1.3),
        (2, 1.85),
        (3, 1.3),
        (5, 1.3),
    ]


def test_data_scan_reads_hand_made_json_and_skips_pe_output(tmp_path):
    note = "SNAP uses 130% of the guideline."
    method = {"value": 1.3, "source": note}
    root = _tree(
        tmp_path,
        {
            METHODS: json.dumps({"snap_gross_limit": method, "on": True}),
            PE_PARAMETERS: json.dumps(
                {"generated_by": PE_GENERATOR, "values": {"x": {"2025": 1.3}}}
            ),
            HIPM_BENCHMARKS: json.dumps({"years": {"2025": {"rate": 1.3}}}),
            "web/src/engine/rules.ts": "export const REDUCED = 1.85;\n",
            "web/src/engine/limits.json": json.dumps({"reduced": 1.85}),
        },
    )
    deny = _deny_rule()
    assert _data_files(root) == [METHODS]
    assert _data_literals(deny, root) == [
        Literal(METHODS, "snap_gross_limit.value", 1.3, "1.3", 0),
        Literal(METHODS, "snap_gross_limit.source", 1.3, json.dumps(note), 0),
    ]
    web = _web_literals(deny, root)
    assert [(literal.file, literal.value) for literal in web] == [
        ("web/src/engine/rules.ts", 1.85),
        ("web/src/engine/limits.json", 1.85),
    ]


def test_methods_json_holds_only_reviewed_method_choices():
    methods = json.loads(_read_source(METHODS))
    assert set(methods) == METHOD_KEYS, (
        "Review each new methods.json entry: it must be a statistical "
        "method choice, not a policy value. Then add its key to METHOD_KEYS."
    )
    for key, entry in methods.items():
        assert set(entry) == {"value", "source"}, key
        assert entry["source"].strip(), key


def test_exception_site_matches_exactly_its_count():
    site = next(
        site
        for site in ALLOWLIST
        if (site.file, site.value, site.source_fragment)
        == (APP, 1.25, "(NAS high)")
    )
    deny = _code_deny(_deny_rule())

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
