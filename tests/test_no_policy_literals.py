"""Catch hand-entered policy values and track the literals still being migrated."""

import ast
import json
import re
from bisect import bisect_right
from collections.abc import Callable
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
# Deny the HHS guideline for every unit size up to this one. The engines
# compute it for any size, so the bound sits well past HHS's printed table,
# which stops at eight people.
LARGEST_GUIDELINE_UNIT = 20
FIRST_PERSON = "gov.hhs.fpg.first_person."
ADDITIONAL_PERSON = "gov.hhs.fpg.additional_person."
PE_GENERATOR = "scripts/build_pe_parameters.py"
DATA_DIRECTORY = "povcalc/data"
WEB_DIRECTORY = "web/src"
PE_PARAMETERS = "povcalc/data/pe_parameters.json"
# The files the PE generator writes, which CI's rebuild check compares with
# a fresh build. A marked file anywhere else is a copy, and the scan reads it.
PE_OUTPUTS = {PE_PARAMETERS, "povcalc/data/fpl_guidelines.json"}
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
    HIPM_BENCHMARKS: (
        "The offline rebuild checks the new schedules. The scan still "
        "checks the carried-over schedules key by key."
    ),
    "povcalc/data/hipm_area_prices.json": (
        "Plan prices and limits rebuilt from CMS files and compared byte "
        "for byte by scripts/build_hipm_benchmarks.py --check."
    ),
    "povcalc/data/receipt_2021_2025.json": (
        "Model output that scripts/build_all_artifacts.py writes; over 1 MB."
    ),
    "povcalc/data/ce_choice_ratios.json": (
        "spm-calculator model output (CE replication threshold ratios) that "
        "scripts/import_ce_choice_ratios.py copies from a pinned receipt; "
        "thousands of ratios near 1.1 to 1.2 fall within the AK/HI "
        "tolerance by chance."
    ),
}
# The file types that pass the unread-file check in each tree that can hold
# policy data: the value scan reads JSON and the code scans read Python and
# browser code. CSS passes unread, since the guard's boundary leaves styles
# out. Any other file there, such as YAML, TOML or CSV, fails until it moves
# to JSON or REVIEWED_DATA_FILES lists it.
READ_SUFFIXES = {
    DATA_DIRECTORY: {".json", ".py"},
    WEB_DIRECTORY: {
        ".json",
        ".css",
        *(f".{extension}" for extension in WEB_CODE_EXTENSIONS),
    },
}
# Files in those trees that no scan reads, each reviewed to hold no policy
# values, with the reason.
REVIEWED_DATA_FILES: dict[str, str] = {
    "web/src/uk/assets/policyengine-white.svg": (
        "PolicyEngine wordmark image for the UK footer; artwork, no values."
    ),
    "web/src/uk/ui/README.md": (
        "Usage guide for the UK UI primitives; prose and examples, no values."
    ),
}
# Operating-system and editor files, never data: macOS metadata, Vim swap
# files, backups ending in "~", and Emacs auto-save and lock files. They
# come and go as a developer works, so listing one would soon go stale.
NOT_DATA_NAME = re.compile(r"\.DS_Store|\._.+|\..+\.sw[a-p]|.+~|#.+#|\.#.+")
PAPER = "paper/us-poverty-measurement.qmd"
APP = "web/src/App.jsx"
WIZARD = "web/src/components/Wizard.jsx"
MODULE = "<module>"

CENSUS_AGE = "Census OPM threshold cell."
REPORTING_AGE = "Poverty reporting age group."
MEDICAID = "PE-US has no national Medicaid income limit yet."
HIPM = "Package C4 will migrate HIPM policy inputs."
HIPM_PAPER = "Package C6 will rebuild the paper after the HIPM migration."
COINCIDENCE = "Published poverty threshold equal to an HHS guideline amount."
CE_TABLE = (
    "A standard error in percentage points in the CE choices table, which "
    "scripts/import_ce_choice_ratios.py writes from spm-calculator's "
    "ratios; it equals a policy value by chance."
)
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


CENSUS_RENT = (
    "Census's historical tenant payment imputation uses the age of the "
    "unit head. Its cutoff happens to equal Social Security's minimum age."
)

ALLOWLIST = [
    *[
        ExceptionSite(
            "povcalc/data/asec2010_layout.json",
            scope,
            val,
            str(val),
            "CPS ASEC fixed-width byte offset from cpsmar10.pdf; coincides "
            "with a PE policy age or income-limit percentage by chance.",
        )
        for scope, val in (
            ("records.F.FDISVAL", 125),
            ("records.F.FINC_DIS", 125),
            ("records.F.FINC_FR", 62),
            ("records.F.FSEVAL", 62),
            ("records.H.HSSIVAL", 138),
            ("records.H.HSSI_YN", 138),
            ("records.H.HSSVAL", 130),
            ("records.H.HSS_YN", 130),
            ("records.P.A_ERNLWT", 65),
            ("records.P.A_GRSWK", 138),
            ("records.P.A_HRLYWK", 130),
            ("records.P.A_HRSPAY", 130),
            ("records.P.A_UNMEM", 138),
            ("records.P.MARSUPWT", 65),
            ("records.P.PEAFWHN3", 125),
            ("records.P.PEAFWHN4", 125),
        )
    ],
    ExceptionSite(
        "scripts/build_historical_2009_2017.py",
        "_rates",
        65,
        "ages < 65",
        REPORTING_AGE,
    ),
    ExceptionSite(
        "scripts/build_historical_2009_2017.py",
        "_rates",
        65,
        "ages >= 65",
        REPORTING_AGE,
    ),
    ExceptionSite(
        "povcalc/data/policyengine_us_build.json",
        "checks.2025.programs.tanf.paid_units",
        115,
        "115",
        "Count of 2025 TANF units paid in overlay build diagnostics, "
        "coinciding by chance with a policy literal.",
    ),
    ExceptionSite(
        "povcalc/data/policyengine_us_build.json",
        "checks.2025.census_school_lunch.summer_ebt_only.units",
        138,
        "138",
        "Count of 2025 units with only Summer EBT in their Census lunch "
        "value, coinciding by chance with a policy literal.",
    ),
    ExceptionSite(
        "povcalc/data/policyengine_us_build.json",
        "checks.2025.census_school_lunch.kept.units",
        138,
        "138",
        "Count of 2025 units with only Summer EBT in their Census lunch "
        "value, coinciding by chance with a policy literal.",
    ),
    ExceptionSite(
        "povcalc/data/ce_components.json",
        "census_housing_cap.older_head_age",
        62,
        "62",
        CENSUS_RENT,
    ),
    ExceptionSite(
        PAPER,
        "Atomic specification (`PovertyMeasure`)",
        62,
        "for a unit head aged",
        CENSUS_RENT,
    ),
    ExceptionSite(
        "scripts/compare_spm_housing.py",
        "table_2",
        65,
        "df.A_AGE >=",
        REPORTING_AGE,
        count=2,
    ),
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
        ExceptionSite(
            "web/src/components/Wizard.test.js",
            MODULE,
            value,
            f"other_needs_multiplier={value}",
            "NAS other-needs option in an old Explorer link.",
            count=8,
        )
        for value in (1.15, 1.25)
    ],
    *[
        ExceptionSite(APP, "App", 65, fragment, REPORTING_AGE)
        for fragment in (
            'name: "Older adults (65+)"',
            'liveResult.older_adult_pct, "#d97706"',
            "liveResult.older_adult_pct, null",
            '"Older adults (65+)", "older_adult_pct"',
            "2025 OPM (Older adults",
            "2025 SPM (Older adults",
        )
    ],
    ExceptionSite(
        WIZARD,
        MODULE,
        65,
        'value: "older_adult", label: "Older adults',
        REPORTING_AGE,
    ),
    ExceptionSite(
        "web/src/lib/censusRates.js",
        "olderAdultHipmNote",
        65,
        "For people 65 and over in 2024",
        REPORTING_AGE,
    ),
    ExceptionSite(
        "web/src/lib/variantPresets.js",
        MODULE,
        65,
        "For people under 65 without Medicare",
        HIPM,
    ),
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
        "CE threshold choices",
        1.3,
        "| 45th to 55th percentile | +0.1% (0.3) | −0.1% (0.3) | +0.8% (1.3) |",
        CE_TABLE,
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

