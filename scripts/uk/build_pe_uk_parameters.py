"""Generate povcalc/uk/data/pe_uk_parameters.json from policyengine-uk.

Run in the environment pinned by scripts/uk/requirements-policyengine-uk.txt
(``policyengine[uk]==6.27.2``, which certifies policyengine-uk 3.0.1 and
policyengine-core 3.43.0). ``--check`` rebuilds in memory and exits 1 if
the committed file differs, as ``scripts/build_pe_parameters.py`` does for
the US.

Each value is read with ``parameter(f"{year}-01-01")``: policyengine-uk
period ``2024`` (FYE 2025) is evaluated at its start instant, which is what
``parameters(period)`` does inside the model's formulas. Years where a
parameter has no value yet (the equivalence weights start 2010-04-01) are
left out rather than filled.
"""

from __future__ import annotations

import argparse
import json
import sys
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

GENERATED_BY = "scripts/uk/build_pe_uk_parameters.py"
OUT = (
    Path(__file__).resolve().parents[2]
    / "povcalc"
    / "uk"
    / "data"
    / "pe_uk_parameters.json"
)
# FYE 2011 (the statutory absolute anchor) to a few years past the last
# bundle year, so projections and smoothing have room.
YEARS = range(2010, 2031)

EQUIV = "household.demographic.equiv"
POVERTY = "household.poverty"
OBR = "gov.economic_assumptions.indices.obr"
SCALAR_PARAMETERS = (
    *(
        f"{EQUIV}.{variant}.{weight}"
        for variant in ("bhc", "ahc")
        for weight in (
            "first_adult",
            "second_adult",
            "child_over_14",
            "child_under_14",
        )
    ),
    f"{EQUIV}.child_age_threshold",
    "household.demographic.hbai.dependent_child.age_limit",
    "household.demographic.hbai.dependent_child.young_person_age_limit",
    f"{POVERTY}.absolute_poverty_threshold_bhc",
    f"{POVERTY}.absolute_poverty_threshold_ahc",
    f"{POVERTY}.absolute_poverty_threshold_fye2011_bhc",
    f"{POVERTY}.absolute_poverty_threshold_fye2011_ahc",
    f"{OBR}.consumer_price_index",
    f"{OBR}.cpih",
    f"{OBR}.rpi",
    f"{OBR}.average_earnings",
)
# State Pension age is a date-of-birth bracket schedule at 3.0.1, not a
# scalar. It is recorded as its brackets; povcalc reads pensioner status
# from the model's is_hbai_pensioner, so no engine uses it directly.
BRACKET_PARAMETERS = (
    "gov.dwp.state_pension.age.age_by_birth_date",
    "gov.dwp.state_pension.age.day_by_birth_date",
)
BRACKET_INSTANT = "2024-01-01"


def _version(name: str) -> str | None:
    try:
        return distribution(name).version
    except PackageNotFoundError:
        return None


def provenance() -> dict:
    return {
        "policyengine": _version("policyengine"),
        "policyengine_uk": _version("policyengine-uk"),
        "policyengine_core": _version("policyengine-core"),
    }


def _references(parameter) -> list:
    metadata = getattr(parameter, "metadata", None) or {}
    refs = metadata.get("reference") or []
    if isinstance(refs, dict):
        refs = [refs]
    out = []
    for ref in refs:
        if isinstance(ref, dict):
            out.append({"title": ref.get("title"), "href": ref.get("href")})
        else:
            out.append({"title": None, "href": str(ref)})
    return out


def _describe(parameter) -> dict:
    metadata = getattr(parameter, "metadata", None) or {}
    return {
        "description": getattr(parameter, "description", None),
        "label": metadata.get("label"),
        "unit": metadata.get("unit"),
        "period": metadata.get("period"),
        "uprating": metadata.get("uprating"),
        "references": _references(parameter),
    }


def _bracket_schedule(parameter) -> list:
    brackets = []
    for bracket in parameter.brackets:
        row = {}
        for field in ("threshold", "amount"):
            child = getattr(bracket, field, None)
            if child is not None:
                row[field] = child(BRACKET_INSTANT)
        brackets.append(row)
    return brackets


def parameter_values() -> dict:
    from policyengine_core.model_api import WEEKS_IN_YEAR
    from policyengine_uk.system import system

    root = system.parameters
    values, metadata = {}, {}
    for path in SCALAR_PARAMETERS:
        parameter = root.get_child(path)
        series = {}
        for year in YEARS:
            value = parameter(f"{year}-01-01")
            if value is not None:
                series[str(year)] = value
        values[path] = series
        metadata[path] = _describe(parameter)
    brackets = {}
    for path in BRACKET_PARAMETERS:
        parameter = root.get_child(path)
        brackets[path] = {
            "instant": BRACKET_INSTANT,
            "brackets": _bracket_schedule(parameter),
            **_describe(parameter),
        }
    return {
        "constants": {
            "weeks_in_year": {
                "value": WEEKS_IN_YEAR,
                "source": (
                    "policyengine_core.model_api.WEEKS_IN_YEAR, the factor "
                    "policyengine-uk's poverty_threshold_* variables use to "
                    "turn the weekly absolute lines into annual amounts"
                ),
            }
        },
        "values": values,
        "metadata": metadata,
        "brackets": brackets,
    }


def build(params: dict) -> dict:
    return {
        "generated_by": GENERATED_BY,
        "period_convention": (
            "Keys are policyengine-uk periods: 2024 is FYE 2025 (2024-25). "
            "Each value is the parameter at the period's start instant "
            "(YYYY-01-01)."
        ),
        **provenance(),
        **params,
    }


def render(data: dict) -> bytes:
    text = json.dumps(data, indent=1, allow_nan=False, default=str)
    return (text + "\n").encode("utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    contents = render(build(parameter_values()))
    if args.check:
        if not OUT.exists() or OUT.read_bytes() != contents:
            print(f"Rebuild with {GENERATED_BY}: {OUT.name}", file=sys.stderr)
            return 1
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(contents)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
