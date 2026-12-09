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

from povcalc.engine import TRANSFER_OVERLAY_COLUMNS, _align_and_sum_overlay
from povcalc.pe_inputs import (
    DST_CODE_INPUTS,
    MONTHLY_INPUTS,
    PERSON_COLS,
    RETIREMENT_INPUTS,
    SOI_SPLITS,
    SOI_YAML_DIR,
    build_input_arrays,
    check_retirement_conservation,
    county_fips_codes,
    cps_other_assistance,
    household_chunk,
    input_diagnostics,
    retirement_components,
    social_security_components,
    soi_shares,
    soi_values_from_yaml,
    tanf_reporters,
)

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


def build(pp, hh, takeup="reported"):
    return build_input_arrays(
        pp, hh, shares_2024(), takeup=takeup, wic_child_age_limit=WIC_CHILD_AGE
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


def test_full_takeup_writes_no_takeup_or_receipt_inputs():
    pp, hh = synthetic_year()
    a = build_input_arrays(pp, hh, shares_2024(), takeup="full")
    assert not [k for k in a if k.startswith(("takes_up_", "receives_"))]


def test_reported_takeup_needs_pe_wic_child_age_limit():
    pp, hh = synthetic_year()
    with pytest.raises(ValueError, match="WIC child age"):
        build_input_arrays(pp, hh, shares_2024(), takeup="reported")
    with pytest.raises(ValueError, match="WIC child age"):
        build_input_arrays(
            pp, hh, shares_2024(), takeup="reported", wic_child_age_limit=0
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


def test_retirement_conservation_fails_fast():
    pp, hh = synthetic_year()
    pp.loc[0, "DBTN_VAL"] = 7_500  # DST_VAL1 + DST_VAL2 is 7,000
    with pytest.raises(ValueError, match="PNSN_VAL \\+ ANN_VAL \\+ DBTN_VAL"):
        build(pp, hh)
    with pytest.raises(ValueError, match="P_SEQ 1"):
        build_input_arrays(pp, hh, shares_2024(), takeup="full")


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