GROUPED_DIGITS = r"\d{1,3}(?:,\d{3})+"
CODE_DIGITS = r"\d(?:_?\d)*"
PROSE_DIGITS = rf"{GROUPED_DIGITS}|{CODE_DIGITS}"


def _unsigned_number(digits: str) -> str:
    """Return a regex for a number whose integer part matches ``digits``."""
    return (
        rf"(?P<number>(?:{digits})(?:\.(?:{CODE_DIGITS})?)?|\.{CODE_DIGITS})"
        rf"(?P<exponent>[eE][+-]?{CODE_DIGITS})?"
    )


def _number_pattern(digits: str, end: str) -> re.Pattern[str]:
    """Return a regex for a number in text that ends as ``end`` says."""
    return re.compile(rf"(?<![\w.]){_unsigned_number(digits)}{end}")


# A period followed by a space can end a sentence, as in "age 65. Percent".
PERCENT_WORD_START = r"(?!(?<=\.)\s)"
# A number in code ends at a percent sign or word, an "x" multiplier
# suffix, or a character that cannot continue it. A spaced "65 % 10" in
# code is a remainder, and "65 %s" is a format directive, so a percent sign
# must touch the number, as "pct" must in a label such as "130pct".
CODE_END = (
    rf"(?:(?P<percent>\\?%|{PERCENT_WORD_START}(?i:\s*per\s*cent|pct)\b)"
    r"|[xX](?!\w)|(?!\w|\.\d))"
)
# Prose also writes a percentage as "130 %", "130\,\%", "130-percent" or
# "130 pct".
PERCENT_GAP = r"[\s\-\u2010\u2011]*"
PROSE_PERCENT = (
    r"(?:\s|~|\\[,;: ])*\\?%"
    rf"|{PERCENT_WORD_START}(?i:{PERCENT_GAP}(?:per{PERCENT_GAP}cent|pct))\b"
)
PROSE_END = rf"(?:(?P<percent>{PROSE_PERCENT})|[xX](?!\w)|(?!\w|\.\d))"
# Prose groups thousands with commas, as in "$31,200".
PROSE_NUMBER = _number_pattern(PROSE_DIGITS, PROSE_END)
# In a range such as "130 to 200 percent" or "130-200%", the percent sign
# or word after the second bound marks the first bound too.
RANGE_LINK = (
    r"\s*(?:-{1,3}|[\u2010-\u2015\u2212])\s*"
    r"|\s+(?i:to|and|or|through|thru)\s+"
)
PROSE_RANGE_START = re.compile(
    rf"(?<![\w.]){_unsigned_number(PROSE_DIGITS)}"
    rf"(?=(?:{RANGE_LINK})(?:{PROSE_DIGITS})(?:\.\d+)?"
    rf"(?P<percent>{PROSE_PERCENT}))"
)
PROSE_NUMBERS = (PROSE_NUMBER, PROSE_RANGE_START)
# Neither JavaScript nor Python allows a comma in a numeric literal, so code
# reads "[130,185]" as two numbers.
CODE_NUMBER = _number_pattern(CODE_DIGITS, CODE_END)
# Strings, templates, comments and JSX text can group thousands. The
# browser scan also reads the grouped number in those regions. Python
# strings retain both readings since they can contain embedded code.
GROUPED_CODE_NUMBER = _number_pattern(GROUPED_DIGITS, CODE_END)
# A JavaScript BigInt literal, such as 130n: an integer with an "n" suffix.
BIGINT_NUMBER = re.compile(rf"(?<![\w.])(?P<number>{CODE_DIGITS})n(?!\w)")
CODE_NUMBERS = (CODE_NUMBER, GROUPED_CODE_NUMBER, BIGINT_NUMBER)
# A JSON string can be a format template, as in "Medicare at 65 %s", so
# its numbers also read with the percent sign touching them, as in code.
JSON_TEXT_NUMBERS = (
    *PROSE_NUMBERS,
    _number_pattern(PROSE_DIGITS, CODE_END),
)
# A JSON string that holds nothing but a number, such as "130" or "1,300".
PURE_NUMBER = re.compile(rf"\s*[+-]?{_unsigned_number(PROSE_DIGITS)}\s*")
# A wrapped code line can leave "percent" at the start of the next line.
# A line that starts with a percent sign in code continues a remainder.
LINE_STARTS_WITH_PERCENT = re.compile(r"\s*(?i:per\s*cent)\b")
# Markup that prose can put next to a number: Markdown emphasis, as in
# "**130**%"; HTML spaces, as in "130&nbsp;%"; and LaTeX thousands
# separators, as in "$32{,}150" or "$32\,150".
EMPHASIS_BY_DIGIT = re.compile(
    r"(?<![\w.*])(?:\*{1,3}|_{1,3})(?=\d)"
    r"|(?<=\d)(?:\*{1,3}|_{1,3})(?![\w*]|\.\d)"
)
HTML_SPACE = re.compile(
    r"&(?:nbsp|ensp|emsp|thinsp|#160|#8194|#8195|#8201|#8239"
    r"|#x0*a0|#x2002|#x2003|#x2009|#x202f);",
    re.IGNORECASE,
)
LATEX_THOUSANDS = re.compile(r"(?<=\d)(?:\{,\}|\\,)(?=\d{3}(?!\d))")
JS_FUNCTION = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+(\w+)\s*\("
)
MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+)")
MD_LIST_ITEM = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
MD_BLOCKQUOTE = re.compile(r"^(?:\s*>)+\s*")
MD_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
MD_TABLE_SEPARATOR = re.compile(r"\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*")
FAILURE_HELP = """\
How to fix these:
- A "file:line (scope): value in source" line is a number that equals a
  PolicyEngine US policy value. A policy value must come from
  povcalc/data/pe_parameters.json, which scripts/build_pe_parameters.py
  generates: read it with povcalc.reference.pe_parameter in Python or
  refData.pe_parameters in the browser instead of typing it.
- If the number only coincides with a policy value, such as a count, a
  chart size or an index level, allowlist that one site: add an
  ExceptionSite to ALLOWLIST in tests/test_no_policy_literals.py with its
  file, scope, value, a source fragment from the line, and a reason that
  says why the match is a coincidence.
- An "expected N occurrence(s)" line means an ExceptionSite no longer
  matches the code: correct its count, or delete it once the value is gone.
"""


