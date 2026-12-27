"""CE threshold choices: spm-calculator's ratios scale BLS's thresholds.

The committed ratio file is checked as data. Engine behaviour is checked on
synthetic ratio files, so the cases do not move when the receipt is
refreshed.
"""

from __future__ import annotations

import hashlib
import importlib.util
import itertools
import json
import math
import re
from dataclasses import asdict, fields, replace
from pathlib import Path

import numpy as np
import pytest
from test_povcalc import (
    _household_overlays,
    _microcosm_bundle,
    _synthetic_households,
)

from povcalc import PRESETS, PovertyMeasure, engine, reference
from povcalc.engine import (
    TENURE_CODE_TO_KEY,
    _pooled_base,
    compute_thresholds,
)
from povcalc.export import (
    build_web_unit_bundle,
    generate_python_snippet,
    generate_stata_do,
)
from povcalc.household import build_household_frame
from povcalc.microcosm import (
    evaluate_microcosm_measure,
    microcosm_uses_cohabiting_unit,
)
from povcalc.reference import (
    CE_CHOICE_FIELDS,
    census_geoadj_housing_shares,
    load_ce_components,
    load_fpl_guidelines,
    load_hipm_benchmarks,
    load_inflation_indices,
    load_methods,
    load_opm_threshold_matrices,
    load_pe_parameters,
    load_spm_base_thresholds,
)
from povcalc.spec import CE_CHOICE_DEFAULT_KEY

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "povcalc" / "data" / "ce_choice_ratios.json"
WEB = ROOT / "web" / "public" / "data" / "ce_choice_ratios.json"
FIXTURE = Path(__file__).with_name("fixtures") / "ce_choices_bundle.json"
ORDER = ["renter", "owner_with_mortgage", "owner_without_mortgage", "pooled"]
OPTIONS = {
    "years": ["5", "3", "1"],
    "lag": ["1", "2", "0"],
    "price_index": ["fcsuti", "cpi_u"],
    "sample": ["with_children", "two_children", "all_units"],
    "band": ["47_53", "45_55", "40_60", "30_36"],
    "tenure": [
        "pooled_band",
        "own_band",
        "rent_free_renters",
        "rent_free_owners",
    ],
}
YEARS = tuple(range(2019, 2026))
BAND = "5|1|fcsuti|with_children|40_60|pooled_band"
THREE_YEARS = "3|1|fcsuti|with_children|47_53|pooled_band"
# One year leaves owners without mortgages too few interviews, so the file
# suppresses their ratio and keeps the others.
ONE_YEAR = "1|1|fcsuti|with_children|47_53|pooled_band"
SUPPRESSED = "owner_without_mortgage rests on 19 interviews (fewer than 30)"
# Renters' 65/64 has an exact binary form, so it lands thresholds on exact
# halves and the browser fixture checks rounding. The other ratios have no
# exact binary form, so it checks float order too.
HALF = "5|1|fcsuti|with_children|45_55|pooled_band"
HALF_RENTER = 1.015625
# Under this pooled ratio a 2021-anchored renter's threshold is 17,167.5
# with Python's compensated sum of the 2021 pooled base and 17,167.4999...
# with a left-to-right one, so the two round to different dollars.
SUM_ORDER = "5|1|fcsuti|with_children|30_36|pooled_band"
SUM_ORDER_POOLED = 0.977252012132404
SYNTHETIC = {
    HALF: [HALF_RENTER, 0.9412, 1.1093, 1.0187],
    SUM_ORDER: [0.9621, 1.0412, 0.9733, SUM_ORDER_POOLED],
    BAND: [1.0731, 0.9412, 1.1093, 1.0187],
    ONE_YEAR: [1.0623, 0.9707, None, 1.0391],
    THREE_YEARS: [
        0.9871,
        1.0333,
        0.9517,
        1.0049,
    ],
    "5|1|cpi_u|with_children|47_53|pooled_band": [
        0.9911,
        0.9874,
        1.0061,
        0.9952,
    ],
    "5|1|fcsuti|with_children|47_53|own_band": [
        0.9402,
        1.1311,
        0.8607,
        0.9813,
    ],
    "5|1|fcsuti|all_units|47_53|pooled_band": [
        1.1271,
        1.0917,
        1.1529,
        1.1142,
    ],
}


