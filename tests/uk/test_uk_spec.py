"""Tests for the UK specification grammar and presets.

The presets are built from a synthetic ``methods`` table, so these tests
need neither ``methods.json`` nor any other UK piece.
"""

from __future__ import annotations

import ast
import math
import subprocess
import sys
from dataclasses import fields, replace
from pathlib import Path

import pytest

import povcalc.uk as uk
from povcalc.uk import spec as spec_module
from povcalc.uk.spec import (
    CHOICES,
    DEDUCTION_FLAGS,
    INCOME_FLAGS,
    PRESET_METHOD_KEYS,
    STATE_SUPPORT_FLAGS,
    UK_BUNDLE_YEARS,
    UK_PRESET_KEYS,
    UKPovertyMeasure,
    build_uk_presets,
)

ROOT = Path(__file__).resolve().parents[2]
UK_ENGINE_FILES = ("__init__.py", "spec.py", "engine.py")

METHODS = {
    "headline_median_share": {"value": 0.6, "source": "test"},
    "deep_median_share_40": {"value": 0.4, "source": "test"},
    "deep_median_share_50": {"value": 0.5, "source": "test"},
    "broad_median_share_70": {"value": 0.7, "source": "test"},
    "smc_median_share": {"value": 0.55, "source": "test"},
    "smc_smoothing_years": {"value": 3, "source": "test"},
    "mis_below_75_budget_share": {"value": 0.75, "source": "test"},
    "energy_burden_share": {"value": 0.1, "source": "test"},
}
REF = {"methods": METHODS}

DESIGN_PRESETS = {
    "hbai_relative_bhc",
    "hbai_relative_ahc",
    "hbai_absolute_bhc",
    "hbai_absolute_ahc",
    "hbai_absolute_fye2011_bhc",
    "hbai_absolute_fye2011_ahc",
    *(
        f"hbai_relative_{v}_{s}"
        for v in ("bhc", "ahc")
        for s in ("40", "50", "70")
    ),
    "cpa2010_relative",
    "cpa2010_absolute",
    "cpa2010_combined_low_income",
    "scotland2017_relative",
    "scotland2017_absolute",
    "scotland2017_combined_low_income",
    "smc_style",
    "mis_below",
    "mis_below_75",
    "destitution_income",
    "energy_burden_10pct",
    "lilee_low_income_leg",
    "pre_tax_benefit",
}


@pytest.fixture
def presets():
    return build_uk_presets(METHODS)


def _spec(**kw):
    kw.setdefault("median_share", 0.6)
    return UKPovertyMeasure("t", "t", **kw)


# ----------------------------------------------------------------- presets


def test_preset_keys_are_the_design_set(presets):
    assert set(presets) == DESIGN_PRESETS
    assert set(UK_PRESET_KEYS) == DESIGN_PRESETS


@pytest.mark.parametrize("key", sorted(DESIGN_PRESETS))
def test_every_preset_round_trips_through_from_preset(key, presets):
    spec = presets[key]
    assert spec.name == key
    assert UKPovertyMeasure.from_preset(key, ref=REF) == spec
    rebuilt = UKPovertyMeasure(
        **{f.name: getattr(spec, f.name) for f in fields(spec)}
    )
    assert rebuilt == spec


def test_from_preset_override_names_a_custom_spec(presets):
    custom = UKPovertyMeasure.from_preset(
        "hbai_relative_ahc", ref=REF, median_share=0.5
    )
    assert custom.name == "hbai_relative_ahc_custom"
    assert custom.label == f"Custom ({presets['hbai_relative_ahc'].label})"
    assert custom.base_preset == "hbai_relative_ahc"
    named = UKPovertyMeasure.from_preset(
        "hbai_relative_ahc", ref=REF, name="x", label="y", median_share=0.5
    )
    assert (named.name, named.label) == ("x", "y")
    with pytest.raises(ValueError, match="Unknown preset"):
        UKPovertyMeasure.from_preset("spm", ref=REF)