@dataclass(frozen=True)
class DenyRule:
    """Deny exact PE values and anything near a PE-derived AK/HI ratio.

    With ``percent_points`` set, the rule also denies the multipliers and
    ratios written as percentage points, such as 130 for 1.3 or 125 for an
    AK ratio. Code scans, JSON numbers and paper table cells set it;
    other paper text and JSON strings read percentages
    only where a percent sign or word marks them.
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


def _number_value(match: re.Match[str]) -> float | None:
    groups = match.groupdict()
    number = groups["number"].replace(",", "")
    try:
        return float(number + (groups.get("exponent") or ""))
    except ValueError:
        # Text may resemble a number without being a valid numeric literal.
        return None


def _denied_number_matches(
    source: str,
    patterns: tuple[re.Pattern[str], ...],
    deny: DenyRule,
    *,
    wrapped_percent: bool = False,
    allow_match: Callable[[re.Pattern[str], re.Match[str]], bool]
    | None = None,
    line_breaks: tuple[int, ...] = (),
):
    """Yield the offset and value of each denied number, in text order.

    The patterns can read one number in several ways, such as "32,150" as
    32 or as 32150, or "130" in "130 to 200 percent" as 130 or as 1.3. The
    readings of a number share its start; the scan yields the first denied
    reading, once, so a number fails if any reading of it is denied. A
    percentage reads as a fraction. If the next line starts with a percent
    sign or word, also read the last number as if it ended in "percent".
    For a joined paragraph, ``line_breaks`` gives the offsets of the spaces
    that replaced newlines. Keep the bare reading when a percentage unit
    straddles one of those breaks, as in "age 65\n% note".
    """
    readings: dict[int, list[float]] = {}
    sources = (source + " percent", source) if wrapped_percent else (source,)
    for text in sources:
        for pattern in patterns:
            for match in pattern.finditer(text):
                if allow_match is not None and not allow_match(pattern, match):
                    continue
                value = _number_value(match)
                if value is None:
                    continue
                values = readings.setdefault(match.start(), [])
                if match.groupdict().get("percent"):
                    values.append(value / 100)
                    if pattern is PROSE_NUMBER and any(
                        match.start("percent") <= offset < match.end("percent")
                        for offset in line_breaks
                    ):
                        values.append(value)
                else:
                    values.append(value)
    for start in sorted(readings):
        denied = [value for value in readings[start] if value in deny]
        if denied:
            yield start, denied[0]


def _denied_numbers(
    source: str,
    patterns: tuple[re.Pattern[str], ...],
    deny: DenyRule,
    *,
    wrapped_percent: bool = False,
    allow_match: Callable[[re.Pattern[str], re.Match[str]], bool]
    | None = None,
):
    """Yield just the values of the denied number matches."""
    for _, value in _denied_number_matches(
        source,
        patterns,
        deny,
        wrapped_percent=wrapped_percent,
        allow_match=allow_match,
    ):
        yield value


def _prose_text(text: str) -> str:
    """Return prose with the markup next to its numbers taken out."""
    text = HTML_SPACE.sub(" ", text)
    text = LATEX_THOUSANDS.sub(",", text)
    return EMPHASIS_BY_DIGIT.sub("", text)


def _pure_number(text: str) -> float | None:
    """Return the number a string holds when it holds nothing else."""
    match = PURE_NUMBER.fullmatch(text)
    return None if match is None else _number_value(match)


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
            # A Python string can hold code, such as the Stata that
            # export.py writes, or a format template, so it reads like
            # browser code text: a comma ends a number, and a percent sign
            # must touch it.
            for value in _denied_numbers(node.value, CODE_NUMBERS, self.deny):
                source = "\n".join(
                    self.lines[node.lineno - 1 : node.end_lineno]
                ).strip()
                self.literals.append(
                    Literal(self.file, scope, value, source, node.lineno)
                )


def _literal_deny(deny: DenyRule) -> DenyRule:
    """Return the rule for numbers written as literals in code or JSON."""
    return deny.in_percent_points()


def _paper_deny(deny: DenyRule) -> DenyRule:
    """Return the rule for the paper, which also denies HIPM inputs."""
    return deny.with_values({0.412, 2512.8})


def _browser_text_mask(source: str) -> bytearray:
    """Mark string, template, comment and JSX text.

    This lexical pass only controls the additional comma-grouped reading.
    The ordinary number scan still reads all the source, including code
    inside JSX braces and template substitutions.
    """
    mask = bytearray(len(source))
    end = len(source)
    word = re.compile(r"[\w$]+")
    tag = re.compile(r"<(?:[A-Za-z_$][\w$.:-]*(?=[\s/>])|(?=>))")
    regex = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/[a-z]*")

    def mark(start: int, stop: int) -> None:
        mask[start:stop] = b"\1" * (stop - start)

    def string(i: int) -> int:
        quote = source[i]
        i += 1
        start = i
        while i < end:
            if source[i] == "\\":
                i = min(i + 2, end)
            elif source[i] == quote:
                mark(start, i)
                return i + 1
            elif quote == "`" and source.startswith("${", i):
                mark(start, i)
                i = code(i + 2, inside_braces=True)
                start = i
            else:
                i += 1
        mark(start, i)
        return i

    def jsx(i: int) -> int:
        # Attributes can contain quoted strings or embedded code. A
        # self-closing tag has no JSX text after the closing angle bracket.
        i += 1
        while i < end:
            if source.startswith("/>", i):
                return i + 2
            if source[i] == ">":
                i += 1
                break
            if source[i] in "\"'":
                i = string(i)
            elif source[i] == "{":
                i = code(i + 1, inside_braces=True)
            else:
                i += 1
        while i < end:
            if source.startswith("</", i):
                close = source.find(">", i + 2)
                return end if close == -1 else close + 1
            if tag.match(source, i):
                i = jsx(i)
            elif source[i] == "{":
                i = code(i + 1, inside_braces=True)
            else:
                start = i
                i += 1
                while i < end and source[i] not in "<{":
                    i += 1
                mark(start, i)
        return i

    def code(i: int, *, inside_braces: bool = False) -> int:
        # Track where an expression may start to distinguish JSX's opening
        # angle bracket (or a regex literal) from a comparison or division.
        expression_start = True
        while i < end:
            char = source[i]
            if char.isspace():
                i += 1
                continue
            if source.startswith("//", i):
                newline = source.find("\n", i + 2)
                stop = end if newline == -1 else newline
                mark(i + 2, stop)
                i = stop
                continue
            if source.startswith("/*", i):
                close = source.find("*/", i + 2)
                stop = end if close == -1 else close
                mark(i + 2, stop)
                i = min(stop + 2, end)
                continue
            if inside_braces and char == "}":
                return i + 1
            if char in "\"'`":
                i = string(i)
                expression_start = False
            elif char == "{":
                i = code(i + 1, inside_braces=True)
                expression_start = False
            elif (
                char == "/"
                and expression_start
                and (match := regex.match(source, i))
            ):
                i = match.end()
                expression_start = False
            elif (
                char == "<"
                and expression_start
                and (match := tag.match(source, i))
            ):
                # A TypeScript type parameter can also look like a tag.
                # Require a closing tag or self-closing form, not just '<T>'.
                name = match[0][1:]
                closing = re.compile(rf"</{re.escape(name)}\s*>").search(
                    source, i
                )
                close = source.find(">", i + 1)
                if closing or (close != -1 and source[close - 1] == "/"):
                    i = jsx(i)
                    expression_start = False
                else:
                    i += 1
            elif match := word.match(source, i):
                expression_start = match[0] in {
                    "return",
                    "default",
                    "throw",
                    "yield",
                    "await",
                    "case",
                    "new",
                    "void",
                    "typeof",
                    "delete",
                    "in",
                    "instanceof",
                }
                i = match.end()
            else:
                expression_start = char in "([,;:=!?&|+-*/%~^<>"
                i += 1
        return i

    code(0)
    return mask


def _browser_code_literals(file: str, source: str, deny: DenyRule):
    """Yield denied numbers in browser code, which the scan reads as text.

    A numeric literal has no thousands separators, so a comma ends it. The
    scan also reads a comma-grouped token such as "$31,200" whole, since
    strings, templates, comments and JSX text group thousands as prose does.
    """
    literal_deny = _literal_deny(deny)
    mask = _browser_text_mask(source)
    scope = MODULE
    lines = source.splitlines()
    offset = 0
    for line_number, (line, original) in enumerate(
        zip(lines, source.splitlines(keepends=True)), 1
    ):
        if match := JS_FUNCTION.match(line):
            scope = match[1]
        line_mask = mask[offset : offset + len(line)]
        offset += len(original)

        def allow_match(pattern, match):
            if pattern is not GROUPED_CODE_NUMBER:
                return True
            start, stop = match.span("number")
            return all(line_mask[start:stop])

        following = lines[line_number] if line_number < len(lines) else ""
        for value in _denied_numbers(
            line,
            CODE_NUMBERS,
            literal_deny,
            wrapped_percent=bool(LINE_STARTS_WITH_PERCENT.match(following)),
            allow_match=allow_match,
        ):
            yield Literal(file, scope, value, line.strip(), line_number)
        if line.rstrip() == "}":
            scope = MODULE


def _paper_paragraph_literals(
    paragraph: list[tuple[int, str]], scope: str, deny: DenyRule
):
    """Read a paragraph as prose and attribute hits to their original lines."""
    if not paragraph:
        return
    # Normalize markup with newlines still in place (the substitutions
    # preserve newlines), then join the lines with spaces. The normalized
    # offsets identify the original line even if markup was removed there.
    lines = _prose_text(
        "\n".join(MD_BLOCKQUOTE.sub("", line).strip() for _, line in paragraph)
    ).split("\n")
    starts = [0]
    for line in lines[:-1]:
        starts.append(starts[-1] + len(line) + 1)
    for start, value in _denied_number_matches(
        " ".join(lines),
        PROSE_NUMBERS,
        deny,
        line_breaks=tuple(offset - 1 for offset in starts[1:]),
    ):
        number, source = paragraph[bisect_right(starts, start) - 1]
        yield Literal(PAPER, scope, value, source.strip(), number)


def _paper_table_literals(line: str, number: int, scope: str, deny: DenyRule):
    """Read each table cell, including values in percentage points."""
    for cell in line.split("|"):
        for value in _denied_numbers(
            _prose_text(cell), PROSE_NUMBERS, _literal_deny(deny)
        ):
            yield Literal(PAPER, scope, value, line.strip(), number)


def _json_leaves(data, path: tuple = ()):
    """Yield each scalar and key in a JSON value with its path and source.

    A key reads as a string at its parent's path, written as ``"key":`` so
    a report tells it from a value, since a table keyed by "130" holds a
    policy value as much as one whose value is 130.
    """
    if isinstance(data, dict):
        for key, value in data.items():
            key = str(key)
            yield path, key, f"{json.dumps(key)}:"
            yield from _json_leaves(value, (*path, key))
    elif isinstance(data, list):
        for value in data:
            yield from _json_leaves(value, path)
    else:
        yield path, data, json.dumps(data)


def _json_literals(file: str, data, deny: DenyRule):
    """Yield denied numbers in a JSON value, scoped by their key path.

    A JSON number, or a string or key that holds only a number, reads like
    a code literal, so 130 also counts as 1.3 in percentage points. Other
    strings and keys read as prose: a percentage needs a percent sign or
    word. Since a string can be a format template, a number with a space
    before its percent sign also reads as a bare number.
    """
    literal_deny = _literal_deny(deny)
    for path, leaf, source in _json_leaves(data):
        if type(leaf) in (int, float):
            found = [leaf] if leaf in literal_deny else []
        elif isinstance(leaf, str):
            text = _prose_text(leaf)
            number = _pure_number(text)
            if number is None:
                found = list(_denied_numbers(text, JSON_TEXT_NUMBERS, deny))
            else:
                found = [number] if number in literal_deny else []
        else:
            found = []
        for value in found:
            scope = ".".join(path) or MODULE
            yield Literal(file, scope, value, source, 0)


def _data_files(root: Path = ROOT) -> list[str]:
    """List the JSON files at any depth under povcalc/data the scan reads.

    The scan skips PE output, which is the source of the denied values, and
    the files in DATA_SKIPS. PE output means a file the generator writes
    that carries its marker; CI rebuilds those and compares. A marked copy
    elsewhere is hand-made, so the scan reads it.
    """
    files = []
    for path in sorted((root / DATA_DIRECTORY).rglob("*.json")):
        file = path.relative_to(root).as_posix()
        if file in DATA_SKIPS:
            continue
        data = json.loads(_read_source(file, root))
        if (
            file in PE_OUTPUTS
            and isinstance(data, dict)
            and data.get("generated_by") == PE_GENERATOR
        ):
            continue
        files.append(file)
    return files


def _unread_file_problems(
    root: Path = ROOT, reviewed: dict[str, str] = REVIEWED_DATA_FILES
) -> list[str]:
    """Report files under povcalc/data or web/src that no scan reads.

    The value scan reads JSON only, so policy data in YAML, TOML, CSV or
    any other format would escape it. Each such file fails unless
    ``reviewed`` lists it; a listed file that has gone fails too.
    """
    unread = set()
    for directory, suffixes in READ_SUFFIXES.items():
        for path in sorted((root / directory).rglob("*")):
            relative = path.relative_to(root)
            if (
                path.is_file()
                and path.suffix not in suffixes
                and not NOT_DATA_NAME.fullmatch(path.name)
                and "__pycache__" not in relative.parts
            ):
                unread.add(relative.as_posix())
    return [
        *(
            f"{file}: no scan reads this file. Policy data must be JSON, "
            "which the value scan reads; if the file holds no policy "
            "values, add it to REVIEWED_DATA_FILES with a reason. Delete "
            "a stray local file, such as a merge leftover, instead."
            for file in sorted(unread - reviewed.keys())
        ),
        *(
            f"{file}: REVIEWED_DATA_FILES lists it, but no such unread "
            "file exists; delete the entry."
            for file in sorted(reviewed.keys() - unread)
        ),
    ]


def _python_literals(file: str, source: str, deny: DenyRule) -> list[Literal]:
    visitor = PythonLiterals(file, source, _literal_deny(deny))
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


def _web_literals(deny: DenyRule, root: Path = ROOT) -> list[Literal]:
    """Scan browser code as text and any JSON under web/src by value."""
    web = root / WEB_DIRECTORY
    literals = []
    for extension in WEB_CODE_EXTENSIONS:
        for path in sorted(web.rglob(f"*.{extension}")):
            file = path.relative_to(root).as_posix()
            literals.extend(
                _browser_code_literals(file, _read_source(file, root), deny)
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
    """Scan prose by paragraph, table rows by cell and headings alone."""
    paper_deny = _paper_deny(deny)
    lines = _read_source(PAPER, root).splitlines()
    separators = {
        number
        for number, line in enumerate(lines, 1)
        if "|" in line and MD_TABLE_SEPARATOR.fullmatch(line)
    }
    literals = []
    paragraph: list[tuple[int, str]] = []
    scope = MODULE
    fence = ""
    in_table = False

    def flush():
        literals.extend(
            _paper_paragraph_literals(paragraph, scope, paper_deny)
        )
        paragraph.clear()

    for number, line in enumerate(lines, 1):
        fence_match = MD_FENCE.match(line)
        if fence:
            if (
                fence_match
                and fence_match[1].startswith(fence)
                and not fence_match[2].strip()
            ):
                fence = ""
            continue
        # Backtick fence info strings cannot contain backticks.
        if fence_match and (
            fence_match[1].startswith("~") or "`" not in fence_match[2]
        ):
            flush()
            fence = fence_match[1]
            in_table = False
            continue
        heading = MD_HEADING.match(line)
        if heading:
            flush()
            scope = heading[1]
            paragraph.append((number, line))
            flush()
            in_table = False
            continue
        if not line.strip():
            flush()
            in_table = False
            continue
        list_item = MD_LIST_ITEM.match(line)
        if (
            not list_item
            and "|" in line
            and (in_table or number in separators or number + 1 in separators)
        ):
            flush()
            literals.extend(
                _paper_table_literals(line, number, scope, paper_deny)
            )
            in_table = in_table or number in separators
            continue
        in_table = False
        if list_item:
            flush()
        paragraph.append((number, line))
    flush()
    return literals


def _hipm_schedules():
    if not (ROOT / HIPM_BENCHMARKS).is_file():
        return
    config = json.loads(_read_source(HIPM_BENCHMARKS))
    if config.get("generated_by") == "scripts/build_hipm_benchmarks.py":
        config = {key: config[key] for key in config["carried_over"]}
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


def _failure_message(
    literals: list[Literal], sites: list[ExceptionSite]
) -> str:
    """Return the guard's failure report, or an empty string if it passes."""
    problems = _problems(literals, sites)
    return "\n".join([*problems, "", FAILURE_HELP]) if problems else ""


