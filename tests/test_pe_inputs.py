"""Offline tests for the CPS ASEC to PolicyEngine US input mapping."""

from __future__ import annotations

import ast
import importlib.resources
import importlib.util
import inspect
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from povcalc import pe_inputs
from povcalc.engine import TRANSFER_OVERLAY_COLUMNS, _align_and_sum_overlay
from povcalc.pe_diagnostics import sum_chunks
from povcalc.pe_inputs import (
    DBTN_VAL_DIAGNOSTIC,
    DBTN_VAL_WHOLE_DOLLAR_FIELDS,
    DST_CODE_INPUTS,
    INPUT_DIAGNOSTIC_KEYS,
    INPUT_NOTES,
    MONTHLY_INPUTS,
    PERSON_COLS,
    RETIREMENT_INPUTS,
    SOI_SPLITS,
    SOI_YAML_DIR,
    build_input_arrays,
    check_distribution_conservation,
    check_retirement_conservation,
    check_source_structure,
    county_fips_codes,
    cps_other_assistance,
    distribution_components,
    entity_ids,
    household_chunk,
    input_diagnostics,
    marital_unit_ids,
    person_takeup_flags,
    retirement_components,
    social_security_components,
    soi_shares,
    soi_values_from_yaml,
    source_integers,
    tanf_reporters,
)
from povcalc.reference import pe_parameter

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "build_policyengine_overlays.py"

# Observed IRS SOI totals (dollars) from the raw calibration.gov.irs.soi
# YAML files of policyengine-us 2.184.2 (commit 11cdb89204b): TY2019-2020
# for interest, dividends and pensions; long-term gains through TY2023 and
# short-term gains through TY2022, as the pin records them.
SOI = {
    "taxable_interest_income": {2019: 153_253_476_000, 2020: 127_375_994_000},
    "tax_exempt_interest_income": {2019: 61_575_197_000, 2020: 59_449_107_000},
    "qualified_dividend_income": {
        2019: 248_190_601_000,
        2020: 260_244_440_000,
    },
    "non_qualified_dividend_income": {
        2019: 83_600_037_000,
        2020: 67_632_347_000,
    },
    "taxable_pension_income": {2019: 784_497_673_000, 2020: 827_597_726_000},
    "tax_exempt_pension_income": {
        2019: 506_377_761_000,
        2020: 580_350_454_000,
    },
    "long_term_capital_gains": {
        2020: 1_063_500_316_000,
        2021: 1_922_391_473_000,
        2022: 1_351_166_751_000,
        2023: 971_279_947_000,
    },
    "short_term_capital_gains": {
        2020: 150_302_155_000,
        2021: 208_522_006_000,
        2022: 77_731_595_000,
    },
}
SOURCE = "raw YAML at policyengine-us 2.184.2"
# gov.usda.wic.age_limit.child at policyengine-us 2.184.2.
WIC_CHILD_AGE = 5
SS_RETIREMENT_AGE = pe_parameter(
    "gov.ssa.social_security.minimum_retirement_age", 2024
)
SSI_AGED_THRESHOLD = 67  # Synthetic test threshold.


def shares_2024():
    return soi_shares(SOI, 2024, source=SOURCE)


