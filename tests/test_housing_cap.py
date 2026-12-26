"""Census §4.3.1 applied to changes in the 2018–25 housing allowance."""

import json
import shutil
import subprocess
from dataclasses import asdict, replace
from itertools import product
from pathlib import Path

import numpy as np
import pytest
from test_engine_invariants import browser
from test_povcalc import (
    _household_overlays,
    _synthetic_asec,
    _synthetic_households,
)

from povcalc import (
    PRESETS,
    build_web_unit_bundle,
    compute_resources,
    compute_thresholds,
    evaluate_measure,
    load_asec_microdata,
)
from povcalc.asec import default_asec_zip_path
from povcalc.engine import _adjusts_housing_subsidy, load_cached_overlays
from povcalc.export import build_web_reference
from povcalc.household import build_household_frame
from povcalc.housing import _tenant_payment
from scripts.compare_spm_housing import table_2

HARMONIZED = PRESETS["spm_consistent_2026"]


def test_housing_adjustment_agrees_for_every_page_pooling_choice():
    if shutil.which("node") is None:
        pytest.skip("Node is required to evaluate the browser engine")
    scales = (
        "three_parameter",
        "orshansky_48cell",
        "nas_two_parameter",
        "linear_per_person",
        "hhs_guideline",
    )
    transfers = ("reported_receipt", "reported_dollars_only", "policyengine")
    specs = []
    for flags, transfer, scale in product(
        product((False, True), repeat=6), transfers, scales
    ):
        cohabit, household, related, work, support, housing = flags
        # The page pools related subfamilies with cohabiters and all four
        # groups with households. SPM-only expenses also force the SPM unit.
        if (household and not cohabit) or (cohabit and not related):
            continue
        spec = replace(
            PRESETS["spm"],
            pool_cohabiting_partners=cohabit,
            pool_foster_children=cohabit,
            pool_unrelated_children_under_15=cohabit,
            exclude_unrelated_children_under_15=not cohabit,
            pool_household=household,
            pool_related_subfamilies=related,
            deduct_work_and_childcare=work,
            deduct_child_support_paid=support,
            include_housing_subsidies=housing,
            include_snap=False,
            include_school_lunch=False,
            include_liheap=False,
            include_wic=False,
            include_broadband_subsidies=False,
            transfer_source=transfer,
            equivalence_scale=scale,
        )
        if spec.requires_cohabiting_unit_columns and not cohabit:
            continue
        specs.append(spec)
    assert len(specs) == 290
    script = """
        import { readFileSync } from "node:fs";
        import { adjustsHousingSubsidy } from "./web/src/engine/povEngine.js";
        const { methods } = JSON.parse(readFileSync("web/public/data/reference.json"));
        const specs = JSON.parse(readFileSync(0, "utf8"));
        console.log(JSON.stringify(specs.map(s => adjustsHousingSubsidy(s, methods))));
    """
    result = subprocess.check_output(
        ["node", "--input-type=module", "-e", script],
        cwd=Path(__file__).resolve().parents[1],
        input=json.dumps([asdict(s) for s in specs]),
        text=True,
    )
    for spec, actual in zip(specs, json.loads(result), strict=True):
        assert actual == _adjusts_housing_subsidy(spec, 2024), spec


def test_harmonized_rates_track_census_to_one_printed_increment():
    # Census SEHSD-WP2026-17 prints its corrected series to a tenth of a
    # percentage point. The public-use data cannot reproduce it exactly.
    path = Path(__file__).resolve().parents[1] / "web/public/data/summary.json"
    presets = json.loads(path.read_text())["presets"]
    corrected = (11.7, 9.1, 7.7, 12.1, 12.7, 13.0)
    for year, rate in enumerate(corrected, start=2019):
        assert abs(presets[str(year)][HARMONIZED.name]["all_pct"] - rate) < 0.1


@pytest.mark.skipif(
    not default_asec_zip_path(2019).exists(), reason="ASEC 2020 not cached"
)
def test_cap_improves_agreement_with_census_table_2():
    df = load_asec_microdata(2019)
    threshold = compute_thresholds(df, HARMONIZED)[0]
    resources = compute_resources(df, PRESETS["spm"])
    original = resources < df.SPM_POVTHRESHOLD.to_numpy()
    flags = np.array(
        [resources < threshold, compute_resources(df, HARMONIZED) < threshold],
        dtype=float,
    )
    gaps = []
    for mask, target in table_2(df).values():
        weights = mask.to_numpy() * df.weight.to_numpy()
        changes = (flags - original) @ weights / weights.sum() * 100
        gaps.append(np.abs(changes - target))
    assert len(gaps) == 47
    fixed, adjusted = np.mean(gaps, axis=0)
    assert adjusted < fixed


