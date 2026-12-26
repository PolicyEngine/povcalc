"""Check the rent index against the factors each source supplies."""

import gzip
import json
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from test_povcalc import _microcosm_bundle

from povcalc import PovertyMeasure, evaluate_microcosm_measure
from povcalc.engine import _component_basket_2a2c
from povcalc.reference import load_ce_components, recover_acs_rent_index
from scripts.build_microcosm_bundles import _geoadj_housing_share

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "web/public/data"


@pytest.mark.parametrize("year", range(2018, 2026))
def test_shipped_rent_index_agrees_across_tenures(year):
    with gzip.open(DATA / f"units_{year}.json.gz") as stream:
        units = json.load(stream)["cohabiting"]
    by_state = defaultdict(lambda: [set(), set(), set()])
    for state, tenure, factor in zip(
        units["fips"], units["ten"], units["geo10k"], strict=True
    ):
        by_state[state][tenure - 1].add(factor)

    # Bundles omit area IDs. Positive shares preserve the rent ranking, so
    # match by rank only in states with equal counts of distinct factors.
    # Equal counts cannot rule out different missing areas across tenures.
    matched = []
    for mortgage, outright, rent in by_state.values():
        if len(mortgage) == len(outright) == len(rent):
            matched.extend(
                zip(sorted(mortgage), sorted(outright), sorted(rent))
            )
    assert matched
    indices = recover_acs_rent_index(
        np.asarray(matched) / 10000, np.array([1, 2, 3]), year
    )
    assert np.ptp(indices, axis=1).max() <= 0.0005


@pytest.mark.parametrize("year", [2024, 2025])
def test_microcosm_builder_records_shares_for_the_active_formula(year):
    class DistrictFactor:
        __module__ = "policyengine_us.variables.household.income.spm_unit"

    class AreaFactor:
        __module__ = "spm_calculator.policyengine_adapter"

    key = "spm_unit_geographic_adjustment"
    system = SimpleNamespace(variables={key: DistrictFactor()})
    assert (
        _geoadj_housing_share(system, year)
        == load_ce_components()["microcosm_geoadj_housing_share"]
    )

    shares = {
        "owner_with_mortgage": 0.412345678,
        "owner_without_mortgage": 0.312345678,
        "renter": 0.432109876,
    }

    def year_metadata(requested):
        assert requested == year
        return {"housing_shares": shares}

    system.variables[key] = AreaFactor()
    system.spm_forecast_provider = SimpleNamespace(year_metadata=year_metadata)
    assert _geoadj_housing_share(system, year) == shares


@pytest.mark.parametrize("year", [2024, 2025])
def test_microcosm_uses_the_shares_that_built_its_factors(year):
    # District rent is 1.5 times the national rent. PolicyEngine US used
    # shares of 0.434, 0.323 and 0.443 in both Microcosm years.
    geo = [12170, 11615, 12215]
    indices = recover_acs_rent_index(
        np.asarray(geo) / 10000,
        np.array([1, 2, 3]),
        year,
        factor_shares=load_ce_components()["microcosm_geoadj_housing_share"],
    )
    np.testing.assert_allclose(indices, 1.5)

    # A pooled basket has the same cutoff for all three tenures. Test the
    # evaluator at that cutoff and one dollar below it for each tenure.
    spec = PovertyMeasure.from_preset(
        "spm_consistent_2026", housing_tenure_split=False
    )
    basket = _component_basket_2a2c(year, spec)
    share = basket["housing_share_by_tenure"][1]
    cutoff = round(basket["total_by_tenure"][1] * (1 + 0.5 * share))
    bundle = _microcosm_bundle(
        year,
        fips=[6] * 6,
        nper=[4] * 6,
        kids=[2] * 6,
        adults=[2] * 6,
        cash=[cutoff] * 3 + [cutoff - 1] * 3,
    )
    bundle["cohabiting"].update(ten=[1, 2, 3] * 2, geo10k=geo * 2)
    result = evaluate_microcosm_measure(year, spec, bundle)
    assert result["owner_with_mortgage_pct"] == 50
    assert result["owner_without_mortgage_pct"] == 50
    assert result["renter_pct"] == 50

    # New bundles can specify their own shares. These factors encode
    # the same 1.5 rent ratio with different illustrative shares.
    bundle["geoadj_housing_share"] = {
        "owner_with_mortgage": 0.40,
        "owner_without_mortgage": 0.32,
        "renter": 0.42,
    }
    bundle["cohabiting"]["geo10k"] = [12000, 11600, 12100] * 2
    assert evaluate_microcosm_measure(year, spec, bundle) == result