def _document(cells, years=YEARS):
    """Return a ratio file holding ``cells`` beside the baseline."""
    ratios = {
        str(year): {CE_CHOICE_DEFAULT_KEY: [1.0] * 4, **cells}
        for year in years
    }
    return {
        "key_order": [key for _, key in CE_CHOICE_FIELDS],
        "ratio_order": ORDER,
        "baseline_key": CE_CHOICE_DEFAULT_KEY,
        "choices": [
            {
                "key": key,
                "label": key,
                "default": values[0],
                "options": [{"value": v, "label": v} for v in values],
            }
            for key, values in OPTIONS.items()
        ],
        "ratios": ratios,
        "standard_errors": {
            year: {
                key: [
                    None
                    if v is None
                    else 0.0
                    if key == CE_CHOICE_DEFAULT_KEY
                    else 0.01
                    for v in cell
                ]
                for key, cell in cells_by_key.items()
                if isinstance(cell, list)
            }
            for year, cells_by_key in ratios.items()
        },
        "min_group_rows": 30,
        "no_standard_error": {year: {} for year in ratios},
        "suppressed": {
            year: {
                key: SUPPRESSED
                for key, cell in cells_by_key.items()
                if isinstance(cell, list) and None in cell
            }
            for year, cells_by_key in ratios.items()
        },
    }


@pytest.fixture
def ratio_file(monkeypatch):
    def use(cells, years=YEARS):
        document = _document(cells, years)
        monkeypatch.setattr(
            reference, "load_ce_choice_ratios", lambda: document
        )
        return document

    return use


def _first_rows(df):
    return ~df["SPM_ID"].duplicated().to_numpy()


def _basket_specs():
    spm = PRESETS["spm"]
    return {
        "SPM": spm,
        "SPM without tenure split": replace(spm, housing_tenure_split=False),
        "Harmonized SPM": PRESETS["spm_consistent_2026"],
        "2021-anchored SPM": replace(spm, anchor_year=2021),
        "SPM without geography": replace(spm, geographic_adjustment="none"),
        "NAS equivalence scale": PRESETS["spm_nas_scale"],
        "Household SPM": replace(spm, pool_household=True),
    }


# The committed ratio file.


def test_spec_defaults_are_the_ratio_files_baseline():
    data = json.loads(DATA.read_text())
    spec = PovertyMeasure(name="x", label="x")
    assert spec.ce_choice_key == CE_CHOICE_DEFAULT_KEY == data["baseline_key"]
    assert not spec.uses_ce_choices
    defaults = {f.name: f.default for f in fields(PovertyMeasure)}
    for (field, key), choice in zip(CE_CHOICE_FIELDS, data["choices"]):
        assert choice["key"] == key
        assert str(defaults[field]) == choice["default"]
        assert choice["options"][0]["value"] == choice["default"]


def test_ratio_file_covers_every_combination_or_names_why_not():
    data = json.loads(DATA.read_text())
    options = [
        [option["value"] for option in choice["options"]]
        for choice in data["choices"]
    ]
    every = {"|".join(cell) for cell in itertools.product(*options)}
    assert data["ratio_order"] and sorted(data["ratio_order"]) == sorted(ORDER)
    assert [int(y) for y in data["ratios"]] == list(YEARS)
    for year, cells in data["ratios"].items():
        assert set(cells) == every, year
        assert cells[data["baseline_key"]] == [1.0] * 4
        assert data["standard_errors"][year][data["baseline_key"]] == [0.0] * 4
        for key, cell in cells.items():
            if isinstance(cell, dict):
                assert set(cell) == {"unavailable"} and cell["unavailable"]
                assert key not in data["standard_errors"][year]
                continue
            assert len(cell) == 4
            # A null (suppressed) ratio carries a null standard error and a
            # named reason; every other ratio carries a standard error.
            se = data["standard_errors"][year][key]
            assert [v is None for v in se] == [v is None for v in cell], key
            assert (None in cell) == (key in data["suppressed"][year]), key
            lost = data["no_standard_error"][year].get(key, {})
            position = {n: i for i, n in enumerate(data["ratio_order"])}
            assert all(cell[position[name]] is None for name in lost), key
            for value, error in zip(cell, se):
                if value is not None:
                    assert math.isfinite(value) and value > 0, key
                    assert math.isfinite(error) and error >= 0, key
    assert data["min_group_rows"] == 30


