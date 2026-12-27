#!/usr/bin/env python3
"""Write the Python engine's results on the synthetic fixture.

``tests/fixtures/uk/expected_results.json`` holds what
``povcalc.uk.engine.evaluate_uk_measure`` returns on
``tests/fixtures/uk/units_uk_fixture.json`` (with the fixture's own
synthetic ``fixture_ref`` block) for every preset and for a seeded set of
random specs. ``web/src/uk/engine/ukEngine.test.js`` evaluates the same
specs in the browser engine and compares every number, which is the
Python/JavaScript parity test. Everything here is synthetic.

Usage:
    python scripts/uk/make_uk_expected_results.py [--check]
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import random
import sys
from dataclasses import replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from povcalc.uk.bundle import (  # noqa: E402
    UK_BUNDLE_YEARS,
    WEB_DATA_DIR,
    bundle_filename,
    read_bundle_file,
)
from povcalc.uk.engine import evaluate_uk_measure  # noqa: E402
from povcalc.uk.spec import (  # noqa: E402
    CHOICES,
    INCOME_FLAGS,
    UKPovertyMeasure,
    build_uk_presets,
)

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "uk"
FIXTURE = FIXTURES / "units_uk_fixture.json"
EXPECTED = FIXTURES / "expected_results.json"
SEED = 20261213
RANDOM_SPECS = 200
MAX_DRAWS = 20 * RANDOM_SPECS
P_FLAG_ON = 0.8
P_DEFAULT_NUMBER = 0.5
# Arbitrary draw ranges for the numeric fields; not policy values.
MEDIAN_SHARE_RANGE = (0.31, 0.93)
MULTIPLIER_RANGE = (0.61, 1.57)
BUDGET_SHARE_RANGE = (0.41, 1.29)
EXPENDITURE_LIMIT_RANGE = (0.041, 0.29)
DECIMALS = 3
BREAKDOWN_KEYS = (
    "by_country",
    "by_region",
    "by_tenure",
    "by_family_type",
    "by_work_status",
)
BOOLEAN_FIELDS = (
    *INCOME_FLAGS,
    "reset_negative_bhc_to_zero",
    "deduct_childcare",
    "deduct_energy_costs",
    "add_liquid_assets",
)


def _numbers(result: dict) -> dict:
    """Top-level finite numbers of a result (what the JS test compares)."""
    out = {}
    for key, value in result.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if math.isfinite(value):
            out[key] = float(value) if isinstance(value, float) else value
    return out


def _case(result: dict) -> dict:
    """What a case records: the numbers, each breakdown cell, which figures
    are absent, and which units are poor and counted."""
    units = result["unit_results"]
    return {
        "result": _numbers(result),
        "absent": sorted(
            k
            for k, v in result.items()
            if v is None and k.endswith(("_pct", "_week", "_annual"))
        ),
        "median_years": result["median_years"],
        "breakdowns": {k: result[k] for k in BREAKDOWN_KEYS},
        "poor": _bits(units["poor"]),
        "in_universe": _bits(units["in_universe"]),
    }


def _bits(mask) -> str:
    """A mask as 0s and 1s, one per unit."""
    return "".join("1" if x else "0" for x in mask)


def _scenario_specs(presets: dict) -> list[dict]:
    """Rules that need another year, the published medians or a group with
    nobody in it, which the fixture-year presets do not reach."""
    bhc = presets["hbai_relative_bhc"]
    ahc = presets["hbai_relative_ahc"]
    pre = presets["pre_tax_benefit"]
    local = {
        "geography": "scotland",
        "median_geography": "same_as_geography",
    }
    first, last = UK_BUNDLE_YEARS[0], UK_BUNDLE_YEARS[-1]
    return [
        {"year": first, "spec": replace(ahc, median_source="published")},
        {"year": last, "spec": replace(bhc, median_smoothing_years=3)},
        {
            "year": last,
            "spec": replace(bhc, median_smoothing_years=3, **local),
            "without": {"year": first, "country": "SCOTLAND"},
        },
        {
            "year": last,
            "spec": replace(ahc, anchor="bundle_year", anchor_year=first),
        },
        {
            "year": first,
            "spec": replace(ahc, anchor="bundle_year", anchor_year=first),
        },
        {
            "year": first,
            "spec": replace(ahc, geography="scotland"),
            "without": {"year": first, "country": "SCOTLAND"},
        },
        {"year": first, "spec": replace(pre, universe="children")},
        {"year": first, "spec": replace(pre, geography="LONDON")},
        {"year": first, "spec": replace(ahc, threshold_multiplier=0.0)},
        {
            "year": first,
            "spec": replace(
                presets["energy_burden_10pct"], housing_costs="hbai"
            ),
        },
        {"year": first, "spec": replace(pre, benefit_source="reported")},
        {"year": first, "spec": replace(bhc, benefit_source="reported")},
        {"year": first, "spec": replace(bhc, unit="benefit_unit")},
        {"year": last, "spec": presets["smc_style"]},
        {"year": last, "spec": presets["destitution_income"]},
    ]


def _moved(bundle: dict, country: str) -> dict:
    """The bundle with everyone in ``country`` moved to the first nation."""
    code = bundle["codes"]["country"].index(country)
    out = dict(bundle)
    for table in ("household", "benefit_unit"):
        out[table] = {
            **bundle[table],
            "country": [
                0 if c == code else c for c in bundle[table]["country"]
            ],
        }
    return out


def _random_fields(draw: random.Random, year: int) -> dict:
    fields = {name: draw.choice(allowed) for name, allowed in CHOICES.items()}
    for name in BOOLEAN_FIELDS:
        fields[name] = draw.random() < P_FLAG_ON
    if draw.random() > P_DEFAULT_NUMBER:
        fields["median_share"] = round(
            draw.uniform(*MEDIAN_SHARE_RANGE), DECIMALS
        )
    if draw.random() > P_DEFAULT_NUMBER:
        fields["threshold_multiplier"] = round(
            draw.uniform(*MULTIPLIER_RANGE), DECIMALS
        )
    if draw.random() > P_DEFAULT_NUMBER:
        fields["budget_share"] = round(
            draw.uniform(*BUDGET_SHARE_RANGE), DECIMALS
        )
    if draw.random() > P_DEFAULT_NUMBER:
        fields["expenditure_share_limit"] = round(
            draw.uniform(*EXPENDITURE_LIMIT_RANGE), DECIMALS
        )
    if fields["anchor"] == "bundle_year":
        fields["anchor_year"] = year
    return fields


def build() -> dict:
    bundle = json.loads(FIXTURE.read_text(encoding="utf-8"))
    ref = bundle["fixture_ref"]
    cases = []
    for name, measure in build_uk_presets(ref["methods"]).items():
        result = evaluate_uk_measure(
            bundle, measure, ref=ref, return_units=True
        )
        cases.append({"preset": name, **_case(result)})
    bundles = {
        year: read_bundle_file(
            WEB_DATA_DIR / bundle_filename(year, synthetic=True)
        )
        for year in UK_BUNDLE_YEARS
    }
    for scenario in _scenario_specs(build_uk_presets(ref["methods"])):
        by_year = dict(bundles)
        without = scenario.get("without")
        if without:
            by_year[without["year"]] = _moved(
                by_year[without["year"]], without["country"]
            )
        year = scenario["year"]
        result = evaluate_uk_measure(
            by_year[year],
            scenario["spec"],
            ref=ref,
            bundles_by_year=by_year,
            return_units=True,
        )
        cases.append(
            {
                **scenario,
                "spec": dataclasses.asdict(scenario["spec"]),
                **_case(result),
            }
        )
    draw = random.Random(SEED)
    made = 0
    for _ in range(MAX_DRAWS):
        if made == RANDOM_SPECS:
            break
        fields = _random_fields(draw, int(bundle["year"]))
        try:
            measure = UKPovertyMeasure(
                name=f"random_{made:03d}", label="Random spec", **fields
            )
        except ValueError:
            continue  # an invalid combination; the grammar refuses it
        result = evaluate_uk_measure(
            bundle, measure, ref=ref, return_units=True
        )
        case = _case(result)
        if made % 10:
            # Every tenth random spec keeps its breakdowns, for file size.
            del case["breakdowns"]
        cases.append({"spec": dataclasses.asdict(measure), **case})
        made += 1
    if made != RANDOM_SPECS:
        raise SystemExit(f"only {made} valid random specs were drawn")
    return {
        "description": (
            "povcalc.uk.engine results on the synthetic fixture, written "
            "by scripts/uk/make_uk_expected_results.py. Synthetic: not "
            "estimates for the UK."
        ),
        "synthetic": True,
        "seed": SEED,
        "cases": cases,
    }


def render(data: dict) -> str:
    # One case to a line keeps the file small and its diffs readable.
    head = {k: v for k, v in data.items() if k != "cases"}
    lines = ",\n".join(
        json.dumps(c, sort_keys=True, separators=(",", ":"))
        for c in data["cases"]
    )
    body = json.dumps(head, indent=1, sort_keys=True)
    return body[:-2] + ',\n "cases": [\n' + lines + "\n]\n}\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    text = render(build())
    if args.check:
        if not EXPECTED.exists() or EXPECTED.read_text("utf-8") != text:
            print(f"{EXPECTED.relative_to(REPO_ROOT)} is stale.")
            return 1
        print("UK expected results are up to date.")
        return 0
    EXPECTED.write_text(text, encoding="utf-8")
    print(f"wrote {EXPECTED.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