def test_no_hand_typed_policy_values():
    message = _failure_message(
        _repository_literals(), ALLOWLIST + KNOWN_FAILURES
    )
    assert not message, message


def test_data_trees_hold_only_files_a_scan_reads():
    problems = _unread_file_problems()
    assert not problems, "\n".join(problems)


def _write(root: Path, file: str, text: str) -> None:
    """Write a synthetic source under a temporary root."""
    path = root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _tree(root: Path, files: dict[str, str]) -> Path:
    """Lay out synthetic sources in the folders the scanners read."""
    for directory in (*PYTHON_DIRECTORIES, DATA_DIRECTORY, WEB_DIRECTORY):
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
    deny = _deny_rule()
    source = f"FACTOR = {near_miss}\n"
    assert _python_literals("povcalc/engine.py", source, deny) == []
    assert list(_browser_code_literals(APP, source, deny)) == []


def test_scanners_flag_hhs_guideline_amounts_by_unit_size(tmp_path):
    values = json.loads(_read_source(PE_PARAMETERS))["values"]

    def guideline(region: str, size: int) -> int:
        base = values[FIRST_PERSON + region]["2025"]
        return base + values[ADDITIONAL_PERSON + region]["2025"] * (size - 1)

    four, two, alaska_four, eleven, twenty = (
        guideline("CONTIGUOUS_US", 4),
        guideline("CONTIGUOUS_US", 2),
        guideline("AK", 4),
        guideline("CONTIGUOUS_US", 11),
        guideline("CONTIGUOUS_US", LARGEST_GUIDELINE_UNIT),
    )
    # The 2025 HHS poverty guidelines for these households.
    assert (four, two, alaska_four, eleven) == (32150, 21150, 40190, 70650)
    root = _tree(
        tmp_path,
        {
            "povcalc/engine.py": (
                f"FOUR_PERSON_FPL = {four}\n"
                f"LARGE_UNIT_FPL = [{eleven}, {twenty}]\n"
                f'NOTE = "${two:,} for two"\n'
            ),
            "web/src/components/Fpl.jsx": (
                f"export function Fpl() {{\n  const fpg4 = {alaska_four};\n}}\n"
            ),
            PAPER: f"The 2025 guideline for a family of four is ${four:,}.\n",
        },
    )
    deny = _deny_rule()
    python = _python_tree_literals(deny, root)
    assert [literal.value for literal in python] == [four, eleven, twenty, two]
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
    # 130 in the sentence on the last line, outside any table, passes.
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