def test_ce_pooled_base_adds_left_to_right_as_the_browser_does():
    # 2021's tenure-weighted bases are a case where Python's compensated
    # sum and a left-to-right sum differ in the last bit.
    mix = load_ce_components()["years"]["2021"]["tenure_mix"]
    bases = load_spm_base_thresholds()[2021]
    terms = [
        float(mix[key]) * bases[code]
        for code, key in TENURE_CODE_TO_KEY.items()
    ]
    browser = terms[0] + terms[1] + terms[2]
    assert _pooled_base(terms, {"pooled": 1.0}) == browser
    # The default path keeps the sum its published numbers came from.
    assert _pooled_base(terms, None) == sum(terms)


def test_importer_keeps_reasons_and_rejects_unexplained_nulls():
    importer = _importer()
    key = ONE_YEAR
    receipt = {
        "baseline_key": CE_CHOICE_DEFAULT_KEY,
        "ratio_order": ORDER,
        "targets": [2025],
        "cells": {
            "2025": {
                CE_CHOICE_DEFAULT_KEY: [1.0] * 4,
                key: [1.01234567, 0.99, None, None],
            }
        },
        "cell_standard_errors": {
            "2025": {
                CE_CHOICE_DEFAULT_KEY: [0.0] * 4,
                key: [0.01, 0.02, None, None],
            }
        },
        "suppressed": {
            "2025": {
                key: SUPPRESSED + "; pooled has no standard error "
                "(replicate 7: a tenure group in the band has no units in "
                "its own range)"
            }
        },
        "no_standard_error": {"2025": {key: {"pooled": "replicate 7: x"}}},
        "min_group_rows": 30,
        "generated_on": "2026-12-11",
        "method": "m",
        "limitations": ["l"],
        "choices": [],
        "key_order": [k for _, k in CE_CHOICE_FIELDS],
    }
    raw = json.dumps(receipt).encode()
    document = importer.convert(raw, "a" * 40)
    assert document["ratios"]["2025"][key] == [1.012346, 0.99, None, None]
    assert document["suppressed"] == receipt["suppressed"]
    assert document["no_standard_error"] == receipt["no_standard_error"]
    assert document["source"]["sha256"] == hashlib.sha256(raw).hexdigest()
    receipt["suppressed"] = {"2025": {}}
    with pytest.raises(ValueError, match="null with no reason"):
        importer.convert(json.dumps(receipt).encode(), "a" * 40)
    receipt["cell_standard_errors"]["2025"][key] = [0.01, None, None, None]
    with pytest.raises(ValueError, match="differ"):
        importer.convert(json.dumps(receipt).encode(), "a" * 40)


def test_ratio_file_names_its_pinned_source():
    source = json.loads(DATA.read_text())["source"]
    assert source["repository"] == "PolicyEngine/spm-calculator"
    assert re.fullmatch(r"[0-9a-f]{40}", source["commit"])
    assert re.fullmatch(r"[0-9a-f]{64}", source["sha256"])
    assert source["path"].endswith(".json")


def test_web_copy_matches_the_package_copy():
    assert WEB.read_bytes() == DATA.read_bytes()


# Engine behaviour on synthetic ratio files.


def test_default_choices_never_read_the_ratio_file(monkeypatch):
    def unread():
        raise AssertionError("read the CE ratio file")

    monkeypatch.setattr(reference, "load_ce_choice_ratios", unread)
    df = _synthetic_households()
    for spec in _basket_specs().values():
        thresholds, meta = compute_thresholds(df, spec)
        assert "ce_choices" not in meta
        assert np.isfinite(thresholds).all()
        # Nor do the exports, even for 2019.
        assert "evaluate_measure" in generate_python_snippet(spec, 2019)


@pytest.mark.parametrize("case", _basket_specs())
def test_unit_ratios_reproduce_bls_thresholds(ratio_file, case):
    ratio_file({BAND: [1.0] * 4})
    df = _synthetic_households()
    spec = _basket_specs()[case]
    chosen = replace(spec, ce_band="40_60")
    thresholds, meta = compute_thresholds(df, chosen)
    np.testing.assert_array_equal(thresholds, compute_thresholds(df, spec)[0])
    assert meta["ce_choices"] == BAND