def test_payment_estimate():
    # Two children, older head with excess medical costs, gross-income
    # floor, and a loss. All amounts are annual.
    np.testing.assert_allclose(
        _tenant_payment(
            np.array([10000, 10000, 1000, -10]),
            np.array([2, 0, 2, 0]),
            np.array([61, 62, 40, 40]),
            np.array([1000, 1000, 0, 0]),
        ),
        [0.30 * 9040, 0.30 * 8900, 100, 0],
    )


def _housing(df, spec):
    without = replace(spec, include_housing_subsidies=False)
    return compute_resources(df, spec) - compute_resources(df, without)


@pytest.mark.parametrize("benefit", [0, 5000, 10400, 12000, 15000])
def test_only_reduce_assistance_above_the_new_cap(benefit):
    frame = _synthetic_asec(2019).assign(
        SPM_TENMORTSTATUS=3,
        SPM_GEOADJ=1,
        SPM_EQUIVSCALE=1,
        SPM_CAPHOUSESUB=benefit,
        rec_spm_totval=10000,
        SPM_NUMKIDS=0,
        SPM_HAGE=40,
    )
    # Published renter base and share, then the corrected renter basket.
    old = 28881 * 0.493
    new = 0.82 * (12254.2828 + 2433.0622 + 630.3205 + 29.0971)
    expected = max(benefit - (old - new), min(benefit, new - 3000))
    np.testing.assert_allclose(_housing(frame, HARMONIZED), expected)
    np.testing.assert_allclose(_housing(frame, PRESETS["spm"]), benefit)
    for multiplier in (0, 0.5, 2):
        modified = replace(HARMONIZED, threshold_multiplier=multiplier)
        np.testing.assert_allclose(_housing(frame, modified), expected)
    health = replace(HARMONIZED, include_health_insurance_need=True)
    np.testing.assert_allclose(_housing(frame, health), expected)


@pytest.mark.parametrize("year", range(2018, 2026))
def test_housing_scope_and_browser_parity(year):
    frame = _synthetic_asec(year).assign(
        SPM_TENMORTSTATUS=3,
        SPM_CAPHOUSESUB=9000,
        rec_spm_totval=20000,
    )
    bundle = build_web_unit_bundle(frame, overlays={})
    first = ~frame.SPM_ID.duplicated()
    published = [
        PRESETS[k]
        for k in (
            "spm",
            "spm_no_moop",
            "spm_anchored_2019_pce",
            "spm_200pct",
            "spm_deep_50pct",
            "hipm",
            "opm_plus",
        )
    ]
    published.append(
        replace(
            HARMONIZED,
            anchor_year=2018 if year == 2019 else 2019,
            inflation_index="pce",
        )
    )
    same_year = replace(HARMONIZED, anchor_year=year)
    np.testing.assert_array_equal(
        _housing(frame, same_year), _housing(frame, HARMONIZED)
    )
    np.testing.assert_array_equal(
        compute_resources(frame, same_year),
        compute_resources(frame, HARMONIZED),
    )
    variants = [
        HARMONIZED,
        PRESETS["spm_ce_cash_only"],
        PRESETS["spm_ce_no_internet"],
        PRESETS["spm_no_tenure"],
        PRESETS["spm_no_geoadj"],
        PRESETS["spm_nas_scale"],
        replace(PRESETS["spm"], ce_reference_share=0.78),
        replace(PRESETS["spm"], other_needs_multiplier=1.15),
    ]
    cases = published + variants + [same_year]
    results = browser(build_web_reference(), [(bundle, s) for s in cases])
    for spec, result in zip(cases, results, strict=True):
        np.testing.assert_allclose(
            [row["resources"] for row in result["unit_results"]],
            compute_resources(frame, spec)[first],
            atol=1e-8,
            rtol=0,
            err_msg=spec.name,
        )
        housing = _housing(frame, spec)
        if spec in published:
            np.testing.assert_allclose(housing, 9000)
        else:
            assert np.all((housing >= 0) & (housing <= 9000))
            if spec.ce_reference_share == 0.78 or (
                year not in (2018, 2025) and spec in variants[:4]
            ):
                assert np.any(housing < 9000), spec.name
    assert not _housing(
        frame, replace(HARMONIZED, transfer_source="reported_dollars_only")
    ).any()


