"""Tests for the UK measure engine on an inline ten-unit bundle.

Every reference value here is a synthetic test value in the shape of the
``ref`` contract (design Amendment A2.3), not a real policy value. The
tests need neither policyengine-uk nor any other UK piece.
"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from povcalc.uk import engine as eng
from povcalc.uk.bundle import REPORTED_GROUPS, SCHEMA
from povcalc.uk.engine import (
    compute_uk_resources,
    compute_uk_thresholds,
    equivalence_factors,
    evaluate_uk_inflation_index_sweep,
    evaluate_uk_measure,
    weighted_median,
)
from povcalc.uk.spec import (
    STATE_SUPPORT_FLAGS,
    UKPovertyMeasure,
    build_uk_presets,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/fixtures/uk/units_uk_fixture.json"

WEEKS = 52
SCALE = 100

GROUPS = {
    "emp": ("include_employment_income", 1),
    "semp": ("include_self_employment_income", 1),
    "tloss": ("include_self_employment_income", -1),
    "inv": ("include_investment_income", 1),
    "ppen": ("include_private_pension_income", 1),
    "ptrans": ("include_private_transfers", 1),
    "sp": ("include_state_pension", 1),
    "uc": ("include_universal_credit", 1),
    "legacy": ("include_legacy_means_tested", 1),
    "pc": ("include_pension_credit", 1),
    "cb": ("include_child_benefit", 1),
    "scp": ("include_scottish_child_payment", 1),
    "disab": ("include_disability_benefits", 1),
    "carer": ("include_carer_benefits", 1),
    "contrib": ("include_contributory_benefits", 1),
    "othben": ("include_other_benefits", 1),
    "cts": ("include_council_tax_support", 1),
    "inkind": ("include_inkind_benefits", 1),
    "oth_add": (None, 1),
    "it": ("deduct_income_tax", -1),
    "ni": ("deduct_national_insurance", -1),
    "ct": ("deduct_council_tax", -1),
    "pencon": ("deduct_pension_contributions", -1),
    "slr": ("deduct_student_loan_repayments", -1),
    "maint": ("deduct_maintenance_paid", -1),
    "oth_sub": (None, -1),
}
HOUSING = ("rent", "water", "mortint", "strins", "svc")
OTHER = ("mortcap", "childcare", "energy", "liquid")

CODES = {
    "region": [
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
    ],
    "country": ["ENGLAND", "WALES", "SCOTLAND", "NORTHERN_IRELAND"],
    "tenure": [
        "RENT_FROM_COUNCIL",
        "RENT_FROM_HA",
        "RENT_PRIVATELY",
        "OWNED_OUTRIGHT",
        "OWNED_WITH_MORTGAGE",
    ],
    "famtype": [
        "SINGLE",
        "COUPLE_NO_CHILDREN",
        "LONE_PARENT",
        "COUPLE_WITH_CHILDREN",
        "MULTI_UNIT",
    ],
    "work": [
        "ALL_ADULTS_WORKING",
        "SOME_WORKING",
        "WORKLESS",
        "PENSIONER_HOUSEHOLD",
    ],
    "mis_type": [
        "SINGLE_WORKING_AGE",
        "COUPLE_WORKING_AGE",
        "LONE_PARENT_2",
        "SINGLE_PENSIONER",
        "COUPLE_PENSIONER",
    ],
}


def make_ref(*, wrapped_groups: bool = False) -> dict:
    """A synthetic ``ref`` in the A2.3 shape."""
    groups = {
        col: {"flag": flag, "sign": sign, "variables": [col]}
        for col, (flag, sign) in GROUPS.items()
    }
    return {
        "methods": {
            "headline_median_share": {"value": 0.6, "source": "test"},
            "deep_median_share_40": {"value": 0.4, "source": "test"},
            "deep_median_share_50": {"value": 0.5, "source": "test"},
            "broad_median_share_70": {"value": 0.7, "source": "test"},
            "smc_median_share": {"value": 0.55, "source": "test"},
            "smc_smoothing_years": {"value": 3, "source": "test"},
            "mis_below_75_budget_share": {"value": 0.75, "source": "test"},
            "energy_burden_share": {"value": 0.1, "source": "test"},
            "weeks_per_year": {"value": WEEKS, "source": "test"},
            "median_convention": {"value": "inverse_cdf", "source": "test"},
            "weight_scale": {"value": SCALE, "source": "test"},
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
                "form": "additive",
                "source": "test",
            },
            "oecd_original": {
                "any": {
                    "first_adult": 1.0,
                    "other_adult": 0.7,
                    "child_14_plus": 0.7,
                    "child_under_14": 0.5,
                },
                "form": "additive",
                "source": "test",
            },
            "square_root": {
                "any": {
                    "first_adult": 1.0,
                    "other_adult": 1.0,
                    "child_14_plus": 1.0,
                    "child_under_14": 1.0,
                },
                "form": "power",
                "exponent": 0.5,
                "source": "test",
            },
            "smc": {
                "any": {
                    "first_adult": 1.0,
                    "other_adult": 0.5,
                    "child_14_plus": 0.5,
                    "child_under_14": 0.25,
                },
                "form": "additive",
                "source": "test",
            },
        },
        "medians_and_lines": {
            "published_median_week": {
                "bhc": {"2010": 400.0, "2024": 700.0},
                "ahc": {"2010": 350.0, "2024": 600.0},
            },
            "absolute_line_week": {
                "fye2025": {
                    "bhc": {"2024": 420.0, "2025": 430.0},
                    "ahc": {"2024": 360.0, "2025": 370.0},
                },
                "fye2011": {
                    "bhc": {"2024": 330.0},
                    "ahc": {"2024": 280.0},
                },
            },
            "anchor_year": {"fye2025": 2024, "fye2011": 2010},
        },
        "inflation_indices": {
            "hbai_deflator": {
                "bhc": {"2010": 80.0, "2024": 100.0, "2025": 104.0},
                "ahc": {"2010": 75.0, "2024": 100.0, "2025": 105.0},
                "projection_from": 2025,
                "source": "test",
            },
            "cpi": {
                "bhc": {"2010": 70.0, "2024": 100.0, "2025": 102.0},
                "ahc": {"2010": 70.0, "2024": 100.0, "2025": 102.0},
                "projection_from": 2025,
                "source": "test",
            },
        },
        "budgets": {
            "mis": {
                "2024": {
                    "SINGLE_WORKING_AGE": 300.0,
                    "COUPLE_WORKING_AGE": 500.0,
                    "LONE_PARENT_2": 550.0,
                    "SINGLE_PENSIONER": 250.0,
                }
            },
            "destitution": {"2024": {"SINGLE_WORKING_AGE": 100.0}},
        },
        "component_groups": (
            {"description": "test", "groups": groups}
            if wrapped_groups
            else groups
        ),
    }


# One dict per unit: composition, codes, weights and the money columns that
# are not zero. ``target`` is the pre-reset BHC income the model would give;
# resid_bhc makes up any difference from the rounded columns.
UNITS = [
    # 0 couple, no children, renting privately, England
    dict(
        w=300,
        ad=2,
        ch=(0, 0),
        pen=0,
        region=6,
        country=0,
        tenure=2,
        famtype=1,
        work=0,
        dis=0,
        mis=1,
        target=24000,
        emp=30000,
        it=3000,
        ni=1500,
        ct=1500,
        rent=6000,
        water=500,
        energy=1800,
        childcare=0,
    ),
    # 1 single pensioner, owner
    dict(
        w=200,
        ad=1,
        ch=(0, 0),
        pen=1,
        region=1,
        country=0,
        tenure=3,
        famtype=0,
        work=3,
        dis=1,
        mis=3,
        target=12001,
        sp=11000,
        pc=2000,
        ct=1000,
        energy=1500,
        liquid=4000,
    ),
    # 2 lone parent, two children under 14, social renter
    dict(
        w=150,
        ad=1,
        ch=(2, 0),
        pen=0,
        region=2,
        country=0,
        tenure=0,
        famtype=2,
        work=0,
        dis=0,
        mis=2,
        target=20999,
        emp=12000,
        uc=8000,
        cb=2000,
        ni=200,
        ct=800,
        rent=9000,
        childcare=3000,
        energy=1400,
    ),
    # 3 self-employed with a trading loss: negative pre-reset income
    dict(
        w=100,
        ad=1,
        ch=(0, 0),
        pen=0,
        region=7,
        country=0,
        tenure=2,
        famtype=0,
        work=0,
        dis=0,
        mis=0,
        target=-5000,
        semp=1000,
        tloss=6000,
        rent=3000,
        energy=900,
    ),
    # 4 couple, one child under 14 and one aged 14 or over, mortgage
    dict(
        w=250,
        ad=2,
        ch=(1, 1),
        pen=0,
        region=8,
        country=0,
        tenure=4,
        famtype=3,
        work=0,
        dis=0,
        mis=-1,
        target=30500,
        emp=40000,
        it=5000,
        ni=2500,
        cb=2000,
        ct=2000,
        pencon=2000,
        mortint=3000,
        mortcap=4000,
        strins=200,
        energy=2000,
    ),
    # 5 single disabled adult, private renter, Wales
    dict(
        w=120,
        ad=1,
        ch=(0, 0),
        pen=0,
        region=9,
        country=1,
        tenure=2,
        famtype=0,
        work=2,
        dis=1,
        mis=0,
        target=9000,
        uc=5000,
        disab=4000,
        cts=900,
        ct=900,
        rent=7000,
        svc=300,
        energy=1700,
    ),
    # 6 pensioner couple, owner, Northern Ireland
    dict(
        w=180,
        ad=2,
        ch=(0, 0),
        pen=2,
        region=11,
        country=3,
        tenure=3,
        famtype=1,
        work=3,
        dis=0,
        mis=4,
        target=27500,
        sp=20000,
        ppen=10000,
        inv=1000,
        it=1500,
        ct=2000,
        energy=2100,
    ),
    # 7 three adults (multi-benefit-unit household), private renter
    dict(
        w=90,
        ad=3,
        ch=(0, 0),
        pen=0,
        region=6,
        country=0,
        tenure=2,
        famtype=4,
        work=1,
        dis=0,
        mis=-1,
        target=37000,
        emp=50000,
        it=7000,
        ni=3500,
        ct=2500,
        rent=12000,
        energy=2500,
    ),
    # 8 zero weight: never counted
    dict(
        w=0,
        ad=1,
        ch=(0, 0),
        pen=0,
        region=0,
        country=0,
        tenure=2,
        famtype=0,
        work=2,
        dis=0,
        mis=0,
        target=1000,
        uc=1000,
        energy=500,
    ),
    # 9 Scottish family, couple with two children under 14
    dict(
        w=130,
        ad=2,
        ch=(2, 0),
        pen=0,
        region=10,
        country=2,
        tenure=1,
        famtype=3,
        work=1,
        dis=0,
        mis=-1,
        target=22200,
        emp=15000,
        uc=6000,
        scp=1300,
        cb=1300,
        ni=300,
        ct=1100,
        rent=6500,
        energy=1600,
    ),
]


def make_bundle(units=UNITS, *, year: int = 2024, base_year: int = 2024):
    cols: dict[str, list] = {}

    def put(name, value):
        cols.setdefault(name, []).append(value)

    for unit in units:
        u14, o14 = unit["ch"]
        nper = unit["ad"] + u14 + o14
        w = unit["w"]
        pen = unit["pen"]
        put("w_all", w * nper)
        put("w_child", w * (u14 + o14))
        put("w_wa", w * (unit["ad"] - pen))
        put("w_pen", w * pen)
        put("w_dis", w * nper * unit["dis"])
        put("w_inwork", w * nper * (unit["work"] in (0, 1)))
        put("nper", nper)
        put("n_adult", unit["ad"])
        put("n_ch_u14", u14)
        put("n_ch_14p", o14)
        put("n_pen", pen)
        put("hage", 40)
        for key in ("region", "country", "tenure", "famtype", "work"):
            put(key, unit[key])
        put("any_dis", unit["dis"])
        put("mis_type", unit["mis"])
        total = 0
        for col, (_, sign) in GROUPS.items():
            value = unit.get(col, 0)
            put(col, value)
            total += sign * value
        for col in HOUSING + OTHER:
            put(col, unit.get(col, 0))
        put("resid_bhc", unit["target"] - total)
    for group in REPORTED_GROUPS:
        cols[f"mod_{group}"] = list(cols[group])
        cols[f"rep_{group}"] = list(cols[group])
    # reported benefits on unit 2: reported UC lower than modelled
    cols["rep_uc"][2] = 7000
    cols["src"] = list(range(len(units)))
    bhc_pre = [u["target"] for u in units]
    bhc = [max(0, v) for v in bhc_pre]
    housing = [sum(cols[c][i] for c in HOUSING) for i in range(len(units))]
    ahc = [b - h for b, h in zip(bhc, housing)]
    return {
        "schema": SCHEMA,
        "country": "uk",
        "year": year,
        "fiscal_year_label": f"FYE {year + 1}",
        "synthetic": True,
        "weight_scale": SCALE,
        "base_year": base_year,
        "codes": CODES,
        "household": cols,
        "pe": {"bhc_pre": bhc_pre, "bhc": bhc, "ahc": ahc},
    }


@pytest.fixture
def ref():
    return make_ref()


@pytest.fixture
def bundle():
    return make_bundle()


@pytest.fixture
def presets(ref):
    return build_uk_presets(ref["methods"])


def _eq(bundle, spec, ref):
    res = compute_uk_resources(bundle, spec, ref=ref)
    return res / equivalence_factors(bundle, spec, ref=ref)


def _w(bundle):
    return np.asarray(bundle["household"]["w_all"])


# ---------------------------------------------------------------- resources


def test_resources_reproduce_model_bhc_and_ahc(bundle, ref, presets):
    bhc = compute_uk_resources(bundle, presets["hbai_relative_bhc"], ref=ref)
    ahc = compute_uk_resources(bundle, presets["hbai_relative_ahc"], ref=ref)
    assert bhc.tolist() == bundle["pe"]["bhc"]
    assert ahc.tolist() == bundle["pe"]["ahc"]


def test_wrapped_component_groups_read_the_same(bundle, presets):
    plain = compute_uk_resources(
        bundle, presets["hbai_relative_bhc"], ref=make_ref()
    )
    wrapped = compute_uk_resources(
        bundle,
        presets["hbai_relative_bhc"],
        ref=make_ref(wrapped_groups=True),
    )
    assert plain.tolist() == wrapped.tolist()


def test_zero_reset_and_negative_ahc(bundle, ref, presets):
    spec = presets["hbai_relative_bhc"]
    res = compute_uk_resources(bundle, spec, ref=ref)
    assert res[3] == 0
    no_reset = replace(spec, reset_negative_bhc_to_zero=False)
    raw = compute_uk_resources(bundle, no_reset, ref=ref)
    assert raw.tolist() == bundle["pe"]["bhc_pre"]
    ahc = compute_uk_resources(bundle, presets["hbai_relative_ahc"], ref=ref)
    # AHC is taken from BHC after the reset, so it can be negative.
    assert ahc[3] == -3000


def _random_bundle(seed=7, n=12):
    rng = np.random.default_rng(seed)
    b = make_bundle()
    u = b["household"]
    n = len(u["w_all"])
    for col in [*GROUPS, *HOUSING, *OTHER, "resid_bhc"]:
        u[col] = rng.integers(1, 5000, size=n).tolist()
    return b


@pytest.mark.parametrize("column", [c for c, g in GROUPS.items() if g[0]])
def test_each_flag_moves_resources_by_its_column(column, ref, presets):
    b = _random_bundle()
    u = b["household"]
    flag = GROUPS[column][0]
    base = presets["hbai_relative_bhc"]
    base = replace(base, reset_negative_bhc_to_zero=False)
    res0 = compute_uk_resources(b, base, ref=ref)
    res1 = compute_uk_resources(b, replace(base, **{flag: False}), ref=ref)
    # Turning a flag off removes the columns it governs and nothing else:
    # the rounding residual stays.
    governed = [c for c, (f, _) in GROUPS.items() if f == flag]
    expected = sum(
        GROUPS[c][1] * np.asarray(u[c], dtype=float) for c in governed
    )
    assert np.array_equal(res0 - res1, expected)


@pytest.mark.parametrize(
    "overrides, columns, sign",
    [
        ({"housing_costs": "hbai"}, HOUSING, -1),
        (
            {"housing_costs": "hbai_plus_mortgage_capital"},
            (*HOUSING, "mortcap"),
            -1,
        ),
        ({"deduct_childcare": True}, ("childcare",), -1),
        ({"deduct_energy_costs": True}, ("energy",), -1),
        ({"add_liquid_assets": True}, ("liquid",), 1),
    ],
)
def test_cost_toggles_move_resources_by_their_columns(
    overrides, columns, sign, ref, presets
):
    b = _random_bundle()
    u = b["household"]
    base = replace(
        presets["hbai_relative_bhc"], reset_negative_bhc_to_zero=False
    )
    res0 = compute_uk_resources(b, base, ref=ref)
    res1 = compute_uk_resources(b, replace(base, **overrides), ref=ref)
    expected = sign * sum(np.asarray(u[c], dtype=float) for c in columns)
    assert np.array_equal(res1 - res0, expected)


def test_reported_benefits_swap_modelled_for_reported(bundle, ref, presets):
    raw = replace(
        presets["hbai_relative_bhc"], reset_negative_bhc_to_zero=False
    )
    reported = replace(raw, benefit_source="reported")
    diff = compute_uk_resources(bundle, reported, ref=ref) - (
        compute_uk_resources(bundle, raw, ref=ref)
    )
    assert diff.tolist() == [0, 0, -1000] + [0] * (len(diff) - 3)


def test_reported_benefits_replace_only_the_groups_the_spec_counts(
    bundle, ref, presets
):
    # Universal Credit is the only group whose reported amount differs.
    for changes in (
        {"include_universal_credit": False},
        {flag: False for flag in STATE_SUPPORT_FLAGS},
    ):
        modelled = replace(presets["hbai_relative_bhc"], **changes)
        reported = replace(modelled, benefit_source="reported")
        assert np.array_equal(
            compute_uk_resources(bundle, reported, ref=ref),
            compute_uk_resources(bundle, modelled, ref=ref),
        )


def test_reported_benefits_need_the_group_columns(bundle, ref, presets):
    del bundle["household"]["rep_uc"]
    spec = replace(presets["hbai_relative_bhc"], benefit_source="reported")
    with pytest.raises(ValueError, match="rep_uc"):
        compute_uk_resources(bundle, spec, ref=ref)


def test_reported_benefits_refused_outside_base_year(ref, presets):
    later = make_bundle(year=2025, base_year=2024)
    rep = replace(presets["hbai_relative_bhc"], benefit_source="reported")
    with pytest.raises(ValueError, match="base year"):
        compute_uk_resources(later, rep, ref=ref)


def test_missing_benefit_unit_table_is_refused(bundle, ref, presets):
    spec = replace(presets["hbai_relative_bhc"], unit="benefit_unit")
    with pytest.raises(ValueError, match="benefit_unit"):
        evaluate_uk_measure(bundle, spec, ref=ref)


# ---------------------------------------------------------- equivalisation

COMPOSITIONS = [
    # adults, under 14, 14 plus
    (1, 0, 0),
    (2, 0, 0),
    (1, 2, 0),
    (2, 1, 1),
    (3, 0, 0),
    (0, 1, 0),
]


def _comp_bundle():
    units = [
        dict(
            w=1,
            ad=a,
            ch=(c, o),
            pen=0,
            region=0,
            country=0,
            tenure=0,
            famtype=0,
            work=0,
            dis=0,
            mis=0,
            target=1000,
        )
        for a, c, o in COMPOSITIONS
    ]
    return make_bundle(units)


def _expected_factor(weights, a, c, o, exponent=1.0, normalise=True):
    total = (
        weights["first_adult"]
        + weights["other_adult"] * max(a - 1, 0)
        + weights["child_14_plus"] * o
        + weights["child_under_14"] * c
    )
    couple = weights["first_adult"] + weights["other_adult"]
    total, couple = total**exponent, couple**exponent
    return total / couple if normalise else total


@pytest.mark.parametrize(
    "scale, housing, key, variant, exponent, normalise",
    [
        ("modified_oecd", "none", "modified_oecd", "bhc", 1.0, False),
        ("modified_oecd", "hbai", "modified_oecd", "ahc", 1.0, False),
        ("modified_oecd_bhc", "hbai", "modified_oecd", "bhc", 1.0, False),
        ("modified_oecd_ahc", "none", "modified_oecd", "ahc", 1.0, False),
        ("oecd_original", "none", "oecd_original", "any", 1.0, True),
        ("square_root", "none", "square_root", "any", 0.5, True),
        ("smc", "hbai", "smc", "any", 1.0, True),
    ],
)
def test_equivalence_factors_by_scale(
    scale, housing, key, variant, exponent, normalise, ref
):
    b = _comp_bundle()
    spec = UKPovertyMeasure(
        "t",
        "t",
        equivalence_scale=scale,
        housing_costs=housing,
        median_share=0.6,
    )
    got = equivalence_factors(b, spec, ref=ref)
    weights = ref["equivalence_scales"][key][variant]
    expected = [
        _expected_factor(weights, *comp, exponent, normalise)
        for comp in COMPOSITIONS
    ]
    assert got.tolist() == pytest.approx(expected, rel=1e-12)


def test_modified_oecd_matches_model_formula_exactly(ref):
    b = _comp_bundle()
    spec = UKPovertyMeasure("t", "t", median_share=0.6)
    got = equivalence_factors(b, spec, ref=ref)
    w = ref["equivalence_scales"]["modified_oecd"]["bhc"]
    # The household_equivalisation_bhc formula, term by term.
    for factor, (a, c, o) in zip(got, COMPOSITIONS):
        model = (
            w["first_adult"]
            + w["other_adult"] * max(a - 1, 0)
            + w["child_14_plus"] * o
            + w["child_under_14"] * c
        )
        assert factor == model
    # A childless couple is the reference household.
    assert got[1] == 1.0


def test_none_and_per_capita_scales(ref):
    b = _comp_bundle()
    none = UKPovertyMeasure("t", "t", equivalence_scale="none")
    assert equivalence_factors(b, none, ref=ref).tolist() == [1.0] * 6
    per = UKPovertyMeasure("t", "t", equivalence_scale="per_capita")
    expected = [(a + c + o) / 2 for a, c, o in COMPOSITIONS]
    assert equivalence_factors(b, per, ref=ref).tolist() == expected


def test_missing_scale_is_refused(ref):
    b = _comp_bundle()
    del ref["equivalence_scales"]["smc"]
    spec = UKPovertyMeasure("t", "t", equivalence_scale="smc")
    with pytest.raises(ValueError, match="smc"):
        equivalence_factors(b, spec, ref=ref)


# ------------------------------------------------------------------ median


@pytest.mark.parametrize(
    "values, weights, expected",
    [
        ([1, 2, 3], [1, 1, 1], 2),
        # Exactly half the weight at 2: the inverse CDF takes 2, no
        # interpolation towards 3.
        ([1, 2, 3, 4], [1, 1, 1, 1], 2),
        ([4, 3, 2, 1], [1, 1, 1, 1], 2),
        ([5, 5, 5, 1], [1, 1, 1, 1], 5),
        ([10, 20, 30], [1, 1, 2], 20),
        ([10, 20, 30], [1, 1, 3], 30),
        ([7], [3], 7),
        ([10, 20, 30], [0, 1, 1], 20),
        ([-5, 0, 0, 8], [2, 1, 1, 4], 0),
        ([1.5, 2.5], [1.0, 3.0], 2.5),
    ],
)
def test_weighted_median_hand_cases(values, weights, expected):
    got = weighted_median(np.array(values), np.array(weights))
    assert got == expected


def test_weighted_median_edge_cases():
    assert math.isnan(weighted_median(np.array([1, 2]), np.array([0, 0])))
    with pytest.raises(ValueError, match="convention"):
        weighted_median(np.array([1]), np.array([1]), "interpolated")
    with pytest.raises(ValueError, match="length"):
        weighted_median(np.array([1, 2]), np.array([1]))


def test_weighted_median_matches_microdf():
    microdf = pytest.importorskip("microdf")
    rng = np.random.default_rng(3)
    for _ in range(50):
        n = int(rng.integers(1, 40))
        values = rng.integers(-50, 50, size=n).astype(float)
        weights = rng.integers(0, 6, size=n)
        if weights.sum() == 0:
            continue
        ms = microdf.MicroSeries(values, weights=weights)
        assert weighted_median(values, weights) == float(ms.median())


# ------------------------------------------------------------------ lines


def test_relative_line_is_share_of_person_weighted_median(
    bundle, ref, presets
):
    spec = presets["hbai_relative_bhc"]
    eq = _eq(bundle, spec, ref)
    median = weighted_median(eq, _w(bundle))
    res = evaluate_uk_measure(bundle, spec, ref=ref)
    assert res["median_annual"] == median
    assert res["line_annual"] == 0.6 * median
    assert res["line_week"] == 0.6 * median / WEEKS
    assert res["line_source"] == "model"
    assert res["line_mode"] == "floating"
    poor = (eq < 0.6 * median) & (_w(bundle) > 0)
    w = _w(bundle)
    assert res["all_pct"] == pytest.approx(
        100 * w[poor].sum() / w.sum(), abs=1e-12
    )


def test_published_median_line(bundle, ref, presets):
    spec = replace(presets["hbai_relative_ahc"], median_source="published")
    res = evaluate_uk_measure(bundle, spec, ref=ref)
    assert res["line_annual"] == 0.6 * (600.0 * WEEKS)
    assert res["line_source"] == "published_median"


def test_published_median_missing_year_is_refused(ref, presets):
    later = make_bundle(year=2025)
    spec = replace(presets["hbai_relative_bhc"], median_source="published")
    with pytest.raises(ValueError, match="2025"):
        evaluate_uk_measure(later, spec, ref=ref)


def test_published_median_refused_for_non_hbai_income(presets):
    with pytest.raises(ValueError, match="HBAI-comparable"):
        replace(
            presets["hbai_relative_bhc"],
            median_source="published",
            include_child_benefit=False,
        )


@pytest.mark.parametrize(
    "preset, line_week",
    [
        ("hbai_absolute_bhc", 420.0),
        ("hbai_absolute_ahc", 360.0),
        ("hbai_absolute_fye2011_bhc", 330.0),
        ("hbai_absolute_fye2011_ahc", 280.0),
    ],
)
def test_absolute_lines_read_the_published_line(
    preset, line_week, bundle, ref, presets
):
    spec = presets[preset]
    res = evaluate_uk_measure(bundle, spec, ref=ref)
    assert res["line_annual"] == line_week * WEEKS
    assert res["line_source"] == "published_absolute_line"
    eq = _eq(bundle, spec, ref)
    poor = (eq < line_week * WEEKS) & (_w(bundle) > 0)
    w = _w(bundle)
    assert res["all_pct"] == pytest.approx(100 * w[poor].sum() / w.sum())


def test_absolute_line_at_other_share_scales_the_line(bundle, ref, presets):
    spec = replace(presets["hbai_absolute_bhc"], median_share=0.5)
    res = evaluate_uk_measure(bundle, spec, ref=ref)
    assert res["line_annual"] == pytest.approx(420.0 * WEEKS * 0.5 / 0.6)


def test_absolute_line_under_other_index_rebuilds_from_anchor_median(
    ref, presets
):
    later = make_bundle(year=2025)
    spec = replace(presets["hbai_absolute_fye2011_bhc"], inflation_index="cpi")
    res = evaluate_uk_measure(later, spec, ref=ref)
    expected = 0.6 * 400.0 * WEEKS * 102.0 / 70.0
    assert res["line_annual"] == pytest.approx(expected, rel=1e-12)
    assert res["line_source"] == "published_anchor_median"
    assert any("projection" in note for note in res["notices"])


def test_absolute_line_without_published_year_uses_deflator(ref, presets):
    later = make_bundle(year=2025)
    spec = presets["hbai_absolute_fye2011_ahc"]
    res = evaluate_uk_measure(later, spec, ref=ref)
    expected = 0.6 * 350.0 * WEEKS * 105.0 / 75.0
    assert res["line_annual"] == pytest.approx(expected, rel=1e-12)


def test_bundle_year_anchor(ref, presets):
    b24 = make_bundle(year=2024)
    b25 = make_bundle(year=2025)
    spec = replace(
        presets["hbai_relative_bhc"], anchor="bundle_year", anchor_year=2024
    )
    res = evaluate_uk_measure(b25, spec, ref=ref, bundles_by_year={2024: b24})
    median24 = weighted_median(_eq(b24, spec, ref), _w(b24))
    assert res["line_annual"] == pytest.approx(
        0.6 * median24 * 104.0 / 100.0, rel=1e-12
    )
    with pytest.raises(ValueError, match="bundles_by_year"):
        evaluate_uk_measure(b25, spec, ref=ref)


def test_three_year_smoothing(ref, presets):
    b24 = make_bundle(year=2024)
    b25 = make_bundle(year=2025)
    spec = replace(presets["hbai_relative_bhc"], median_smoothing_years=3)
    res = evaluate_uk_measure(b25, spec, ref=ref, bundles_by_year={2024: b24})
    m = weighted_median(_eq(b24, spec, ref), _w(b24))
    expected = (m * 104.0 / 100.0 + m) / 2
    assert res["median_annual"] == pytest.approx(expected, rel=1e-12)
    assert res["median_years"] == [2024, 2025]
    assert any("2 of 3 years" in note for note in res["notices"])


def test_fixed_line_overrides_and_reports_fixed(bundle, ref, presets):
    spec = presets["hbai_relative_bhc"]
    res = evaluate_uk_measure(bundle, spec, ref=ref, fixed_line=10000.0)
    assert res["line_annual"] == 10000.0
    assert res["line_mode"] == "fixed"


def test_pre_tax_benefit_uses_headline_bhc_line(bundle, ref, presets):
    base = evaluate_uk_measure(bundle, presets["hbai_relative_bhc"], ref=ref)
    pre = evaluate_uk_measure(bundle, presets["pre_tax_benefit"], ref=ref)
    assert pre["line_annual"] == base["line_annual"]
    assert pre["line_mode"] == "fixed"
    assert pre["all_pct"] >= base["all_pct"]


def test_pre_tax_benefit_line_floats_once_any_field_changes(
    bundle, ref, presets
):
    # dataclasses.replace keeps the name; the fixed line follows fields.
    spec = replace(presets["pre_tax_benefit"], include_state_pension=True)
    res = evaluate_uk_measure(bundle, spec, ref=ref)
    assert res["line_mode"] == "floating"
    custom = replace(presets["pre_tax_benefit"], name="pre_tax_benefit_custom")
    assert evaluate_uk_measure(bundle, custom, ref=ref)["line_mode"] == "fixed"


def test_held_line_ignores_who_is_reported_on(bundle, ref, presets):
    pre = presets["pre_tax_benefit"]
    line = evaluate_uk_measure(bundle, pre, ref=ref)["line_annual"]
    for changes in (
        {"universe": "children"},
        {"geography": "scotland"},
        {"universe": "pensioners", "geography": "LONDON"},
    ):
        res = evaluate_uk_measure(bundle, replace(pre, **changes), ref=ref)
        assert res["line_mode"] == "fixed", changes
        assert res["line_annual"] == line, changes
    # A local median is part of the line, so it does float.
    local = replace(
        pre, geography="LONDON", median_geography="same_as_geography"
    )
    assert evaluate_uk_measure(bundle, local, ref=ref)["line_mode"] == (
        "floating"
    )


def test_held_line_reports_the_median_it_comes_from(bundle, ref, presets):
    base = evaluate_uk_measure(bundle, presets["hbai_relative_bhc"], ref=ref)
    pre = evaluate_uk_measure(bundle, presets["pre_tax_benefit"], ref=ref)
    assert pre["median_annual"] == base["median_annual"]
    assert pre["line_from"] == "hbai_relative_bhc"
    assert base["line_from"] is None


def test_lilee_line_is_set_before_energy_costs(bundle, ref, presets):
    """DESNZ handbook 2026, section 6.1: a household has a low income when
    its equivalised income after housing costs is below 60% of the median
    plus its own equivalised fuel cost."""
    spec = presets["lilee_low_income_leg"]
    res = evaluate_uk_measure(bundle, spec, ref=ref, return_units=True)
    income = replace(spec, deduct_energy_costs=False)
    eq = _eq(bundle, income, ref)
    line = 0.6 * weighted_median(eq, _w(bundle))
    fuel = np.array(bundle["household"]["energy"], dtype=float)
    fuel = fuel / equivalence_factors(bundle, spec, ref=ref)
    assert res["line_annual"] == pytest.approx(line, rel=1e-12)
    low = (eq < line + fuel) & (_w(bundle) > 0)
    assert np.array_equal(res["unit_results"]["poor"], low)
    # The line does not fall when energy costs rise.
    dearer = copy.deepcopy(bundle)
    dearer["household"]["energy"] = [
        2 * v for v in bundle["household"]["energy"]
    ]
    again = evaluate_uk_measure(dearer, spec, ref=ref)
    assert again["line_annual"] == res["line_annual"]
    assert again["all_pct"] >= res["all_pct"]


def test_model_anchored_line_equals_the_relative_one_in_its_year(
    bundle, ref, presets
):
    for key in ("hbai_relative_bhc", "hbai_relative_ahc"):
        relative = evaluate_uk_measure(bundle, presets[key], ref=ref)
        anchored = evaluate_uk_measure(
            bundle,
            replace(presets[key], anchor="bundle_year", anchor_year=2024),
            ref=ref,
        )
        assert anchored["line_annual"] == relative["line_annual"]
        assert anchored["all_pct"] == relative["all_pct"]


def test_share_of_the_line_measures_need_a_positive_line(bundle, ref, presets):
    ratios = ("deep_50_pct", "near_200_pct", "fgt1_pct", "fgt2_pct")
    for line in (0.0, -500.0):
        res = evaluate_uk_measure(
            bundle, presets["hbai_relative_ahc"], ref=ref, fixed_line=line
        )
        assert [res[k] for k in ratios] == [None] * 4, line
        assert res["all_pct"] is not None
    res = evaluate_uk_measure(bundle, presets["hbai_relative_ahc"], ref=ref)
    assert None not in [res[k] for k in ratios]


def test_years_without_anyone_in_the_area_leave_the_average(ref, presets):
    b24, b25 = make_bundle(year=2024), make_bundle(year=2025)
    scotland = CODES["country"].index("SCOTLAND")
    b24["household"]["country"] = [
        0 if c == scotland else c for c in b24["household"]["country"]
    ]
    local = replace(
        presets["hbai_relative_bhc"],
        geography="scotland",
        median_geography="same_as_geography",
    )
    res = evaluate_uk_measure(
        b25,
        replace(local, median_smoothing_years=3),
        ref=ref,
        bundles_by_year={2024: b24},
    )
    assert res["median_years"] == [2025]
    assert (
        res["median_annual"]
        == (evaluate_uk_measure(b25, local, ref=ref)["median_annual"])
    )
    with pytest.raises(ValueError, match="nobody in"):
        evaluate_uk_measure(
            b25,
            replace(local, anchor="bundle_year", anchor_year=2024),
            ref=ref,
            bundles_by_year={2024: b24},
        )


def test_liquid_asset_source_is_named_only_for_real_data(bundle, ref, presets):
    def notes():
        return " ".join(
            evaluate_uk_measure(bundle, presets["smc_style"], ref=ref)[
                "notices"
            ]
        )

    assert "Wealth and Assets Survey" not in notes()
    bundle["synthetic"] = False
    assert "Wealth and Assets Survey" in notes()


def test_preset_only_approximation_follows_fields(bundle, ref, presets):
    combined = presets["cpa2010_combined_low_income"]
    res = evaluate_uk_measure(bundle, combined, ref=ref)
    assert res["approximation"] is True
    assert any("Low-income leg only" in n for n in res["notices"])
    plain = replace(combined, median_share=0.6)
    res = evaluate_uk_measure(bundle, plain, ref=ref)
    assert res["approximation"] is False


def test_lowest_share_carries_a_caution(bundle, ref, presets):
    res = evaluate_uk_measure(bundle, presets["hbai_relative_bhc_40"], ref=ref)
    assert any("poorly measured" in n for n in res["notices"])
    res = evaluate_uk_measure(bundle, presets["hbai_relative_bhc"], ref=ref)
    assert not any("poorly measured" in n for n in res["notices"])


def test_unknown_component_flag_is_refused(bundle, ref, presets):
    ref["component_groups"]["emp"]["flag"] = "include_employment"
    with pytest.raises(ValueError, match="include_employment"):
        compute_uk_resources(bundle, presets["hbai_relative_bhc"], ref=ref)


def test_threshold_multiplier_scales_line(bundle, ref, presets):
    base = evaluate_uk_measure(bundle, presets["hbai_relative_bhc"], ref=ref)
    spec = replace(presets["hbai_relative_bhc"], threshold_multiplier=1.5)
    res = evaluate_uk_measure(bundle, spec, ref=ref)
    assert res["line_annual"] == pytest.approx(1.5 * base["line_annual"])


def test_thresholds_are_line_times_factor(bundle, ref, presets):
    spec = presets["hbai_relative_ahc"]
    thresh, info = compute_uk_thresholds(bundle, spec, ref=ref)
    factor = equivalence_factors(bundle, spec, ref=ref)
    assert np.allclose(thresh, info["line"] * factor)
    assert np.array_equal(info["factor"], factor)


# ---------------------------------------------- other threshold structures


def test_budget_standard_compares_unequivalised_resources(
    bundle, ref, presets
):
    spec = presets["mis_below"]
    res = evaluate_uk_measure(bundle, spec, ref=ref, return_units=True)
    units = res["unit_results"]
    weekly = {0: 300.0, 1: 500.0, 2: 550.0, 3: 250.0}
    codes = bundle["household"]["mis_type"]
    covered = np.array([c in weekly for c in codes])
    assert np.array_equal(units["in_universe"], covered & (_w(bundle) > 0))
    lines = np.array([weekly.get(c, 0.0) * WEEKS for c in codes])
    assert np.allclose(units["threshold"], lines)
    rs = compute_uk_resources(bundle, spec, ref=ref)
    poor = covered & (rs < lines) & (_w(bundle) > 0)
    assert np.array_equal(units["poor"], poor)
    w = _w(bundle)
    assert res["covered_share"] == pytest.approx(w[covered].sum() / w.sum())
    assert res["approximation"] is True
    assert res["line_week"] is None


def test_budget_rule_covers_every_household(bundle, ref, presets):
    """JRF's amounts per adult and child apply to any household; a published
    family type keeps its own figure."""
    spec = presets["destitution_income"]
    named = {CODES["mis_type"][0]: 105.0}
    rule = {"first_adult": 105.0, "additional_adult": 55.0, "child": 35.0}
    ref["budgets"]["destitution"] = {"2024": named}
    partial = evaluate_uk_measure(bundle, spec, ref=ref)
    assert partial["covered_share"] < 1
    ref["budget_formulas"] = {"destitution": {"2024": rule}}
    res = evaluate_uk_measure(bundle, spec, ref=ref, return_units=True)
    assert res["covered_share"] == 1
    # Units 4 (two adults, two children) and 7 (three adults).
    lines = res["unit_results"]["threshold"]
    assert lines[4] == pytest.approx((105 + 55 + 2 * 35) * WEEKS)
    assert lines[7] == pytest.approx((105 + 2 * 55) * WEEKS)


def test_budget_share_scales_budget(bundle, ref, presets):
    full = compute_uk_thresholds(bundle, presets["mis_below"], ref=ref)[0]
    part = compute_uk_thresholds(bundle, presets["mis_below_75"], ref=ref)[0]
    assert np.allclose(part, 0.75 * full)


def test_budget_year_missing_is_refused(ref, presets):
    with pytest.raises(ValueError, match="2025"):
        evaluate_uk_measure(
            make_bundle(year=2025), presets["mis_below"], ref=ref
        )


@pytest.mark.parametrize("housing_costs", ["none", "hbai"])
def test_expenditure_share(bundle, ref, presets, housing_costs):
    spec = replace(presets["energy_burden_10pct"], housing_costs=housing_costs)
    res = evaluate_uk_measure(bundle, spec, ref=ref, return_units=True)
    basis = "bhc" if housing_costs == "none" else "ahc"
    income = np.array(bundle["pe"][basis], dtype=float)
    energy = np.array(bundle["household"]["energy"], dtype=float)
    # No income is above any limit (DESNZ handbook 2026, section 8.1).
    poor = ((energy > 0.1 * income) | (income <= 0)) & (_w(bundle) > 0)
    assert np.array_equal(res["unit_results"]["poor"], poor)
    assert res["unit_results"]["poor"][3]
    json.dumps(res["fgt1_pct"], allow_nan=False)


def test_energy_burden_after_housing_costs_is_higher(bundle, ref, presets):
    bhc = presets["energy_burden_10pct"]
    ahc = replace(bhc, housing_costs="hbai")
    before = evaluate_uk_measure(bundle, bhc, ref=ref)["all_pct"]
    after = evaluate_uk_measure(bundle, ahc, ref=ref)["all_pct"]
    assert after > before


def test_fixed_line_refused_outside_median_share(bundle, ref, presets):
    with pytest.raises(ValueError, match="fixed_line"):
        evaluate_uk_measure(
            bundle, presets["mis_below"], ref=ref, fixed_line=1.0
        )


# ---------------------------------------------------------------- geography


def test_geography_restricts_universe_with_uk_median(bundle, ref, presets):
    spec = replace(presets["hbai_relative_bhc"], geography="scotland")
    res = evaluate_uk_measure(bundle, spec, ref=ref, return_units=True)
    uk = evaluate_uk_measure(bundle, presets["hbai_relative_bhc"], ref=ref)
    assert res["line_annual"] == uk["line_annual"]
    scot = np.array(bundle["household"]["country"]) == 2
    assert np.array_equal(res["unit_results"]["in_universe"], scot)
    assert list(k for k, v in res["by_country"].items() if v["n_units"]) == [
        "SCOTLAND"
    ]


def test_local_median_uses_only_the_geography(bundle, ref, presets):
    spec = replace(
        presets["hbai_relative_bhc"],
        geography="LONDON",
        median_geography="same_as_geography",
    )
    res = evaluate_uk_measure(bundle, spec, ref=ref)
    eq = _eq(bundle, spec, ref)
    london = np.array(bundle["household"]["region"]) == 6
    assert res["median_annual"] == weighted_median(
        eq[london], _w(bundle)[london]
    )


def test_unknown_geography_code_is_refused(ref, presets):
    b = make_bundle()
    b["codes"] = dict(b["codes"], country=["ENGLAND"])
    spec = replace(presets["hbai_relative_bhc"], geography="wales")
    with pytest.raises(ValueError, match="WALES"):
        evaluate_uk_measure(b, spec, ref=ref)


# ------------------------------------------------------------ result object

RESULT_KEYS = {
    "reference_year",
    "fiscal_year_label",
    "n_units",
    "approximation",
    "notices",
    "median_week",
    "line_week",
    "all_pct",
    "child_pct",
    "working_age_pct",
    "pensioner_pct",
    "poor_thousands",
    "child_poor_thousands",
    "universe_thousands",
    "deep_50_pct",
    "near_200_pct",
    "fgt1_pct",
    "fgt2_pct",
    "by_country",
    "by_region",
    "by_tenure",
    "by_family_type",
    "by_work_status",
    "disabled_household_pct",
    "in_work_pct",
    "covered_share",
}


def test_result_has_contract_keys(bundle, ref, presets):
    res = evaluate_uk_measure(bundle, presets["hbai_relative_ahc"], ref=ref)
    assert RESULT_KEYS <= set(res)
    assert res["n_units"] == 9  # the zero-weight unit is not counted
    assert res["reference_year"] == 2024
    assert res["universe_thousands"] == pytest.approx(
        _w(bundle).sum() / SCALE / 1000
    )
    assert set(res["by_region"]) == set(CODES["region"])
    json.dumps(res)  # plain JSON types only


def test_children_universe_headline(bundle, ref, presets):
    res = evaluate_uk_measure(bundle, presets["cpa2010_relative"], ref=ref)
    assert res["headline_pct"] == res["child_pct"]
    w = np.array(bundle["household"]["w_child"])
    assert res["universe_thousands"] == pytest.approx(w.sum() / SCALE / 1e3)


def test_gap_measures(bundle, ref, presets):
    spec = presets["hbai_relative_bhc"]
    res = evaluate_uk_measure(bundle, spec, ref=ref)
    eq = _eq(bundle, spec, ref)
    line = res["line_annual"]
    w = _w(bundle)
    gap = np.where(eq < line, (line - np.maximum(eq, 0)) / line, 0.0)
    assert res["fgt1_pct"] == pytest.approx(100 * (w * gap).sum() / w.sum())
    assert res["fgt2_pct"] == pytest.approx(100 * (w * gap**2).sum() / w.sum())
    deep = eq < line / 2
    assert res["deep_50_pct"] == pytest.approx(100 * w[deep].sum() / w.sum())
    near = eq < 2 * line
    assert res["near_200_pct"] == pytest.approx(100 * w[near].sum() / w.sum())


def test_string_preset_and_inflation_sweep(bundle, ref):
    res = evaluate_uk_measure(bundle, "hbai_relative_bhc", ref=ref)
    assert res["measure"] == "hbai_relative_bhc"
    rows = evaluate_uk_inflation_index_sweep(
        make_bundle(year=2025), "hbai_absolute_fye2011_bhc", ref=ref
    )
    assert [r["inflation_index"] for r in rows] == ["hbai_deflator", "cpi"]
    with pytest.raises(ValueError, match="anchored"):
        evaluate_uk_inflation_index_sweep(bundle, "hbai_relative_bhc", ref=ref)


def test_engine_reads_no_ref_when_given_one(bundle, ref, monkeypatch):
    def boom():
        raise AssertionError("default ref loaded")

    monkeypatch.setattr(eng, "_default_ref", boom)
    evaluate_uk_measure(bundle, "hbai_relative_ahc", ref=copy.deepcopy(ref))


# ---------------------------------------------- committed fixture (piece 1)


def _fixture():
    if not FIXTURE.exists():
        pytest.skip("tests/fixtures/uk/units_uk_fixture.json not built yet")
    bundle = json.loads(FIXTURE.read_text())
    if "fixture_ref" not in bundle:
        pytest.skip("fixture has no fixture_ref block")
    return bundle, bundle["fixture_ref"]


@pytest.mark.parametrize("variant", ["bhc", "ahc"])
def test_fixture_absolute_presets_reproduce_pe_flags(variant):
    bundle, ref = _fixture()
    presets = build_uk_presets(ref["methods"])
    for preset, key in (
        (f"hbai_absolute_{variant}", f"abs_poor_{variant}"),
        (f"hbai_absolute_fye2011_{variant}", f"abs11_poor_{variant}"),
    ):
        if key not in bundle["pe"]:
            continue
        res = evaluate_uk_measure(
            bundle, presets[preset], ref=ref, return_units=True
        )
        units = res["unit_results"]
        w = np.asarray(bundle["household"]["w_all"]) > 0
        flags = np.asarray(bundle["pe"][key], dtype=bool)
        mismatches = int(np.sum((units["poor"] != flags) & w))
        assert mismatches == 0, (preset, mismatches)
        line_key = key.replace("_poor_", "_line_")
        if line_key in bundle["pe"]:
            assert res["line_annual"] == bundle["pe"][line_key]


@pytest.mark.parametrize("variant", ["bhc", "ahc"])
def test_fixture_equivalisation_matches_pe_factors(variant):
    bundle, ref = _fixture()
    key = f"eq_{variant}_1e4"
    if key not in bundle["pe"]:
        pytest.skip(f"fixture pe has no {key}")
    spec = build_uk_presets(ref["methods"])[f"hbai_relative_{variant}"]
    factor = equivalence_factors(bundle, spec, ref=ref)
    scaled = np.round(factor * 10_000).astype(np.int64)
    assert scaled.tolist() == list(bundle["pe"][key])


def test_family_types_follow_the_benefit_unit():
    """DWP: people take the family type of their own benefit unit and the
    poverty status of their household."""
    bundle, ref = _fixture()
    spec = build_uk_presets(ref["methods"])["hbai_relative_ahc"]
    res = evaluate_uk_measure(bundle, spec, ref=ref, return_units=True)
    bu = bundle["benefit_unit"]
    poor = res["unit_results"]["poor"][np.asarray(bu["hh"])]
    w = np.asarray(bu["w_all"], dtype=float)
    table = res["by_family_type"]
    for code, label in enumerate(bundle["codes"]["famtype"]):
        of_type = np.asarray(bu["famtype"]) == code
        if label == "MULTI_UNIT":
            assert table[label]["universe_thousands"] == 0
            continue
        assert table[label]["pct"] == pytest.approx(
            100 * w[of_type & poor].sum() / w[of_type].sum()
        )
    assert sum(c["poor_thousands"] for c in table.values()) == pytest.approx(
        res["poor_thousands"]
    )


def test_fixture_every_preset_evaluates_on_both_units():
    bundle, ref = _fixture()
    for key, spec in build_uk_presets(ref["methods"]).items():
        for unit in ("household", "benefit_unit"):
            if unit not in bundle:
                continue
            res = evaluate_uk_measure(
                bundle, replace(spec, unit=unit), ref=ref
            )
            assert 0 <= res["all_pct"] <= 100, (key, unit)


@pytest.mark.parametrize("variant", ["bhc", "ahc"])
def test_fixture_relative_presets_meet_tier1_check_6(variant):
    bundle, ref = _fixture()
    presets = build_uk_presets(ref["methods"])
    key = f"rel_poor_{variant}"
    if key not in bundle["pe"]:
        pytest.skip(f"fixture pe has no {key}")
    spec = presets[f"hbai_relative_{variant}"]
    res = evaluate_uk_measure(bundle, spec, ref=ref, return_units=True)
    median_key = f"median_{variant}"
    if median_key in bundle["pe"]:
        # The fixture's pe block is computed from float formulas on the
        # same integer columns, so the medians agree exactly.
        assert res["median_annual"] == bundle["pe"][median_key]
    units = res["unit_results"]
    w = np.asarray(bundle["household"]["w_all"]) > 0
    flags = np.asarray(bundle["pe"][key], dtype=bool)
    differ = (units["poor"] != flags) & w
    eq = units["resources"] / units["factor"]
    near_line = np.abs(eq - res["line_annual"]) <= 1.0
    assert not np.any(differ & ~near_line)
    assert int(np.sum(differ)) == 0
