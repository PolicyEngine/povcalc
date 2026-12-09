"""Offline tests for the CPS ASEC to PolicyEngine US input mapping."""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from povcalc.pe_inputs import (
    MONTHLY_INPUTS,
    PERSON_COLS,
    SOI_SPLITS,
    build_input_arrays,
    county_fips_codes,
    household_chunk,
    social_security_components,
    soi_shares,
)

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "build_policyengine_overlays.py"

# IRS SOI Table 1.4 totals as policyengine-us 2.184.2 records them under
# calibration.gov.irs.soi (dollars), for TY2019-2020 and, for capital gains,
# TY2021.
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
    },
    "short_term_capital_gains": {2020: 150_302_155_000, 2021: 208_522_006_000},
}


def load_script():
    spec = importlib.util.spec_from_file_location("overlays", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def synthetic_year() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Three households: a retired couple, a family on SNAP/WIC/TANF, an
    SSI recipient under 65 with no CPS disability flag."""
    rows = [
        # PH_SEQ, P_SEQ, A_LINENO, A_SPOUSE, age, TAX_ID, SPM_ID
        (1, 1, 1, 2, 70, 11, 101),
        (1, 2, 2, 1, 68, 11, 101),
        (2, 1, 1, 2, 35, 21, 201),
        (2, 2, 2, 1, 33, 21, 201),
        (2, 3, 3, 0, 1, 21, 201),
        (3, 1, 1, 0, 50, 31, 301),
    ]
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
    pp["A_SEX"] = [1, 2, 1, 2, 2, 1]
    pp["MARSUPWT"] = 100_000
    pp["FILESTAT"] = [2, 2, 1, 1, 1, 5]
    pp["DEP_STAT"] = [0, 0, 0, 0, 1, 0]
    pp["SPM_TENMORTSTATUS"] = [2, 2, 3, 3, 3, 3]
    pp["SS_VAL"] = [20_000, 9_000, 0, 0, 0, 0]
    pp["RESNSS1"] = [1, 4, 0, 0, 0, 0]
    pp["INT_VAL"] = [1_000, 0, 0, 0, 0, 0]
    pp["DIV_VAL"] = [2_000, 0, 0, 0, 0, 0]
    pp["PNSN_VAL"] = [10_000, 0, 0, 0, 0, 0]
    pp["CAP_VAL"] = [5_000, 0, 0, 0, 0, 0]
    pp["WSAL_VAL"] = [0, 0, 18_000, 0, 0, 0]
    pp["PAW_VAL"] = [0, 0, 0, 2_400, 0, 0]
    pp["SPM_SNAPSUB"] = [0, 0, 3_000, 3_000, 3_000, 0]
    pp["SPM_WICVAL"] = [0, 0, 600, 600, 600, 0]
    pp["SPM_SCHLUNCH"] = 0
    pp["SSI_VAL"] = [0, 0, 0, 0, 0, 9_000]
    pp["OI_VAL"] = [0, 0, 300, 0, 0, 500]
    pp["OI_OFF"] = [0, 0, 20, 0, 0, 12]
    pp["CHSP_VAL"] = [0, 0, 0, 0, 0, 1_200]
    pp["MCAID"] = [2, 2, 1, 1, 1, 1]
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


def test_soi_shares_use_latest_year_at_or_before_tax_year():
    s2020 = soi_shares(SOI, 2020)
    assert s2020["taxable_interest_share"]["soi_tax_year"] == 2020
    assert s2020["taxable_interest_share"]["value"] == pytest.approx(
        127_375_994 / (127_375_994 + 59_449_107)
    )
    s2024 = soi_shares(SOI, 2024)
    # Carried forward from the last year PolicyEngine US records.
    assert s2024["qualified_dividend_share"]["soi_tax_year"] == 2020
    assert s2024["long_term_capital_gains_share"]["soi_tax_year"] == 2021
    assert s2024["taxable_pension_share"]["numerator"] == (
        "calibration.gov.irs.soi.taxable_pension_income"
    )
    with pytest.raises(ValueError):
        soi_shares(SOI, 2018)
    assert set(s2024) == set(SOI_SPLITS)


def test_social_security_reason_codes_and_age_fallback():
    ss = np.array([100.0, 200.0, 300.0, 400.0, 500.0, 600.0])
    r1 = np.array([1, 2, 3, 6, 0, 0])
    r2 = np.array([2, 0, 0, 0, 0, 0])
    age = np.array([70, 50, 60, 10, 66, 40])
    out = social_security_components(ss, r1, r2, age)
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


def test_county_fips_is_state_plus_county_or_blank():
    codes = county_fips_codes(np.array([6, 24]), np.array([37, 0]))
    assert codes.tolist() == [b"06037", b""]


def test_inputs_preserve_totals_and_map_dropped_cps_income():
    pp, hh = synthetic_year()
    shares = soi_shares(SOI, 2024)
    a = build_input_arrays(pp, hh, shares, takeup="reported")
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
    # SSI requires recipients under 65 to be disabled.
    assert a["is_disabled"].tolist() == [False] * 5 + [True]
    for dead in (
        "spm_unit_capped_housing_subsidy_reported",
        "free_school_meals_reported",
        "spm_unit_energy_subsidy_reported",
        "spm_unit_wic_reported",
        "spm_unit_broadband_subsidy_reported",
    ):
        assert dead not in a


def test_reported_takeup_follows_cps_receipt_by_unit():
    pp, hh = synthetic_year()
    a = build_input_arrays(pp, hh, soi_shares(SOI, 2024), takeup="reported")
    # SPM units in id order: 101 (retirees), 201 (family), 301 (SSI).
    assert a["spm_unit_id"].tolist() == [101, 201, 301]
    assert a["takes_up_snap_if_eligible"].tolist() == [False, True, False]
    assert a["receives_snap"].tolist() == [False, True, False]
    assert a["takes_up_tanf_if_eligible"].tolist() == [False, True, False]
    assert a["takes_up_wic_if_eligible"].tolist() == [
        False,
        False,
        True,
        True,
        True,
        False,
    ]
    assert a["takes_up_ssi_if_eligible"].tolist() == [False] * 5 + [True]
    assert a["takes_up_medicaid_if_eligible"].tolist() == [
        False,
        False,
        True,
        True,
        True,
        True,
    ]


def test_full_takeup_writes_no_takeup_or_receipt_inputs():
    pp, hh = synthetic_year()
    a = build_input_arrays(pp, hh, soi_shares(SOI, 2024), takeup="full")
    assert not [k for k in a if k.startswith(("takes_up_", "receives_"))]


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
    Only CPS's two implied decimals (weights / 100) and the 1e9 used to
    report billions are allowed."""
    allowed = {0.0, 100.0, 1e9}
    for path in (REPO / "povcalc" / "pe_inputs.py", SCRIPT):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        floats = {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, float)
        }
        assert floats <= allowed, (path.name, floats - allowed)


def test_check_input_names_rejects_unknown_and_non_monthly():
    mod = load_script()
    month = SimpleNamespace(definition_period="month")
    year = SimpleNamespace(definition_period="year")
    variables = {"age": year, **{n: month for n in MONTHLY_INPUTS}}
    mod.check_input_names(variables, ["age", *MONTHLY_INPUTS])
    with pytest.raises(KeyError):
        mod.check_input_names(variables, ["age", "spm_unit_wic_reported"])
    variables["receives_snap"] = year
    with pytest.raises(ValueError):
        mod.check_input_names(variables, ["receives_snap"])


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