@pytest.mark.parametrize("case", _basket_specs())
def test_ratios_scale_each_tenure(ratio_file, case):
    # Renters double, owners with a mortgage halve, owners without one keep
    # BLS's threshold, and the pooled threshold rises by half.
    ratio_file({BAND: [2.0, 0.5, 1.0, 1.5]})
    df = _synthetic_households()
    spec = _basket_specs()[case]
    base = compute_thresholds(df, spec)[0]
    scaled = compute_thresholds(df, replace(spec, ce_band="40_60"))[0]
    # A pooled household takes its reference person's tenure.
    units = build_household_frame(df) if spec.pool_household else df
    tenure = units["SPM_TENMORTSTATUS"].to_numpy()
    if spec.housing_tenure_split:
        expected = np.select(
            [tenure == 3, tenure == 1, tenure == 2], [2.0, 0.5, 1.0]
        )
    else:
        expected = np.full(len(df), 1.5)
    # Each engine rounds the scaled threshold once, so allow a dollar.
    assert np.abs(scaled - base * expected).max() <= 1.0
    assert (scaled != base).any()


def test_unavailable_years_and_cells_raise(ratio_file):
    window = "the cached CE files do not cover its window"
    ratio_file(
        {BAND: {"unavailable": window}, ONE_YEAR: SYNTHETIC[ONE_YEAR]},
        years=(2021, 2025),
    )
    df = _synthetic_households()
    spm = PRESETS["spm"]
    with pytest.raises(ValueError, match=window):
        compute_thresholds(df, replace(spm, ce_band="40_60"))
    # A suppressed tenure ratio blocks the tenure split but not the pooled
    # threshold.
    with pytest.raises(
        ValueError, match=re.escape(f"tenure ratios: {SUPPRESSED}")
    ):
        compute_thresholds(df, replace(spm, ce_years=1))
    unsplit = replace(spm, housing_tenure_split=False)
    thresholds, meta = compute_thresholds(df, replace(unsplit, ce_years=1))
    assert meta["ce_choice_ratios"]["2"] is None
    assert (thresholds > compute_thresholds(df, unsplit)[0]).all()
    # The file holds 2021 and 2025, so 2020 falls before its span and 2023
    # inside it; the message names the missing year either way.
    for year in (2020, 2023):
        with pytest.raises(
            ValueError, match=f"no ratios for threshold year {year},"
        ):
            compute_thresholds(df, replace(spm, ce_years=3, anchor_year=year))
    # CE choices start in 2020 whatever the file or the basket holds; the
    # harmonized basket builds 2019 from BLS's revised components.
    refusal = re.escape(
        "CE choices apply to threshold years from 2020, the first year "
        "whose published CPS ASEC thresholds follow BLS's current choices, "
        "so povcalc cannot set 2019 thresholds under these CE choices."
    )
    for preset in ("spm", "spm_consistent_2026"):
        with pytest.raises(ValueError, match=refusal):
            compute_thresholds(
                df, replace(PRESETS[preset], ce_years=3, anchor_year=2019)
            )


def test_specs_reject_choices_povcalc_cannot_honor(ratio_file):
    ratio_file(SYNTHETIC)
    spm = PRESETS["spm"]
    with pytest.raises(ValueError, match="component_basket"):
        replace(PRESETS["opm"], ce_band="40_60")
    with pytest.raises(ValueError, match="ce_years=4"):
        replace(spm, ce_years=4)
    with pytest.raises(ValueError, match="ce_band='99_99'"):
        replace(spm, ce_band="99_99")
    assert replace(spm, ce_years=3).uses_ce_choices