def test_data_scan_reads_json_at_any_depth(tmp_path):
    rules = "povcalc/data/rules/snap.json"
    root = _tree(tmp_path, {rules: json.dumps({"gross_limit": 1.3})})
    assert _data_files(root) == [rules]
    assert _data_literals(_deny_rule(), root) == [
        Literal(rules, "gross_limit", 1.3, "1.3", 0)
    ]


def test_data_scan_reads_marked_copies_of_pe_output(tmp_path):
    # A copy of PE output keeps the generator's marker, but CI's rebuild
    # check never compares it, so the scan must read it.
    copy = "povcalc/data/overrides/pe_parameters_2026.json"
    marked = json.dumps(
        {
            "generated_by": PE_GENERATOR,
            "values": {"gov.usda.snap.income.limit.gross": {"2026": 1.3}},
        }
    )
    root = _tree(tmp_path, dict.fromkeys([*sorted(PE_OUTPUTS), copy], marked))
    assert _data_files(root) == [copy]
    assert _data_literals(_deny_rule(), root) == [
        Literal(
            copy, "values.gov.usda.snap.income.limit.gross.2026", 1.3, "1.3", 0
        )
    ]


def test_data_trees_reject_files_no_scan_reads(tmp_path):
    unread = [
        "povcalc/data/rules/snap.yaml",
        "povcalc/data/snap.yml",
        "povcalc/data/snap.toml",
        "web/src/data/limits.csv",
        # Any other format fails too, not only the four above.
        "web/src/data/limits.tsv",
    ]
    reviewed = {
        "web/src/assets/logo.svg": "Artwork with no policy values.",
        "web/src/data/removed.csv": "Deleted since its review.",
    }
    read = [
        "povcalc/data/rules/methods.json",
        "povcalc/data/loader.py",
        "povcalc/data/.DS_Store",
        "povcalc/data/__pycache__/loader.cpython-312.pyc",
        "web/src/App.jsx",
        "web/src/engine/rules.ts",
        "web/src/engine/limits.json",
        "web/src/styles.css",
        # Editor and operating-system files come and go as a developer
        # works, so the check skips them rather than ask for a listing.
        "web/src/components/.Wizard.jsx.swp",
        "povcalc/data/rules/.snap.yaml.swo",
        "web/src/App.jsx~",
        "web/src/#App.jsx#",
        "web/src/.#App.jsx",
        "povcalc/data/._snap.yaml",
    ]
    files = [*unread, "web/src/assets/logo.svg", *read]
    root = _tree(tmp_path, dict.fromkeys(files, "gross_limit: 1.3\n"))
    problems = _unread_file_problems(root, reviewed)
    assert [problem.split(":")[0] for problem in problems] == [
        *sorted(unread),
        "web/src/data/removed.csv",
    ]
    assert "Policy data must be JSON" in problems[0]
    assert "delete the entry" in problems[-1]


