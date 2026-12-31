"""Synthetic invariants across the CPS, Microcosm, and browser evaluators."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from dataclasses import asdict, replace
from fractions import Fraction
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from test_povcalc import (
    _microcosm_bundle,
    _synthetic_households,
    _synthetic_tables,
    _threshold_frame,
)

from povcalc import (
    PRESETS,
    REFERENCE_YEARS,
    assemble_asec_microdata,
    build_web_unit_bundle,
    compute_resources,
    compute_thresholds,
    evaluate_measure,
    evaluate_microcosm_measure,
    load_ce_components,
    load_fpl_guidelines,
    load_hipm_benchmarks,
    load_inflation_indices,
    load_opm_threshold_matrices,
    load_spm_all_tenure_bases,
    load_spm_base_thresholds,
    write_web_unit_bundle,
)
from povcalc.asec import UNRECORDED_FAMILY_CODE
from povcalc.engine import (
    PE_TAX_OVERLAY_YEARS,
    PE_TRANSFER_OVERLAY_YEARS,
    _equivalence_scale_for_unit,
    _frame_for_spec,
    _unit_context,
    poverty_gap,
    poverty_line,
)
from povcalc.export import generate_python_snippet, generate_stata_do
from povcalc.household import (
    _betson_three_parameter_scale,
    build_household_frame,
)
from povcalc.microcosm import microcosm_uses_cohabiting_unit
from povcalc.reference import census_geoadj_housing_shares, inflation_factor
from scripts.build_all_artifacts import (
    PE_BUILD_IN,
    TAXSIM_BUILD_IN,
    check_overlays,
)

YEAR = 2025
ROOT = Path(__file__).resolve().parents[1]
STATES = (  # fmt: skip
    1,
    2,
    4,
    5,
    6,
    8,
    9,
    10,
    11,
    12,
    13,
    15,
    16,
    17,
    18,
    19,
    20,
    21,
    22,
    23,
    24,
    25,
    26,
    27,
    28,
    29,
    30,
    31,
    32,
    33,
    34,
    35,
    36,
    37,
    38,
    39,
    40,
    41,
    42,
    44,
    45,
    46,
    47,
    48,
    49,
    50,
    51,
    53,
    54,
    55,
    56,
)
RACES = ("white", "black", "hispanic", "asian", "other_race")
RACE_COLUMNS = (
    "is_white_nh",
    "is_black_nh",
    "is_hispanic",
    "is_asian_nh",
    "is_other_nh",
)
NODE = """
import { readFileSync } from "node:fs";
import { evaluateBundle } from "./web/src/engine/povEngine.js";
import { VARIANT_PRESETS } from "./web/src/lib/variantPresets.js";