def test_microcosm_applies_the_ratios(ratio_file):
    ratio_file({BAND: [1.0] * 4, THREE_YEARS: [0.5] * 4})
    cash = [1000.0 * k + 0.25 for k in range(80)]
    bundle = _microcosm_bundle(
        2025,
        fips=[6] * 80,
        nper=[4] * 80,
        kids=[2] * 80,
        adults=[2] * 80,
        cash=cash,
    )
    for units in (bundle["related"], bundle["cohabiting"]):
        units["ce_thresh"] = [40000.0] * 80
    for spec in (PRESETS["spm"], PRESETS["spm_consistent_2026"]):
        base = evaluate_microcosm_measure(2025, spec, bundle=bundle)
        same = evaluate_microcosm_measure(
            2025, replace(spec, ce_band="40_60"), bundle=bundle
        )
        assert same == base
        half = evaluate_microcosm_measure(
            2025, replace(spec, ce_years=3), bundle=bundle
        )
        # Cash sits a quarter dollar off each $1,000, so halving the
        # threshold before or after rounding leaves the same units poor.
        expected = evaluate_microcosm_measure(
            2025, replace(spec, threshold_multiplier=0.5), bundle=bundle
        )
        assert half["all_pct"] == expected["all_pct"]
        assert half["all_pct"] < base["all_pct"]


def test_exports_carry_or_flag_the_choices(ratio_file):
    # The exports check the cell, so the file needs this one.
    both = "3|1|fcsuti|with_children|40_60|pooled_band"
    ratio_file({**SYNTHETIC, both: SYNTHETIC[BAND]})
    spec = replace(PRESETS["spm"], ce_years=3, ce_band="40_60")
    snippet = generate_python_snippet(spec, 2025)
    assert "ce_years=3" in snippet and "ce_band='40_60'" in snippet
    # Only the choices that differ from BLS's, and the literal rebuilds the
    # measure.
    assert "ce_lag" not in snippet and "ce_tenure" not in snippet
    literal = snippet.split("spec = ", 1)[1].split("\n", 1)[0]
    assert eval(literal, {"PovertyMeasure": PovertyMeasure}) == spec
    native = generate_stata_do(spec, 2025)
    assert "CE threshold choices 3|1|fcsuti|with_children|40_60" in native
    assert "recomputing the housing subsidy cap" in native
    assert native.endswith("exit 198\n")


def test_exports_of_bls_choices_name_no_ce_field():
    # So the code runs on a povcalc without CE choices too.
    spec = PRESETS["spm"]
    for code in (
        generate_python_snippet(spec, 2025),
        generate_stata_do(spec, 2025, mode="python_bridge"),
    ):
        for name, _ in reference.CE_CHOICE_FIELDS:
            assert f"{name}=" not in code, name
        literal = code.split("spec = ", 1)[1].split("\n", 1)[0]
        assert eval(literal, {"PovertyMeasure": PovertyMeasure}) == spec


def test_exports_refuse_the_choices_the_engines_refuse(ratio_file):
    window = "the cached CE files do not cover its window"
    ratio_file({**SYNTHETIC, BAND: {"unavailable": window}})
    spm = PRESETS["spm"]
    three = replace(spm, ce_years=3)
    # The thresholds' base year decides, as in compute_thresholds: the
    # reference year unanchored, or the anchor year. The file holds 2019
    # cells, but the choices apply from 2020.
    for spec, year, base_year in (
        (three, 2019, 2019),
        (replace(three, anchor_year=2019), 2025, 2019),
        (replace(spm, ce_band="40_60"), 2025, 2025),
        (replace(spm, ce_years=1), 2025, 2025),
    ):
        with pytest.raises(ValueError) as refused:
            engine.ce_choice_ratios(base_year, spec)
        reason = re.escape(str(refused.value))
        with pytest.raises(ValueError, match=reason):
            generate_python_snippet(spec, year)
        for mode in ("native", "python_bridge"):
            with pytest.raises(ValueError, match=reason):
                generate_stata_do(spec, year, mode=mode)
    # A 2020 base applies them to an older reference year.
    based = replace(three, anchor_year=2020)
    assert "ce_years=3" in generate_python_snippet(based, 2019)
    bridge = generate_stata_do(based, 2019, mode="python_bridge")
    assert "ce_years=3" in bridge


# Python and browser parity.


