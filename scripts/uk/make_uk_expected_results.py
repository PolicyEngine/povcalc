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
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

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
        result = evaluate_uk_measure(bundle, measure, ref=ref)
        cases.append({"preset": name, "result": _numbers(result)})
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
        result = evaluate_uk_measure(bundle, measure, ref=ref)
        cases.append(
            {
                "spec": dataclasses.asdict(measure),
                "result": _numbers(result),
            }
        )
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
    return json.dumps(data, indent=1, sort_keys=True) + "\n"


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