const { refData, cases } = JSON.parse(readFileSync(0, "utf8"));
const results = cases.map(({ bundle, spec }) => {
  if (typeof spec === "string") spec = VARIANT_PRESETS[spec].apply(refData);
  const { elapsed_ms, ...result } = evaluateBundle(
    bundle, refData, spec, { includeUnitResults: true },
  );
  return result;
});
console.log(JSON.stringify(results));
"""


@pytest.fixture(scope="module")
def references():
    path = ROOT / "tests" / "fixtures" / "household_bundle.json"
    data = json.loads(path.read_text())["refData"]
    data["inflation_indices"] = load_inflation_indices()
    year = 2019
    data["opm_thresholds"][year] = {
        f"{n}|{k}|{int(old)}": value
        for (n, k, old), value in load_opm_threshold_matrices()[year].items()
    }
    data["ce_components"]["years"][year] = {
        **load_ce_components()["years"][str(year)],
        "census_geoadj_housing_shares": census_geoadj_housing_shares(year),
    }
    data["hipm_benchmarks"]["years"][year] = load_hipm_benchmarks()["years"][
        str(year)
    ]
    data["spm_all_tenure_bases"][year] = load_spm_all_tenure_bases()[year]
    data["spm_base_thresholds"][year] = load_spm_base_thresholds()[year]
    data["fpl_guidelines"][year] = load_fpl_guidelines()[year]
    return data


def browser(references, cases):
    if shutil.which("node") is None:
        pytest.skip("Node is required to evaluate the browser engine")
    payload = {
        "refData": references,
        "cases": [
            {
                "bundle": bundle,
                "spec": spec if isinstance(spec, str) else asdict(spec),
            }
            for bundle, spec in cases
        ],
    }
    process = subprocess.run(
        ["node", "--input-type=module", "-e", NODE],
        input=json.dumps(payload),
        capture_output=True,
        check=True,
        cwd=ROOT,
        text=True,
    )
    return json.loads(process.stdout)


@pytest.fixture(scope="module")
def units():
    rng = np.random.default_rng(20261211)
    templates = list(_synthetic_households().groupby("SPM_ID", sort=False))
    base = load_spm_base_thresholds()[YEAR]
    matrix = load_opm_threshold_matrices()[YEAR]
    frames = []
    for index, state in enumerate(np.repeat(STATES, 4), 1):
        _, source = templates[rng.integers(len(templates))]
        frame = source.copy()
        if index == 1:
            _, family = next(pair for pair in templates if len(pair[1]) == 2)
            frame = family.iloc[[0] + [1] * 11].copy()
        n = len(frame)
        kids = int((frame["A_AGE"] < 18).sum())
        age = int(frame["A_AGE"].iloc[0])
        tenure = index % 3 + 1
        geo = rng.integers(7500, 14501) / 10000
        scale = round(
            _betson_three_parameter_scale(
                np.array([n - kids]), np.array([kids])
            )[0],
            4,
        )
        cash = int(rng.integers(-1000, 110000)) if index % 7 else 0
        frame = frame.assign(
            PH_SEQ=index,
            PF_SEQ=1,
            P_SEQ=np.arange(1, n + 1),
            SPM_ID=index,
            opm_unit_id=index,
            split_unit_id=index,
            GESTFIPS=state,
            HRHTYPE=6,
            PERRP=[40] + [48] * (n - 1),
            POV_UNIV=1,
            weight=10 * rng.integers(0, 40, size=n),
            SPM_HAGE=age,
            SPM_NUMPER=n,
            SPM_NUMKIDS=kids,
            SPM_NUMADULTS=n - kids,
            SPM_EQUIVSCALE=scale,
            SPM_GEOADJ=geo,
            SPM_TENMORTSTATUS=tenure,
            SPM_POVTHRESHOLD=round(base[tenure] * scale * geo),
            rec_spm_totval=float(cash),
            rec_opm_raw21_sum=float(cash),
            rec_opm_nper=n,
            rec_opm_relu18=min(kids, 9),
            rec_opm_relu18_raw=kids,
            rec_opm_head_age=age,
            rec_opm_threshold=matrix[
                min(n, 9), min(kids, 8), n <= 2 and age >= 65
            ],
            raw21_income=[cash] + [0] * (n - 1),
        )
        races = rng.integers(0, len(RACES), size=n)
        for number, column in enumerate(RACE_COLUMNS):
            frame[column] = (races == number).astype(int)
        # Compare the engines on amounts that the bundle stores losslessly.
        for column in frame.filter(regex=r"^(opm|hipm)_unit_").columns:
            frame[column] = frame[column].round()
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def cps_arrays(frame, spec):
    resources = compute_resources(frame, spec, overlays={})
    thresholds = compute_thresholds(frame, spec)[0]
    return resources, thresholds, resources < thresholds


def assert_accounting(result, weights, poor, partitions, *, decimals=None):
    total = weights.sum()

    def rate(mask):
        denominator = weights[mask].sum()
        value = (
            100 * weights[poor & mask].sum() / denominator
            if denominator
            else 0
        )
        return round(value, decimals) if decimals is not None else value

    assert result["all_pct"] == pytest.approx(
        rate(np.ones(len(poor), dtype=bool)), abs=1e-10, rel=0
    )
    for partition in partitions:
        assert np.all(np.sum(list(partition.values()), axis=0) == 1)
        assert (
            sum(weights[mask & poor].sum() for mask in partition.values())
            == weights[poor].sum()
        )
        for key, mask in partition.items():
            assert result[f"{key}_pct"] == pytest.approx(
                rate(mask), abs=1e-10, rel=0
            )
    assert 0 <= weights[poor].sum() <= total
    assert all(
        0 <= value / 100 <= 1
        for key, value in result.items()
        if key.endswith("_pct")
    )


def test_seeded_status_rate_and_accounting(units, references):
    bundle = build_web_unit_bundle(units, overlays={})
    cases = list(PRESETS.values())
    cases += [
        replace(PRESETS["opm"], pool_related_subfamilies=False),
        replace(PRESETS["spm"], transfer_source="reported_dollars_only"),
        replace(PRESETS["spm"], cap_work_and_childcare=False),
    ]
    cases += [
        replace(
            PRESETS["spm"],
            threshold_structure=structure,
            geographic_adjustment=geography,
            equivalence_scale=scale,
            housing_tenure_split=split,
        )
        for structure, geography, scale, split in product(
            (
                "orshansky_food_multiplier",
                "administrative_guideline",
                "component_basket",
            ),
            ("none", "acs_rent_index", "alaska_hawaii"),
            ("three_parameter", "nas_two_parameter", "linear_per_person"),
            (True, False),
        )
    ]
    results = browser(references, [(bundle, spec) for spec in cases] * 2)
    assert results[: len(cases)] == results[len(cases) :]

    first = ~units["SPM_ID"].duplicated().to_numpy()
    weights = units["weight"].to_numpy()
    age = units["A_AGE"].to_numpy()
    tenure = units["SPM_TENMORTSTATUS"].to_numpy()
    partitions = [
        {
            "child": age < 18,
            "working_age": (age >= 18) & (age < 65),
            "older_adult": age >= 65,
        },
        {
            name: units[column].to_numpy() == 1
            for name, column in zip(RACES, RACE_COLUMNS)
        },
        {
            "owner_with_mortgage": tenure == 1,
            "owner_without_mortgage": tenure == 2,
            "renter": tenure == 3,
        },
    ]
    for spec, result in zip(cases, results):
        resources, thresholds, poor = cps_arrays(units, spec)
        assert np.isfinite(resources).all(), spec.name
        assert np.isfinite(thresholds).all() and (thresholds > 0).all(), (
            spec.name
        )
        assert all(
            np.isfinite(row["resources"])
            and np.isfinite(row["threshold"])
            and row["threshold"] > 0
            for row in result["unit_results"]
        )
        assert [row["poor"] for row in result["unit_results"]] == poor[
            first
        ].tolist(), spec.name
        stats = evaluate_measure(units, spec, overlays={})
        assert stats == evaluate_measure(units, spec, overlays={})
        assert_accounting(stats, weights, poor, partitions, decimals=4)
        assert_accounting(result, weights, poor, partitions)
        raw_rate = weights[poor].sum() / weights.sum()
        assert result["all_pct"] / 100 == pytest.approx(
            raw_rate, abs=1e-12, rel=0
        )
        count = weights[poor].sum()
        assert (
            stats["poor_thousands"] == result["poor_thousands"] == count / 1000
        )
        assert (
            sum(row["poor_w"] for row in result["by_state"].values())
            == count * 100
        )
        for state, row in result["by_state"].items():
            match = units["GESTFIPS"].to_numpy() == int(state)
            assert row["poor_w"] == weights[poor & match].sum() * 100
            assert row["tot_w"] == weights[match].sum() * 100


def test_seeded_boundary_monotonicity_and_households(units, references):
    spec = PRESETS["spm"]
    households = replace(spec, pool_household=True)
    larger = replace(spec, threshold_multiplier=1.2)
    offsets = np.resize(
        np.array([-0.01, 0, 0.01]), len(units.drop_duplicates("SPM_ID"))
    )
    delta = units["SPM_ID"].map(dict(enumerate(offsets, 1))).to_numpy()
    resources, thresholds, _ = cps_arrays(units, spec)
    baseline = units.assign(
        rec_spm_totval=units["rec_spm_totval"] + thresholds - resources + delta
    )
    increased = baseline.copy()
    unit = increased["SPM_ID"] == 1
    increased.loc[unit, "rec_spm_totval"] += 1
    transferred = baseline.copy()
    transferred.loc[unit, "SPM_SNAPSUB"] += 1
    paired = units.assign(PH_SEQ=(units["PH_SEQ"] + 1) // 2)
    cases = [
        (baseline, spec),
        (baseline, larger),
        (increased, spec),
        (transferred, spec),
        (baseline, households),
        (paired, spec),
        (paired, households),
        (paired, replace(households, include_housing_subsidies=False)),
    ]
    payload = []
    for frame, measure in cases:
        bundle = build_web_unit_bundle(frame, overlays={})
        # Inject cents after packing to test the comparison at cent boundaries.
        bundle["cohabiting"]["cash"] = frame.drop_duplicates("SPM_ID")[
            "rec_spm_totval"
        ].tolist()
        payload.append((bundle, measure))
    browser_results = browser(references, payload)
    python = [cps_arrays(frame, measure) for frame, measure in cases]
    before, after, income, transfer, singleton = python[:5]
    assert np.array_equal(before[2], delta < 0)
    assert np.all(before[2] <= after[2])
    for changed in (income, transfer):
        assert np.all(changed[2] <= before[2])
        assert np.array_equal(changed[0] - before[0], unit.to_numpy())
    for original, pooled in zip(before, singleton):
        np.testing.assert_array_equal(original, pooled)
    for (frame, measure), (resources, thresholds, poor), result in zip(
        cases, python, browser_results
    ):
        key = "PH_SEQ" if measure.pool_household else "SPM_ID"
        first = ~frame[key].duplicated().to_numpy()
        assert [row["poor"] for row in result["unit_results"]] == poor[
            first
        ].tolist()
        np.testing.assert_allclose(
            [row["resources"] for row in result["unit_results"]],
            resources[first],
            atol=1e-10,
            rtol=0,
        )
        assert np.isfinite(thresholds).all()
    assert browser_results[0] == browser_results[4]
    assert browser_results[0]["all_pct"] <= browser_results[1]["all_pct"]
    before, adjusted, without = browser_results[-3:]
    # Pooling adds up the units' resources, their subsidies included.
    subsidy = paired["SPM_CAPHOUSESUB"].where(~paired["SPM_ID"].duplicated())
    pooled = python[-1][0] + subsidy.groupby(paired["PH_SEQ"]).transform("sum")
    assert python[-3][0][~paired["SPM_ID"].duplicated()].sum() == (
        pytest.approx(pooled[~paired["PH_SEQ"].duplicated()].sum(), abs=1e-6)
    )
    unadjusted = subsidy.sum() + sum(
        row["resources"] for row in without["unit_results"]
    )
    assert unadjusted == pytest.approx(
        sum(row["resources"] for row in before["unit_results"]), abs=1e-6
    )
    # These synthetic pairs mix tenures and areas. A lower pooled housing
    # allowance can reduce assistance, but cannot increase it.
    assert np.all(python[-2][0] <= pooled)
    assert unadjusted > sum(
        row["resources"] for row in adjusted["unit_results"]
    )

    micro_cases = [
        ("baseline", payload[0][0], spec),
        ("threshold", payload[1][0], larger),
        ("income", payload[2][0], spec),
        ("transfer", payload[3][0], spec),
    ]
    for index, (name, bundle, measure) in enumerate(micro_cases):
        data = {**bundle, "calculated_only": True}
        observed = evaluate_microcosm_measure(YEAR, measure, data)
        assert observed == evaluate_microcosm_measure(YEAR, measure, data)
        for key, value in observed.items():
            if key.endswith("_pct"):
                assert 0 <= value / 100 <= 1
                assert value == pytest.approx(
                    browser_results[index][key], abs=1e-10, rel=0
                ), (name, key)
        assert (
            observed["poor_thousands"]
            == browser_results[index]["poor_thousands"]
        )


NEED_BASE, NEED = 38_000, 24_000


def _health_need_frame(units, resources, spec):
    """One-person SPM units with a $38,000 line and a $24,000 health need."""
    frame = units.drop_duplicates("SPM_ID").head(len(resources)).copy()
    ids = np.arange(1, len(resources) + 1)
    frame = frame.assign(
        PH_SEQ=ids,
        SPM_ID=ids,
        opm_unit_id=ids,
        split_unit_id=ids,
        weight=100,
        SPM_POVTHRESHOLD=NEED_BASE,
        SPM_CAPHOUSESUB=0,
        hipm_unit_hin=float(NEED),
    )
    frame["rec_spm_totval"] += resources - compute_resources(
        frame, spec, overlays={}
    )
    return frame


@pytest.mark.parametrize(
    "multiplier, resources, deep, poor, near, gap",
    [
        (1.0, 20_000, True, True, True, 1.0),
        (1.0, 40_000, True, True, True, 22_000 / 38_000),
        (1.0, 43_000, False, True, True, 0.5),
        (1.0, 62_000, False, False, True, 0.0),
        (1.0, 99_999, False, False, True, 0.0),
        (1.0, 100_000, False, False, False, 0.0),
        (1.0, 105_000, False, False, False, 0.0),
        (1.2, 46_000, True, True, True, 23_600 / 45_600),
        (1.2, 47_000, False, True, True, 22_600 / 45_600),
        (1.2, 70_000, False, False, True, 0.0),
        (1.2, 116_000, False, False, False, 0.0),
        # Someone exactly on the 50% line is not below it.
        (0.6, 35_400, False, True, True, 0.5),
        # At a zero multiplier only the health need is left.
        (0.0, 23_999, True, True, True, 1.0),
        (0.0, 24_000, False, False, False, 0.0),
    ],
)
def test_health_need_is_added_whole_at_every_line(
    units, references, multiplier, resources, deep, poor, near, gap
):
    """Census scales the non-health threshold, then adds the full need.

    SEHSD-WP2025-14, pp. 9-10. The gap's divisor is povcalc's own choice.
    """
    spec = replace(PRESETS["hipm"], threshold_multiplier=multiplier)
    frame = _health_need_frame(units, np.array([resources]), spec)
    bundle = build_web_unit_bundle(frame, overlays={})
    (page,) = browser(references, [(bundle, spec)])
    line = multiplier * NEED_BASE + NEED
    assert compute_thresholds(frame, spec)[0] == pytest.approx([line])
    assert page["unit_results"] == [
        {
            "resources": resources,
            "threshold": pytest.approx(line),
            "poor": poor,
        }
    ]
    for result in (
        evaluate_measure(frame, spec, overlays={}),
        evaluate_microcosm_measure(
            YEAR, spec, {**bundle, "calculated_only": True}
        ),
        page,
    ):
        assert (
            result["deep_50_pct"],
            result["all_pct"],
            result["near_200_pct"],
        ) == (100 * deep, 100 * poor, 100 * near)
        assert result["fgt1_pct"] == pytest.approx(100 * gap, abs=5e-5)


def test_someone_on_the_deep_poverty_line_is_not_below_it():
    """The need must not leave a rounding error on the 50% line."""
    base, full = np.array([23_000.0]), np.array([28_000.0])
    assert poverty_line(base, full, 0.6, 0.5) == [11_900]
    assert poverty_gap(np.array([11_900.0]), base, full, 0.6) == [0.5]
    # Every line matches exact decimal arithmetic at two-decimal multipliers.
    base = np.arange(10_001.0, 60_000.0, 997.0)
    need = np.arange(len(base)) * 613.0
    for hundredths in range(0, 301):
        for multiple in (0.5, 1.0, 2.0):
            cents = np.rint(100 * multiple) * hundredths * base.astype(int)
            np.testing.assert_array_equal(
                poverty_line(base, base + need, hundredths / 100, multiple),
                (cents + 10_000 * need) / 10_000,
            )
    # The 100% line is the rounded threshold itself, even at an odd base.
    base, full = np.array([23_000.1]), np.array([28_000.0])
    assert poverty_line(base, full, 1.0) == full
    # With no other threshold, only the need is left.
    zero = np.array([0.0])
    resources = np.array([4_999.0, 5_000.0])
    np.testing.assert_array_equal(
        poverty_gap(resources, zero, np.array([5_000.0]), 1.0), [1, 0]
    )


def test_seeded_depth_agrees_across_engines_and_measures(units, references):
    """Every engine uses one rule for the 50% and 200% lines and the gap.

    Measures without a health need keep plain multiples of the threshold, to
    the bit. With one, the 100% line is the threshold plus the need.
    """
    bundle = build_web_unit_bundle(units, overlays={})
    first = ~units["SPM_ID"].duplicated().to_numpy()
    plain = [
        replace(PRESETS[name], threshold_multiplier=multiplier, **fields)
        for name, fields in (
            ("opm", {}),
            ("spm", {}),
            ("spm", {"anchor_year": 2019}),
            (
                "spm",
                {
                    "threshold_structure": "administrative_guideline",
                    "geographic_adjustment": "acs_rent_index",
                },
            ),
        )
        for multiplier in (0.5, 1.0, 1.3, 2.0)
    ]
    needs = [
        replace(
            spec,
            include_health_insurance_need=True,
            include_health_insurance_benefit=True,
            deduct_medical_oop=False,
        )
        for spec in plain
    ]
    pages = browser(references, [(bundle, spec) for spec in plain + needs])
    weight = units["weight"].to_numpy(dtype=float)

    def rate(values):
        return 100 * np.dot(values, weight) / weight.sum()

    for spec, page in zip(plain + needs, pages):
        unscaled = replace(spec, threshold_multiplier=1.0)
        without = replace(unscaled, include_health_insurance_need=False)
        base = compute_thresholds(units, without)[0]
        full = compute_thresholds(units, unscaled)[0]
        resources, thresholds, poor = cps_arrays(units, spec)
        multiplier = spec.threshold_multiplier
        if spec.include_health_insurance_need:
            scale = "hipm" if spec.is_full_cohabiting_unit else "opm"
            need = units[f"{scale}_unit_hin"].to_numpy()
            assert (need > 0).any()
            if spec.anchor_year is None:
                np.testing.assert_array_equal(full, np.round(base + need))
            half = np.round(0.5 * multiplier * base + (full - base), 6)
            twice = np.round(2.0 * multiplier * base + (full - base), 6)
            if multiplier == 1.0:
                np.testing.assert_array_equal(thresholds, full)
            assert np.all((half <= thresholds) & (thresholds <= twice))
        else:
            np.testing.assert_array_equal(thresholds, base * multiplier)
            half, twice = 0.5 * thresholds, 2.0 * thresholds
        gap = np.where(
            poor,
            np.clip(
                (thresholds - np.maximum(resources, 0)) / (base * multiplier),
                0,
                1,
            ),
            0,
        )
        expected = {
            "all_pct": rate(poor),
            "deep_50_pct": rate(resources < half),
            "near_200_pct": rate(resources < twice),
            "fgt1_pct": rate(gap),
        }
        stats = evaluate_measure(units, spec, overlays={})
        for key, value in expected.items():
            assert stats[key] == round(value, 4), (spec, key)
            assert page[key] == pytest.approx(value, abs=1e-9), (spec, key)
        np.testing.assert_array_equal(
            [row["threshold"] for row in page["unit_results"]],
            thresholds[first],
        )


def test_infants_count_as_uninsured_only_without_a_health_need(
    units, references
):
    """COV is 0 for infants born after the year, whom the question skips.

    Census's OPM and SPM tables count them as not insured (P60-287, Table
    B-4). Its HIPM tables leave them out (SEHSD-WP2025-14, p. 15).
    """
    coverage = np.random.default_rng(71).integers(0, 3, len(units))
    frame = units.assign(
        COV=coverage,
        is_insured=(coverage == 1).astype(int),
        # Two sharing units to a household, so pooling adds up infants.
        PH_SEQ=(units["SPM_ID"] + 1) // 2,
        P_SEQ=np.arange(len(units)),
        PERRP=np.where(
            (units["SPM_ID"] % 2 == 1) & (units["P_SEQ"] == 1), 40, 48
        ),
    )
    weight = frame["weight"].to_numpy(dtype=float)

    def expected(spec, group):
        poor = cps_arrays(_frame_for_spec(frame, spec), spec)[2]
        return 100 * weight[group & poor].sum() / weight[group].sum()

    bundle = build_web_unit_bundle(frame, overlays={})
    for table in ("cohabiting", "related", "split_related"):
        for column, group in (
            ("w_ins", coverage == 1),
            ("w_unins", coverage != 1),
            ("w_cov0", coverage == 0),
        ):
            total = 100 * weight[group].sum()
            assert sum(bundle[table][column]) == total, (table, column)

    # Without a health need: OPM, SPM, and SPM by household. With one: HIPM,
    # HIPM on official family units, and HIPM by household.
    hipm = PRESETS["hipm"]
    specs = [
        PRESETS["opm"],
        PRESETS["spm"],
        replace(PRESETS["spm"], pool_household=True),
        replace(PRESETS["opm"], include_health_insurance_need=True),
        hipm,
        replace(hipm, pool_household=True),
    ]
    for spec, page in zip(
        specs, browser(references, [(bundle, spec) for spec in specs])
    ):
        need = spec.include_health_insurance_need
        with_infants = expected(spec, coverage != 1)
        without_infants = expected(spec, coverage == 2)
        assert abs(with_infants - without_infants) > 0.1
        results = [evaluate_measure(frame, spec, overlays={}), page]
        if not spec.pool_household:
            results.append(
                evaluate_microcosm_measure(
                    YEAR, spec, {**bundle, "calculated_only": True}
                )
            )
        for result in results:
            assert result["insured_pct"] == pytest.approx(
                expected(spec, coverage == 1), abs=5.1e-5
            )
            assert result["uninsured_pct"] == pytest.approx(
                without_infants if need else with_infants, abs=5.1e-5
            )

    # Older and Microcosm bundles lack the column and keep one group.
    older = {
        **bundle,
        "cohabiting": {
            column: values
            for column, values in bundle["cohabiting"].items()
            if column != "w_cov0"
        },
    }
    (page,) = browser(references, [(older, hipm)])
    model = evaluate_microcosm_measure(
        YEAR, hipm, {**older, "calculated_only": True}
    )
    for result in (page, model):
        assert result["uninsured_pct"] == pytest.approx(
            expected(hipm, coverage != 1)
        )


def one_unit(nper, kids, cash):
    bundle = _microcosm_bundle(
        YEAR,
        fips=[6],
        nper=[nper],
        kids=[kids],
        adults=[nper - kids],
        cash=[cash],
    )
    bundle["related"]["orsh_thresh"] = [
        load_opm_threshold_matrices()[YEAR][nper, kids, False]
    ]
    return bundle


def test_unanchored_opm_half_dollar(references):
    spec = replace(PRESETS["opm"], geographic_adjustment="acs_rent_index")
    frame, ctx = _threshold_frame(
        YEAR, fips=[6], nper=[2], kids=[0], adults=[2]
    )
    frame["SPM_GEOADJ"] = 0.75
    expected = compute_thresholds(frame, spec, ctx)[0][0]
    sample = one_unit(2, 0, 16168)
    sample["related"]["geo10k"] = [7500]
    (result,) = browser(references, [(sample, spec)])
    assert result["unit_results"] == [
        {"resources": 16168, "threshold": expected, "poor": 16168 < expected}
    ]


def test_same_year_anchor_moves_no_threshold(references):
    """Anchoring to the year shown changes no threshold in either engine.

    At 0.75 the two-person OPM threshold ends in exactly 50 cents, where
    inflated thresholds round up and the rest round to even.
    """
    frame, ctx = _threshold_frame(
        YEAR, fips=[6], nper=[2], kids=[0], adults=[2]
    )
    frame["SPM_GEOADJ"] = 0.75
    sample = one_unit(2, 0, 16168)
    sample["related"]["geo10k"] = [7500]
    specs = [
        replace(
            PRESETS["opm"],
            geographic_adjustment="acs_rent_index",
            anchor_year=anchor_year,
        )
        for anchor_year in (None, YEAR)
    ]
    results = browser(references, [(sample, spec) for spec in specs])
    for spec, result in zip(specs, results):
        assert compute_thresholds(frame, spec, ctx)[0][0] == 16168
        assert result["unit_results"] == [
            {"resources": 16168, "threshold": 16168, "poor": False}
        ]
        model = evaluate_microcosm_measure(
            YEAR, spec, {**sample, "calculated_only": True}
        )
        assert model["all_pct"] == 0

    # With a $6,000 health need, $14,084 is exactly the 50% line.
    sample["related"]["cash"] = [14084]
    sample["related"]["hin"] = [6000]
    needs = [
        replace(spec, include_health_insurance_need=True) for spec in specs
    ]
    pages = browser(references, [(sample, spec) for spec in needs])
    for spec, page in zip(needs, pages):
        model = evaluate_microcosm_measure(
            YEAR, spec, {**sample, "calculated_only": True}
        )
        for result in (page, model):
            assert (result["deep_50_pct"], result["all_pct"]) == (0, 100)


def test_named_opm_plus_threshold(references):
    frame, ctx = _threshold_frame(
        YEAR, fips=[6], nper=[4], kids=[2], adults=[2]
    )
    expected = compute_thresholds(frame, PRESETS["opm_plus"], ctx)[0][0]
    (result,) = browser(references, [(one_unit(4, 2, 32648), "opm_plus")])
    assert result["unit_results"] == [
        {"resources": 32648, "threshold": expected, "poor": 32648 < expected}
    ]


_SHARING_FIELDS = (
    "pool_related_subfamilies",
    "pool_cohabiting_partners",
    "pool_foster_children",
    "pool_unrelated_children_under_15",
    "exclude_unrelated_children_under_15",
)
_FULL_SPM_UNIT = dict.fromkeys(_SHARING_FIELDS[:4], True) | {
    "exclude_unrelated_children_under_15": False
}


def test_shared_link_sharing_units_match_cps_evaluation(references):
    """Each pair: a spec a link asks for, and the spec the page opens it
    with (Wizard.test.js pins the second for each link). On a frame whose
    pooled, related and split units give different rates, the page shows
    the same rate for both, and Python reproduces the opened spec's rate
    and universe."""
    from test_povcalc import _synthetic_asec

    # The frame has cohabiting partners, a foster child, a related
    # subfamily and an unrelated child outside the OPM universe.
    frame = _synthetic_asec()
    bundle = build_web_unit_bundle(frame, overlays={})
    spm, opm = PRESETS["spm"], PRESETS["opm"]
    unpooled = {
        "pool_cohabiting_partners": False,
        "pool_foster_children": False,
        "pool_unrelated_children_under_15": False,
    }
    full = replace(opm, **_FULL_SPM_UNIT)
    pairs = {
        "spm without foster pooling": (
            replace(spm, pool_foster_children=False),
            spm,
        ),
        "spm with exclusion": (
            replace(spm, exclude_unrelated_children_under_15=True),
            spm,
        ),
        "spm resources, nothing pooled, deductions on": (
            replace(
                spm,
                transfer_source="reported_dollars_only",
                exclude_unrelated_children_under_15=True,
                **unpooled,
            ),
            replace(spm, transfer_source="reported_dollars_only"),
        ),
        "opm, partners only, subfamilies split": (
            replace(
                opm,
                pool_cohabiting_partners=True,
                pool_related_subfamilies=False,
            ),
            full,
        ),
        "opm, foster children only": (
            replace(
                opm,
                pool_foster_children=True,
                exclude_unrelated_children_under_15=False,
            ),
            full,
        ),
        "opm, unrelated children only": (
            replace(
                opm,
                pool_unrelated_children_under_15=True,
                exclude_unrelated_children_under_15=False,
            ),
            full,
        ),
        "opm related, exclusion off": (
            replace(opm, exclude_unrelated_children_under_15=False),
            opm,
        ),
        "opm split, exclusion off": (
            replace(
                opm,
                pool_related_subfamilies=False,
                exclude_unrelated_children_under_15=False,
            ),
            replace(opm, pool_related_subfamilies=False),
        ),
    }
    specs = [spec for pair in pairs.values() for spec in pair]
    results = browser(references, [(bundle, spec) for spec in specs])
    for i, (name, (asked, opened)) in enumerate(pairs.items()):
        shown, reopened = results[2 * i], results[2 * i + 1]
        # The page shows the opened spec's rate for the link it was given.
        assert reopened["all_pct"] == pytest.approx(shown["all_pct"]), name
        stats = evaluate_measure(frame, opened, overlays={})
        assert stats["all_pct"] == pytest.approx(
            reopened["all_pct"], abs=0.0001
        ), name
        universe = (
            frame.loc[frame["POV_UNIV"] == 1]
            if opened.exclude_unrelated_children_under_15
            else frame
        )
        assert reopened["universe_thousands"] == pytest.approx(
            universe["weight"].sum() / 1000
        ), name

    # The frame tells the units apart, so the checks above can fail.
    pooled, related, split = browser(
        references,
        [
            (bundle, full),
            (bundle, opm),
            (bundle, replace(opm, pool_related_subfamilies=False)),
        ],
    )
    rates = {r["all_pct"] for r in (pooled, related, split)}
    assert len(rates) == 3, rates


def test_split_family_threshold_is_independent_of_other_households():
    frame = _synthetic_households().iloc[[2, 3, 5]].copy()
    frame["A_AGE"] = [40, 70, 30]
    frame["A_FAMREL"] = [1, 2, 1]
    frame["A_FAMTYP"] = [1, 1, 3]
    frame["raw21_income"] = [20000, 0, 0]
    spec = replace(PRESETS["opm"], pool_related_subfamilies=False)
    alone = cps_arrays(frame.iloc[:2], spec)
    together = cps_arrays(frame, spec)
    assert alone[2].tolist() == together[2][:2].tolist()


@pytest.fixture
def microcosm_pooling_bundle():
    bundle = one_unit(2, 0, 24000)
    bundle["calculated_only"] = True
    bundle["cohabiting"]["w_all"] = [2.0]
    bundle["cohabiting"]["w_work"] = [2.0]
    bundle["cohabiting"]["w_ins"] = [2.0]
    related = _microcosm_bundle(
        YEAR,
        fips=[6, 6],
        nper=[1, 1],
        kids=[0, 0],
        adults=[1, 1],
        cash=[12000, 12000],
    )["related"]
    related["orsh_thresh"] = [16749, 16749]
    bundle["related"] = related
    return bundle


def test_microcosm_partner_pooling_without_foster_or_unrelated_children(
    microcosm_pooling_bundle, references
):
    bundle = microcosm_pooling_bundle
    partial = replace(PRESETS["opm"], pool_cohabiting_partners=True)
    full = replace(
        partial,
        pool_foster_children=True,
        pool_unrelated_children_under_15=True,
    )
    # Python alone first, so these checks run even without Node.
    result = evaluate_microcosm_measure(YEAR, partial, bundle)
    unpooled = evaluate_microcosm_measure(YEAR, PRESETS["opm"], bundle)
    assert result["all_pct"] == 0.0
    assert result["n_units"] == 1
    assert result == evaluate_microcosm_measure(YEAR, full, bundle)
    assert unpooled["all_pct"] == 100.0
    assert unpooled["n_units"] == 2

    browser_partial, browser_related = browser(
        references, [(bundle, partial), (bundle, PRESETS["opm"])]
    )
    assert browser_partial["all_pct"] == result["all_pct"]
    assert browser_partial["n_units"] == result["n_units"]
    assert (
        result["universe_thousands"] == browser_partial["universe_thousands"]
    )
    assert browser_partial["unit_results"] == [
        {
            "resources": 24000,
            "threshold": load_opm_threshold_matrices()[YEAR][2, 0, False],
            "poor": False,
        }
    ]
    assert browser_related["all_pct"] == unpooled["all_pct"]
    assert browser_related["n_units"] == unpooled["n_units"]


@pytest.mark.parametrize(
    "cohabiting_flag",
    [
        "pool_foster_children",
        "pool_unrelated_children_under_15",
        "include_snap",
        "include_housing_subsidies",
        "include_school_lunch",
        "include_liheap",
        "include_wic",
        "include_broadband_subsidies",
        "deduct_work_and_childcare",
        "deduct_child_support_paid",
    ],
)
def test_microcosm_uses_cohabiting_unit_for_individual_flags(
    microcosm_pooling_bundle, references, cohabiting_flag
):
    bundle = microcosm_pooling_bundle
    spec = replace(
        PRESETS["opm"],
        transfer_source="policyengine",
        **{cohabiting_flag: True},
    )
    assert microcosm_uses_cohabiting_unit(spec)
    result = evaluate_microcosm_measure(YEAR, spec, bundle)
    assert result["all_pct"] == 0.0
    assert result["n_units"] == 1
    (browser_result,) = browser(references, [(bundle, spec)])
    assert browser_result["all_pct"] == result["all_pct"]
    assert browser_result["n_units"] == result["n_units"]


def _adult_with_ten_children(units):
    return units.iloc[:11].assign(
        A_AGE=[40] + [5] * 10,
        A_FAMTYP=1,
        A_FAMREL=[1] + [3] * 10,
        rec_opm_nper=11,
        rec_opm_relu18_raw=10,
        rec_opm_relu18=9,
        rec_opm_head_age=40,
        SPM_NUMPER=11,
        SPM_NUMKIDS=10,
        SPM_NUMADULTS=1,
        SPM_EQUIVSCALE=(1.8 + 0.5 * 9) ** 0.7 / 3**0.7,
        SPM_TENMORTSTATUS=3,
        SPM_GEOADJ=1.0,
    )


# An OPM spec keeps the orshansky_48cell scale when a user changes only the
# threshold structure, and both engines then fall back to the Betson scale.
@pytest.mark.parametrize(
    "scale", ["three_parameter", "orshansky_48cell", "nas_two_parameter"]
)
@pytest.mark.parametrize("section", ["related", "split_related"])
def test_scales_count_every_child_in_a_large_family(
    units, references, section, scale
):
    """One adult and ten children get the scale the same people get as an
    SPM unit, and the same threshold in both engines (#27)."""
    frame = _adult_with_ten_children(units)
    spec = replace(
        PRESETS["opm"],
        threshold_structure="component_basket",
        equivalence_scale=scale,
        housing_tenure_split=True,
        pool_related_subfamilies=section == "related",
    )
    whole = replace(
        spec,
        pool_related_subfamilies=True,
        pool_cohabiting_partners=True,
        pool_foster_children=True,
        pool_unrelated_children_under_15=True,
    )
    np.testing.assert_allclose(
        _equivalence_scale_for_unit(_unit_context(frame, spec), spec),
        _equivalence_scale_for_unit(_unit_context(frame, whole), whole),
    )
    threshold = compute_thresholds(frame, spec)[0]
    cash = int(threshold[0]) - 1
    frame = frame.assign(
        rec_opm_raw21_sum=cash, raw21_income=[cash] + [0] * 10
    )
    bundle = build_web_unit_bundle(frame, overlays={})
    assert bundle[section]["kids"] == [10]
    (result,) = browser(references, [(bundle, spec)])
    assert result["unit_results"] == [
        {"resources": cash, "threshold": threshold[0], "poor": True}
    ]


@pytest.mark.parametrize("section", ["related", "split_related"])
def test_orshansky_lookup_caps_a_large_family(units, references, section):
    """The Orshansky table stops at nine people and eight children, and each
    engine caps the count itself when it looks up an anchored threshold."""
    frame = _adult_with_ten_children(units)
    spec = replace(
        PRESETS["opm"],
        anchor_year=2021,
        threshold_multiplier=1.0,
        pool_related_subfamilies=section == "related",
    )
    # Thresholds from another year round half up.
    expected = np.floor(
        load_opm_threshold_matrices()[2021][9, 8, False]
        * inflation_factor(spec.inflation_index, 2021, YEAR)
        + 0.5
    )
    assert compute_thresholds(frame, spec)[0].tolist() == [expected] * 11
    bundle = build_web_unit_bundle(frame, overlays={})
    (result,) = browser(references, [(bundle, spec)])
    assert [u["threshold"] for u in result["unit_results"]] == [expected]


# 10**5000 is too long for repr(), so the ids are spelled out.
BAD_MULTIPLIERS = pytest.mark.parametrize(
    "multiplier",
    [
        -1,
        Fraction(-1, 10**324),  # -0.0 as a float
        np.inf,
        -np.inf,
        np.nan,
        10**400,
        10**5000,
        "2",
        True,
        None,
    ],
    ids=[
        "neg",
        "neg_underflow",
        "inf",
        "neg_inf",
        "nan",
        "big_int",
        "huge_int",
        "str",
        "bool",
        "none",
    ],
)


@BAD_MULTIPLIERS
def test_negative_threshold_multiplier_is_rejected(multiplier):
    with pytest.raises(ValueError, match="threshold_multiplier"):
        replace(PRESETS["opm"], threshold_multiplier=multiplier)


@BAD_MULTIPLIERS
@pytest.mark.parametrize(
    "entry_point",
    [
        "compute_thresholds",
        "evaluate_measure",
        "microcosm",
        "stata_native",
        "stata_bridge",
        "python_snippet",
    ],
)
def test_every_entry_point_refuses_a_bad_multiplier(multiplier, entry_point):
    """Each engine and exporter checks again, for specs built around
    PovertyMeasure's own check."""
    spec = replace(PRESETS["opm"])
    object.__setattr__(spec, "threshold_multiplier", multiplier)
    frame, ctx = _threshold_frame(
        YEAR, fips=[6], nper=[1], kids=[0], adults=[1]
    )
    calls = {
        "compute_thresholds": lambda: compute_thresholds(frame, spec, ctx),
        "evaluate_measure": lambda: evaluate_measure(
            _synthetic_households(), spec, overlays={}
        ),
        "microcosm": lambda: evaluate_microcosm_measure(
            YEAR, spec, one_unit(1, 0, 0)
        ),
        "stata_native": lambda: generate_stata_do(spec, YEAR, "native"),
        "stata_bridge": lambda: generate_stata_do(spec, YEAR, "python_bridge"),
        "python_snippet": lambda: generate_python_snippet(spec, YEAR),
    }
    with pytest.raises(ValueError, match="threshold_multiplier"):
        calls[entry_point]()


@pytest.mark.parametrize(
    "multiplier",
    [0, 2, 1.5, np.float64(1.5), np.int64(2), np.float32(0.5)],
    ids=["int0", "int2", "float", "np_float64", "np_int64", "np_float32"],
)
def test_numeric_multipliers_are_accepted_and_exported_as_plain_numbers(
    multiplier,
):
    spec = replace(PRESETS["opm"], threshold_multiplier=multiplier)
    assert type(spec.threshold_multiplier) in (int, float)
    assert spec.threshold_multiplier == float(multiplier)
    snippet = generate_python_snippet(spec, YEAR)
    assert f"threshold_multiplier={spec.threshold_multiplier!r}" in snippet
    assert "np." not in snippet
    frame, ctx = _threshold_frame(
        YEAR, fips=[6], nper=[1], kids=[0], adults=[1]
    )
    base, _ = compute_thresholds(frame, PRESETS["opm"], ctx)
    scaled, _ = compute_thresholds(frame, spec, ctx)
    assert scaled.tolist() == (base * float(multiplier)).tolist()


def test_zero_threshold_multiplier_preserves_strict_poverty_boundary():
    spec = replace(PRESETS["opm"], threshold_multiplier=0)
    frame, ctx = _threshold_frame(
        YEAR, fips=[6], nper=[1], kids=[0], adults=[1]
    )
    thresholds, _ = compute_thresholds(frame, spec, ctx)
    assert thresholds.tolist() == [0]

    for cash, expected_rate in [(-1, 100), (0, 0), (1, 0)]:
        result = evaluate_microcosm_measure(YEAR, spec, one_unit(1, 0, cash))
        assert result["all_pct"] == expected_rate
        assert result["fgt1_pct"] == 0


def _custom_unit_outcomes(frame, spec):
    _, thresholds, poor = cps_arrays(frame, spec)
    return {
        person: (float(threshold), bool(status))
        for person, threshold, status in zip(
            frame["audit_person"], thresholds, poor, strict=True
        )
    }


def _recorded_family_tables():
    persons, families, households = _synthetic_tables(YEAR)
    persons = persons.assign(
        audit_person=np.arange(len(persons)),
        A_FAMTYP=[1, 3, 3, 0, 0, 0],
        A_FAMREL=[1, 1, 3, 0, 0, 0],
        A_FAMNUM=[1, 2, 2, 0, 0, 0],
    )
    return persons, families, households


def _relabel_household_and_family(tables, household_ids, family_ids):
    persons, families, households = tables
    return (
        persons.assign(
            PH_SEQ=persons["PH_SEQ"].replace(household_ids),
            PF_SEQ=persons["PF_SEQ"].replace(family_ids),
        ),
        families.assign(
            FH_SEQ=families["FH_SEQ"].replace(household_ids),
            FFPOS=families["FFPOS"].replace(family_ids),
        ),
        households.assign(H_SEQ=households["H_SEQ"].replace(household_ids)),
    )


def _only_households(tables, ids):
    return tuple(
        table[table[column].isin(ids)].copy()
        for table, column in zip(
            tables, ("PH_SEQ", "FH_SEQ", "H_SEQ"), strict=True
        )
    )


def test_custom_unit_outcomes_survive_permutations_and_new_households():
    seed, trials = 20261212, 4
    rng = np.random.default_rng(seed)
    fields = (
        "pool_related_subfamilies",
        "pool_cohabiting_partners",
        "pool_foster_children",
        "pool_unrelated_children_under_15",
    )
    specs = [
        replace(PRESETS["opm"], **dict(zip(fields, flags, strict=True)))
        for flags in product((False, True), repeat=4)
        if flags not in ((True, False, False, False), (True,) * 4)
    ]
    print(f"custom units seed={seed} cases={trials * len(specs)}")
    for trial in range(trials):
        persons, families, households = _recorded_family_tables()
        persons["A_AGE"] = [
            rng.integers(25, 80),
            rng.integers(19, 45),
            rng.integers(1, 15),
            rng.integers(65, 86),
            rng.integers(1, 15),
            rng.integers(18, 80),
        ]
        persons["WSAL_VAL"] = rng.integers(-500, 26000, len(persons))
        if trial == 0:
            # A young head and older spouse distinguish the recorded head
            # from the oldest member. Only the added household lacks codes.
            persons.loc[2, ["A_AGE", "A_FAMREL"]] = [70, 2]
            persons.loc[5, ["A_FAMTYP", "A_FAMREL"]] = UNRECORDED_FAMILY_CODE
        else:
            row = rng.integers(len(persons))
            same_family = (
                persons[["PH_SEQ", "PF_SEQ"]]
                .eq(persons.loc[row, ["PH_SEQ", "PF_SEQ"]])
                .all(axis=1)
            )
            persons.loc[same_family, "A_FAMTYP"] = UNRECORDED_FAMILY_CODE
            row = rng.integers(len(persons))
            persons.loc[row, "A_FAMREL"] = UNRECORDED_FAMILY_CODE
        for column in ("SPM_WCOHABIT", "SPM_WFOSTER22", "SPM_WUI_LT15"):
            flags = dict(zip([1001, 2001, 3001], rng.integers(0, 2, 3)))
            persons[column] = persons["SPM_ID"].map(flags)

        tables = (persons, families, households)
        relabeled = _relabel_household_and_family(
            tables,
            dict(zip([1, 2, 3], rng.choice(100, 3, replace=False))),
            dict(
                zip([1, 2], rng.choice(np.arange(10, 100), 2, replace=False))
            ),
        )
        permuted = tuple(
            table.iloc[rng.permutation(len(table))] for table in tables
        )
        target = assemble_asec_microdata(
            *_only_households(tables, [1, 2]), YEAR
        )
        alternatives = [
            assemble_asec_microdata(*other, YEAR)
            for other in (tables, relabeled, permuted)
        ]
        for spec in specs:
            expected = _custom_unit_outcomes(target, spec)
            for other in alternatives:
                actual = _custom_unit_outcomes(other, spec)
                assert {key: actual[key] for key in expected} == expected, (
                    seed,
                    trial,
                    spec,
                )


AUDIT_HOUSEHOLD_SEED = 20261212019
AUDIT_HOUSEHOLD_CASES = 11


@pytest.mark.parametrize(
    "amounts, expected",
    [
        ((2.01, -0.51), 2),
        ((-1860.86, 983.36), -878),
        ((2.50, 0), 2),
        ((3.50, 0), 4),
        ((-2.50, 0), -2),
        ((-3.50, 0), -4),
        ((1.496, 0), 1),  # Preserve finer precision from external overlays.
    ],
)
def test_unit_tax_rounding(amounts, expected):
    # Two people in one SPM unit and a third in the same household.
    df = _synthetic_households().query("PH_SEQ == 2")
    tax = df[["PH_SEQ", "P_SEQ"]].assign(sttax=[*amounts, 0.51])
    overlays = {"taxsim": tax, "policyengine_tax": tax.iloc[::-1]}
    for frame in (df, df.iloc[[1, 0, 2]]):
        packed = build_web_unit_bundle(frame, overlays=overlays)["cohabiting"]
        for model, key in (
            ("taxsim", "ts_sttax"),
            ("policyengine", "pe_sttax"),
        ):
            assert packed[key] == [expected, 1]
            spec = replace(PRESETS["spm"], tax_model=model)
            for pooled, due in (
                (False, [expected, expected, 1]),
                (True, [expected + 1] * 3),
            ):
                measure = replace(spec, pool_household=pooled)
                before = replace(measure, include_state_income_tax=False)
                delta = compute_resources(frame, before, overlays=overlays)
                delta -= compute_resources(frame, measure, overlays=overlays)
                np.testing.assert_array_equal(delta, due)


def test_seeded_python_rounding_and_household_conservation():
    rng = np.random.default_rng(AUDIT_HOUSEHOLD_SEED)
    fixture = _synthetic_households()
    full = replace(
        PRESETS["opm"],
        pool_cohabiting_partners=True,
        pool_foster_children=True,
        pool_unrelated_children_under_15=True,
        exclude_unrelated_children_under_15=False,
    )
    modes = (
        ("cohabiting", "SPM_ID", full),
        ("related", "opm_unit_id", PRESETS["opm"]),
        (
            "split_related",
            "split_unit_id",
            replace(PRESETS["opm"], pool_related_subfamilies=False),
        ),
    )
    fractions = [0.0, 0.125, 0.375, 0.5, 0.625, 0.875]
    for case in range(AUDIT_HOUSEHOLD_CASES):
        df = fixture.sample(frac=1, random_state=case).copy()
        keys = df[["PH_SEQ", "P_SEQ"]]
        tax = keys.assign(
            fedtax_bc=rng.integers(-50, 500, len(df))
            + rng.choice(fractions, len(df)),
            eitc=rng.integers(0, 200, len(df))
            + rng.choice(fractions, len(df)),
        ).iloc[::-1]
        transfer = keys.assign(
            snap=rng.integers(0, 500, len(df))
            + rng.choice(fractions, len(df)),
        ).iloc[::-1]
        overlay = {"taxsim": tax, "policyengine_transfer": transfer}
        for field in ("hin", "hib", "prem", "nonprem_moop"):
            person = f"hipm_person_{field}"
            df[person] = rng.integers(0, 500, len(df)) + rng.choice(
                fractions, len(df)
            )
            df[f"hipm_unit_{field}"] = df.groupby("SPM_ID")[person].transform(
                "sum"
            )
            df[f"opm_unit_{field}"] = df.groupby("opm_unit_id")[
                person
            ].transform("sum")
        bundle = build_web_unit_bundle(df, overlays=overlay)
        assert bundle == build_web_unit_bundle(df, overlays=overlay)

        for mode, ids, base in modes:
            spec = replace(
                base,
                include_federal_income_tax=True,
                include_eitc=True,
                tax_model="taxsim",
                include_snap=True,
                transfer_source="policyengine",
                include_health_insurance_need=True,
                include_health_insurance_benefit=True,
            )
            first = ~df[ids].duplicated()
            packed = bundle[mode]
            expected_delta = (
                -np.array(packed["ts_fedtax_bc"])
                + np.array(packed["ts_eitc"])
                + np.array(packed["pe_snap"])
                + np.array(packed["hib"])
                - np.array(packed["prem"])
                - np.array(packed["nonprem"])
            )
            resources = compute_resources(df, spec, overlays=overlay)
            thresholds = compute_thresholds(df, spec)[0]
            np.testing.assert_array_equal(
                resources[first]
                - compute_resources(df, base, overlays={})[first],
                expected_delta,
                err_msg=f"case {case}, {mode}",
            )
            np.testing.assert_array_equal(
                thresholds[first] - compute_thresholds(df, base)[0][first],
                packed["hin"],
                err_msg=f"case {case}, {mode}",
            )

            if mode == "cohabiting":
                _assert_household_conservation(
                    df, spec, overlay, resources, thresholds
                )

    print(
        f"household and rounding seed={AUDIT_HOUSEHOLD_SEED} "
        f"cases={AUDIT_HOUSEHOLD_CASES} modes={len(modes)}"
    )


def _assert_household_conservation(df, spec, overlay, resources, thresholds):
    pooled = replace(spec, pool_household=True)
    household = build_household_frame(df)["SPM_ID"]
    pooled_cash = compute_resources(df, pooled, overlays=overlay)
    pooled_threshold = compute_thresholds(df, pooled)[0]
    source = ~df["SPM_ID"].duplicated()
    expected = (
        pd.Series(resources[source], index=df.index[source])
        .groupby(household[source])
        .sum()
    )
    np.testing.assert_array_equal(pooled_cash, household.map(expected))

    alone = df.groupby("PH_SEQ")["SPM_ID"].transform("nunique").eq(1)
    np.testing.assert_array_equal(pooled_cash[alone], resources[alone])
    np.testing.assert_array_equal(pooled_threshold[alone], thresholds[alone])
    np.testing.assert_array_equal(
        pooled_cash[alone] < pooled_threshold[alone],
        resources[alone] < thresholds[alone],
    )
    assert evaluate_measure(df, pooled, overlays=overlay) == evaluate_measure(
        df, pooled, overlays=overlay
    )


def test_bundle_refuses_unsupported_transfer_columns():
    df = _synthetic_households().query("PH_SEQ == 4").copy()
    overlay = {"policyengine_transfer": df[["PH_SEQ", "P_SEQ"]].assign(ss=1)}
    spec = replace(PRESETS["spm"], transfer_source="policyengine")
    with pytest.raises(ValueError, match="unsupported columns ss") as rejected:
        compute_resources(df, spec, overlays=overlay)
    try:
        bundle = build_web_unit_bundle(df, overlays=overlay)
    except ValueError as bundle_error:
        assert str(bundle_error) == str(rejected.value)
    else:
        evidence = (
            f"engine={str(rejected.value)!r}; "
            f"bundle={bundle['available_transfer_sources']!r}"
        )
        print(evidence)
        raise AssertionError(evidence)


@pytest.mark.parametrize("keyed", [True, False])
@pytest.mark.parametrize("bad", [None, np.nan, np.inf, -np.inf])
@pytest.mark.parametrize(
    "model, column, options",
    [
        ("taxsim", "fedtax_bc", {"tax_model": "taxsim"}),
        ("policyengine_transfer", "snap", {"transfer_source": "policyengine"}),
    ],
)
def test_incomplete_overlay(tmp_path, keyed, bad, model, column, options):
    df = _synthetic_households()
    overlay = df[["PH_SEQ", "P_SEQ"] if keyed else []].copy()
    overlay[column] = 123.45
    if bad is None:
        if keyed:
            overlay.iloc[:2, 0] *= -1
        else:
            overlay = overlay.iloc[2:]
    else:
        overlay.iloc[:2, -1] = bad
    overlays = {model: overlay}
    spec = replace(PRESETS["spm"], **options)
    with pytest.raises(ValueError) as error:
        compute_resources(df, spec, overlays=overlays)
    message = str(error.value)
    assert column in message and "123.45" not in message
    assert ("2 missing" if bad is None else "2 of") in message
    household = replace(spec, pool_household=True)
    with pytest.raises(ValueError) as pooled:
        compute_resources(df, household, overlays=overlays)
    assert str(pooled.value) == message
    path = tmp_path / "units.json.gz"
    with pytest.raises(ValueError) as bundle:
        write_web_unit_bundle(df, path, overlays=overlays)
    assert str(bundle.value) == message
    assert not path.exists()


def test_cached_overlay_with_extra_people(tmp_path, monkeypatch):
    monkeypatch.setenv("POVCALC_OVERLAY_CACHE", str(tmp_path))
    people = _synthetic_households()
    df = people.query("PH_SEQ == 4").copy()
    tax = people[["PH_SEQ", "P_SEQ"]].assign(eitc=1.0)
    tax.loc[~tax.index.isin(df.index), "eitc"] = np.nan
    path = tmp_path / f"taxsim_{YEAR}.csv.gz"
    tax.iloc[::-1].to_csv(path, index=False)
    spec = replace(PRESETS["spm"], tax_model="taxsim")
    matching = {"taxsim": tax.loc[df.index]}
    np.testing.assert_array_equal(
        compute_resources(df, spec),
        compute_resources(df, spec, overlays=matching),
    )
    bundle = build_web_unit_bundle(df)
    assert bundle == build_web_unit_bundle(df, overlays=matching)
    assert "ts_eitc" in bundle["cohabiting"]
    tax.loc[df.index[1:]].to_csv(path, index=False)
    with pytest.raises(ValueError, match="eitc"):
        build_web_unit_bundle(df)


def test_artifact_overlays_match_record(tmp_path):
    hashes = json.loads(PE_BUILD_IN.read_text())["overlays"]
    assert set(hashes) == {
        f"policyengine_tax_{year}.csv.gz" for year in PE_TAX_OVERLAY_YEARS
    } | {
        f"policyengine_transfer_{year}.csv.gz"
        for year in PE_TRANSFER_OVERLAY_YEARS
    }
    ts_hashes = json.loads(TAXSIM_BUILD_IN.read_text())["overlays"]
    assert set(ts_hashes) == {
        f"taxsim_{year}.csv.gz" for year in REFERENCE_YEARS
    }
    for name in ts_hashes:
        data = name.encode()
        (tmp_path / name).write_bytes(data)
        ts_hashes[name] = hashlib.sha256(data).hexdigest()
    for name in hashes:
        data = name.encode()
        (tmp_path / name).write_bytes(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    record = {"overlays": hashes}
    ts_record = {"overlays": ts_hashes}
    check_overlays(tmp_path, record)
    check_overlays(tmp_path, record, ts_record)
    with pytest.raises(
        ValueError, match="No recorded SHA-256 for taxsim_2018"
    ):
        check_overlays(tmp_path, record, {})

    (tmp_path / "taxsim_2018.csv.gz").unlink()
    (tmp_path / "taxsim_2019.csv.gz").write_bytes(b"changed")
    del ts_hashes["taxsim_2020.csv.gz"]
    (tmp_path / "policyengine_tax_2021.csv.gz").unlink()
    (tmp_path / "policyengine_tax_2023.csv.gz").write_bytes(b"changed")
    (tmp_path / "policyengine_transfer_2024.csv.gz").write_bytes(b"changed")
    del hashes["policyengine_tax_2025.csv.gz"]
    with pytest.raises(ValueError) as error:
        check_overlays(tmp_path, record, ts_record)
    assert set(str(error.value).splitlines()) == {
        "Missing taxsim_2018.csv.gz",
        "SHA-256 mismatch for taxsim_2019.csv.gz",
        "No recorded SHA-256 for taxsim_2020.csv.gz",
        "Missing policyengine_tax_2021.csv.gz",
        "SHA-256 mismatch for policyengine_tax_2023.csv.gz",
        "SHA-256 mismatch for policyengine_transfer_2024.csv.gz",
        "No recorded SHA-256 for policyengine_tax_2025.csv.gz",
    }


def test_bundle_slices_positional_overlays_to_the_official_universe():
    tables = _only_households(_synthetic_tables(YEAR), [2])
    df = assemble_asec_microdata(*tables, YEAR).iloc[::-1]
    assert df["POV_UNIV"].tolist() == [0, 1]
    overlay = {
        "taxsim": pd.DataFrame({"fedtax_bc": [4.5, 1.5]}, index=[20, 10]),
        "policyengine_tax": df[["PH_SEQ", "P_SEQ"]]
        .assign(fedtax_bc=[5.5, 3.5])
        .iloc[::-1],
        "policyengine_transfer": pd.DataFrame({"snap": [8, 12]}),
    }
    spec = replace(
        PRESETS["spm"], tax_model="taxsim", transfer_source="policyengine"
    )
    compute_resources(df, spec, overlays=overlay)
    bundle = build_web_unit_bundle(df, overlays=overlay)
    assert bundle["cohabiting"]["ts_fedtax_bc"] == [6]
    assert bundle["cohabiting"]["pe_fedtax_bc"] == [9]
    assert bundle["cohabiting"]["pe_snap"] == [20]
    for mode in ("related", "split_related"):
        assert bundle[mode]["ts_fedtax_bc"] == [2]
        assert bundle[mode]["pe_fedtax_bc"] == [4]
        assert bundle[mode]["pe_snap"] == [12]