def load_script():
    spec = importlib.util.spec_from_file_location("overlays", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def custom_year(rows) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Persons from (PH_SEQ, P_SEQ, A_LINENO, A_SPOUSE, age, TAX_ID,
    SPM_ID) rows, every other CPS column zero, and their households."""
    pp = pd.DataFrame(
        rows,
        columns=[
            "PH_SEQ",
            "P_SEQ",
            "A_LINENO",
            "A_SPOUSE",
            "A_AGE",
            "TAX_ID",
            "SPM_ID",
        ],
    )
    for c in PERSON_COLS:
        if c not in pp:
            pp[c] = 0
    pp["PF_SEQ"] = 1
    pp["MARSUPWT"] = 100_000
    ph = sorted(pp["PH_SEQ"].unique())
    hh = pd.DataFrame(
        {
            "H_SEQ": ph,
            "GESTFIPS": 6,
            "HSUP_WGT": 100_000,
            "GTCO": 0,
        }
    )
    return pp, hh


def synthetic_year() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Three households: a retired couple, a family on SNAP/WIC/TANF, an
    SSI recipient under 65 with no CPS disability flag."""
    pp, _ = custom_year(
        [
            # PH_SEQ, P_SEQ, A_LINENO, A_SPOUSE, age, TAX_ID, SPM_ID
            (1, 1, 1, 2, 70, 11, 101),
            (1, 2, 2, 1, 68, 11, 101),
            (2, 1, 1, 2, 35, 21, 201),
            (2, 2, 2, 1, 33, 21, 201),
            (2, 3, 3, 0, 1, 21, 201),
            (3, 1, 1, 0, 50, 31, 301),
        ]
    )
    pp["A_SEX"] = [1, 2, 1, 2, 2, 1]
    pp["FILESTAT"] = [2, 2, 1, 1, 1, 5]
    pp["DEP_STAT"] = [0, 0, 0, 0, 1, 0]
    pp["SPM_TENMORTSTATUS"] = [2, 2, 3, 3, 3, 3]
    pp["SS_VAL"] = [20_000, 9_000, 0, 0, 0, 0]
    pp["RESNSS1"] = [1, 4, 0, 0, 0, 0]
    pp["INT_VAL"] = [1_000, 0, 0, 0, 0, 0]
    pp["DIV_VAL"] = [2_000, 0, 0, 0, 0, 0]
    pp["PNSN_VAL"] = [10_000, 0, 0, 0, 0, 0]
    pp["ANN_VAL"] = [0, 500, 0, 0, 0, 0]
    # A regular IRA and a Roth IRA distribution, an "other" account, and
    # an early withdrawal that Census leaves out of money income.
    pp["DST_SC1"] = [4, 7, 0, 0, 0, 0]
    pp["DST_VAL1"] = [6_000, 2_000, 0, 0, 0, 0]
    pp["DST_SC2"] = [3, 0, 0, 0, 0, 0]
    pp["DST_VAL2"] = [1_000, 0, 0, 0, 0, 0]
    pp["DBTN_VAL"] = [7_000, 2_000, 0, 0, 0, 0]
    pp["DST_VAL1_YNG"] = [0, 0, 3_000, 0, 0, 0]
    pp["CAP_VAL"] = [5_000, 0, 0, 0, 0, 0]
    pp["WSAL_VAL"] = [0, 0, 18_000, 0, 0, 0]
    pp["PAW_VAL"] = [0, 0, 0, 2_400, 0, 0]
    pp["PAW_TYP"] = [0, 0, 0, 1, 0, 0]
    pp["SPM_SNAPSUB"] = [0, 0, 3_000, 3_000, 3_000, 0]
    pp["SPM_WICVAL"] = [0, 0, 600, 600, 600, 0]
    pp["WICYN"] = [0, 2, 0, 1, 0, 0]
    pp["SPM_SCHLUNCH"] = 0
    pp["SSI_VAL"] = [0, 0, 0, 0, 0, 9_000]
    pp["OI_VAL"] = [0, 0, 300, 0, 0, 500]
    pp["OI_OFF"] = [0, 0, 20, 0, 0, 12]
    pp["CHSP_VAL"] = [0, 0, 0, 0, 0, 1_200]
    pp["CAID"] = [2, 2, 1, 1, 1, 1]
    pp["FRSE_VAL"] = [0, 0, 0, 4_000, 0, 0]
    hh = pd.DataFrame(
        {
            "H_SEQ": [3, 1, 2],
            "GESTFIPS": [6, 24, 36],
            "HSUP_WGT": [100_000, 100_000, 100_000],
            "GTCO": [37, 0, 61],
        }
    )
    return pp, hh


def build(
    pp,
    hh,
    takeup="reported",
    *,
    ss_retirement_age=SS_RETIREMENT_AGE,
    ssi_aged_threshold=SSI_AGED_THRESHOLD,
):
    return build_input_arrays(
        pp,
        hh,
        shares_2024(),
        takeup=takeup,
        wic_child_age_limit=WIC_CHILD_AGE,
        ss_retirement_age=ss_retirement_age,
        ssi_aged_threshold=ssi_aged_threshold,
    )


# --- D3: SOI shares from observed raw YAML values ---------------------------


def write_soi_yaml(folder: Path, series) -> None:
    """Write raw SOI YAML files in PolicyEngine US's layout, with the
    metadata.uprating entry that makes the processed tree hold projected
    years."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, values in series.items():
        lines = ["description: Fixture SOI series.", "values:"]
        lines += [
            f"  {y}-01-01: {int(v):_}" for y, v in sorted(values.items())
        ]
        lines += [
            "metadata:",
            "  unit: currency-USD",
            "  uprating: calibration.gov.cbo.income_by_source.fixture",
        ]
        (folder / f"{name}.yaml").write_text("\n".join(lines) + "\n")


def test_soi_series_reads_only_observed_values_from_package_yaml(
    tmp_path, monkeypatch
):
    """The default path reads <package>/parameters/.../soi/*.yaml through
    importlib.resources and never touches a processed parameter tree, so
    the projected years that uprating appends cannot enter."""
    mod = load_script()
    package = tmp_path / "policyengine_us"
    write_soi_yaml(package.joinpath(*SOI_YAML_DIR.split("/")), SOI)

    def fake_files(name):
        assert name == "policyengine_us"
        return package

    monkeypatch.setattr(importlib.resources, "files", fake_files)
    assert list(inspect.signature(mod.soi_series).parameters) == ["root"]
    series = mod.soi_series()
    assert "policyengine_us" not in sys.modules
    assert series == {
        k: {y: float(v) for y, v in s.items()} for k, s in SOI.items()
    }
    # A processed tree would carry uprated years past the last observation.
    assert max(series["taxable_interest_income"]) == 2020
    assert max(series["long_term_capital_gains"]) == 2023
    s2025 = soi_shares(series, 2025, source=SOURCE)
    assert s2025["taxable_interest_share"]["soi_tax_year"] == 2020
    assert s2025["taxable_interest_share"]["value"] == pytest.approx(
        127_375_994 / (127_375_994 + 59_449_107)
    )


def test_soi_series_reads_an_explicit_folder(tmp_path):
    mod = load_script()
    write_soi_yaml(tmp_path, SOI)
    assert mod.soi_series(root=tmp_path)["short_term_capital_gains"] == {
        2020: 150_302_155_000.0,
        2021: 208_522_006_000.0,
        2022: 77_731_595_000.0,
    }


@pytest.mark.parametrize(
    "text",
    [
        "description: no values\n",
        "values: {}\n",
        "values:\n  2020-01-01: 0\n",
        "values:\n  2020-01-01: -5\n",
        "values:\n  2020-01-01: .nan\n",
        "values:\n  2020-01-01: .inf\n",
        "values:\n  2020-01-01: null\n",
        "values:\n  2020-01-01: abc\n",
        "values:\n  2020-01-01: true\n",
        "values:\n  2020-07-01: 100\n",
    ],
)
def test_soi_yaml_rejects_missing_or_bad_values(text):
    with pytest.raises(ValueError):
        soi_values_from_yaml(text, "fixture")


def test_soi_yaml_accepts_plain_and_nested_values():
    text = "values:\n  2019-01-01: 1_000\n  2020-01-01:\n    value: 2500.5\n"
    assert soi_values_from_yaml(text, "fixture") == {
        2019: 1000.0,
        2020: 2500.5,
    }


def test_soi_shares_use_latest_year_both_series_observe():
    s2020 = soi_shares(SOI, 2020, source=SOURCE)
    assert s2020["taxable_interest_share"]["soi_tax_year"] == 2020
    assert s2020["long_term_capital_gains_share"]["soi_tax_year"] == 2020
    s2021 = soi_shares(SOI, 2021, source=SOURCE)
    assert s2021["long_term_capital_gains_share"]["soi_tax_year"] == 2021
    s2024 = shares_2024()
    assert s2024["qualified_dividend_share"]["soi_tax_year"] == 2020
    # Long-term gains run to TY2023 but short-term gains stop at TY2022.
    gains = s2024["long_term_capital_gains_share"]
    assert gains["soi_tax_year"] == 2022
    assert gains["value"] == pytest.approx(
        1_351_166_751 / (1_351_166_751 + 77_731_595)
    )
    pension = s2024["taxable_pension_share"]
    assert pension["numerator"] == (
        "policyengine_us/parameters/calibration/gov/irs/soi/"
        "taxable_pension_income.yaml"
    )
    assert pension["denominator"].endswith("tax_exempt_pension_income.yaml")
    assert pension["source"] == SOURCE
    assert pension["note"].startswith("Imputation")
    assert "note" not in s2024["taxable_interest_share"]
    assert set(s2024) == set(SOI_SPLITS)
    with pytest.raises(ValueError):
        soi_shares(SOI, 2018, source=SOURCE)
    disjoint = dict(SOI)
    disjoint["long_term_capital_gains"] = {2023: 1.0}
    disjoint["short_term_capital_gains"] = {2022: 1.0}
    with pytest.raises(ValueError, match="observes both"):
        soi_shares(disjoint, 2024, source=SOURCE)


# --- existing mapping --------------------------------------------------------


def test_social_security_reason_codes_and_age_fallback():
    ss = np.array([100.0, 200.0, 300.0, 400.0, 500.0, 600.0])
    r1 = np.array([1, 2, 3, 6, 0, 0])
    r2 = np.array([2, 0, 0, 0, 0, 0])
    age = np.array([70, 50, 60, 10, 66, 40])
    out = social_security_components(ss, r1, r2, age, SS_RETIREMENT_AGE)
    total = sum(out.values())
    np.testing.assert_allclose(total, ss)
    np.testing.assert_allclose(
        out["social_security_retirement"], [100, 0, 0, 0, 500, 0]
    )
    np.testing.assert_allclose(
        out["social_security_disability"], [0, 200, 0, 0, 0, 600]
    )
    np.testing.assert_allclose(
        out["social_security_survivors"], [0, 0, 300, 0, 0, 0]
    )
    np.testing.assert_allclose(
        out["social_security_dependents"], [0, 0, 0, 400, 0, 0]
    )


def test_social_security_fallback_follows_retirement_age():
    pp, hh = custom_year([(1, 1, 1, 0, 62, 11, 101)])
    pp["SS_VAL"] = 100
    at_age = build(pp, hh)
    below_age = build(pp, hh, ss_retirement_age=SS_RETIREMENT_AGE + 1)
    assert at_age["social_security_retirement"].tolist() == [100]
    assert at_age["social_security_disability"].tolist() == [0]
    assert below_age["social_security_retirement"].tolist() == [0]
    assert below_age["social_security_disability"].tolist() == [100]


@pytest.mark.parametrize("takeup", ["reported", "full"])
def test_ssi_disability_imputation_follows_aged_threshold(takeup):
    pp, hh = custom_year([(1, 1, 1, 0, SSI_AGED_THRESHOLD, 11, 101)])
    pp["SSI_VAL"] = 100
    at_age = build(pp, hh, takeup=takeup)
    below_age = build(
        pp, hh, takeup=takeup, ssi_aged_threshold=SSI_AGED_THRESHOLD + 1
    )
    assert at_age["is_disabled"].tolist() == [False]
    assert below_age["is_disabled"].tolist() == [True]


def test_county_fips_is_state_plus_county_or_blank():
    codes = county_fips_codes(np.array([6, 24]), np.array([37, 0]))
    assert codes.tolist() == [b"06037", b""]


def test_inputs_preserve_totals_and_map_dropped_cps_income():
    pp, hh = synthetic_year()
    a = build(pp, hh)
    for split, (num, den) in {
        "INT_VAL": ("taxable_interest_income", "tax_exempt_interest_income"),
        "DIV_VAL": (
            "qualified_dividend_income",
            "non_qualified_dividend_income",
        ),
        "CAP_VAL": ("long_term_capital_gains", "short_term_capital_gains"),
    }.items():
        np.testing.assert_allclose(a[num] + a[den], pp[split], rtol=1e-6)
    ss = sum(
        a[f"social_security_{k}"]
        for k in ("retirement", "disability", "survivors", "dependents")
    )
    np.testing.assert_allclose(ss, pp["SS_VAL"])
    assert a["social_security_dependents"][1] == 9_000  # RESNSS 4: spouse
    assert a["alimony_income"][2] == 300
    assert a["strike_benefits"][5] == 500
    assert a["miscellaneous_income"].sum() == 0
    assert a["child_support_expense"][5] == 1_200
    assert a["farm_operations_income"][3] == 4_000
    assert "farm_income" not in a
    # Households in id order, with five-character county codes.
    assert a["household_id"].tolist() == [1, 2, 3]
    assert a["county_fips"].tolist() == [b"", b"36061", b"06037"]
    # SSI requires recipients below the aged threshold to be disabled.
    assert a["is_disabled"].tolist() == [False] * 5 + [True]
    for dead in (
        "spm_unit_capped_housing_subsidy_reported",
        "free_school_meals_reported",
        "spm_unit_energy_subsidy_reported",
        "spm_unit_wic_reported",
        "spm_unit_broadband_subsidy_reported",
    ):
        assert dead not in a


def test_full_takeup_writes_no_takeup_or_receipt_inputs():
    pp, hh = synthetic_year()
    a = build_input_arrays(
        pp,
        hh,
        shares_2024(),
        takeup="full",
        ss_retirement_age=SS_RETIREMENT_AGE,
        ssi_aged_threshold=SSI_AGED_THRESHOLD,
    )
    assert not [k for k in a if k.startswith(("takes_up_", "receives_"))]


def test_reported_takeup_needs_pe_wic_child_age_limit():
    pp, hh = synthetic_year()
    for wic_age in ({}, {"wic_child_age_limit": 0}):
        with pytest.raises(ValueError, match="WIC child age"):
            build_input_arrays(
                pp,
                hh,
                shares_2024(),
                takeup="reported",
                ss_retirement_age=SS_RETIREMENT_AGE,
                ssi_aged_threshold=SSI_AGED_THRESHOLD,
                **wic_age,
            )


@pytest.mark.parametrize("takeup", ["reported", "full"])
@pytest.mark.parametrize("name", ["ss_retirement_age", "ssi_aged_threshold"])
@pytest.mark.parametrize(
    "invalid_age",
    [None, np.nan, np.inf, 0, -1],
    ids=["missing", "nan", "inf", "zero", "negative"],
)
def test_build_input_arrays_requires_finite_positive_policy_ages(
    takeup, name, invalid_age
):
    pp, hh = synthetic_year()
    ages = {
        "ss_retirement_age": SS_RETIREMENT_AGE,
        "ssi_aged_threshold": SSI_AGED_THRESHOLD,
    }
    if invalid_age is None:
        del ages[name]
    else:
        ages[name] = invalid_age
    with pytest.raises(ValueError, match=name):
        build_input_arrays(
            pp,
            hh,
            shares_2024(),
            takeup=takeup,
            wic_child_age_limit=WIC_CHILD_AGE,
            **ages,
        )


def test_reported_inputs_have_their_pe_entity_lengths():
    """Person, SPM-unit inputs at the pin: receives_wic, takes_up_wic,
    receives_medicaid and takes_up_medicaid are Person; receives_tanf and
    takes_up_tanf are SPMUnit."""
    pp, hh = synthetic_year()
    a = build(pp, hh)
    n_person, n_spm = len(a["person_id"]), len(a["spm_unit_id"])
    for name in (
        "takes_up_wic_if_eligible",
        "receives_wic",
        "takes_up_medicaid_if_eligible",
        "receives_medicaid",
        "takes_up_ssi_if_eligible",
        *RETIREMENT_INPUTS,
    ):
        assert len(a[name]) == n_person, name
    for name in (
        "takes_up_tanf_if_eligible",
        "receives_tanf",
        "takes_up_snap_if_eligible",
        "takes_up_school_meals_if_eligible",
    ):
        assert len(a[name]) == n_spm, name


# --- D8: pensions and retirement distributions -------------------------------


def test_retirement_distributions_map_by_dst_sc_code_and_conserve():
    rows = [(i, 1, 1, 0, 60, i, i * 100 + 1) for i in range(1, 11)]
    pp, _ = custom_year(rows)
    # Persons 1-7: one distribution under each code in pair 1.
    pp.loc[:6, "DST_SC1"] = list(DST_CODE_INPUTS)
    pp.loc[:6, "DST_VAL1"] = [1_000 * c for c in DST_CODE_INPUTS]
    # Person 8: a regular IRA in pair 1 and a Roth IRA in pair 2.
    pp.loc[7, ["DST_SC1", "DST_VAL1", "DST_SC2", "DST_VAL2"]] = [
        4,
        500,
        3,
        300,
    ]
    # Person 9: pensions and annuities only.
    pp.loc[8, ["PNSN_VAL", "ANN_VAL"]] = [10_000, 2_000]
    # Person 10: an early withdrawal only, which stays out.
    pp.loc[9, ["DST_SC1", "DST_VAL1"]] = [0, 0]
    pp.loc[9, "DST_VAL1_YNG"] = 4_000
    pp["DBTN_VAL"] = pp["DST_VAL1"] + pp["DST_VAL2"]
    share = shares_2024()["taxable_pension_share"]["value"]
    out = retirement_components(pp, share)
    assert set(out) == set(RETIREMENT_INPUTS)
    for i, (code, name) in enumerate(DST_CODE_INPUTS.items()):
        assert out[name][i] == 1_000 * code, name
        others = [k for k in RETIREMENT_INPUTS if k != name]
        assert all(out[k][i] == 0 for k in others), name
    # Code 7 ("other") is taxable private pension income in full.
    assert out["taxable_private_pension_income"][6] == 7_000
    assert out["taxable_ira_distributions"][7] == 500
    assert out["tax_exempt_ira_distributions"][7] == 300
    assert out["taxable_private_pension_income"][8] == pytest.approx(
        12_000 * share, abs=0.01
    )
    assert out["tax_exempt_private_pension_income"][8] == pytest.approx(
        12_000 * (1 - share), abs=0.01
    )
    assert all(out[k][9] == 0 for k in RETIREMENT_INPUTS)
    total = sum(out[k].astype(np.float64) for k in RETIREMENT_INPUTS)
    np.testing.assert_allclose(
        total, pp["PNSN_VAL"] + pp["ANN_VAL"] + pp["DBTN_VAL"], rtol=0, atol=1
    )
    check_retirement_conservation(pp, out)


def test_a_one_dollar_dbtn_val_mismatch_is_recorded_not_fatal():
    """D17: DBTN_VAL against DST_VAL1 + DST_VAL2 is a diagnostic on the
    source integers; the inputs follow DST_VAL1 and DST_VAL2."""
    pp, hh = synthetic_year()
    assert input_diagnostics(pp)[DBTN_VAL_DIAGNOSTIC] == {
        "persons": 0,
        "absolute_dollars": 0,
        "net_dollars": 0,
        "weighted_absolute_billions": 0.0,
    }
    pp.loc[0, "DBTN_VAL"] = 7_001  # DST_VAL1 + DST_VAL2 is 7,000
    for takeup in ("reported", "full"):
        a = build(pp, hh, takeup=takeup)
        assert a["taxable_ira_distributions"][0] == 6_000
        assert a["tax_exempt_ira_distributions"][0] == 1_000
    got = input_diagnostics(pp)[DBTN_VAL_DIAGNOSTIC]
    assert got == {
        "persons": 1,
        "absolute_dollars": 1,
        "net_dollars": -1,
        "weighted_absolute_billions": pytest.approx(1 * 1_000 / 1e9),
    }
    assert list(got)[:3] == list(DBTN_VAL_WHOLE_DOLLAR_FIELDS)
    for field in DBTN_VAL_WHOLE_DOLLAR_FIELDS:
        assert type(got[field]) is int, field
    assert "DBTN_VAL" in INPUT_NOTES["retirement_source_totals"]


def test_the_dbtn_val_comparison_reads_source_integers():
    """The comparison never rounds: a float column must hold whole
    numbers, and a fraction fails rather than truncating to a match."""
    pp, _ = synthetic_year()
    pp["DBTN_VAL"] = pp["DBTN_VAL"].astype(np.float64)
    assert input_diagnostics(pp)[DBTN_VAL_DIAGNOSTIC]["persons"] == 0
    pp.loc[0, "DBTN_VAL"] = 7_000.5
    with pytest.raises(ValueError, match="DBTN_VAL holds 1 values"):
        input_diagnostics(pp)
    np.testing.assert_array_equal(
        source_integers(pd.DataFrame({"x": [1.0, 2.0]}), "x"), [1, 2]
    )
    with pytest.raises(ValueError, match="not whole"):
        source_integers(pd.DataFrame({"x": [1.0, np.nan]}), "x")


def test_a_mapping_loss_is_fatal(monkeypatch):
    """D17: the mapping must conserve DST_VAL1 + DST_VAL2 exactly; one lost
    dollar stops the run, with no tolerance."""
    pp, hh = synthetic_year()
    mapped = distribution_components(pp)
    check_distribution_conservation(pp, mapped)
    lossy = {k: v.copy() for k, v in mapped.items()}
    lossy["taxable_ira_distributions"][0] -= 1
    with pytest.raises(ValueError, match="DST_VAL1 \\+ DST_VAL2 exactly"):
        check_distribution_conservation(pp, lossy)
    with pytest.raises(TypeError, match="integers"):
        check_distribution_conservation(
            pp, {k: v.astype(np.float64) for k, v in mapped.items()}
        )

    # The end-to-end check on the float32 inputs also catches one dollar.
    arrays = build(pp, hh)
    check_retirement_conservation(pp, arrays)
    off = dict(arrays)
    off["taxable_ira_distributions"] = arrays["taxable_ira_distributions"] - 1
    with pytest.raises(ValueError, match="DST_VAL1 \\+ DST_VAL2"):
        check_retirement_conservation(pp, off)

    # A mapping that loses a dollar stops build_input_arrays in both modes.
    original = pe_inputs.distribution_components

    def loses_a_dollar(frame):
        out = original(frame)
        out["tax_exempt_ira_distributions"] = np.maximum(
            out["tax_exempt_ira_distributions"] - 1, 0
        )
        return out

    monkeypatch.setattr(pe_inputs, "distribution_components", loses_a_dollar)
    with pytest.raises(ValueError, match="P_SEQ 1"):
        build(pp, hh)
    with pytest.raises(ValueError, match="DST_VAL1 \\+ DST_VAL2"):
        build(pp, hh, takeup="full")


def test_unknown_dst_sc_code_with_an_amount_fails():
    pp, _ = custom_year([(1, 1, 1, 0, 60, 1, 101)])
    pp[["DST_SC1", "DST_VAL1", "DBTN_VAL"]] = [9, 100, 100]
    with pytest.raises(ValueError, match="DST_SC1 codes \\[9\\]"):
        retirement_components(pp, 0.5)


def test_synthetic_year_retirement_inputs_and_diagnostics():
    pp, hh = synthetic_year()
    a = build(pp, hh)
    share = shares_2024()["taxable_pension_share"]["value"]
    assert a["taxable_ira_distributions"].tolist()[:2] == [6_000, 0]
    assert a["tax_exempt_ira_distributions"].tolist()[:2] == [1_000, 0]
    assert a["taxable_private_pension_income"][1] == pytest.approx(
        500 * share + 2_000, abs=0.01
    )
    # The early withdrawal (person 3) reaches no input.
    assert all(a[k][2] == 0 for k in RETIREMENT_INPUTS)
    d = input_diagnostics(pp)
    assert d["early_withdrawals_excluded_persons"] == 1
    # 3,000 dollars at weight 1,000 (MARSUPWT 100,000 / 100).
    assert d["early_withdrawals_excluded_weighted_billions"] == pytest.approx(
        3_000 * 1_000 / 1e9
    )
    by_code = d["retirement_distributions_weighted_billions_by_dst_sc"]
    assert by_code["4"] == pytest.approx(6_000 * 1_000 / 1e9)
    assert by_code["7"] == pytest.approx(2_000 * 1_000 / 1e9)
    assert by_code["1"] == 0
    assert d["public_assistance_persons_by_paw_typ"] == {
        "1": 1,
        "2": 0,
        "3": 0,
    }
    assert "designated Roth" in d["input_notes"]["designated_roth"]


def test_input_diagnostics_add_up_over_household_chunks():
    """merge adds each chunk's input diagnostics into the year's (D8)."""
    pp, _ = synthetic_year()
    whole = input_diagnostics(pp)
    assert list(whole) == list(INPUT_DIAGNOSTIC_KEYS)
    ph = pp["PH_SEQ"].to_numpy()
    parts = [
        input_diagnostics(pp[household_chunk(ph, i, 3)]) for i in range(3)
    ]
    summed = sum_chunks(parts, "input_diagnostics")
    assert summed["input_notes"] == whole["input_notes"]
    for key in INPUT_DIAGNOSTIC_KEYS[:-1]:
        got, want = summed[key], whole[key]
        if isinstance(want, dict):
            assert got.keys() == want.keys()
            for k in want:
                assert got[k] == pytest.approx(want[k]), (key, k)
        else:
            assert got == pytest.approx(want), key
    assert summed["early_withdrawals_excluded_weighted_billions"] > 0


# --- D7: Medicaid and WIC ----------------------------------------------------


def test_medicaid_follows_caid_not_mcaid():
    assert "MCAID" not in PERSON_COLS and "CAID" in PERSON_COLS
    pp, hh = synthetic_year()
    pp["MCAID"] = [1, 1, 2, 2, 2, 2]  # ignored: not an input column
    a = build(pp, hh)
    expected = [False, False, True, True, True, True]
    assert a["takes_up_medicaid_if_eligible"].tolist() == expected
    assert a["receives_medicaid"].tolist() == expected
    assert "receives_medicaid" not in MONTHLY_INPUTS


def test_wic_follows_wicyn_and_assumes_young_children_in_wic_units():
    pp, hh = custom_year(
        [
            # Unit 101 reports WIC value.
            (1, 1, 1, 2, 28, 11, 101),  # woman, WICYN 1
            (1, 2, 2, 1, 30, 11, 101),  # man
            (1, 3, 3, 0, 0, 11, 101),  # infant
            (1, 4, 4, 0, 4, 11, 101),  # child of 4
            (1, 5, 5, 0, 5, 11, 101),  # child of 5: past the limit
            # Unit 201 reports no WIC value.
            (2, 1, 1, 0, 24, 21, 201),  # woman, WICYN 1
            (2, 2, 2, 0, 2, 21, 201),  # child of 2
        ]
    )
    pp["SPM_WICVAL"] = [900] * 5 + [0, 0]
    pp["WICYN"] = [1, 0, 0, 0, 0, 1, 0]
    a = build(pp, hh)
    expected = [True, False, True, True, False, True, False]
    assert a["takes_up_wic_if_eligible"].tolist() == expected
    assert a["receives_wic"].tolist() == expected
    assert {"takes_up_wic_if_eligible", "receives_wic"} <= MONTHLY_INPUTS


# --- D1: TANF receipt and non-TANF assistance --------------------------------


def tanf_year():
    pp, hh = custom_year(
        [
            (1, 1, 1, 0, 30, 11, 101),
            (1, 2, 2, 0, 5, 11, 101),
            (2, 1, 1, 0, 40, 21, 201),
            (3, 1, 1, 0, 50, 31, 301),
            (4, 1, 1, 0, 60, 41, 401),
        ]
    )
    # TANF; other assistance only; both; none.
    pp["PAW_VAL"] = [2_000, 0, 1_500, 900, 0]
    pp["PAW_TYP"] = [1, 0, 2, 3, 0]
    return pp, hh


def test_tanf_receipt_uses_paw_typ_one_or_three():
    pp, hh = tanf_year()
    assert tanf_reporters(pp).tolist() == [True, False, False, True, False]
    a = build(pp, hh)
    assert a["spm_unit_id"].tolist() == [101, 201, 301, 401]
    assert a["takes_up_tanf_if_eligible"].tolist() == [
        True,
        False,
        True,
        False,
    ]
    assert a["receives_tanf"].tolist() == [True, False, True, False]
    np.testing.assert_array_equal(
        cps_other_assistance(pp), [0, 0, 1_500, 0, 0]
    )
    # Other assistance only (PAW_TYP 2) reaches PolicyEngine US's income
    # tests as reported general assistance, in both take-up modes; TANF
    # amounts (PAW_TYP 1 or 3) do not.
    full = build(pp, hh, takeup="full")
    for arrays in (a, full):
        np.testing.assert_array_equal(
            arrays["general_assistance"], [0, 0, 1_500, 0, 0]
        )
        assert arrays["general_assistance"].dtype == np.float32
    assert "general_assistance" not in MONTHLY_INPUTS
    assert "PAW_TYP 2" in INPUT_NOTES["general_assistance"]
    pp.loc[4, "PAW_VAL"] = 300  # an amount with no assistance type
    with pytest.raises(ValueError, match="PAW_TYP codes \\[0\\]"):
        tanf_reporters(pp)


def test_reported_takeup_follows_cps_receipt_by_unit():
    pp, hh = synthetic_year()
    a = build(pp, hh)
    # SPM units in id order: 101 (retirees), 201 (family), 301 (SSI).
    assert a["spm_unit_id"].tolist() == [101, 201, 301]
    assert a["takes_up_snap_if_eligible"].tolist() == [False, True, False]
    assert a["receives_snap"].tolist() == [False, True, False]
    assert a["takes_up_tanf_if_eligible"].tolist() == [False, True, False]
    # The mother reports WIC (WICYN 1) and her infant is assumed enrolled;
    # the father is not.
    assert a["takes_up_wic_if_eligible"].tolist() == [
        False,
        False,
        False,
        True,
        True,
        False,
    ]
    assert a["takes_up_ssi_if_eligible"].tolist() == [False] * 5 + [True]


class FakeSim:
    """Returns fixed arrays from ``calculate`` (no PolicyEngine import)."""

    def __init__(self, values):
        self.values = values

    def calculate(self, var, year):
        return SimpleNamespace(values=np.asarray(self.values[var]))


def test_transfer_overlay_tanf_keeps_cps_other_assistance():
    mod = load_script()
    pp, _ = tanf_year()
    pp["SPM_CAPHOUSESUB"] = [1_200, 1_200, 0, 0, 0]
    sim = FakeSim(
        {
            "spm_unit_id": [101, 201, 301, 401],
            "snap": [0, 0, 0, 0],
            "tanf": [3_000, 0, 4_000, 0],
            "free_school_meals": [0, 0, 0, 0],
            "reduced_price_school_meals": [0, 0, 0, 0],
            "ssi": [0] * 5,
            "wic": [0] * 5,
        }
    )
    key = {"PH_SEQ": pp["PH_SEQ"].to_numpy(), "P_SEQ": pp["P_SEQ"].to_numpy()}
    df = mod.transfer_overlay(sim, pp, 2024, key, len(pp))
    assert list(df.columns) == ["PH_SEQ", "P_SEQ", *mod.TRANSFER_COLUMNS]
    assert df["pe_tanf_only"].tolist() == [3_000, 0, 0, 4_000, 0]
    assert df["cps_other_assistance"].tolist() == [0, 0, 1_500, 0, 0]
    assert df["tanf"].tolist() == [3_000, 0, 1_500, 4_000, 0]
    assert df["housing"].tolist() == [1_200, 0, 0, 0, 0]

    # engine.py swaps unit PAW_VAL for the overlay's tanf, so resources
    # change by PolicyEngine US TANF minus CPS TANF (PAW_TYP 1 or 3) only.
    assert "pe_tanf_only" not in TRANSFER_OVERLAY_COLUMNS
    assert "cps_other_assistance" not in TRANSFER_OVERLAY_COLUMNS
    unit = pp["SPM_ID"]
    aligned = _align_and_sum_overlay(pp, df, unit, TRANSFER_OVERLAY_COLUMNS)
    cps_paw = pp.groupby("SPM_ID")["PAW_VAL"].transform("sum").to_numpy()
    cps_tanf = (
        pd.Series(np.where(tanf_reporters(pp), pp["PAW_VAL"], 0))
        .groupby(unit)
        .transform("sum")
        .to_numpy()
    )
    pe_tanf = df["pe_tanf_only"].groupby(unit).transform("sum").to_numpy()
    np.testing.assert_allclose(aligned["tanf"] - cps_paw, pe_tanf - cps_tanf)

    checks = mod.transfer_checks(pp, df)
    w = 1_000 / 1e9
    assert checks["cps_other_assistance_weighted_billions"] == pytest.approx(
        1_500 * w
    )
    assert checks["pe_tanf_only_weighted_billions"] == pytest.approx(7_000 * w)
    assert checks["cps_tanf_replaced_weighted_billions"] == pytest.approx(
        2_900 * w
    )
    assert "PAW_TYP 3" in checks["tanf_column"]
    # D6: TANF participation compares PAW_TYP 1 or 3 with pe_tanf_only by
    # SPM unit (units 101 and 301 both report and get TANF).
    tanf = checks["participation"]["programs"]["tanf"]
    assert tanf["unweighted"] == {
        "cps_positive": 2,
        "pe_positive": 2,
        "both": 2,
        "cps_only": 0,
        "pe_only": 0,
        "neither": 2,
    }
    assert tanf["dollars_billions"]["cps"] == pytest.approx(2_900 * w)
    assert tanf["dollars_billions"]["pe"] == pytest.approx(7_000 * w)
    assert set(checks["disclosures"]) >= {"tanf_paw_typ_3", "wic_children"}


# --- D2: school lunch only (breakfast rates set to 0 by reform) -------------


class FakeParameter:
    """A leaf with Core's ``values_list`` (newest first) and lookup."""

    def __init__(self, dated):
        self.values_list = [
            SimpleNamespace(instant_str=k, value=v)
            for k, v in sorted(dated.items(), reverse=True)
        ]

    def __call__(self, instant):
        for v in self.values_list:
            if v.instant_str <= instant:
                return v.value
        return None

    def update(self, value):
        # Core 3.43.0's Parameter.update(value=...) with no period ("ETERNITY"
        # in Reform.from_dict) keeps one value from 0000-01-01.
        self.values_list = [
            SimpleNamespace(instant_str="0000-01-01", value=value)
        ]


class FakeNode:
    def __init__(self, children):
        self.children = children

    def get_child(self, path):
        node = self
        for part in path.split("."):
            node = node.children[part]
        return node


class FakeAtInstant:
    def __init__(self, node, instant):
        self.node, self.instant = node, instant

    def __getitem__(self, key):
        child = self.node.children[key]
        if hasattr(child, "children"):
            return FakeAtInstant(child, self.instant)
        return child(self.instant)


class FakeSystem:
    def __init__(self, parameters):
        self.parameters = parameters

    def get_parameters_at_instant(self, instant):
        return FakeAtInstant(self.parameters, instant)


SCHOOL_GROUPS = ("CONTIGUOUS_US", "AK", "HI")
SCHOOL_TIERS = ("PAID", "REDUCED", "FREE")


def school_meal_tree():
    """A parameter tree shaped like gov.usda.school_meals.amount at the
    pin: sbp and nslp, each by state group and tier, dated July 1."""

    def program(base):
        return FakeNode(
            {
                g: FakeNode(
                    {
                        t: FakeParameter(
                            {
                                "2023-07-01": base + i + j / 10,
                                "2024-07-01": base + i + j / 10 + 0.1,
                            }
                        )
                        for j, t in enumerate(SCHOOL_TIERS)
                    }
                )
                for i, g in enumerate(SCHOOL_GROUPS)
            }
        )

    amount = FakeNode({"sbp": program(1), "nslp": program(3)})
    other = FakeParameter({"2020-01-01": 5})
    return FakeNode(
        {
            "gov": FakeNode(
                {
                    "usda": FakeNode(
                        {
                            "school_meals": FakeNode({"amount": amount}),
                            "wic": FakeNode({"child": other}),
                            "snap": snap_sources_node(),
                        }
                    )
                }
            )
        }
    )


# A fixture of gov.usda.snap.income.sources.unearned_spm_unit: some names
# the pin lists, one of each kind (D15).
SNAP_SOURCES = (
    "tanf",
    "dc_gac",
    "ny_safety_net_assistance",
    "snap_reported_unit_cash_assistance",
    "ca_ala_general_assistance",
    "la_general_relief",
)
# The formula programs in SNAP_SOURCES, less tanf and the pass-through.
SNAP_ZEROED = ["dc_gac", "ca_ala_general_assistance", "la_general_relief"]


def snap_sources_node(dated=None):
    """gov.usda.snap.income.sources.unearned_spm_unit under a ``snap``
    node, holding SNAP_SOURCES from 2009 unless ``dated`` says otherwise."""
    dated = dated or {"2009-01-01": list(SNAP_SOURCES)}
    return FakeNode(
        {
            "income": FakeNode(
                {
                    "sources": FakeNode(
                        {"unearned_spm_unit": FakeParameter(dated)}
                    )
                }
            )
        }
    )


def fake_variable(
    entity="spm_unit", period="month", formula=False, adds=None, subtracts=None
):
    """A variable with Core's attributes: a formula (``formulas`` holds one
    by start date), ``adds`` or ``subtracts``, or none of them (an input
    variable)."""
    return SimpleNamespace(
        formulas={"0001-01-01": object()} if formula else {},
        adds=adds,
        subtracts=subtracts,
        entity=SimpleNamespace(key=entity),
        definition_period=period,
    )


def snap_variables():
    """The fixture programs as the pin defines them (entity, period, and
    formula, adds/subtracts or input only)."""
    return {
        "tanf": fake_variable(period="year", adds=["tanf_if_takes_up"]),
        "dc_gac": fake_variable(formula=True),
        "ny_safety_net_assistance": fake_variable(),
        "snap_reported_unit_cash_assistance": fake_variable(formula=True),
        "ca_ala_general_assistance": fake_variable(
            adds=["ca_ala_general_assistance_base_amount"],
            subtracts=["ca_ala_general_assistance_countable_income"],
        ),
        "la_general_relief": fake_variable(
            adds=["la_general_relief_base_amount"]
        ),
        "wa_sfa": fake_variable(formula=True),
    }


class FakeVariables(dict):
    """Every input name exists: the SNAP fixture programs as
    ``snap_variables`` defines them, ``MONTHLY_INPUTS`` by month and
    everything else by year."""

    def __init__(self):
        super().__init__(snap_variables())

    def __contains__(self, name):
        return True

    def __getitem__(self, name):
        if dict.__contains__(self, name):
            return dict.__getitem__(self, name)
        period = "month" if name in MONTHLY_INPUTS else "year"
        return SimpleNamespace(definition_period=period)


def apply_reform_values(tree, values):
    """Apply ``school_breakfast_reform_values`` the way Core's
    Reform.from_dict applies an "ETERNITY" key."""
    for path, periods in values.items():
        assert list(periods) == ["ETERNITY"]
        tree.get_child(path).update(value=periods["ETERNITY"])
    return tree


def sbp_paths():
    return [
        f"gov.usda.school_meals.amount.sbp.{g}.{t}"
        for g in sorted(SCHOOL_GROUPS)
        for t in sorted(SCHOOL_TIERS)
    ]


def test_parameter_leaves_enumerate_the_loaded_tree():
    mod = load_script()
    tree = school_meal_tree()
    assert mod.parameter_leaves(tree, mod.SCHOOL_BREAKFAST_PARAMETER) == (
        sbp_paths()
    )
    # The walk finds a leaf added upstream without a script change.
    tree.get_child("gov.usda.school_meals.amount.sbp").children["PR"] = (
        FakeNode({"FREE": FakeParameter({"2024-07-01": 2})})
    )
    assert "gov.usda.school_meals.amount.sbp.PR.FREE" in mod.parameter_leaves(
        tree, mod.SCHOOL_BREAKFAST_PARAMETER
    )
    # A node that is neither a branch nor a parameter (a scale) fails.
    tree.get_child("gov.usda.school_meals.amount.sbp").children["X"] = (
        SimpleNamespace(brackets=[])
    )
    with pytest.raises(TypeError, match="neither"):
        mod.parameter_leaves(tree, mod.SCHOOL_BREAKFAST_PARAMETER)


def test_school_breakfast_reform_zeroes_every_breakfast_leaf_forever():
    mod = load_script()
    values = mod.school_breakfast_reform_values(school_meal_tree())
    assert list(values) == sbp_paths()
    for periods in values.values():
        assert periods == {"ETERNITY": 0.0}
        assert isinstance(periods["ETERNITY"], float)
    assert not [p for p in values if ".nslp." in p]
    empty = FakeNode(
        {
            "gov": FakeNode(
                {
                    "usda": FakeNode(
                        {
                            "school_meals": FakeNode(
                                {"amount": FakeNode({"sbp": FakeNode({})})}
                            )
                        }
                    )
                }
            )
        }
    )
    with pytest.raises(ValueError, match="no leaves"):
        mod.school_breakfast_reform_values(empty)


def test_check_school_breakfast_reform_proves_lunch_only():
    import copy

    mod = load_script()
    base = school_meal_tree()
    values = mod.school_breakfast_reform_values(base)
    reformed = apply_reform_values(copy.deepcopy(base), values)
    got = mod.check_school_breakfast_reform(FakeSystem(reformed), base, 2024)
    assert got == {
        "school_meals_scope": "NSLP lunch only (SBP rates set to 0 by reform)",
        "breakfast_leaves_zeroed": 9,
        "lunch_leaves_unchanged": 9,
        "checked_at": "2024-01-01",
    }
    # The baseline tree keeps its breakfast rates.
    assert base.get_child(sbp_paths()[0])("2024-01-01") > 0

    # One breakfast leaf missed.
    partial = apply_reform_values(
        copy.deepcopy(base), dict(list(values.items())[1:])
    )
    with pytest.raises(AssertionError, match="did not zero"):
        mod.check_school_breakfast_reform(FakeSystem(partial), base, 2024)

    # A lunch rate changed.
    lunch_hit = copy.deepcopy(reformed)
    lunch_hit.get_child("gov.usda.school_meals.amount.nslp.AK.FREE").update(
        value=0.0
    )
    with pytest.raises(AssertionError, match="changed"):
        mod.check_school_breakfast_reform(FakeSystem(lunch_hit), base, 2024)

    # The stored values hold zeros but formulas would still read the old
    # rates (a stale at-instant cache).
    class Stale(FakeSystem):
        def get_parameters_at_instant(self, instant):
            return FakeAtInstant(base, instant)

    with pytest.raises(AssertionError, match="did not zero"):
        mod.check_school_breakfast_reform(Stale(reformed), base, 2024)

    # A breakfast leaf set that differs from the baseline's.
    extra = copy.deepcopy(reformed)
    extra.get_child("gov.usda.school_meals.amount.sbp").children["PR"] = (
        FakeNode({"FREE": FakeParameter({"2024-07-01": 0.0})})
    )
    with pytest.raises(AssertionError, match="differ"):
        mod.check_school_breakfast_reform(FakeSystem(extra), base, 2024)


def stub_policyengine(monkeypatch, mod, pp, arrays, base, formula=None):
    """Install stub PolicyEngine modules (no PolicyEngine import) and a
    ``write_h5`` that keeps what it would write.

    A simulation reads its inputs from the file it was built on. A zeroed
    SNAP unit grant reads its 0 input, unless ``formula`` maps the grant
    to the amount its formula gives SPM unit 0 in every month: then the
    stub returns that amount, as if Core had ignored the input. Returns the
    simulations built and the files written, by path.
    """
    import copy
    import types

    built, written = [], {}
    formula = formula or {}

    class Microsimulation:
        def __init__(self, dataset, reform=None):
            tree = copy.deepcopy(base)
            if reform is not None:
                apply_reform_values(tree, reform.parameter_values)
            self.reform = reform
            self.inputs = written[str(dataset.file_path)]
            self.tax_benefit_system = FakeSystem(tree)
            self.tax_benefit_system.variables = FakeVariables()
            built.append(self)

        def calculate(self, var, period):
            year = int(str(period)[:4])
            n_tax = len(arrays["tax_unit_id"])
            n_spm = len(arrays["spm_unit_id"])
            values = {
                "person_id": arrays["person_id"],
                "tax_unit_id": arrays["tax_unit_id"],
                "spm_unit_id": arrays["spm_unit_id"],
                "filing_status": np.array(["SINGLE"] * n_tax),
                "county_fips": arrays["county_fips"],
            }
            if var == "free_school_meals":
                at = self.tax_benefit_system.get_parameters_at_instant(
                    f"{year}-01-01"
                )
                meals = at["gov"]["usda"]["school_meals"]["amount"]
                # Breakfast plus lunch, as school_meal_daily_rate sums them.
                free = (
                    meals["sbp"]["CONTIGUOUS_US"]["FREE"]
                    + (meals["nslp"]["CONTIGUOUS_US"]["FREE"])
                )
                out = np.full(n_spm, free * 100)
            elif var in values:
                out = values[var]
            elif var in formula:
                out = np.zeros(n_spm)
                out[0] = formula[var]
            elif var in SNAP_ZEROED and var in self.inputs["arrays"]:
                out = self.inputs["arrays"][var]
            elif var in ("snap", "tanf", "reduced_price_school_meals"):
                out = np.zeros(n_spm)
            elif var in ("ssi", "wic", "social_security"):
                out = np.zeros(len(pp))
            elif var == "self_employment_tax":
                out = np.zeros(len(pp))
            else:
                out = np.zeros(n_tax)
            return SimpleNamespace(values=np.asarray(out))

    class Dataset:
        TIME_PERIOD_ARRAYS = "time_period_arrays"

    class Reform:
        @staticmethod
        def from_dict(parameter_values, country_id=None, name=None):
            return SimpleNamespace(
                parameter_values=parameter_values,
                country_id=country_id,
                name=name,
            )

    def module(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        return m

    system = FakeSystem(base)
    system.variables = FakeVariables()
    stubs = {
        "policyengine_core": module("policyengine_core"),
        "policyengine_core.data": module(
            "policyengine_core.data", Dataset=Dataset
        ),
        "policyengine_core.reforms": module(
            "policyengine_core.reforms", Reform=Reform
        ),
        "policyengine_us": module(
            "policyengine_us", Microsimulation=Microsimulation
        ),
        "policyengine_us.system": module(
            "policyengine_us.system", system=system
        ),
    }
    for name, stub in stubs.items():
        monkeypatch.setitem(sys.modules, name, stub)

    def write_h5(inputs, year, path, monthly=MONTHLY_INPUTS):
        written[str(path)] = {
            "arrays": dict(inputs),
            "monthly": frozenset(monthly),
            "year": year,
        }

    monkeypatch.setattr(mod, "write_h5", write_h5)
    return built, written


def test_simulate_applies_the_reform_to_transfer_runs_only(monkeypatch):
    """simulate with stub PolicyEngine modules (no PolicyEngine import):
    the tax overlay comes from a current-law simulation, the transfer
    overlay from one built with the breakfast reform, checked first."""
    mod = load_script()
    pp, hh = synthetic_year()
    arrays = build(pp, hh)
    base = school_meal_tree()
    built, _ = stub_policyengine(monkeypatch, mod, pp, arrays, base)

    tax_df, tr_df, checks = mod.simulate(
        pp,
        hh,
        2024,
        shares_2024(),
        "reported",
        ["tax", "transfer"],
        wic_child_age=WIC_CHILD_AGE,
        ss_retirement_age=SS_RETIREMENT_AGE,
        ssi_aged_threshold=SSI_AGED_THRESHOLD,
    )
    assert [sim.reform is None for sim in built] == [True, False]
    reform = built[1].reform
    assert reform.country_id == "us"
    assert list(reform.parameter_values) == sbp_paths()
    assert checks["school_meals_scope"] == mod.SCHOOL_MEALS_SCOPE
    assert checks["school_meals_reform"]["breakfast_leaves_zeroed"] == 9
    assert "USDA Foods" in checks["school_meals_notes"]["census_differences"]
    # Lunch only: the FREE lunch rate in force on 2024-01-01, times 100, on
    # each SPM unit's first member.
    lunch = base.get_child(
        "gov.usda.school_meals.amount.nslp.CONTIGUOUS_US.FREE"
    )("2024-01-01")
    first = [0, 2, 5]
    np.testing.assert_allclose(
        tr_df["school_lunch"].to_numpy()[first], round(lunch * 100, 2)
    )
    assert tr_df["school_lunch"].sum() == pytest.approx(3 * lunch * 100)
    assert tax_df is not None

    # A tax-only run builds no reform simulation.
    built.clear()
    mod.simulate(
        pp,
        hh,
        2023,
        shares_2024(),
        "reported",
        ["tax"],
        wic_child_age=WIC_CHILD_AGE,
        ss_retirement_age=SS_RETIREMENT_AGE,
        ssi_aged_threshold=SSI_AGED_THRESHOLD,
    )
    assert [sim.reform for sim in built] == [None]


def test_simulate_records_social_security_age_checks(monkeypatch):
    mod = load_script()
    pp, hh = synthetic_year()
    stub_policyengine(monkeypatch, mod, pp, build(pp, hh), school_meal_tree())

    _, _, checks = mod.simulate(
        pp,
        hh,
        2024,
        shares_2024(),
        "reported",
        ["tax"],
        wic_child_age=WIC_CHILD_AGE,
        ss_retirement_age=SS_RETIREMENT_AGE,
        ssi_aged_threshold=SSI_AGED_THRESHOLD,
    )
    assert checks["ss_retirement_age"] == {
        "value": SS_RETIREMENT_AGE,
        "parameter": "gov.ssa.social_security.minimum_retirement_age",
    }
    assert checks["ssi_aged_threshold"] == {
        "value": SSI_AGED_THRESHOLD,
        "parameter": "gov.ssa.ssi.eligibility.aged_threshold",
    }


# --- D15: other assistance counts once in SNAP --------------------------------


def snap_tree(dated=None):
    usda = FakeNode({"snap": snap_sources_node(dated)})
    return FakeNode({"gov": FakeNode({"usda": usda})})


def test_snap_unit_grants_zero_the_formula_programs_in_the_list():
    """The zeroed list is every program on the loaded list that PolicyEngine
    US computes (a formula, adds or subtracts), less tanf and the CAPI and
    AABD pass-through; input-only programs get nothing."""
    mod = load_script()
    sources = mod.snap_unit_sources(snap_tree(), 2024)
    assert sources == list(SNAP_SOURCES)
    records = mod.snap_unit_grants(sources, snap_variables())
    assert mod.zeroed_snap_unit_grants(records) == SNAP_ZEROED
    by_name = {r["name"]: r for r in records}
    assert by_name["tanf"]["action"] == "kept"
    assert by_name["snap_reported_unit_cash_assistance"]["action"] == "kept"
    assert by_name["ny_safety_net_assistance"] == {
        "name": "ny_safety_net_assistance",
        "computed_by": None,
        "entity": "spm_unit",
        "definition_period": "month",
        "action": "input only",
    }
    assert by_name["dc_gac"]["computed_by"] == "formula"
    assert by_name["la_general_relief"]["computed_by"] == "adds/subtracts"
    assert set(mod.SNAP_UNIT_SOURCES_KEPT) == {
        "tanf",
        "snap_reported_unit_cash_assistance",
    }
    # Runs in both take-up modes record this reason, and a full take-up
    # run sets no TANF receipt, so the reason names both modes and matches
    # the manifest's general_assistance disclosure.
    tanf_reason = by_name["tanf"]["reason"]
    assert "reported TANF receipt in reported mode" in tanf_reason
    assert "default full take-up in full mode" in tanf_reason
    assert tanf_reason in mod.DISCLOSURES["general_assistance"]
    doc = " ".join(mod.__doc__.split())
    assert "leaves out ``tanf`` (PolicyEngine US computes it" in doc
    assert "its default full take-up in full mode" in doc
    assert "receipt sets" not in doc
    json.dumps(records)

    # The list comes from the loaded tree: a program added mid-year is
    # zeroed for that year's run, not the year before.
    dated = {
        "2009-01-01": list(SNAP_SOURCES),
        "2024-07-01": [*SNAP_SOURCES, "wa_sfa"],
    }
    later = mod.snap_unit_sources(snap_tree(dated), 2024)
    assert later == [*SNAP_SOURCES, "wa_sfa"]
    assert mod.snap_unit_sources(snap_tree(dated), 2023) == list(SNAP_SOURCES)
    assert mod.zeroed_snap_unit_grants(
        mod.snap_unit_grants(later, snap_variables())
    ) == [*SNAP_ZEROED, "wa_sfa"]


def test_snap_unit_grants_refuse_what_the_overlay_cannot_zero():
    mod = load_script()
    variables = snap_variables()
    with pytest.raises(KeyError, match="does not define"):
        mod.snap_unit_grants(["dc_gac", "xx_grant"], variables)
    variables["dc_gac"] = fake_variable(entity="person", formula=True)
    with pytest.raises(ValueError, match="person variable"):
        mod.snap_unit_grants(["dc_gac"], variables)
    variables["dc_gac"] = fake_variable(period="eternity", formula=True)
    with pytest.raises(ValueError, match="defined by eternity"):
        mod.snap_unit_grants(["dc_gac"], variables)
    # An input-only or kept program is never zeroed, whatever its entity.
    variables["tanf"] = fake_variable(entity="person", period="year")
    assert mod.snap_unit_grants(["tanf"], variables)[0]["action"] == "kept"
    with pytest.raises(TypeError, match="list of names"):
        mod.snap_unit_sources(snap_tree({"2009-01-01": 5}), 2024)
    with pytest.raises(ValueError, match="empty"):
        mod.snap_unit_sources(snap_tree({"2009-01-01": []}), 2024)


def test_zeroed_grants_become_monthly_spm_unit_inputs():
    mod = load_script()
    pp, hh = synthetic_year()
    arrays = build(pp, hh)
    records = mod.snap_unit_grants(SNAP_SOURCES, snap_variables())
    inputs, monthly = mod.with_snap_unit_grant_inputs(arrays, records)
    assert set(inputs) - set(arrays) == set(SNAP_ZEROED)
    for name in SNAP_ZEROED:
        assert inputs[name].dtype == np.float32
        np.testing.assert_array_equal(inputs[name], np.zeros(3))
    assert monthly == MONTHLY_INPUTS | set(SNAP_ZEROED)
    # Each passes the input name and period check.
    mod.check_input_names(FakeVariables(), inputs, monthly)
    with pytest.raises(ValueError, match="monthly"):
        mod.check_input_names(
            {**snap_variables(), "dc_gac": fake_variable(period="year")},
            ["dc_gac"],
            monthly,
        )
    with pytest.raises(ValueError, match="already sets"):
        mod.with_snap_unit_grant_inputs(
            {**arrays, "dc_gac": np.ones(3)}, records
        )


def test_check_snap_unit_grants_zero_fails_on_a_nonzero_amount():
    mod = load_script()
    records = mod.snap_unit_grants(SNAP_SOURCES, snap_variables())
    reads = []

    class Sim:
        def __init__(self, bad=None, units=3):
            self.bad, self.units = bad or {}, units

        def calculate(self, var, period):
            reads.append((var, period))
            out = np.zeros(self.units)
            if (var, period) in self.bad:
                out[1] = self.bad[(var, period)]
            return SimpleNamespace(values=out)

    got = mod.check_snap_unit_grants_zero(Sim(), records, 2024, 3)
    assert got["zeroed"] == SNAP_ZEROED and got["all_zero"] is True
    assert got["checked_periods"] == {name: 12 for name in SNAP_ZEROED}
    assert got["parameter"] == mod.SNAP_UNIT_SOURCES_PARAMETER
    # Every month of every zeroed program, and nothing else.
    assert sorted(reads) == sorted(
        (name, f"2024-{m:02d}") for name in SNAP_ZEROED for m in range(1, 13)
    )
    with pytest.raises(AssertionError, match="la_general_relief reads"):
        mod.check_snap_unit_grants_zero(
            Sim({("la_general_relief", "2024-11"): 1.0}), records, 2024, 3
        )
    with pytest.raises(AssertionError, match="dc_gac reads"):
        mod.check_snap_unit_grants_zero(
            Sim({("dc_gac", "2024-01"): np.nan}), records, 2024, 3
        )
    with pytest.raises(AssertionError, match="amounts for 3 SPM units"):
        mod.check_snap_unit_grants_zero(Sim(units=6), records, 2024, 3)


def test_simulate_zeroes_snap_unit_grants_in_transfer_runs_only(
    monkeypatch,
):
    """The transfer simulation's inputs set each zeroed grant to 0 for all
    twelve months, the tax simulation's do not, and a grant that reads
    nonzero after the simulation stops the run."""
    mod = load_script()
    pp, hh = synthetic_year()
    arrays = build(pp, hh)
    base = school_meal_tree()
    built, written = stub_policyengine(monkeypatch, mod, pp, arrays, base)
    for takeup, age in (("reported", WIC_CHILD_AGE), ("full", None)):
        built.clear()
        written.clear()
        _, _, checks = mod.simulate(
            pp,
            hh,
            2024,
            shares_2024(),
            takeup,
            ["tax", "transfer"],
            wic_child_age=age,
            ss_retirement_age=SS_RETIREMENT_AGE,
            ssi_aged_threshold=SSI_AGED_THRESHOLD,
        )
        tax, transfer = (sim.inputs for sim in built)
        assert not set(SNAP_SOURCES) & set(tax["arrays"])
        assert tax["monthly"] == MONTHLY_INPUTS
        assert set(transfer["arrays"]) - set(tax["arrays"]) == set(SNAP_ZEROED)
        assert transfer["monthly"] == MONTHLY_INPUTS | set(SNAP_ZEROED)
        for name in SNAP_ZEROED:
            np.testing.assert_array_equal(
                transfer["arrays"][name], np.zeros(3)
            )
        grants = checks["snap_unit_grants"]
        assert grants["zeroed"] == SNAP_ZEROED and grants["all_zero"]
        json.dumps(checks["snap_unit_grants"])

    # Core ignoring the dc_gac input would leave its formula's amount.
    built, _ = stub_policyengine(
        monkeypatch, mod, pp, arrays, base, formula={"dc_gac": 250.0}
    )
    with pytest.raises(AssertionError, match="dc_gac reads"):
        mod.simulate(
            pp,
            hh,
            2024,
            shares_2024(),
            "reported",
            ["transfer"],
            wic_child_age=WIC_CHILD_AGE,
            ss_retirement_age=SS_RETIREMENT_AGE,
            ssi_aged_threshold=SSI_AGED_THRESHOLD,
        )
    # A tax-only run reads no grant and needs no SNAP list.
    built.clear()
    no_list = school_meal_tree()
    del no_list.get_child("gov.usda").children["snap"]
    built, _ = stub_policyengine(monkeypatch, mod, pp, arrays, no_list)
    mod.simulate(
        pp,
        hh,
        2024,
        shares_2024(),
        "reported",
        ["tax"],
        wic_child_age=WIC_CHILD_AGE,
        ss_retirement_age=SS_RETIREMENT_AGE,
        ssi_aged_threshold=SSI_AGED_THRESHOLD,
    )
    assert [sim.reform for sim in built] == [None]


# --- D5: source structure, entity ids and the preflight ---------------------


def test_marital_unit_ids_are_dense_and_int32_safe():
    pp, hh = custom_year(
        [
            # The largest RY2024 PH_SEQ; the old PH_SEQ * 1e6 + line
            # encoding reached 8.9e10 and overflowed Core's int32 ids.
            (88_932, 1, 1, 2, 40, 8_893_201, 88_932_001),
            (88_932, 2, 2, 1, 38, 8_893_201, 88_932_001),
            (88_932, 3, 3, 0, 9, 8_893_201, 88_932_001),
            (5, 1, 1, 0, 70, 501, 5_001),
        ]
    )
    assert 88_932 * 1_000_000 + 2 >= 2**31
    ids = marital_unit_ids(pp)
    assert ids.tolist() == [2, 2, 3, 1]
    a = build(pp, hh)
    np.testing.assert_array_equal(a["person_marital_unit_id"], ids)
    assert a["marital_unit_id"].tolist() == [1, 2, 3]
    for name, values in entity_ids(pp).items():
        assert values.min() >= 0 and values.max() < 2**31, name
    assert marital_unit_ids(pp.iloc[:0]).tolist() == []


def test_source_structure_passes_and_counts():
    pp, hh = synthetic_year()
    got = check_source_structure(pp, hh)
    assert got["persons"] == 6
    assert got["households"] == 3
    assert got["tax_units"] == 3
    assert got["spm_units"] == 3
    assert got["families"] == 3
    # Two couples and two persons alone (a child and the SSI recipient).
    assert got["marital_units"] == 4
    assert got["couples"] == 2
    assert got["one_way_spouse_pointers"] == 0
    assert got["max_ids"]["spm_unit"] == 301
    pp.loc[1, "A_SPOUSE"] = 0  # the spouse does not point back
    assert check_source_structure(pp, hh)["one_way_spouse_pointers"] == 1


def _dup_key(pp, hh):
    pp.loc[1, "P_SEQ"] = 1


def _tax_unit_across_households(pp, hh):
    pp.loc[5, "TAX_ID"] = 11


def _spm_unit_across_households(pp, hh):
    pp.loc[5, "SPM_ID"] = 101


def _spm_id_overflow(pp, hh):
    pp["SPM_ID"] = pp["SPM_ID"] + 2**31


def _negative_tax_id(pp, hh):
    pp.loc[0, "TAX_ID"] = -1
    pp.loc[1, "TAX_ID"] = -1


def _three_person_marital_unit(pp, hh):
    pp.loc[2:4, "A_SPOUSE"] = [3, 3, 1]


def _dangling_spouse(pp, hh):
    pp.loc[5, "A_SPOUSE"] = 4


def _duplicate_line(pp, hh):
    pp.loc[1, "A_LINENO"] = 1


def _person_id_collision(pp, hh):
    pp.loc[1, "P_SEQ"] = 101  # 1 * 100 + 101 == 2 * 100 + 1


@pytest.mark.parametrize(
    "breaks, message",
    [
        (_dup_key, "duplicate \\(PH_SEQ, P_SEQ\\)"),
        (_tax_unit_across_households, "tax_unit ids span households"),
        (_spm_unit_across_households, "spm_unit ids span households"),
        (_spm_id_overflow, "spm_unit ids run from"),
        (_negative_tax_id, "tax_unit ids run from -1"),
        (_three_person_marital_unit, "hold more than 2 persons"),
        (_dangling_spouse, "absent from their household"),
        (_duplicate_line, "duplicate \\(PH_SEQ, A_LINENO\\)"),
        (_person_id_collision, "duplicate person ids"),
    ],
)
def test_source_structure_failures(breaks, message):
    pp, hh = synthetic_year()
    breaks(pp, hh)
    with pytest.raises(ValueError, match=message):
        check_source_structure(pp, hh)


def test_source_structure_checks_the_household_file():
    pp, hh = synthetic_year()
    with pytest.raises(ValueError, match="no household record"):
        check_source_structure(pp, hh[hh["H_SEQ"] != 3])
    with pytest.raises(ValueError, match="duplicate H_SEQ"):
        check_source_structure(pp, pd.concat([hh, hh.iloc[:1]]))


def keyed(**cols):
    return pd.DataFrame({"PH_SEQ": [1, 1, 2], "P_SEQ": [1, 2, 1], **cols})


def test_compare_by_key_rules():
    mod = load_script()
    whole = keyed(flag=[True, False, True], snap=[10.0, 0.0, 99.99])
    assert mod.compare_by_key(whole, whole.copy())["identical"]
    # Row order does not matter: rows join by (PH_SEQ, P_SEQ).
    shuffled = whole.iloc[[2, 0, 1]].reset_index(drop=True)
    assert mod.compare_by_key(whole, shuffled)["identical"]
    # One cent apart passes; two cents fail.
    cent = whole.assign(snap=[10.01, 0.0, 100.0])
    got = mod.compare_by_key(whole, cent)
    assert got["identical"] and got["dollar_max_abs_diff"]["snap"] == 0.01
    got = mod.compare_by_key(whole, whole.assign(snap=[10.02, 0.0, 99.99]))
    assert not got["identical"]
    assert got["dollars_over_tolerance"] == {"snap": 1}
    # Flags must match exactly.
    got = mod.compare_by_key(whole, whole.assign(flag=[True, True, True]))
    assert not got["identical"] and got["flag_mismatches"] == {"flag": 1}
    # Missing, extra and duplicate keys, missing values, column changes.
    got = mod.compare_by_key(whole, whole.iloc[:2])
    assert got["missing_keys"] == 1 and not got["identical"]
    got = mod.compare_by_key(whole.iloc[:2], whole)
    assert got["extra_keys"] == 1 and not got["identical"]
    got = mod.compare_by_key(whole, pd.concat([whole, whole.iloc[:1]]))
    assert got["duplicate_keys"] == 1 and not got["identical"]
    got = mod.compare_by_key(whole, whole.assign(snap=[10.0, np.nan, 99.99]))
    assert got["dollars_over_tolerance"] == {"snap": 1}
    assert not got["identical"]
    got = mod.compare_by_key(whole, whole[["PH_SEQ", "P_SEQ", "snap", "flag"]])
    assert not got["columns_match"] and not got["identical"]


def test_person_takeup_flags_do_not_depend_on_household_chunks():
    mod = load_script()
    pp, hh = synthetic_year()
    whole = person_takeup_flags(pp, build(pp, hh))
    # SPM-unit flags reach every member; person flags stay personal.
    assert whole["receives_snap"].tolist() == [False] * 2 + [True] * 3 + [
        False
    ]
    assert whole["receives_ssi"].tolist() == [False] * 5 + [True]
    assert all(whole[c].dtype == bool for c in whole.columns[2:])
    parts = []
    for i in range(3):
        sub = pp[household_chunk(pp["PH_SEQ"].to_numpy(), i, 3)]
        sub = sub.reset_index(drop=True)
        parts.append(person_takeup_flags(sub, build(sub, hh)))
    got = mod.compare_by_key(whole, pd.concat(parts, ignore_index=True))
    assert got["identical"], got
    assert set(got["flag_mismatches"]) == {
        c for c in whole.columns if c.startswith(("takes_up_", "receives_"))
    }
    with pytest.raises(ValueError, match="per SPM unit"):
        person_takeup_flags(
            pp, {**build(pp, hh), "receives_snap": np.array([True])}
        )


def preflight_year():
    """Eight households, so chunk 0 of 2 holds four and chunks 0 and 1 of
    4 hold two each."""
    rows = []
    for h in range(1, 9):
        rows.append((h, 1, 1, 2, 30 + h, h * 10 + 1, h * 100 + 1))
        rows.append((h, 2, 2, 1, 28 + h, h * 10 + 1, h * 100 + 1))
        rows.append((h, 3, 3, 0, h, h * 10 + 1, h * 100 + 1))
    pp, hh = custom_year(rows)
    pp["SPM_SNAPSUB"] = np.where(pp["PH_SEQ"] % 2 == 0, 2_000, 0)
    pp["WSAL_VAL"] = pp["A_AGE"] * 1_000
    return pp, hh


def fake_simulate(chunk_bias=0.0, full_tax_bias=0.0, grant_check=True):
    """A simulate stand-in whose outputs depend only on each person (plus
    ``chunk_bias`` times the run's size in transfers, or
    ``full_tax_bias`` times it in full take-up taxes, to model a chunking
    bug). Transfer runs record the zeroed SNAP unit grant check unless
    ``grant_check`` is False."""
    calls = []

    def simulate(
        pp,
        hh,
        year,
        shares,
        takeup,
        kinds,
        wic_child_age=None,
        *,
        ss_retirement_age,
        ssi_aged_threshold,
    ):
        assert ss_retirement_age == SS_RETIREMENT_AGE
        assert ssi_aged_threshold == SSI_AGED_THRESHOLD
        calls.append((takeup, tuple(kinds), len(pp)))
        key = pp[["PH_SEQ", "P_SEQ"]].reset_index(drop=True)
        wages = pp["WSAL_VAL"].to_numpy(dtype=np.float64)
        tax = tr = None
        if "tax" in kinds:
            bias = full_tax_bias * len(pp) if takeup == "full" else 0.0
            tax = key.assign(fedtax_bc=np.round(wages * 0.1 + bias, 2))
        if "transfer" in kinds:
            snap = pp["SPM_SNAPSUB"].to_numpy(dtype=np.float64)
            tr = key.assign(snap=snap + chunk_bias * len(pp))
        checks = {}
        if "transfer" in kinds:
            checks["school_meals_reform"] = {"breakfast_leaves_zeroed": 9}
            if grant_check:
                checks["snap_unit_grants"] = {
                    "zeroed": list(SNAP_ZEROED),
                    "all_zero": True,
                }
        return tax, tr, checks

    return simulate, calls


def test_preflight_passes_when_chunks_match_the_whole_run():
    mod = load_script()
    pp, hh = preflight_year()
    simulate, calls = fake_simulate()
    report = mod.run_preflight(
        pp,
        hh,
        2024,
        shares_2024(),
        WIC_CHILD_AGE,
        simulate,
        chunks=2,
        ss_retirement_age=SS_RETIREMENT_AGE,
        ssi_aged_threshold=SSI_AGED_THRESHOLD,
    )
    assert report["verdict"] == "pass"
    assert report["chunks"] == {"whole": "0/2", "halves": ["0/4", "1/4"]}
    assert report["households"] == {"whole": 4, "half_0": 2, "half_1": 2}
    assert report["persons"] == {"whole": 12, "half_0": 6, "half_1": 6}
    # Both kinds in both take-up modes (D5, D16).
    assert [(c["takeup"], c["kind"]) for c in report["comparisons"]] == [
        ("reported", "tax"),
        ("reported", "transfer"),
        ("reported", "takeup_flags"),
        ("full", "tax"),
        ("full", "transfer"),
    ]
    assert calls == [
        ("reported", ("tax", "transfer"), 12),
        ("reported", ("tax", "transfer"), 6),
        ("reported", ("tax", "transfer"), 6),
        ("full", ("tax", "transfer"), 12),
        ("full", ("tax", "transfer"), 6),
        ("full", ("tax", "transfer"), 6),
    ]
    assert len(report["school_meals_reform"]) == 6
    # D15: every transfer run passed the zeroed SNAP unit grant check.
    assert [
        (g["takeup"], g["run"], g["all_zero"])
        for g in report["snap_unit_grants"]
    ] == [
        (takeup, run, True)
        for takeup in ("reported", "full")
        for run in ("whole", "half_0", "half_1")
    ]
    assert report["snap_unit_grants"][0]["zeroed"] == SNAP_ZEROED
    assert report["dollar_tolerance"] == 0.01
    json.dumps(report)


def test_preflight_fails_without_the_zeroed_grant_check():
    """The runtime check is the D15 gate: a transfer run that does not
    record it fails the verdict even when every output matches."""
    mod = load_script()
    pp, hh = preflight_year()
    simulate, _ = fake_simulate(grant_check=False)
    report = mod.run_preflight(
        pp,
        hh,
        2024,
        shares_2024(),
        WIC_CHILD_AGE,
        simulate,
        chunks=2,
        ss_retirement_age=SS_RETIREMENT_AGE,
        ssi_aged_threshold=SSI_AGED_THRESHOLD,
    )
    assert all(c["identical"] for c in report["comparisons"])
    assert report["verdict"] == "fail"
    assert not any(g["all_zero"] for g in report["snap_unit_grants"])


def test_preflight_fails_when_chunking_changes_outputs():
    mod = load_script()
    pp, hh = preflight_year()
    simulate, _ = fake_simulate(chunk_bias=0.5)
    report = mod.run_preflight(
        pp,
        hh,
        2024,
        shares_2024(),
        WIC_CHILD_AGE,
        simulate,
        chunks=2,
        ss_retirement_age=SS_RETIREMENT_AGE,
        ssi_aged_threshold=SSI_AGED_THRESHOLD,
    )
    assert report["verdict"] == "fail"
    bad = {
        (c["takeup"], c["kind"])
        for c in report["comparisons"]
        if not c["identical"]
    }
    assert bad == {("reported", "transfer"), ("full", "transfer")}


def test_preflight_fails_when_chunking_changes_full_takeup_taxes():
    """A chunking bug that shows only in the full take-up tax simulation
    fails the preflight: it compares the tax overlay in both modes, though
    run publishes no full take-up tax overlay."""
    mod = load_script()
    pp, hh = preflight_year()
    simulate, _ = fake_simulate(full_tax_bias=0.5)
    report = mod.run_preflight(
        pp,
        hh,
        2024,
        shares_2024(),
        WIC_CHILD_AGE,
        simulate,
        chunks=2,
        ss_retirement_age=SS_RETIREMENT_AGE,
        ssi_aged_threshold=SSI_AGED_THRESHOLD,
    )
    assert report["verdict"] == "fail"
    bad = {
        (c["takeup"], c["kind"])
        for c in report["comparisons"]
        if not c["identical"]
    }
    assert bad == {("full", "tax")}


def test_preflight_command_rejects_a_year_without_both_kinds(tmp_path):
    mod = load_script()
    with pytest.raises(SystemExit, match="tax and transfer"):
        mod.main(
            ["preflight", "--year", "2022", "--out", str(tmp_path / "v.json")]
        )
    assert not (tmp_path / "v.json").exists()


# --- build script helpers ----------------------------------------------------


def test_household_chunks_partition_and_nest():
    ids = np.repeat(np.arange(1, 101), 3)
    k = 16
    masks = [household_chunk(ids, i, k) for i in range(k)]
    assert (np.sum(masks, axis=0) == 1).all()
    for i in range(k):
        halves = household_chunk(ids, 2 * i, 2 * k) | household_chunk(
            ids, 2 * i + 1, 2 * k
        )
        np.testing.assert_array_equal(halves, masks[i])


def test_overlay_inputs_contain_no_hand_typed_fractions():
    """Max's 2026-12-09 rule: policy parameters and income splits come from
    PolicyEngine US, so the mapping and build code may not type fractions.
    Only CPS's two implied decimals (weights / 100), the 1e9 used to
    report billions and the preflight's one-cent tolerance may appear.
    The tolerance holds no policy: the overlay rounds dollars to
    cents, so a whole and a chunked run may differ by at most one cent."""
    allowed = {0.0, 100.0, 1e9, 0.01}
    for path in (
        REPO / "povcalc" / "pe_inputs.py",
        REPO / "povcalc" / "pe_diagnostics.py",
        SCRIPT,
    ):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        floats = {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, float)
        }
        assert floats <= allowed, (path.name, floats - allowed)


def test_check_input_names_rejects_unknown_and_wrong_periods():
    mod = load_script()
    month = SimpleNamespace(definition_period="month")
    year = SimpleNamespace(definition_period="year")
    eternity = SimpleNamespace(definition_period="eternity")
    variables = {
        "age": year,
        "is_household_head": eternity,
        "receives_medicaid": year,
        **{n: month for n in MONTHLY_INPUTS},
    }
    mod.check_input_names(variables, list(variables))
    with pytest.raises(KeyError):
        mod.check_input_names(variables, ["age", "spm_unit_wic_reported"])
    variables["receives_snap"] = year
    with pytest.raises(ValueError, match="monthly"):
        mod.check_input_names(variables, ["receives_snap"])
    variables["receives_medicaid"] = month
    with pytest.raises(ValueError, match="annual"):
        mod.check_input_names(variables, ["receives_medicaid"])


def test_wic_child_age_limit_reads_the_pe_parameter():
    mod = load_script()
    calls = []

    def child(instant):
        calls.append(instant)
        return 5

    tree = SimpleNamespace(
        gov=SimpleNamespace(
            usda=SimpleNamespace(
                wic=SimpleNamespace(age_limit=SimpleNamespace(child=child))
            )
        )
    )
    assert mod.wic_child_age_limit(tree, 2024) == 5
    assert calls == ["2024-01-01"]


def test_social_security_ages_read_the_pe_parameters():
    mod = load_script()
    calls = []

    def minimum_retirement_age(instant):
        calls.append(("minimum_retirement_age", instant))
        return 63

    def aged_threshold(instant):
        calls.append(("aged_threshold", instant))
        return 68

    tree = SimpleNamespace(
        gov=SimpleNamespace(
            ssa=SimpleNamespace(
                social_security=SimpleNamespace(
                    minimum_retirement_age=minimum_retirement_age
                ),
                ssi=SimpleNamespace(
                    eligibility=SimpleNamespace(aged_threshold=aged_threshold)
                ),
            )
        )
    )
    assert mod.social_security_ages(tree, 2024) == (63, 68)
    assert calls == [
        ("minimum_retirement_age", "2024-01-01"),
        ("aged_threshold", "2024-01-01"),
    ]


def test_expected_overlays_and_kinds():
    mod = load_script()
    assert mod.expected_overlays([2023, 2024]) == [
        "policyengine_tax_2023.csv.gz",
        "policyengine_tax_2024.csv.gz",
        "policyengine_transfer_2024.csv.gz",
        "policyengine_transfer_full_takeup_2024.csv.gz",
    ]
    assert mod.kinds_for("all", 2024) == ["tax", "transfer"]
    assert mod.kinds_for("all", 2024, "full") == ["transfer"]
    assert mod.kinds_for("transfer", 2022) == []


def test_merge_recorded_build_keeps_fields_for_same_pypi_release(tmp_path):
    mod = load_script()
    path = tmp_path / "build.json"
    path.write_text(
        json.dumps({"version": "2.184.2", "commit": None, "note": "kept"})
    )
    same = mod.merge_recorded_build(
        {"version": "2.184.2", "commit": None}, path
    )
    assert same["note"] == "kept"
    other = mod.merge_recorded_build(
        {"version": "2.185.0", "commit": None}, path
    )
    assert "note" not in other
