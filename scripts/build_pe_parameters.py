"""Generate povcalc's policy JSON from the PolicyEngine US parameter API.

Run in the separate PolicyEngine US environment, pinned to 2.184.2. Use
``--check`` to compare the rebuilt files without writing them.
"""

import argparse
import json
import subprocess
import sys
from importlib.metadata import distribution
from pathlib import Path
from urllib.parse import unquote, urlparse

GENERATED_BY = "scripts/build_pe_parameters.py"
DATA = Path(__file__).resolve().parents[1] / "povcalc" / "data"
YEARS = range(2018, 2026)
JURISDICTIONS = {
    "CONTIGUOUS_US": "contiguous_48_dc",
    "AK": "alaska",
    "HI": "hawaii",
}
FPG_PARAMETERS = {
    "base_1": "gov.hhs.fpg.first_person",
    "increment": "gov.hhs.fpg.additional_person",
}
SNAP_GROSS_LIMIT = "gov.usda.snap.income.limit.gross"
# PolicyEngine uses the reduced school meal limit for WIC direct eligibility.
WIC_LIMIT = "gov.usda.school_meals.income.limit.REDUCED"
PARAMETER_PATHS = (
    *(
        f"{path}.{area}"
        for path in FPG_PARAMETERS.values()
        for area in JURISDICTIONS
    ),
    SNAP_GROSS_LIMIT,
    WIC_LIMIT,
    "gov.ssa.social_security.minimum_retirement_age",
    "gov.hhs.medicare.eligibility.min_age",
)

# Dates from the HHS Federal Register notices, separate from PE's effective dates.
PUBLICATION_DATES = {
    "2018": "2018-01-18",
    "2019": "2019-02-01",
    "2020": "2020-01-17",
    "2021": "2021-02-01",
    "2022": "2022-01-21",
    "2023": "2023-01-19",
    "2024": "2024-01-17",
    "2025": "2025-01-17",
}


def provenance():
    dist = distribution("policyengine-us")
    origin = json.loads(dist.read_text("direct_url.json") or "{}")
    commit = origin.get("vcs_info", {}).get("commit_id")
    if origin.get("dir_info", {}).get("editable"):
        source = urlparse(origin["url"])
        commit = subprocess.run(
            ["git", "-C", unquote(source.path), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    return {"version": dist.version, "commit": commit}


def parameter_values():
    from policyengine_us.system import system

    parameters = {
        path: system.parameters.get_child(path) for path in PARAMETER_PATHS
    }
    return {
        path: {str(year): parameter(f"{year}-01-01") for year in YEARS}
        for path, parameter in parameters.items()
    }


def build(values):
    metadata = {"policyengine_us": provenance(), "generated_by": GENERATED_BY}
    latest_year = str(YEARS[-1])
    snap = values[SNAP_GROSS_LIMIT][latest_year]
    wic = values[WIC_LIMIT][latest_year]
    guidelines = {}
    ratios = {}
    for year in map(str, YEARS):
        areas = {
            name: {
                field: values[f"{path}.{area}"][year]
                for field, path in FPG_PARAMETERS.items()
            }
            for area, name in JURISDICTIONS.items()
        }
        guidelines[year] = {"published": PUBLICATION_DATES[year], **areas}
        four_person = {
            name: amounts["base_1"] + 3 * amounts["increment"]
            for name, amounts in areas.items()
        }
        contiguous = four_person["contiguous_48_dc"]
        ratios[year] = {
            area: four_person[JURISDICTIONS[area]] / contiguous
            for area in ("AK", "HI")
        }

    return {
        "pe_parameters.json": {
            **metadata,
            "values": values,
            "derived": {"ak_hi_ratio_4p": ratios},
        },
        "fpl_guidelines.json": {
            "source": (
                "U.S. Department of Health and Human Services (HHS), Office of "
                "the Assistant Secretary for Planning and Evaluation (ASPE), "
                "Annual Federal Poverty Guidelines (Federal Register notices)"
            ),
            "formula": (
                "guideline(size, jurisdiction) = base_1_person + "
                "increment_per_additional_person * (size - 1)"
            ),
            "jurisdiction_fips": {"alaska": 2, "hawaii": 15},
            "note": (
                "HHS Federal Poverty Guidelines (FPL) are administrative "
                f"guidelines used for program eligibility (SNAP {snap:.0%} FPL, "
                f"Medicaid 138% FPL, WIC {wic:.0%} FPL, etc.) and differ from Census "
                "Bureau Official Poverty Measure (OPM) thresholds in both "
                "levels and Alaska/Hawaii adjustments."
            ),
            **metadata,
            "years": guidelines,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    outputs = {
        DATA / name: (
            json.dumps(data, indent=1, allow_nan=False) + "\n"
        ).encode("utf-8")
        for name, data in build(parameter_values()).items()
    }
    if args.check:
        stale = [
            path.name
            for path, contents in outputs.items()
            if not path.exists() or path.read_bytes() != contents
        ]
        if stale:
            print(
                f"Rebuild with {GENERATED_BY}: {', '.join(stale)}",
                file=sys.stderr,
            )
        return int(bool(stale))

    for path, contents in outputs.items():
        path.write_bytes(contents)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