def test_two_subsidized_roommates_share_one_housing_allowance():
    frame = (
        _synthetic_households()
        .query("PH_SEQ == 1")
        .assign(
            reference_year=2024,
            SPM_TENMORTSTATUS=3,
            SPM_GEOADJ=1,
            SPM_CAPHOUSESUB=5000,
            rec_spm_totval=[-1000, 10000],
        )
    )
    spec = replace(PRESETS["spm"], pool_household=True)
    # Each single person's published allowance is below the new one, so
    # separate caps would keep both $5,000 subsidies. Only one pays rent.
    base = 39430 * 0.439
    selected = base * (1.41 / 3**0.7)
    payment = 3000
    assert base * 0.4635 < selected < 10000 + payment < 2 * base * 0.4635
    expected = selected - payment
    np.testing.assert_allclose(_housing(frame, spec), expected)
    bundle = build_web_unit_bundle(frame, overlays={})
    with_housing, without = browser(
        build_web_reference(),
        [
            (bundle, spec),
            (bundle, replace(spec, include_housing_subsidies=False)),
        ],
    )
    actual = (
        with_housing["unit_results"][0]["resources"]
        - without["unit_results"][0]["resources"]
    )
    assert actual == pytest.approx(expected)


def test_cps_transfer_overlay_and_household_use_the_same_cap_in_both_engines():
    frame = _synthetic_households().assign(
        reference_year=2024, SPM_CAPHOUSESUB=9000
    )
    overlays = _household_overlays(frame)
    transfer = overlays["policyengine_transfer"]
    transfer["housing"] = (9000 * ~frame.SPM_ID.duplicated()).reindex(
        transfer.index
    )
    bundle = build_web_unit_bundle(frame, overlays=overlays)
    cases = [
        replace(
            HARMONIZED,
            transfer_source="policyengine",
            pool_household=pool,
            ce_reference_share=0.78,
        )
        for pool in (True, False)
    ]
    results = browser(build_web_reference(), [(bundle, s) for s in cases])
    for spec, result in zip(cases, results, strict=True):
        units = build_household_frame(frame) if spec.pool_household else frame
        first = ~units.SPM_ID.duplicated()
        resources = compute_resources(frame, spec, overlays=overlays)
        np.testing.assert_allclose(
            [row["resources"] for row in result["unit_results"]],
            resources[first],
            atol=1e-8,
            rtol=0,
        )
        unadjusted = compute_resources(
            frame, replace(spec, anchor_year=2019), overlays=overlays
        )
        assert np.any(resources < unadjusted)


@pytest.mark.skipif(
    not default_asec_zip_path(2024).exists(), reason="ASEC 2025 not cached"
)
def test_legal_family_housing_with_age_sorted_cps_and_keyed_overlay():
    overlays = load_cached_overlays(2024)
    if "policyengine_transfer" not in overlays:
        pytest.skip("PolicyEngine transfers for 2024 not cached")
    frame = load_asec_microdata(2024).sort_values("A_AGE")
    bundle = build_web_unit_bundle(frame, overlays=overlays)
    specs = [
        replace(
            PRESETS["opm"],
            threshold_structure="component_basket",
            ce_reference_share=0.78,
            housing_tenure_split=True,
            geographic_adjustment="acs_rent_index",
            equivalence_scale="three_parameter",
            transfer_source="policyengine",
            pool_related_subfamilies=related,
            include_housing_subsidies=True,
        )
        for related in (True, False)
    ]
    results = browser(build_web_reference(), [(bundle, s) for s in specs])
    for spec, result, expected in zip(
        specs, results, (12.3294, 13.3632), strict=True
    ):
        assert evaluate_measure(frame, spec, overlays)["all_pct"] == expected
        assert round(result["all_pct"], 4) == expected


@pytest.mark.parametrize("pool_related", [True, False])
def test_legal_families_use_the_original_spm_allowance(pool_related):
    frame = _synthetic_households().assign(
        reference_year=2024,
        SPM_TENMORTSTATUS=3,
        SPM_EQUIVSCALE=1,
        SPM_GEOADJ=1,
        rec_spm_totval=60000,
        SPM_CAPHOUSESUB=12000,
    )
    overlays = _household_overlays(frame)
    overlays["policyengine_transfer"]["housing"] = (
        12000 * ~frame.SPM_ID.duplicated()
    )
    bundle = build_web_unit_bundle(frame, overlays=overlays)
    spec = replace(
        PRESETS["opm"],
        threshold_structure="component_basket",
        housing_tenure_split=True,
        geographic_adjustment="acs_rent_index",
        equivalence_scale="three_parameter",
        transfer_source="policyengine",
        pool_related_subfamilies=pool_related,
        include_housing_subsidies=True,
    )
    (result,) = browser(build_web_reference(), [(bundle, spec)])
    resources = compute_resources(frame, spec, overlays=overlays)
    family = "opm_unit_id" if pool_related else "split_unit_id"
    first = ~frame[family].duplicated()
    np.testing.assert_allclose(
        [row["resources"] for row in result["unit_results"]],
        resources[first],
        atol=1e-8,
        rtol=0,
    )
    published = compute_resources(
        frame, replace(spec, anchor_year=2019), overlays=overlays
    )
    assert np.any(resources < published)
