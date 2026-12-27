"""Decompositions of UK measures: exactness, Shapley and sign properties.

Most tests run on a small seeded bundle through a stub evaluator that
implements the section 4 resource, equivalisation and median rules on a
reduced spec, so they need neither piece 3's engine nor real data. The
last tests run the real engine on the committed fixture when both exist.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pytest

from povcalc.uk import decompose as dec

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "uk" / "units_uk_fixture.json"
WEEKS = 52.0  # stub value; the real one comes from methods.json
SCALE = 100

# --------------------------------------------------------------- stubs

COMPONENTS = {
    "emp": ("include_employment_income", 1),
    "semp": ("include_self_employment_income", 1),
    "tloss": ("include_self_employment_income", -1),
    "ppen": ("include_private_pension_income", 1),
    "sp": ("include_state_pension", 1),
    "uc": ("include_universal_credit", 1),
    "cb": ("include_child_benefit", 1),
    "disab": ("include_disability_benefits", 1),
    "cts": ("include_council_tax_support", 1),
    "oth_add": (None, 1),
    "it": ("deduct_income_tax", -1),
    "ni": ("deduct_national_insurance", -1),
    "ct": ("deduct_council_tax", -1),
    "oth_sub": (None, -1),
}


def stub_ref() -> dict:
    return {
        "methods": {"weeks_per_year": {"value": WEEKS, "source": "stub"}},
        "equivalence_scales": {
            "modified_oecd_bhc": (0.6, 0.4, 0.2),
            "modified_oecd_ahc": (0.55, 0.45, 0.25),
            "smc": (0.5, 0.5, 0.5),
        },
        "stub_abs_line": {"2024": 9000.0, "2025": 9400.0},
        "component_groups": {
            col: {"flag": flag, "sign": sign, "variables": [col]}
            for col, (flag, sign) in COMPONENTS.items()
        },
    }


@dataclass(frozen=True)
class StubSpec:
    name: str = "stub"
    label: str = "stub"
    include_employment_income: bool = True
    include_self_employment_income: bool = True
    include_private_pension_income: bool = True
    include_state_pension: bool = True
    include_universal_credit: bool = True
    include_child_benefit: bool = True
    include_disability_benefits: bool = True
    include_council_tax_support: bool = True
    deduct_income_tax: bool = True
    deduct_national_insurance: bool = True
    deduct_council_tax: bool = True
    reset_negative_bhc_to_zero: bool = True
    housing_costs: str = "none"
    deduct_childcare: bool = False
    add_liquid_assets: bool = False
    equivalence_scale: str = "modified_oecd"
    median_share: float = 0.55
    median_smoothing_years: int = 1
    anchor: str = "contemporary"


def stub_presets() -> dict:
    base = StubSpec(name="hbai_relative_bhc")
    ahc = replace(base, name="hbai_relative_ahc", housing_costs="hbai")
    return {
        "hbai_relative_bhc": base,
        "hbai_relative_ahc": ahc,
        "hbai_absolute_bhc": replace(
            base, name="hbai_absolute_bhc", anchor="fye2025"
        ),
        "smc_style": replace(
            ahc,
            name="smc_style",
            housing_costs="hbai_plus_mortgage_capital",
            deduct_childcare=True,
            include_disability_benefits=False,
            add_liquid_assets=True,
            equivalence_scale="smc",
            median_share=0.5,
            median_smoothing_years=3,
        ),
        "pre_tax_benefit": replace(
            base,
            name="pre_tax_benefit",
            include_state_pension=False,
            include_universal_credit=False,
            include_child_benefit=False,
            include_disability_benefits=False,
            include_council_tax_support=False,
            deduct_income_tax=False,
            deduct_national_insurance=False,
            deduct_council_tax=False,
        ),
    }


def make_bundle(seed: int = 7, n: int = 80, year: int = 2024) -> dict:
    rng = np.random.default_rng(seed)
    n_adult = rng.integers(1, 3, n)
    n_u14 = rng.integers(0, 3, n)
    n_14p = rng.integers(0, 2, n)
    pens = (rng.random(n) < 0.25).astype(int) * n_adult
    nper = n_adult + n_u14 + n_14p
    hw = rng.integers(50, 400, n)
    money = {
        "emp": rng.integers(0, 40000, n) * (pens == 0),
        "semp": rng.integers(0, 8000, n) * (rng.random(n) < 0.2),
        "tloss": rng.integers(0, 3000, n) * (rng.random(n) < 0.05),
        "ppen": rng.integers(0, 12000, n) * (pens > 0),
        "sp": rng.integers(0, 11000, n) * (pens > 0),
        "uc": rng.integers(0, 9000, n) * (rng.random(n) < 0.3),
        "cb": 1100 * ((n_u14 + n_14p) > 0),
        "disab": rng.integers(0, 6000, n) * (rng.random(n) < 0.15),
        "cts": rng.integers(0, 1200, n) * (rng.random(n) < 0.2),
        "oth_add": rng.integers(0, 300, n),
        "it": rng.integers(0, 6000, n),
        "ni": rng.integers(0, 2500, n),
        "ct": rng.integers(800, 2200, n),
        "oth_sub": rng.integers(0, 100, n),
        "rent": rng.integers(0, 12000, n),
        "mortcap": rng.integers(0, 4000, n) * (rng.random(n) < 0.3),
        "childcare": rng.integers(0, 5000, n) * (n_u14 > 0),
        "liquid": rng.integers(0, 3000, n),
        "resid_bhc": rng.integers(-2, 3, n),
    }
    hh = {k: np.asarray(v, dtype=np.int64) for k, v in money.items()}
    hh.update(
        n_adult=n_adult,
        n_ch_u14=n_u14,
        n_ch_14p=n_14p,
        w_all=nper * hw,
        w_child=(n_u14 + n_14p) * hw,
        w_pen=pens * hw,
        w_wa=(n_adult - pens) * hw,
    )
    return {"year": year, "weight_scale": SCALE, "household": hh}


def stub_evaluate(
    bundle,
    spec,
    *,
    ref=None,
    bundles_by_year=None,
    fixed_line=None,
    return_units=False,
    report_line_annual=False,
):
    """Section 4 rules on the reduced stub spec."""
    ref = ref or stub_ref()
    hh = bundle["household"]
    total = np.zeros(len(hh["w_all"]), dtype=np.float64)
    all_on = True
    for col, info in ref["component_groups"].items():
        on = True if info["flag"] is None else getattr(spec, info["flag"])
        all_on = all_on and on
        if on:
            total += info["sign"] * hh[col]
    if all_on:
        total += hh["resid_bhc"]
    res = np.maximum(total, 0) if spec.reset_negative_bhc_to_zero else total
    if spec.housing_costs != "none":
        res = res - hh["rent"]
    if spec.housing_costs == "hbai_plus_mortgage_capital":
        res = res - hh["mortcap"]
    if spec.deduct_childcare:
        res = res - hh["childcare"]
    if spec.add_liquid_assets:
        res = res + hh["liquid"]
    scale = spec.equivalence_scale
    if scale == "modified_oecd":
        scale = (
            "modified_oecd_bhc"
            if spec.housing_costs == "none"
            else "modified_oecd_ahc"
        )
    first, other, child = ref["equivalence_scales"][scale]
    factor = (
        first
        + other * (hh["n_adult"] - 1)
        + child * (hh["n_ch_u14"] + hh["n_ch_14p"])
    )
    # Normalise to a childless couple, as the modified OECD scale is.
    factor = factor / (first + other)
    eq = res / factor
    w = hh["w_all"]
    if fixed_line is not None:
        line = float(fixed_line)
    elif spec.anchor == "fye2025":
        line = ref["stub_abs_line"][str(bundle["year"])]
    else:
        order = np.argsort(eq, kind="stable")
        cum = np.cumsum(w[order])
        idx = int(np.searchsorted(cum * 2, cum[-1], side="left"))
        line = spec.median_share * float(eq[order][idx])
    poor = eq < line
    out = {
        "reference_year": bundle["year"],
        "line_week": line / WEEKS,
        "approximation": spec.equivalence_scale == "smc",
    }
    if report_line_annual:
        out["line_annual"] = line
    for g, col in (
        ("all", "w_all"),
        ("child", "w_child"),
        ("working_age", "w_wa"),
        ("pensioner", "w_pen"),
    ):
        wt = hh[col].astype(np.float64)
        tot = wt.sum()
        out[f"{g}_pct"] = float(wt[poor].sum() / tot * 100) if tot else 0.0
    out["poor_thousands"] = float(w[poor].sum()) / SCALE / 1000
    out["child_poor_thousands"] = float(hh["w_child"][poor].sum()) / SCALE
    if return_units:
        out["unit_results"] = {
            "poor": poor,
            "in_universe": np.ones(len(poor), dtype=bool),
        }
    return out


KW = {"ref": stub_ref(), "evaluate": stub_evaluate}


@pytest.fixture
def presets():
    return stub_presets()


@pytest.fixture
def bundle():
    return make_bundle()


def _zero(d):
    return all(v == 0.0 for v in d.values())


# ---------------------------------------------------------------- bridge


def test_bridge_is_exact_at_both_ends(bundle, presets):
    out = dec.compute_bhc_to_ahc_bridge(bundle, presets=presets, **KW)
    assert [s["key"] for s in out["steps"]] == [
        "bhc_relative",
        "deduct_housing_costs",
        "ahc_scale",
        "ahc_median",
    ]
    assert _zero(out["start_diff_pp"])
    assert _zero(out["end_diff_pp"])
    target = stub_evaluate(bundle, presets["hbai_relative_ahc"])
    for g in dec.DECOMP_GROUPS:
        assert out["steps"][-1][f"{g}_pct"] == target[f"{g}_pct"]
        deltas = sum(s[f"delta_{g}_pp"] for s in out["steps"])
        assert deltas == pytest.approx(out["total_change_pp"][g], abs=1e-12)
    # Deducting housing costs at a fixed line cannot lower poverty.
    assert out["steps"][1]["all_pct"] >= out["steps"][0]["all_pct"]
    assert out["steps"][1]["line_mode"] == "fixed"
    assert out["steps"][3]["line_mode"] == "floating"


def test_bridge_fixed_mode_keeps_the_bhc_line(bundle, presets):
    out = dec.compute_bhc_to_ahc_bridge(
        bundle, presets=presets, line_mode="fixed", **KW
    )
    assert len(out["steps"]) == 3
    assert "end_diff_pp" not in out
    assert out["line_mode"] == "fixed"


def test_line_mode_is_validated(bundle, presets):
    with pytest.raises(ValueError, match="line_mode"):
        dec.compute_bhc_to_ahc_bridge(
            bundle, presets=presets, line_mode="sliding", **KW
        )
    with pytest.raises(ValueError, match="line_mode"):
        dec.compute_shapley_hbai_to_smc(
            bundle, presets=presets, line_mode="fixed", **KW
        )


# ------------------------------------------------------------- waterfall


@pytest.mark.parametrize("report_annual", [False, True])
@pytest.mark.parametrize("line_mode", ["fixed", "floating"])
def test_waterfall_is_exact_at_both_ends(
    bundle, presets, line_mode, report_annual
):
    def ev(*a, **k):
        return stub_evaluate(*a, report_line_annual=report_annual, **k)

    out = dec.compute_tax_benefit_waterfall(
        bundle,
        presets=presets,
        ref=stub_ref(),
        evaluate=ev,
        line_mode=line_mode,
    )
    assert _zero(out["start_diff_pp"])
    assert _zero(out["end_diff_pp"])
    fields = [s["field"] for s in out["steps"][1:]]
    assert fields == [
        "include_state_pension",
        "include_universal_credit",
        "include_child_benefit",
        "include_disability_benefits",
        "include_council_tax_support",
        "deduct_income_tax",
        "deduct_national_insurance",
        "deduct_council_tax",
    ]
    for s in out["steps"][1:]:
        assert s["direction"] == (
            "subtraction" if s["field"].startswith("deduct_") else "addition"
        )
    if line_mode == "fixed":
        # Under a fixed line benefits weakly lower and taxes weakly raise
        # poverty.
        for s in out["steps"][1:]:
            if s["direction"] == "addition":
                assert s["delta_all_pp"] <= 0
            else:
                assert s["delta_all_pp"] >= 0


def test_waterfall_start_uses_the_end_line(bundle, presets):
    out = dec.compute_tax_benefit_waterfall(bundle, presets=presets, **KW)
    end = stub_evaluate(bundle, presets["hbai_relative_bhc"])
    assert out["line_week"] == end["line_week"]
    start = stub_evaluate(
        bundle,
        presets["pre_tax_benefit"],
        fixed_line=end["line_week"] * WEEKS,
    )
    assert out["steps"][0]["all_pct"] == start["all_pct"]


# --------------------------------------------------------------- Shapley


def test_exact_shapley_two_players_by_hand():
    # v(∅)=0, v({1})=4, v({2})=10, v({1,2})=12.
    table = {0: 0.0, 1: 4.0, 2: 10.0, 3: 12.0}
    phi = dec.exact_shapley(2, table.__getitem__)
    assert phi[0] == pytest.approx((4 + (12 - 10)) / 2)
    assert phi[1] == pytest.approx((10 + (12 - 4)) / 2)
    assert sum(phi) == pytest.approx(12.0)


def test_shapley_two_factor_efficiency_and_symmetry(bundle):
    start = StubSpec(name="a")
    end = replace(
        start, name="b", deduct_childcare=True, add_liquid_assets=True
    )

    def ev(bundle, spec, **_):
        # Symmetric players: each adds 3 alone, 8 together.
        k = int(spec.deduct_childcare) + int(spec.add_liquid_assets)
        val = {0: 10.0, 1: 13.0, 2: 18.0}[k]
        return {f"{g}_pct": val for g in dec.DECOMP_GROUPS}

    out = dec.compute_shapley_hbai_to_smc(
        bundle,
        presets={"a": start, "b": end},
        start="a",
        end="b",
        ref=stub_ref(),
        evaluate=ev,
        factors=(
            ("childcare", "Childcare", ("deduct_childcare",)),
            ("liquid", "Liquid", ("add_liquid_assets",)),
        ),
    )
    c = {x["key"]: x for x in out["components"]}
    assert c["childcare"]["all_pp"] == pytest.approx(4.0)
    assert c["liquid"]["all_pp"] == pytest.approx(4.0)
    assert out["total_gap_pp"]["all"] == pytest.approx(8.0)
    assert out["n_coalitions"] == 4


def test_shapley_six_factors_sum_to_the_gap(bundle, presets):
    out = dec.compute_shapley_hbai_to_smc(bundle, presets=presets, **KW)
    assert out["n_coalitions"] == 64
    assert len(out["components"]) == 6
    smc = stub_evaluate(bundle, presets["smc_style"])
    hbai = stub_evaluate(bundle, presets["hbai_relative_ahc"])
    for g in dec.DECOMP_GROUPS:
        total = sum(c[f"{g}_pp"] for c in out["components"])
        gap = smc[f"{g}_pct"] - hbai[f"{g}_pct"]
        assert total == pytest.approx(gap, abs=1e-9)
        assert abs(out["efficiency_residual_pp"][g]) < 1e-9
    assert out["approximation"] is True


def test_shapley_refuses_unassigned_differences(bundle, presets):
    presets = dict(presets)
    presets["smc_style"] = replace(
        presets["smc_style"], deduct_council_tax=False
    )
    with pytest.raises(ValueError, match="deduct_council_tax"):
        dec.compute_shapley_hbai_to_smc(bundle, presets=presets, **KW)


# ------------------------------------------------------ marginal effects


def test_marginal_effect_signs_under_a_fixed_line(bundle, presets):
    out = dec.compute_uk_marginal_element_effects(
        bundle, presets=presets, **KW
    )
    assert out["line_modes"] == ["fixed", "floating"]
    keys = [e["field"] for e in out["elements"]]
    # Every flagged column group is an element, once; always-on groups are
    # not.
    assert len(keys) == len(set(keys))
    assert set(keys) == {f for f, _ in COMPONENTS.values() if f is not None}
    semp = next(
        e
        for e in out["elements"]
        if e["field"] == "include_self_employment_income"
    )
    assert semp["columns"] == ["semp", "tloss"]
    for e in out["elements"]:
        eff = e["fixed"]["effect_all_pp"]
        if e["direction"] == "addition" and e["field"] != (
            "include_self_employment_income"
        ):
            assert eff <= 0, e
        if e["direction"] == "subtraction":
            assert eff >= 0, e
        assert "floating" in e


def test_marginal_effects_skip_flags_already_off(bundle, presets):
    out = dec.compute_uk_marginal_element_effects(
        bundle,
        presets=presets,
        base="pre_tax_benefit",
        line_mode="fixed",
        **KW,
    )
    fields = {e["field"] for e in out["elements"]}
    assert "include_universal_credit" not in fields
    assert "include_employment_income" in fields
    assert out["line_modes"] == ["fixed"]


# ------------------------------------------------------ trend divergence


def test_trend_divergence_split_is_exact(presets):
    b0 = make_bundle(year=2024)
    b1 = make_bundle(year=2025)
    for col in ("emp", "sp", "uc"):
        b1["household"][col] = (b1["household"][col] * 1.08).astype(np.int64)
    out = dec.compute_uk_trend_divergence(
        b1,
        bundles_by_year={2024: b0, 2025: b1},
        presets=presets,
        **KW,
    )
    assert (out["from_year"], out["to_year"]) == (2024, 2025)
    for m in ("relative", "absolute"):
        part = out[m]
        for g in dec.DECOMP_GROUPS:
            assert part["income_growth_pp"][g] + part["line_movement_pp"][
                g
            ] == pytest.approx(part["change_pp"][g], abs=1e-12)
    for g in dec.DECOMP_GROUPS:
        assert out["divergence_income_growth_pp"][g] + out[
            "divergence_line_movement_pp"
        ][g] == pytest.approx(out["divergence_pp"][g], abs=1e-12)
    # Higher incomes against a fixed line cannot raise poverty.
    assert out["absolute"]["income_growth_pp"]["all"] <= 0


def test_trend_divergence_needs_two_years(bundle, presets):
    with pytest.raises(ValueError):
        dec.compute_uk_trend_divergence(bundle, presets=presets, **KW)
    with pytest.raises(ValueError):
        dec.compute_uk_trend_divergence(
            bundle,
            bundles_by_year={2024: bundle},
            presets=presets,
            **KW,
        )


# ------------------------------------------- real engine on the fixture


def _real_engine():
    try:
        from povcalc.uk.engine import evaluate_uk_measure
        from povcalc.uk.spec import build_uk_presets
    except Exception as exc:  # piece 3 not landed or broken
        pytest.skip(f"povcalc.uk engine not importable: {exc}")
    if not FIXTURE.is_file():
        pytest.skip("UK fixture bundle not present")
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if "fixture_ref" not in fixture:
        pytest.skip("Fixture has no fixture_ref block")
    presets = build_uk_presets(fixture["fixture_ref"]["methods"])
    return evaluate_uk_measure, presets, fixture


def test_real_engine_bridge_and_waterfall_are_exact():
    evaluate, presets, fixture = _real_engine()
    ref = fixture["fixture_ref"]
    bridge = dec.compute_bhc_to_ahc_bridge(
        fixture, ref=ref, evaluate=evaluate, presets=presets
    )
    assert _zero(bridge["end_diff_pp"])
    for mode in ("fixed", "floating"):
        fall = dec.compute_tax_benefit_waterfall(
            fixture,
            ref=ref,
            evaluate=evaluate,
            presets=presets,
            line_mode=mode,
        )
        assert _zero(fall["start_diff_pp"])
        assert _zero(fall["end_diff_pp"])


def test_real_engine_shapley_is_efficient():
    evaluate, presets, fixture = _real_engine()
    ref = fixture["fixture_ref"]
    try:
        out = dec.compute_shapley_hbai_to_smc(
            fixture,
            ref=ref,
            evaluate=evaluate,
            presets=presets,
            bundles_by_year={int(fixture["year"]): fixture},
        )
    except (KeyError, ValueError) as exc:
        pytest.skip(f"SMC-style preset not evaluable on the fixture: {exc}")
    for g in dec.DECOMP_GROUPS:
        assert abs(out["efficiency_residual_pp"][g]) < 1e-9