def test_json_scans_read_percentage_points(tmp_path):
    rules = json.dumps(
        {
            "gross_limit_pct": 130,
            "reduced_price_pct": "185",
            "note": "SNAP uses 130% of the guideline.",
            # Prose needs a percent sign or word, so this count passes.
            "sample": "130 households",
        }
    )
    root = _tree(
        tmp_path,
        {"povcalc/data/snap.json": rules, "web/src/engine/snap.json": rules},
    )
    deny = _deny_rule()
    expected = [
        ("gross_limit_pct", 130),
        ("reduced_price_pct", 185),
        ("note", 1.3),
    ]
    for literals in (_data_literals(deny, root), _web_literals(deny, root)):
        found = [(literal.scope, literal.value) for literal in literals]
        assert found == expected


def test_json_scans_read_keys(tmp_path):
    rules = json.dumps(
        {
            "limits": {
                "130": "snap",
                "1.3": "snap_gross",
                "gross at 185% of the guideline": "wic",
                # Prose needs a percent sign or word, so this count passes.
                "130 households": "sample",
            }
        }
    )
    root = _tree(
        tmp_path,
        {"povcalc/data/snap.json": rules, "web/src/engine/snap.json": rules},
    )
    deny = _deny_rule()
    expected = [
        ("limits", 130, '"130":'),
        ("limits", 1.3, '"1.3":'),
        ("limits", 1.85, '"gross at 185% of the guideline":'),
    ]
    for literals in (_data_literals(deny, root), _web_literals(deny, root)):
        found = [
            (literal.scope, literal.value, literal.source)
            for literal in literals
        ]
        assert found == expected


def test_json_coincidence_site_matches_exactly_its_count(tmp_path):
    survey = "povcalc/data/survey.json"
    site = ExceptionSite(
        survey,
        "sample.households",
        130,
        "130",
        "Survey sample size equal to a percentage-point limit by chance.",
    )
    deny = _deny_rule()

    def problems(sample: dict) -> list[str]:
        root = _tree(tmp_path, {survey: json.dumps({"sample": sample})})
        return _problems(_data_literals(deny, root), [site])

    assert problems({"households": 130}) == []
    assert problems({"households": [130, 130]}) == [
        f"{survey} (sample.households) '130': expected 1 occurrence(s) of "
        f"130, found 2. {site.reason}"
    ]
    # The site covers one key path, not every 130 in the file.
    assert problems({"households": 130, "families": 130}) == [
        f"{survey}:0 (sample.families): 130 in 130"
    ]


@pytest.mark.parametrize(
    "code, values",
    [
        ("[130,185]", [130, 185]),
        ("[2,130]", [130]),
        ("[32,150]", []),
        ("[1.3,2]", [1.3]),
        ("f(1.3,185)", [1.3, 185]),
    ],
)
def test_browser_code_scan_ends_numbers_at_commas(tmp_path, code, values):
    root = _tree(
        tmp_path,
        {
            "web/src/components/Limits.jsx": (
                f"export function Limits() {{\n  return {code};\n}}\n"
            )
        },
    )
    literals = _web_literals(_deny_rule(), root)
    assert [(literal.scope, literal.value) for literal in literals] == [
        ("Limits", value) for value in values
    ]


@pytest.mark.parametrize(
    "source",
    [
        "const xs = [32,150];",
        "const xs = f(32,150);",
        "const xs = `${f(32,150)}`;",
        "const xs = `${{values: [32,150]}.values}`;",
        "const xs = <p>{[32,150]}</p>;",
        "const xs = <p values={[32,150]} />;",
        "const xs = <>{[32,150]}</>;",
        "// 'not a quote\nconst xs = [32,150];",
    ],
)
def test_browser_code_scan_does_not_group_code_commas(tmp_path, source):
    root = _tree(tmp_path, {"web/src/Values.jsx": source})
    # 32150 is a guideline amount, but the code has only 32 and 150.
    deny = _deny_rule()
    assert _web_literals(deny, root) == []
    deny = deny.with_values({32, 150})
    assert [literal.value for literal in _web_literals(deny, root)] == [
        32,
        150,
    ]


def test_python_strings_end_numbers_at_commas(tmp_path):
    # The Stata that export.py writes can list values with no spaces, so a
    # comma in a Python string ends a number, as it does in browser code.
    root = _tree(
        tmp_path,
        {
            "povcalc/export.py": (
                "def generate_stata_do():\n"
                "    return [\n"
                '        "gen byte reduced = inrange(fpl_pct,130,185)",\n'
                '        "gen byte medicare = inlist(age,65,66)",\n'
                "    ]\n"
            )
        },
    )
    literals = _python_tree_literals(_deny_rule(), root)
    assert [(literal.scope, literal.value) for literal in literals] == [
        ("generate_stata_do", 130),
        ("generate_stata_do", 185),
        ("generate_stata_do", 65),
    ]


@pytest.mark.parametrize(
    "source",
    [
        'if path.name.startswith("._"):\n    pass\n',
        'root.glob("2025_*.csv")\n',
        'NOTE = "1__3"\n',
    ],
)
def test_python_strings_skip_malformed_numeric_tokens(tmp_path, source):
    root = _tree(tmp_path, {"scripts/files.py": source})
    deny = _deny_rule()
    assert _python_tree_literals(deny, root) == []
    # Separators between digits are still valid in integers, decimals and
    # exponents, including in numeric tokens written inside a string.
    source = 'NOTE = "1_000 1.2_5 .1_3 1e+0_3"\n'
    literals = _python_literals(
        "scripts/files.py", source, deny.with_values({1000, 1.25, 0.13})
    )
    assert [literal.value for literal in literals] == [1000, 1.25, 0.13, 1000]


def test_number_conversion_skips_invalid_matches():
    # Even if a text pattern matches a malformed token, the scan continues.
    pattern = re.compile(r"(?P<number>\._|65)")
    assert list(_denied_numbers("._ 65", (pattern,), _deny_rule())) == [65]


@pytest.mark.parametrize(
    "token, value", [("13.e-1", 1.3), ("1_3.e-1", 1.3), ("13.", 13)]
)
def test_scanners_read_decimal_points_without_fractional_digits(
    tmp_path, token, value
):
    # Both Python and JavaScript allow an empty fractional part, even
    # before an exponent. The text scanner must read the entire literal.
    root = _tree(
        tmp_path,
        {
            "scripts/rules/snap.py": f'X = {token}\nNOTE = "{token}"\n',
            "web/src/components/Limits.jsx": (
                f"const snapGrossMultiplier = {token};\n"
            ),
        },
    )
    deny = _deny_rule() if value == 1.3 else _deny_rule().with_values({13})
    browser = _web_literals(deny, root)
    assert [literal.value for literal in browser] == [value]
    python = _python_tree_literals(deny, root)
    assert [literal.value for literal in python] == [value, value]