def _parity_cases():
    spm = PRESETS["spm"]
    return {
        "BLS choices": spm,
        "Band 40-60": replace(spm, ce_band="40_60"),
        "Band 45-55, renters on exact halves": replace(spm, ce_band="45_55"),
        "Band 40-60 without tenure split": replace(
            spm, ce_band="40_60", housing_tenure_split=False
        ),
        "One year without tenure split": replace(
            spm, ce_years=1, housing_tenure_split=False
        ),
        "Harmonized, three years": replace(
            PRESETS["spm_consistent_2026"], ce_years=3
        ),
        "2021-anchored, CPI-U": replace(
            spm, anchor_year=2021, ce_price_index="cpi_u"
        ),
        "2021-anchored band 40-60 without tenure split": replace(
            spm, anchor_year=2021, ce_band="40_60", housing_tenure_split=False
        ),
        "2021-anchored pooled base on a float boundary": replace(
            spm, anchor_year=2021, ce_band="30_36", housing_tenure_split=False
        ),
        "Households, band 40-60": replace(
            spm, pool_household=True, ce_band="40_60"
        ),
        # The synthetic CPS units each hold one family, so the related and
        # cohabiting tables agree there and this case checks the
        # related-family spec's arithmetic; the Microcosm case, with its own
        # related table, checks that the related table is the one read.
        "Related-family spec, band 40-60": replace(
            spm,
            pool_cohabiting_partners=False,
            pool_foster_children=False,
            pool_unrelated_children_under_15=False,
            include_snap=False,
            include_housing_subsidies=False,
            include_school_lunch=False,
            include_liheap=False,
            include_wic=False,
            include_broadband_subsidies=False,
            deduct_work_and_childcare=False,
            deduct_child_support_paid=False,
            ce_band="40_60",
        ),
        "No geography, own bands": replace(
            spm, geographic_adjustment="none", ce_tenure="own_band"
        ),
        "NAS scale, all units": replace(
            PRESETS["spm_nas_scale"], ce_sample="all_units"
        ),
    }


# Microcosm units across tenures, household sizes, geography and states.
# A four-person renter at 20,000 lands on 20,312.5 under HALF.
_MICROCOSM_SHAPES = ((4, 2, 2, 10000), (1, 0, 1, 4635), (3, 1, 2, 8195))


def _microcosm_parity_bundle() -> dict:
    configs = [
        (ten, geo, shape, fips)
        for ten in (1, 2, 3)
        for geo in (10000, 8732)
        for shape in _MICROCOSM_SHAPES
        for fips in (6, 2)
    ]
    n = len(configs)
    bundle = _microcosm_bundle(
        2025,
        fips=[c[3] for c in configs],
        nper=[c[2][0] for c in configs],
        kids=[c[2][1] for c in configs],
        adults=[c[2][2] for c in configs],
        cash=[0.0] * n,
    )
    units = bundle["related"]
    units["ten"] = [c[0] for c in configs]
    units["geo10k"] = [c[1] for c in configs]
    units["eq10k"] = [c[2][3] for c in configs]
    units["ce_thresh"] = [
        20000.0
        if c[2][3] == 10000 and c[1] == 10000
        else float(round(37000 * c[2][3] / 10000 * (0.4 * c[1] / 10000 + 0.6)))
        for c in configs
    ]
    for column in ("w_child", "w_old", "w_unins"):
        units[column] = [0.0] * n
    # Related families get their own table, the same units in reverse, so a
    # spec that reads the wrong table reads other units.
    bundle["related"] = {
        column: list(reversed(values)) for column, values in units.items()
    }
    bundle["cohabiting"] = units
    bundle["calculated_only"] = True
    return bundle