def test_preset_overrides_follow_appendix_a(presets):
    assert presets["hbai_relative_bhc"].housing_costs == "none"
    assert presets["hbai_relative_ahc"].housing_costs == "hbai"
    assert presets["hbai_absolute_ahc"].anchor == "fye2025"
    assert presets["hbai_absolute_fye2011_bhc"].anchor == "fye2011"
    assert presets["hbai_relative_bhc_40"].median_share == 0.4
    assert presets["hbai_relative_ahc_70"].median_share == 0.7
    cpa = presets["cpa2010_absolute"]
    assert (cpa.universe, cpa.anchor, cpa.housing_costs) == (
        "children",
        "fye2011",
        "none",
    )
    assert presets["cpa2010_combined_low_income"].median_share == 0.7
    scot = presets["scotland2017_absolute"]
    assert (scot.geography, scot.median_geography, scot.housing_costs) == (
        "scotland",
        "uk",
        "hbai",
    )
    smc = presets["smc_style"]
    assert smc.housing_costs == "hbai_plus_mortgage_capital"
    assert smc.deduct_childcare and smc.add_liquid_assets
    assert not smc.include_disability_benefits
    assert (smc.equivalence_scale, smc.median_share) == ("smc", 0.55)
    assert smc.median_smoothing_years == 3
    mis = presets["mis_below_75"]
    assert mis.threshold_structure == "budget_standard"
    assert (mis.budget_share, mis.equivalence_scale) == (0.75, "none")
    assert mis.deduct_childcare and mis.housing_costs == "hbai"
    dest = presets["destitution_income"]
    assert dest.budget_standard == "destitution"
    energy = presets["energy_burden_10pct"]
    assert energy.threshold_structure == "expenditure_share"
    assert energy.expenditure_share_limit == 0.1
    # DESNZ takes mortgage payments and disability benefits off income.
    lilee = presets["lilee_low_income_leg"]
    assert lilee.deduct_energy_costs
    assert not lilee.include_disability_benefits
    assert lilee.housing_costs == "hbai_plus_mortgage_capital"
    pre = presets["pre_tax_benefit"]
    assert not any(getattr(pre, f) for f in STATE_SUPPORT_FLAGS)
    assert not any(getattr(pre, f) for f in DEDUCTION_FLAGS)
    assert pre.include_employment_income and pre.include_private_transfers
    for key, spec in presets.items():
        assert spec.median_share is not None, key


def test_flag_groups_partition_income_flags():
    market = (
        set(INCOME_FLAGS) - set(STATE_SUPPORT_FLAGS) - set(DEDUCTION_FLAGS)
    )
    assert len(market) == 5
    assert "include_state_pension" in STATE_SUPPORT_FLAGS
    assert len(DEDUCTION_FLAGS) == 6


# Approximations the fields show; the combined measures are approximations
# only as presets, which the engine adds through matching_preset.
PRESET_ONLY_APPROXIMATIONS = {
    "cpa2010_combined_low_income",
    "scotland2017_combined_low_income",
}


def test_approximation_flags(presets):
    approximate = {
        "smc_style",
        "mis_below",
        "mis_below_75",
        "destitution_income",
        "energy_burden_10pct",
        "lilee_low_income_leg",
    }
    for key, spec in presets.items():
        assert spec.is_approximation == (key in approximate), key
    custom = replace(presets["hbai_relative_bhc"], add_liquid_assets=True)
    assert custom.is_approximation


def test_matching_preset_follows_fields_not_names(presets):
    for key, spec in presets.items():
        assert spec.matching_preset(presets) == key
    pre = presets["pre_tax_benefit"]
    renamed = replace(pre, name="pre_tax_benefit_custom", label="x")
    assert renamed.matching_preset(presets) == "pre_tax_benefit"
    changed = replace(pre, include_state_pension=True)
    assert changed.name == "pre_tax_benefit"
    assert changed.matching_preset(presets) is None
    assert replace(pre, name="other").matching_preset(presets) is None
    for key in PRESET_ONLY_APPROXIMATIONS:
        assert presets[key].matching_preset(presets) == key


def test_line_spec_names_the_line_a_preset_is_held_at(presets):
    pre = presets["pre_tax_benefit"]
    assert pre.line_spec(presets) == presets["hbai_relative_bhc"]
    lilee = presets["lilee_low_income_leg"]
    line = lilee.line_spec(presets)
    assert not line.deduct_energy_costs
    assert (
        replace(
            line, name=lilee.name, label=lilee.label, deduct_energy_costs=True
        )
        == lilee
    )
    for key, spec in presets.items():
        held = key in ("pre_tax_benefit", "lilee_low_income_leg")
        assert (spec.line_spec(presets) is not None) == held, key
    children = replace(pre, universe="children")
    assert children.line_spec(presets) == presets["hbai_relative_bhc"]
    assert replace(pre, threshold_multiplier=2).line_spec(presets) is None