@pytest.mark.parametrize(
    "text, value",
    [
        ("Medicare starts at age 65 %s", 65),
        ("Four-person guideline 32150 %d", 32150),
        ("Gross limit 1.3 %(unit)s", 1.3),
        ("AK ratio 1.2502 %s", 1.2502),
        ("Medicare at 65 % of cost", 65),
    ],
)
def test_strings_read_numbers_before_format_directives(tmp_path, text, value):
    # A space and a percent sign after a number can start a format
    # directive rather than mark a percentage, so "65 %s" still holds 65.
    root = _tree(
        tmp_path,
        {
            "povcalc/messages.py": f"MESSAGE = {text!r} % note\n",
            "povcalc/data/labels.json": json.dumps({"label": text}),
        },
    )
    deny = _deny_rule()
    python = _python_tree_literals(deny, root)
    assert [literal.value for literal in python] == [value]
    data = _data_literals(deny, root)
    assert [literal.value for literal in data] == [value]


@pytest.mark.parametrize(
    "line, value",
    [
        ("const snapGrossPct = 130n;", 130),
        ("const fpg4 = 32150n;", 32150),
        ('const label = "SNAP 130pct FPL";', 1.3),
    ],
)
def test_browser_code_scan_reads_bigints_and_glued_pct(tmp_path, line, value):
    root = _tree(
        tmp_path,
        {
            "web/src/components/Limits.jsx": (
                f"export function Limits() {{\n  {line}\n}}\n"
            )
        },
    )
    literals = _web_literals(_deny_rule(), root)
    assert [(literal.scope, literal.value) for literal in literals] == [
        ("Limits", value)
    ]


def test_browser_code_scan_skips_numbers_inside_identifiers():
    # Preset ids such as fpl_130pct_snap name a policy; the underscore
    # before the digits keeps the scan from reading them.
    source = 'const id = "fpl_130pct_snap";\nconst ordinal = "2nd";\n'
    assert list(_browser_code_literals(APP, source, _deny_rule())) == []


@pytest.mark.parametrize(
    "line",
    [
        'const note = "Four people need $32,150 in 2025";',
        "const note = `Four people need $32,150 in ${year}`;",
        "return <p>Four people need $32,150 in 2025.</p>;",
        'const note = <p title="$32,150">Amount</p>;',
        "return <><p>Four people need $32,150.</p></>;",
        'const note = `${f("$32,150", [32,150])}`;',
        "const note = `A multiline\n$32,150\namount`;",
    ],
)
def test_browser_code_scan_reads_grouped_amounts_in_text(tmp_path, line):
    # $32,150 is the 2025 HHS guideline for a family of four. Strings,
    # templates and JSX text group thousands as prose does.
    root = _tree(
        tmp_path,
        {
            "web/src/components/Fpl.jsx": (
                f"export function Fpl() {{\n  {line}\n}}\n"
            )
        },
    )
    literals = _web_literals(_deny_rule(), root)
    assert [(literal.scope, literal.value) for literal in literals] == [
        ("Fpl", 32150)
    ]


def test_browser_code_scan_keeps_grouped_amounts_in_strings_only(tmp_path):
    root = _tree(
        tmp_path,
        {
            "web/src/Fpl.jsx": (
                "const xs = [32,150];\n"
                'const note = "$31,200";\n'
                "return <div>{[32,150]}$31,200</div>;\n"
            )
        },
    )
    literals = _web_literals(_deny_rule(), root)
    assert [(literal.line, literal.value) for literal in literals] == [
        (2, 31200),
        (3, 31200),
    ]


def test_browser_scan_reads_grouped_amounts_in_comments_and_export_default():
    source = (
        "// The guideline is $32,150.\n"
        "/* The guideline is $32,150. */\n"
        "export default <p>$32,150</p>;\n"
    )
    literals = _browser_code_literals(APP, source, _deny_rule())
    assert [(literal.line, literal.value) for literal in literals] == [
        (1, 32150),
        (2, 32150),
        (3, 32150),
    ]


@pytest.mark.parametrize("amount", ["$31,200", "$\\$31{,}200$", "\\$31\\,200"])
def test_paper_scan_keeps_thousands_separators(tmp_path, amount):
    # $31,200 is the 2024 HHS guideline for a family of four. LaTeX groups
    # thousands with "{,}" in math or a "\," thin space.
    root = _tree(tmp_path, {PAPER: f"Four people need {amount} in 2024.\n"})
    paper = _paper_literals(_deny_rule(), root)
    assert [literal.value for literal in paper] == [31200]


def test_paper_scan_reads_table_cells_that_hold_only_a_number(tmp_path):
    # A table can give the unit in its column header, so a cell that holds
    # only a number reads in percentage points, as a JSON number does.
    table = (
        "| Program | Income limit (% of guideline) |\n"
        "|---|---:|\n"
        "| SNAP gross income test | 130 |\n"
        "| WIC and reduced-price school meals | **185** |\n"
        "| Alaska threshold (% of contiguous) | 125 |\n"
        "| Households in the sample | 2,130 |\n"
        "\n"
        "Table 130 lists sample sizes.\n"
    )
    root = _tree(tmp_path, {PAPER: table})
    paper = _paper_literals(_deny_rule(), root)
    assert [(literal.line, literal.value) for literal in paper] == [
        (3, 130),
        (4, 185),
        (5, 125),
    ]


@pytest.mark.parametrize(
    "cell, value",
    [("130\N{EN DASH}200", 130), ("≤ 185", 185), ("130^a^", 130)],
)
def test_paper_scan_reads_percentage_points_in_decorated_cells(
    tmp_path, cell, value
):
    table = (
        f"| Program | % of guideline |\n|---|---:|\n| Income test | {cell} |\n"
    )
    root = _tree(tmp_path, {PAPER: table})
    paper = _paper_literals(_deny_rule(), root)
    assert [(literal.line, literal.value) for literal in paper] == [(3, value)]


def test_paper_scan_does_not_treat_math_pipes_as_table_rows(tmp_path):
    root = _tree(tmp_path, {PAPER: "We used $|S| = 130$ households.\n"})
    assert _paper_literals(_deny_rule(), root) == []


def test_paper_scan_recognizes_table_rows_without_leading_pipes(tmp_path):
    root = _tree(
        tmp_path,
        {
            PAPER: (
                "Program | Income limit (% of guideline)\n"
                "--- | ---:\n"
                "SNAP | 130\n"
                "School meals | **185**\n"
                "\n"
                "We used $|S| = 130$ households.\n"
            )
        },
    )
    assert [
        (literal.line, literal.value)
        for literal in _paper_literals(_deny_rule(), root)
    ] == [(3, 130), (4, 185)]


@pytest.mark.parametrize(
    "wrapped",
    ["130 to\n200 percent of FPG", "130\npct of FPG"],
)
def test_paper_scan_reads_wrapped_prose_percentages(tmp_path, wrapped):
    root = _tree(
        tmp_path,
        {PAPER: f"# Policies\n\nSNAP uses\n{wrapped}.\n"},
    )
    # The failure belongs to the line where the number starts, not the
    # first line of the paragraph or the line that marks the unit.
    assert _paper_literals(_deny_rule(), root) == [
        Literal(PAPER, "Policies", 1.3, wrapped.splitlines()[0], 4)
    ]


