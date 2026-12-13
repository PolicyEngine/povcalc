"""Property tests for the UK measure engine on seeded random bundles.

The bundles and the ``ref`` are synthetic and built inline, so these tests
need no other UK piece and no policyengine-uk.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from povcalc.uk.engine import (
    compute_uk_resources,
    equivalence_factors,
    evaluate_uk_measure,
    weighted_median,
)
from povcalc.uk.spec import build_uk_presets

SCALE = 100
POSITIVE = {
    "emp": "include_employment_income",
    "semp": "include_self_employment_income",
    "inv": "include_investment_income",
    "ppen": "include_private_pension_income",
    "ptrans": "include_private_transfers",
    "sp": "include_state_pension",
    "uc": "include_universal_credit",
    "legacy": "include_legacy_means_tested",
    "pc": "include_pension_credit",
    "cb": "include_child_benefit",
    "scp": "include_scottish_child_payment",
    "disab": "include_disability_benefits",
    "carer": "include_carer_benefits",
    "contrib": "include_contributory_benefits",
    "othben": "include_other_benefits",
    "cts": "include_council_tax_support",
    "inkind": "include_inkind_benefits",
}
NEGATIVE = {
    "tloss": "include_self_employment_income",
    "it": "deduct_income_tax",
    "ni": "deduct_national_insurance",
    "ct": "deduct_council_tax",
    "pencon": "deduct_pension_contributions",
    "slr": "deduct_student_loan_repayments",
    "maint": "deduct_maintenance_paid",
}
ALWAYS = {"oth_add": 1, "oth_sub": -1}
HOUSING = ("rent", "water", "mortint", "strins", "svc")
OTHER = ("mortcap", "childcare", "energy", "liquid")
COUNTRIES = ["ENGLAND", "WALES", "SCOTLAND", "NORTHERN_IRELAND"]
REGIONS = [
    "NORTH_EAST",
    "NORTH_WEST",
    "YORKSHIRE",
    "EAST_MIDLANDS",
    "WEST_MIDLANDS",
    "EAST_OF_ENGLAND",
    "LONDON",
    "SOUTH_EAST",
    "SOUTH_WEST",
    "WALES",
    "SCOTLAND",
    "NORTHERN_IRELAND",
]
REGION_COUNTRY = [0] * 9 + [1, 2, 3]
CODES = {
    "region": REGIONS,
    "country": COUNTRIES,
    "tenure": ["A", "B", "C", "D", "E"],
    "famtype": ["S", "C", "L", "CC", "M"],
    "work": ["W", "SW", "NW", "P"],
    "mis_type": ["ONE"],
}


def make_ref() -> dict:
    groups = {c: {"flag": f, "sign": 1} for c, f in POSITIVE.items()}
    groups.update({c: {"flag": f, "sign": -1} for c, f in NEGATIVE.items()})
    groups.update({c: {"flag": None, "sign": s} for c, s in ALWAYS.items()})
    return {
        "methods": {
            "headline_median_share": 0.6,
            "deep_median_share_40": 0.4,
            "deep_median_share_50": 0.5,
            "broad_median_share_70": 0.7,
            "smc_median_share": 0.55,
            "smc_smoothing_years": 3,
            "mis_below_75_budget_share": 0.75,
            "energy_burden_share": 0.1,
            "weeks_per_year": 52,
            "median_convention": "inverse_cdf",
        },
        "equivalence_scales": {
            "modified_oecd": {
                "bhc": {
                    "first_adult": 0.67,
                    "other_adult": 0.33,
                    "child_14_plus": 0.33,
                    "child_under_14": 0.2,
                },
                "ahc": {
                    "first_adult": 0.58,
                    "other_adult": 0.42,
                    "child_14_plus": 0.42,
                    "child_under_14": 0.2,
                },
            },
        },
        "medians_and_lines": {
            "published_median_week": {
                "bhc": {"2010": 400.0, "2024": 700.0},
                "ahc": {"2010": 350.0, "2024": 600.0},
            },
            "absolute_line_week": {
                "fye2025": {"bhc": {"2024": 420.0}, "ahc": {"2024": 360.0}},
                "fye2011": {"bhc": {"2024": 330.0}, "ahc": {"2024": 280.0}},
            },
            "anchor_year": {"fye2025": 2024, "fye2011": 2010},
        },
        "inflation_indices": {
            "hbai_deflator": {
                "bhc": {"2010": 80.0, "2024": 100.0},
                "ahc": {"2010": 75.0, "2024": 100.0},
            }
        },
        "budgets": {"mis": {"2024": {"ONE": 300.0}}},
        "component_groups": groups,
    }


def random_bundle(seed: int = 11, n: int = 400, money_scale: int = 1):
    rng = np.random.default_rng(seed)
    adults = rng.integers(1, 4, n)
    under14 = rng.integers(0, 3, n)
    over14 = rng.integers(0, 2, n)
    pens = np.minimum(adults, rng.integers(0, 3, n) * (rng.random(n) < 0.3))
    w = rng.integers(1, 400, n)
    w[rng.random(n) < 0.05] = 0
    nper = adults + under14 + over14
    region = rng.integers(0, 12, n)
    u = {
        "w_all": (w * nper).tolist(),
        "w_child": (w * (under14 + over14)).tolist(),
        "w_wa": (w * (adults - pens)).tolist(),
        "w_pen": (w * pens).tolist(),
        "w_dis": (w * nper * (rng.random(n) < 0.2)).tolist(),
        "w_inwork": (w * nper * (rng.random(n) < 0.6)).tolist(),
        "nper": nper.tolist(),
        "n_adult": adults.tolist(),
        "n_ch_u14": under14.tolist(),
        "n_ch_14p": over14.tolist(),
        "n_pen": pens.tolist(),
        "region": region.tolist(),
        "country": [REGION_COUNTRY[r] for r in region],
        "tenure": rng.integers(0, 5, n).tolist(),
        "famtype": rng.integers(0, 5, n).tolist(),
        "work": rng.integers(0, 4, n).tolist(),
        "mis_type": rng.integers(-1, 1, n).tolist(),
    }
    for col in POSITIVE:
        values = rng.integers(0, 20000, n) * (rng.random(n) < 0.5)
        u[col] = (values * money_scale).tolist()
    for col in [*NEGATIVE, *ALWAYS, *HOUSING, *OTHER]:
        values = rng.integers(0, 3000, n) * (rng.random(n) < 0.5)
        u[col] = (values * money_scale).tolist()
    u["resid_bhc"] = (rng.integers(-3, 4, n) * money_scale).tolist()
    return {
        "year": 2024,
        "base_year": 2024,
        "weight_scale": SCALE,
        "codes": CODES,
        "household": u,
    }


@pytest.fixture(scope="module")
def ref():
    return make_ref()


@pytest.fixture(scope="module")
def presets(ref):
    return build_uk_presets(ref["methods"])


@pytest.fixture(scope="module")
def bundle():
    return random_bundle()


@pytest.mark.parametrize("preset", ["hbai_relative_bhc", "hbai_absolute_ahc"])
def test_rate_monotone_in_median_share(preset, bundle, ref, presets):
    rates = [
        evaluate_uk_measure(
            bundle, replace(presets[preset], median_share=s), ref=ref
        )["all_pct"]
        for s in (0.3, 0.4, 0.5, 0.6, 0.7, 0.9, 1.2)
    ]
    assert rates == sorted(rates)
    assert rates[0] < rates[-1]


@pytest.mark.parametrize("preset", ["hbai_relative_ahc", "mis_below"])
def test_rate_monotone_in_threshold_multiplier(preset, bundle, ref, presets):
    rates = [
        evaluate_uk_measure(
            bundle, replace(presets[preset], threshold_multiplier=m), ref=ref
        )["all_pct"]
        for m in (0, 0.5, 0.8, 1, 1.25, 2)
    ]
    assert rates == sorted(rates)
    assert rates[0] == 0


def test_group_counts_sum_to_total(bundle, ref, presets):
    res = evaluate_uk_measure(bundle, presets["hbai_relative_ahc"], ref=ref)
    for key in (
        "by_country",
        "by_region",
        "by_tenure",
        "by_family_type",
        "by_work_status",
    ):
        cells = res[key].values()
        assert sum(c["poor_thousands"] for c in cells) == pytest.approx(
            res["poor_thousands"]
        )
        assert sum(c["universe_thousands"] for c in cells) == pytest.approx(
            res["universe_thousands"]
        )
        assert sum(c["n_units"] for c in cells) == res["n_units"]
    u = bundle["household"]
    w = {k: np.asarray(u[k]) for k in ("w_all", "w_child", "w_wa", "w_pen")}
    assert np.array_equal(w["w_child"] + w["w_wa"] + w["w_pen"], w["w_all"])
    total = sum(
        res[f"{g}_pct"] * w[c].sum()
        for g, c in (
            ("child", "w_child"),
            ("working_age", "w_wa"),
            ("pensioner", "w_pen"),
        )
    )
    assert total / w["w_all"].sum() == pytest.approx(res["all_pct"])


@pytest.mark.parametrize(
    "preset", ["hbai_relative_bhc", "hbai_relative_ahc_50", "smc_style"]
)
def test_scaling_every_income_leaves_relative_rates_unchanged(
    preset, ref, presets
):
    ref = dict(ref)
    ref["equivalence_scales"] = dict(
        ref["equivalence_scales"],
        smc={
            "any": {
                "first_adult": 1.0,
                "other_adult": 0.5,
                "child_14_plus": 0.5,
                "child_under_14": 0.3,
            }
        },
    )
    spec = presets[preset]
    base = evaluate_uk_measure(random_bundle(), spec, ref=ref)
    scaled = evaluate_uk_measure(random_bundle(money_scale=4), spec, ref=ref)
    for key in ("all_pct", "child_pct", "deep_50_pct", "fgt1_pct"):
        assert scaled[key] == pytest.approx(base[key], abs=1e-9), key
    assert scaled["median_annual"] == 4 * base["median_annual"]


@pytest.mark.parametrize("column", sorted(POSITIVE))
def test_removing_income_under_a_fixed_line_weakly_raises_poverty(
    column, ref, presets
):
    # resid_bhc drops out with any flag change, so zero it to isolate the
    # column; self-employment also governs the trading-loss deduction, so
    # zero the loss too.
    bundle = random_bundle()
    u = bundle["household"]
    u["resid_bhc"] = [0] * len(u["resid_bhc"])
    u["tloss"] = [0] * len(u["tloss"])
    spec = presets["hbai_relative_bhc"]
    base = evaluate_uk_measure(bundle, spec, ref=ref)
    without = evaluate_uk_measure(
        bundle,
        replace(spec, **{POSITIVE[column]: False}),
        ref=ref,
        fixed_line=base["line_annual"],
    )
    assert without["line_mode"] == "fixed"
    assert without["line_annual"] == base["line_annual"]
    for key in ("all_pct", "child_pct", "fgt1_pct", "fgt2_pct"):
        assert without[key] >= base[key], key


def test_geography_restriction_with_uk_and_local_median(bundle, ref, presets):
    spec = presets["hbai_relative_bhc"]
    u = bundle["household"]
    res = compute_uk_resources(bundle, spec, ref=ref)
    eq = res / equivalence_factors(bundle, spec, ref=ref)
    w = np.asarray(u["w_all"])
    scot = np.asarray(u["country"]) == 2
    uk_median = weighted_median(eq, w)
    local_median = weighted_median(eq[scot], w[scot])

    def rate(line):
        poor = scot & (eq < line)
        return 100 * w[poor].sum() / w[scot].sum()

    uk_line = evaluate_uk_measure(
        bundle, replace(spec, geography="scotland"), ref=ref
    )
    local = evaluate_uk_measure(
        bundle,
        replace(
            spec, geography="scotland", median_geography="same_as_geography"
        ),
        ref=ref,
    )
    assert uk_line["median_annual"] == uk_median
    assert local["median_annual"] == local_median
    assert uk_line["all_pct"] == pytest.approx(rate(0.6 * uk_median))
    assert local["all_pct"] == pytest.approx(rate(0.6 * local_median))


def test_region_geography_matches_its_nation_for_scotland(
    bundle, ref, presets
):
    spec = presets["hbai_relative_ahc"]
    nation = evaluate_uk_measure(
        bundle, replace(spec, geography="scotland"), ref=ref
    )
    region = evaluate_uk_measure(
        bundle, replace(spec, geography="SCOTLAND"), ref=ref
    )
    assert nation["all_pct"] == region["all_pct"]


def test_fixed_line_equal_to_floating_line_gives_same_result(
    bundle, ref, presets
):
    spec = presets["hbai_relative_ahc"]
    floating = evaluate_uk_measure(bundle, spec, ref=ref)
    fixed = evaluate_uk_measure(
        bundle, spec, ref=ref, fixed_line=floating["line_annual"]
    )
    for key in ("all_pct", "child_pct", "fgt2_pct", "poor_thousands"):
        assert fixed[key] == floating[key]


def test_deep_below_headline_below_near(bundle, ref, presets):
    res = evaluate_uk_measure(bundle, presets["hbai_relative_bhc"], ref=ref)
    assert res["deep_50_pct"] <= res["all_pct"] <= res["near_200_pct"]
    assert 0 <= res["fgt2_pct"] <= res["fgt1_pct"] <= res["all_pct"]