def test_smoothing_years_stored_as_int():
    spec = _spec(median_smoothing_years=3.0)
    assert type(spec.median_smoothing_years) is int


def test_share_labels_follow_the_method_values():
    methods = dict(METHODS, deep_median_share_40=0.45)
    label = build_uk_presets(methods)["hbai_relative_bhc_40"].label
    assert "45%" in label


def test_presets_read_every_method_key():
    for key in PRESET_METHOD_KEYS.values():
        broken = {k: v for k, v in METHODS.items() if k != key}
        with pytest.raises(KeyError, match=key):
            build_uk_presets(broken)


def test_method_values_may_be_bare_numbers():
    bare = {k: v["value"] for k, v in METHODS.items()}
    assert build_uk_presets(bare) == build_uk_presets(METHODS)


def test_lazy_presets_without_methods(monkeypatch):
    monkeypatch.setattr(spec_module, "_packaged_methods", lambda: None)
    lazy = spec_module._LazyPresets()
    with pytest.raises(RuntimeError, match="methods.json"):
        len(lazy)
    assert UKPovertyMeasure("a", "b").median_share is None


# -------------------------------------------------------------- validation


@pytest.mark.parametrize(
    "value", [-1, -0.01, math.inf, math.nan, True, "1", None]
)
def test_threshold_multiplier_rejects_bad_values(value):
    with pytest.raises(ValueError, match="threshold_multiplier"):
        _spec(threshold_multiplier=value)


def test_threshold_multiplier_numpy_scalar_is_stored_as_float():
    np = pytest.importorskip("numpy")
    spec = _spec(threshold_multiplier=np.float64(1.5))
    assert type(spec.threshold_multiplier) is float


@pytest.mark.parametrize("field_name", sorted(CHOICES))
def test_unknown_choice_is_refused(field_name):
    with pytest.raises(ValueError, match=field_name):
        _spec(**{field_name: "not_a_choice"})


@pytest.mark.parametrize("flag", INCOME_FLAGS)
def test_flags_must_be_bool(flag):
    with pytest.raises(ValueError, match=flag):
        _spec(**{flag: 1})


@pytest.mark.parametrize("value", [0, -0.1, 2.5, math.nan, "0.6", True])
def test_median_share_range(value):
    with pytest.raises(ValueError, match="median_share"):
        _spec(median_share=value)


def test_median_share_accepts_up_to_two():
    assert _spec(median_share=2).median_share == 2.0


def test_budget_and_expenditure_share_ranges():
    with pytest.raises(ValueError, match="budget_share"):
        _spec(budget_share=0)
    with pytest.raises(ValueError, match="expenditure_share_limit"):
        _spec(expenditure_share_limit=1.5)
    with pytest.raises(ValueError, match="expenditure_share_limit"):
        _spec(expenditure_share_limit=0)


def test_bundle_year_anchor_needs_a_bundle_year():
    with pytest.raises(ValueError, match="anchor_year"):
        _spec(anchor="bundle_year")
    with pytest.raises(ValueError, match="anchor_year"):
        _spec(anchor="bundle_year", anchor_year=UK_BUNDLE_YEARS[0] - 1)
    spec = _spec(anchor="bundle_year", anchor_year=UK_BUNDLE_YEARS[0])
    assert spec.anchor_year == UK_BUNDLE_YEARS[0]


def test_anchor_year_without_bundle_year_anchor_is_refused():
    with pytest.raises(ValueError, match="anchor_year applies only"):
        _spec(anchor="fye2011", anchor_year=UK_BUNDLE_YEARS[0])


def test_smoothing_rules():
    with pytest.raises(ValueError, match="median_smoothing_years"):
        _spec(median_smoothing_years=2)
    with pytest.raises(ValueError, match="median_smoothing_years"):
        _spec(median_smoothing_years=True)
    with pytest.raises(ValueError, match="contemporary model median"):
        _spec(median_smoothing_years=3, anchor="fye2025")
    with pytest.raises(ValueError, match="contemporary model median"):
        _spec(median_smoothing_years=3, median_source="published")