def test_paper_paragraphs_keep_list_continuations_and_stop_at_boundaries(
    tmp_path,
):
    root = _tree(
        tmp_path,
        {
            PAPER: (
                "A sample size of 130 to\n"
                "\n"
                "200 percent is in a new paragraph.\n"
                "Another count of 130 to\n"
                "# 200 percent in a heading\n"
                "- SNAP applies **130** to\n"
                "  200 percent of FPG.\n"
                "- A count of 130 to\n"
                "- 200 percent starts a new list item.\n"
                "Another count of 130 to\n"
                "~~~text\n"
                "200 percent of FPG.\n"
                "~~~\n"
                "Another count of 130 to\n"
                "| 200 percent of FPG |\n"
                "|---|\n"
            )
        },
    )
    assert [
        (literal.line, literal.value)
        for literal in _paper_literals(_deny_rule(), root)
    ] == [(6, 1.3)]


@pytest.mark.parametrize("percent", ["%", "\\%"])
def test_paper_scan_keeps_bare_values_before_wrapped_percent(
    tmp_path, percent
):
    root = _tree(
        tmp_path,
        {
            PAPER: (
                "Medicare eligibility begins at age 65\n"
                f"{percent} note\n"
                "Compare age 65 to age 65\n"
                f"{percent} note\n"
            )
        },
    )
    # Read the unmarked numbers too, once per occurrence rather than once
    # per distinct value or once per reading.
    paper = _paper_literals(_deny_rule(), root)
    assert [(literal.line, literal.value) for literal in paper] == [
        (1, 65),
        (3, 65),
        (3, 65),
    ]


def test_prose_scans_keep_age_before_sentence_starting_with_percent(tmp_path):
    text = (
        "Medicare eligibility starts at age 65. "
        "Percent enrolled varies by state."
    )
    root = _tree(
        tmp_path,
        {
            PAPER: text,
            "povcalc/data/notes.json": json.dumps({"note": text}),
            "web/src/Notes.js": f"// {text}\n",
        },
    )
    deny = _deny_rule()
    for literals in (
        _paper_literals(deny, root),
        _data_literals(deny, root),
        _web_literals(deny, root),
    ):
        assert [literal.value for literal in literals] == [65]


def test_paper_scan_reads_wrapped_blockquote_percent_range(tmp_path):
    root = _tree(
        tmp_path, {PAPER: "> SNAP uses 130 to\n> 200 percent of FPG.\n"}
    )
    assert _paper_literals(_deny_rule(), root) == [
        Literal(PAPER, MODULE, 1.3, "> SNAP uses 130 to", 1)
    ]


def test_paper_scan_reads_prose_after_line_starting_with_inline_backticks(
    tmp_path,
):
    root = _tree(
        tmp_path,
        {PAPER: "```SNAP``` eligibility varies.\nThe limit is 130 percent.\n"},
    )
    assert _paper_literals(_deny_rule(), root) == [
        Literal(PAPER, MODULE, 1.3, "The limit is 130 percent.", 2)
    ]


def test_paper_scan_skips_tilde_fence_with_backticks_in_its_info_string(
    tmp_path,
):
    # Only a backtick fence's info string can't hold backticks; a tilde
    # fence's can, so this one opens and its body stays code.
    root = _tree(
        tmp_path,
        {PAPER: "~~~ {.python title=`x`}\nThe limit is 130 percent.\n~~~\n"},
    )
    assert _paper_literals(_deny_rule(), root) == []


def test_paper_scan_treats_leading_pipe_without_table_delimiter_as_prose(
    tmp_path,
):
    root = _tree(
        tmp_path, {PAPER: "The sample contains\n|S| = 130 households.\n"}
    )
    assert _paper_literals(_deny_rule(), root) == []


@pytest.mark.parametrize(
    "text",
    [
        "BBCE raises the gross limit from 130 to 200 percent of FPG.",
        "BBCE raises the gross limit to 130\N{EN DASH}200% of FPG.",
        "BBCE gross limits run 130--200\\% of FPG.",
    ],
)
def test_prose_scans_read_the_first_bound_of_a_percent_range(tmp_path, text):
    # The percent word or sign after the second bound marks the first too.
    root = _tree(
        tmp_path,
        {
            PAPER: f"{text}\nSample sizes run from 130 to 200 households.\n",
            "povcalc/data/notes.json": json.dumps({"note": text}),
            "web/src/data/notes.json": json.dumps({"note": text}),
        },
    )
    deny = _deny_rule()
    for literals in (
        _paper_literals(deny, root),
        _data_literals(deny, root),
        _web_literals(deny, root),
    ):
        assert [literal.value for literal in literals] == [1.3]


def test_prose_scans_read_spaced_marked_up_and_wrapped_percentages(tmp_path):
    forms = [
        "SNAP applies the 130-percent gross income test.",
        "SNAP uses 130 % of the guideline.",
        "SNAP uses 130\\,\\% of the guideline.",
        "School meals use 185\N{THIN SPACE}% of it.",
        "SNAP uses 130&nbsp;% of the guideline.",
        "SNAP uses **130**% of the guideline.",
        "SNAP uses **130** percent of the guideline.",
        "SNAP uses _130_% of the guideline.",
        "SNAP uses 130 pct of the guideline.",
        # A wrapped line can leave the percent sign on the next line.
        "SNAP's gross limit is 130\n% of the guideline.",
        "SNAP's gross limit is 130\n\\% of the guideline.",
    ]
    root = _tree(
        tmp_path,
        {
            PAPER: "".join(f"{form}\n" for form in forms),
            "povcalc/data/notes.json": json.dumps(
                {f"note_{index}": form for index, form in enumerate(forms)}
            ),
        },
    )
    deny = _deny_rule()
    expected = [1.3, 1.3, 1.3, 1.85, *[1.3] * 7]
    paper = _paper_literals(deny, root)
    assert [literal.value for literal in paper] == expected
    data = _data_literals(deny, root)
    assert [literal.value for literal in data] == expected
    # Code keeps its own rule: a spaced percent sign there is a remainder,
    # even at the start of the next line, so the scan still reads 65, the
    # Medicare age, as a bare number.
    for source in ("const r = 65 % 10;\n", "const r = 65\n  % 10;\n"):
        code = _browser_code_literals(APP, source, deny)
        assert [literal.value for literal in code] == [65]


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
    deny = _deny_rule()

    def problems(*labels: str) -> list[str]:
        body = "".join(f'  label: "{label}",\n' for label in labels)
        source = f"function App() {{\n{body}}}\n"
        literals = list(_browser_code_literals(APP, source, deny))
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


def test_failure_message_explains_how_to_fix_a_hit(tmp_path):
    # A bare 185 in code stays denied: it is the school meals limit in
    # percentage points, even where it means a chart width.
    root = _tree(
        tmp_path,
        {
            "web/src/components/Chart.jsx": (
                "export function Chart() {\n  const chartWidth = 185;\n}\n"
            )
        },
    )
    message = _failure_message(_web_literals(_deny_rule(), root), [])
    assert message.startswith(
        "web/src/components/Chart.jsx:2 (Chart): 185.0 in "
        "const chartWidth = 185;\n"
    )
    text = " ".join(message.split())
    assert "must come from povcalc/data/pe_parameters.json" in text
    assert (
        "add an ExceptionSite to ALLOWLIST in "
        "tests/test_no_policy_literals.py with its file, scope, value, a "
        "source fragment from the line, and a reason"
    ) in text
    assert _failure_message([], []) == ""