def _microcosm_thresholds(bundle: dict, spec) -> list[float]:
    """Each unit's Microcosm threshold, read from who counts as poor.

    ``evaluate_microcosm_measure`` reports totals, so unit ``i`` weighs
    ``1000 * 2**i`` and the poor total names the poor units. A binary search
    on each unit's cash then finds the smallest cash that is not poor,
    which is the (whole-dollar) threshold.
    """
    table = "cohabiting" if microcosm_uses_cohabiting_unit(spec) else "related"
    n = len(bundle[table]["ten"])
    trial = json.loads(json.dumps(bundle))
    trial[table]["w_all"] = [1000.0 * 2**i for i in range(n)]
    low, high = [0] * n, [400_000] * n
    while any(h - lo > 1 for lo, h in zip(low, high)):
        middle = [(lo + h) // 2 for lo, h in zip(low, high)]
        trial[table]["cash"] = [float(m) for m in middle]
        stats = evaluate_microcosm_measure(2025, spec, bundle=trial)
        # The totals carry the bundle's weight scale; the share does not.
        poor = round(
            stats["poor_thousands"] / stats["universe_thousands"] * (2**n - 1)
        )
        for i in range(n):
            if poor >> i & 1:
                low[i] = middle[i]
            else:
                high[i] = middle[i]
    return [float(h) for h in high]


def _write_ce_fixture(path, monkeypatch):
    document = _document(SYNTHETIC, years=(2021, 2025))
    monkeypatch.setattr(reference, "load_ce_choice_ratios", lambda: document)
    df = _synthetic_households()
    overlays = _household_overlays(df)
    bundle = build_web_unit_bundle(df, overlays=overlays)
    first = _first_rows(df)
    # The bundle's cohabiting units follow the frame's SPM unit order.
    assert bundle["cohabiting"]["ce_thresh"] == [
        float(t) for t in df["SPM_POVTHRESHOLD"].to_numpy()[first]
    ]
    # Some renter's threshold lands on an exact half under HALF, where
    # rounding half up and half to even part ways.
    units = bundle["cohabiting"]
    assert any(
        (thresh * HALF_RENTER) % 1 == 0.5
        for thresh, ten in zip(units["ce_thresh"], units["ten"])
        if ten == 3
    )
    households = build_household_frame(df)
    first_household = ~households["SPM_ID"].duplicated().to_numpy()

    def python_thresholds(spec):
        if spec.pool_household:
            return compute_thresholds(households, spec)[0][first_household]
        return compute_thresholds(df, spec)[0][first]

    cases = [
        {
            "name": name,
            "spec": asdict(spec),
            "thresholds": [float(t) for t in python_thresholds(spec)],
        }
        for name, spec in _parity_cases().items()
    ]
    # The boundary case moves a dollar when the pooled base is summed
    # exactly (as Python 3.12's sum nearly does) instead of left to right,
    # so the fixture checks the summation order end to end.
    boundary = _parity_cases()["2021-anchored pooled base on a float boundary"]
    with monkeypatch.context() as patch:
        patch.setattr(
            engine, "_pooled_base", lambda terms, ratios: math.fsum(terms)
        )
        compensated = python_thresholds(boundary)
    assert list(compensated) != next(
        c["thresholds"] for c in cases if c["spec"] == asdict(boundary)
    )
    years = (2021, 2025)
    cpi = load_inflation_indices()["cpi_u"]
    hipm = load_hipm_benchmarks()["years"]
    ref_data = {
        "spm_base_thresholds": {
            y: load_spm_base_thresholds()[y] for y in years
        },
        "opm_thresholds": {
            y: {
                f"{n}|{k}|{int(e)}": value
                for (n, k, e), value in load_opm_threshold_matrices()[
                    y
                ].items()
            }
            for y in years
        },
        "fpl_guidelines": {y: load_fpl_guidelines()[y] for y in years},
        "ce_components": {
            "census_housing_cap": load_ce_components()["census_housing_cap"],
            "microcosm_geoadj_housing_share": load_ce_components()[
                "microcosm_geoadj_housing_share"
            ],
            "years": {
                y: {
                    **load_ce_components()["years"][str(y)],
                    "census_geoadj_housing_shares": census_geoadj_housing_shares(
                        y
                    ),
                }
                for y in years
            },
        },
        "hipm_benchmarks": {
            "years": {
                y: {
                    "aca_silver_40_monthly": hipm[str(y)][
                        "aca_silver_40_monthly"
                    ]
                }
                for y in years
            }
        },
        "inflation_indices": {
            "cpi_u": {"values": {y: cpi["values"][str(y)] for y in years}}
        },
        "pe_parameters": load_pe_parameters(),
        "methods": load_methods(),
        "ce_choice_ratios": document,
    }
    microcosm = _microcosm_parity_bundle()
    microcosm_cases = [
        {
            "name": name,
            "spec": asdict(spec),
            "thresholds": _microcosm_thresholds(microcosm, spec),
        }
        for name, spec in _parity_cases().items()
        if spec.pool_related_subfamilies and not spec.is_household_unit
    ]
    data = {
        "bundle": bundle,
        "refData": ref_data,
        "cases": cases,
        "microcosm": {"bundle": microcosm, "cases": microcosm_cases},
    }
    path.write_text(
        json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8"
    )


def test_ce_browser_fixture_is_current(tmp_path, monkeypatch):
    fresh = tmp_path / FIXTURE.name
    _write_ce_fixture(fresh, monkeypatch)
    assert fresh.read_bytes() == FIXTURE.read_bytes()


# The paper section, which shows only once the option is live.

PAPER = ROOT / "paper" / "us-poverty-measurement.qmd"
RENDERED = ROOT / "paper" / "us-poverty-measurement.html"
APP = ROOT / "web" / "src" / "App.jsx"
GATE = '::: {.content-visible when-meta="ce_choices_live"}'


def _importer():
    path = ROOT / "scripts" / "import_ce_choice_ratios.py"
    spec = importlib.util.spec_from_file_location(
        "import_ce_choice_ratios", path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _gated_block() -> str:
    qmd = PAPER.read_text(encoding="utf-8")
    start = qmd.index(GATE)
    return qmd[start : qmd.index("\n:::\n", start)]


def test_paper_section_goes_live_with_the_app():
    qmd = PAPER.read_text(encoding="utf-8")
    front = qmd.split("---", 2)[1]
    live = "const CE_CHOICES_LIVE = true;" in APP.read_text(encoding="utf-8")
    assert live or "const CE_CHOICES_LIVE = false;" in APP.read_text(
        encoding="utf-8"
    )
    # The front matter sets the gate exactly when the app shows the option,
    # and the committed render shows the section exactly then too. (The PDF
    # is compressed; it is rendered from the same source.)
    assert ("ce_choices_live: true" in front) == live
    quarto = (ROOT / "paper" / "_quarto.yml").read_text(encoding="utf-8")
    assert "ce_choices_live" not in quarto
    html = RENDERED.read_text(encoding="utf-8")
    assert ("tbl-ce-choices" in html) == live
    # Every mention of the section sits inside the gate.
    block = _gated_block()
    assert qmd.count("tbl-ce-choices") == block.count("tbl-ce-choices")
    assert "PLACEHOLDER" not in qmd


def test_paper_table_never_prints_a_positive_standard_error_as_zero():
    change = _importer()._change
    assert change(0.985, 0.0003) == "−1.5% (<0.1)"
    assert change(1.0004, 0.0004) == "0.0% (<0.1)"
    assert change(1.0, 0.0) == "0.0% (0.0)"
    assert change(1.019, 0.005) == "+1.9% (0.5)"


def test_paper_table_matches_the_ratio_file():
    data = json.loads(DATA.read_text())
    rows = _importer().paper_table(data, 2025)
    block = _gated_block()
    table = [line for line in block.splitlines() if line.startswith("|")]
    assert table == rows
    assert f"commit `{data['source']['commit'][:7]}`" in " ".join(
        block.split()
    )


def test_ce_choice_scales_housing_before_comparing_caps(ratio_file):
    from test_engine_invariants import browser

    from povcalc.export import build_web_reference

    ratios = ratio_file({BAND: [0.9, 1, 1, 1]})
    frame = _synthetic_households().assign(
        SPM_TENMORTSTATUS=3,
        SPM_GEOADJ=1.0,
        SPM_EQUIVSCALE=1.0,
        SPM_CAPHOUSESUB=15000,
        rec_spm_totval=20000,
    )
    year = int(frame["reference_year"].iat[0])
    original = (
        load_spm_base_thresholds()[year][3]
        * census_geoadj_housing_shares(year)["renter"]
    )
    spec = replace(PRESETS["spm"], ce_band="40_60")
    baseline = engine.compute_resources(frame, PRESETS["spm"])
    resources = engine.compute_resources(frame, spec)
    np.testing.assert_allclose(baseline - resources, 0.1 * original)
    refs = {**build_web_reference(), "ce_choice_ratios": ratios}
    bundle = build_web_unit_bundle(frame, overlays={})
    (result,) = browser(refs, [(bundle, spec)])
    np.testing.assert_allclose(
        [row["resources"] for row in result["unit_results"]],
        resources[_first_rows(frame)],
        rtol=0,
        atol=1e-8,
    )