@pytest.mark.parametrize(
    "overrides, problem",
    [
        ({"include_child_benefit": False}, "include_child_benefit"),
        ({"deduct_council_tax": False}, "deduct_council_tax"),
        ({"reset_negative_bhc_to_zero": False}, "reset_negative"),
        ({"deduct_childcare": True}, "deduct_childcare"),
        ({"deduct_energy_costs": True}, "deduct_energy_costs"),
        ({"add_liquid_assets": True}, "add_liquid_assets"),
        ({"unit": "benefit_unit"}, "unit"),
        ({"housing_costs": "hbai_plus_mortgage_capital"}, "housing_costs"),
        ({"equivalence_scale": "square_root"}, "modified OECD"),
        ({"equivalence_scale": "modified_oecd_ahc"}, "variant"),
        (
            {"geography": "scotland", "median_geography": "same_as_geography"},
            "median_geography",
        ),
    ],
)
def test_published_median_needs_hbai_income(overrides, problem):
    with pytest.raises(ValueError, match=problem):
        _spec(median_source="published", **overrides)


def test_published_median_allows_hbai_definitions():
    _spec(median_source="published")
    _spec(median_source="published", housing_costs="hbai")
    _spec(
        median_source="published",
        housing_costs="hbai",
        equivalence_scale="modified_oecd_ahc",
    )
    _spec(median_source="published", geography="wales")


def test_variants():
    assert _spec().housing_variant == "bhc"
    assert _spec(housing_costs="hbai").housing_variant == "ahc"
    assert (
        _spec(housing_costs="hbai_plus_mortgage_capital").scale_variant
        == "ahc"
    )
    assert (
        _spec(
            housing_costs="hbai", equivalence_scale="modified_oecd_bhc"
        ).scale_variant
        == "bhc"
    )


# ------------------------------------------------------ package boundaries


def test_bundle_years_agree_with_bundle_module():
    try:
        from povcalc.uk import bundle
    except ImportError:
        pytest.skip("povcalc.uk.bundle not present")
    assert tuple(bundle.UK_BUNDLE_YEARS) == UK_BUNDLE_YEARS


def test_uk_engine_imports_nothing_from_us_modules():
    for name in UK_ENGINE_FILES:
        tree = ast.parse((ROOT / "povcalc/uk" / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                # A level-1 import stays inside povcalc.uk; level 2 would
                # reach the US modules.
                module = node.module or ""
                assert node.level <= 1, (name, module)
                assert not module.startswith("povcalc"), (name, module)
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("povcalc"), name


def test_importing_povcalc_does_not_import_uk():
    code = (
        "import sys, povcalc; "
        "assert 'povcalc.uk' not in sys.modules, 'povcalc.uk imported'"
    )
    subprocess.run(
        [sys.executable, "-c", code], check=True, cwd=ROOT, timeout=120
    )


def test_lazy_attributes():
    assert uk.UKPovertyMeasure is UKPovertyMeasure
    assert "load_uk_bundle" in dir(uk)
    with pytest.raises(AttributeError):
        uk.not_a_name  # noqa: B018
    for name in uk.__all__:
        module = uk._LAZY.get(name)
        if module is None:
            assert hasattr(uk, name), name
            continue
        try:
            __import__(f"povcalc.uk.{module}")
        except ImportError:
            continue
        assert callable(getattr(uk, name)), name


# ------------------------------------------- published comparison mapping


def test_combined_presets_compare_only_with_their_low_income_leg(presets):
    from dataclasses import asdict

    from povcalc.uk.spec import UK_PRESET_PUBLISHED_COMPARISON

    assert set(UK_PRESET_PUBLISHED_COMPARISON) == {
        "cpa2010_combined_low_income",
        "scotland2017_combined_low_income",
    }
    for key, entry in UK_PRESET_PUBLISHED_COMPARISON.items():
        assert key in presets
        assert "material deprivation" in entry["context_label"]
        assert entry["context_label"].startswith("Not comparable")
        series = entry["low_income_series"]
        if series is None:
            continue
        # The comparable series is the same measure for everyone: it may
        # differ from the statutory preset only in the universe.
        a, b = asdict(presets[key]), asdict(presets[series])
        differing = {
            f for f in a if a[f] != b[f] and f not in ("name", "label")
        }
        assert differing == {"universe"}, (key, differing)
