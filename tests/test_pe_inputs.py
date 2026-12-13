"""Check the PolicyEngine inputs on synthetic CPS households."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from test_no_policy_literals import CODE_NUMBER
from test_povcalc import _make_person

from povcalc import pe_inputs as pe
from povcalc.asec import PERSON_INCOME_COLUMNS

POLICY = {
    "aged": 57,
    "retirement_age": 56,
    "wic_child_age": 4,
    "shares": {"interest": 0.8, "dividends": 0.7, "capital_gains": 0.6},
    "grants_off": {"person_grant": "person", "unit_grant": "spm_unit"},
}
LINKS = {
    "household": [8, 8, 8, 8, 8, 8, 2, 2, 2, 6, 6, 6],
    "family": [801, 801, 801, 802, 803, 803, 201, 202, 202, 601, 601, 601],
    "marital_unit": [7, 7, 8, 9, 10, 11, 1, 2, 3, 4, 5, 6],
    "tax_unit": [9, 9, 9, 9, 7, 7, 2, 4, 4, 5, 5, 5],
    "spm_unit": [10, 10, 10, 10, 6, 6, 3, 3, 3, 8, 8, 8],
}
AGES = [56, 57, 0, 20, 30, 4, 38, 40, 2, 55, 56, 32]
DIRECT = """employment_income self_employment_income farm_operations_income
rental_income unemployment_compensation veterans_benefits survivor_benefits
financial_assistance educational_assistance child_support_received""".split()
SPLITS = """taxable_interest_income tax_exempt_interest_income qualified_dividend_income
non_qualified_dividend_income long_term_capital_gains short_term_capital_gains""".split()
WITHDRAWALS = """taxable_401k_distributions taxable_403b_distributions tax_exempt_ira_distributions
taxable_ira_distributions keogh_distributions taxable_sep_distributions""".split()
SS = """social_security_retirement social_security_disability social_security_survivors
social_security_dependents""".split()
OTHER = "alimony_income strike_benefits miscellaneous_income".split()
BENEFITS = """taxable_public_pension_income taxable_private_pension_income
military_retirement_pay general_assistance workers_compensation disability_benefits""".split()
INCOMES = DIRECT + SPLITS + WITHDRAWALS + SS + OTHER + BENEFITS
EXPENSES = """health_insurance_premiums_without_medicare_part_b
other_medical_expenses over_the_counter_health_expenses child_support_expense""".split()
CASH = "snap_reported_unit_cash_assistance"
CARE = "spm_unit_pre_subsidy_childcare_expenses"
FLAGS = {
    "is_female": [0, 4],
    "is_household_head": [0, 6, 9],
    "is_tax_unit_head": [0, 4, 6, 7, 9],
    "is_tax_unit_spouse": [1, 5, 8, 10],
    "is_tax_unit_dependent": [2, 3],
    "is_full_time_college_student": [3],
    "is_disabled": [0, 2, 3, 4, 5, 6, 8],
    "is_pregnant": [4],
    "is_snap_abawd_discretionary_exempt": [0, 1, 2, 3],
    "is_snap_employment_training_or_work_incentive_student": [0, 1, 2, 3],
    "takes_up_ssi_if_eligible": [0, 1],
    "is_ssi_aged_blind_disabled": [0, 1],
    "meets_ssi_disability_criteria": [0],
    "ssi_section_1619a_continuing_recipient": [0],
    "medicaid_enrolled": [2],
    "takes_up_ak_permanent_fund_dividend_if_eligible": [],
    "receives_ssi": [0, 1],
    "takes_up_wic_if_eligible": [0, 2, 4],
    "receives_wic": [0, 2, 4],
}
UNIT_FLAGS = {
    "receives_snap": [0],
    "takes_up_snap_if_eligible": [0],
    "takes_up_tanf_if_eligible": [0, 2],
    "receives_tanf": [0, 2],
    "takes_up_school_meals_if_eligible": [2],
    "receives_housing_assistance": [1],
}


@pytest.fixture
def cps():
    seq = [1, 2, 3, 4, 5, 6] + [1, 2, 3] * 2
    rows = [
        _make_person(
            ph_seq=h, pf_seq=f % 100, p_seq=n, age=a, famrel=0, spm_id=s
        )
        for h, f, n, a, s in zip(
            LINKS["household"], LINKS["family"], seq, AGES, LINKS["spm_unit"]
        )
    ]
    p = pd.DataFrame(rows).reindex(columns=pe.CPS_PERSON_COLUMNS, fill_value=0)
    p["A_LINENO"] = [4, 2, 6, 8, 9, 10, 1, 2, 3, 1, 2, 3]
    p["TAX_ID"] = LINKS["tax_unit"]
    p.loc[:1, "A_SPOUSE"] = [2, 4]
    p.loc[2, ["PEPAR1", "PEPAR2", "CAID"]] = [4, 2, 1]
    p.loc[[0, 4], ["A_SEX", "WICYN"]] = [2, 1]
    p.loc[2:3, "DEP_STAT"] = [1, 2]
    p.loc[3:5, ["A_HSCOL", "A_FTPT"]] = [[2, 1], [2, 2], [1, 1]]
    p.loc[:1, ["HRSWK", "WKSWORK"]] = [[-1, -1], [23, 60]]
    p.loc[:3, "SPM_CHILDCAREXPNS"] = 456
    p.loc[0, "SPM_SNAPSUB"] = 100
    p.loc[[0, 5], "SPM_WICVAL"] = 120
    p.loc[4:5, "SPM_CAPHOUSESUB"] = 90
    p.loc[6:8, "SPM_SCHLUNCH"] = 70
    p.loc[[1, 4, 7], ["PAW_VAL", "PAW_TYP"]] = [[100, 1], [200, 2], [300, 3]]
    p.loc[[0, 1, 6, 7], "SSI_VAL"] = [220, 330, 440, 550]
    p.loc[6, "RESNSSI1"], p.loc[7, "RESNSSI2"] = 3, 4
    p.loc[10, "PAW_TYP"] = 1
    for i, suffix in zip(
        [2, 3, 4, 5, 6, 8], "DRS EAR EYE OUT PHY REM".split()
    ):
        p.loc[i, "PEDIS" + suffix] = 1
    h = pd.DataFrame(
        [(2, 12, 0, 321), (5, 3, 2, 100), (6, 36, 123, 450), (8, 6, 1, 899)],
        columns=["H_SEQ", "GESTFIPS", "GTCO", "HSUP_WGT"],
    )
    return p.set_axis(range(10, 22)), h


def test_units_and_people(cps):
    tables = pe.build_tables(*cps, POLICY)
    p, h = tables["person"], tables["household"]
    assert set(tables) == {"person", *LINKS}
    for key, ids in LINKS.items():
        assert p[f"person_{key}_id"].tolist() == ids
        assert tables[key][f"{key}_id"].tolist() == list(dict.fromkeys(ids))
    ids = [804, 802, 806, 808, 809, 810, 201, 202, 203, 601, 602, 603]
    assert p.person_id.tolist() == ids
    assert p.parent_1_id.tolist() == [0, 0, 804] + [0] * 9
    assert p.parent_2_id.tolist() == [0, 0, 802] + [0] * 9
    assert p.age.tolist() == AGES
    assert p.weekly_hours_worked_before_lsr.tolist() == [0, 23] + [0] * 10
    assert p.weeks_worked.tolist() == [0, 52] + [0] * 10
    assert h.state_fips.tolist() == [6, 12, 36]
    assert h.county_fips.tolist() == ["06001", "", "36123"]
    assert h.household_weight.tolist() == [8.99, 3.21, 4.5]


def test_schema_and_receipt(cps):
    tables = pe.build_tables(*cps, POLICY)

    def schema(entity, ints=(), floats=(), text=None, flags=None):
        table = tables[entity]
        kinds = {f"{entity}_id": "i"}
        kinds.update(dict.fromkeys(ints, "i"))
        kinds.update(dict.fromkeys(floats, "f"))
        for name, rows in (flags or {}).items():
            kinds[name] = "b"
            assert np.flatnonzero(table[name]).tolist() == rows, name
        if text:
            assert all(isinstance(x, str) for x in table[text])
        assert {
            k: v.dtype.kind for k, v in table.items() if k != text
        } == kinds

    for key in ("family", "marital_unit", "tax_unit"):
        schema(key)
    schema("household", ["state_fips"], ["household_weight"], "county_fips")
    unit_money = [CARE, CASH, "unit_grant"]
    schema(
        "spm_unit", [], unit_money, "school_meal_breakfast_tier", UNIT_FLAGS
    )
    ints = [f"person_{key}_id" for key in LINKS]
    ints += ["weeks_worked", "parent_1_id", "parent_2_id"]
    floats = INCOMES + EXPENSES + ["mn_msa_person", "person_grant"]
    floats += ["age", "weekly_hours_worked_before_lsr"]
    schema("person", ints, floats, "school_meal_child_breakfast_tier", FLAGS)
    person, unit = tables["person"], tables["spm_unit"]
    assert person[["person_grant", "mn_msa_person"]].eq(0).all().all()
    assert unit.unit_grant.eq(0).all()
    assert person.school_meal_child_breakfast_tier.eq("PAID").all()
    assert unit.school_meal_breakfast_tier.eq("PAID").all()
    assert unit[CARE].tolist() == [456, 0, 0, 0]
    assert unit[CASH].tolist() == [0, 0, 990, 0]
    assert person.general_assistance.tolist() == [0] * 4 + [200] + [0] * 7


def test_income_and_expenses(cps):
    p, h = cps
    cols = "WSAL SEMP FRSE RNT UC VET SRVS FIN ED CSP".split()
    amounts = [111, -22, -33, -44, 55, 66, 77, 88, 99, 12]
    p[[f"{col}_VAL" for col in cols]] = amounts
    p[["INT_VAL", "TRDINT_VAL", "DIV_VAL", "CAP_VAL"]] = [250, 100, 200, -300]
    p[["PHIP_VAL", "PMED_VAL", "POTC_VAL", "CHSP_VAL"]] = [80, 70, 60, 50]
    p[["PEMCPREM", "DST_VAL1_YNG", "DST_VAL2_YNG"]] = [30, 20, 10]
    p[["WC_VAL", "DIS_VAL1", "DIS_VAL2", "DSAB_VAL"]] = [90, 20, 40, 60]
    p.loc[10:12, ["DIS_SC1", "DIS_SC2"]] = [[1, 2], [2, 1], [1, 1]]
    p["OI_VAL"] = 123
    p.loc[10:12, "OI_OFF"] = [20, 12, 99]
    tables = pe.build_tables(p, h, POLICY)
    pe.check_income_conserved(p, tables)
    out = tables["person"]
    assert out[DIRECT].iloc[0].tolist() == amounts
    assert out[EXPENSES].iloc[0].tolist() == [80, 70, 60, 50]
    assert out[SPLITS].iloc[0].tolist() == [80, 20, 140, 60, -180, -120]
    assert out.workers_compensation.tolist()[:4] == [110, 130, 150, 90]
    assert out.disability_benefits.tolist()[:4] == [40, 20, 0, 60]
    np.testing.assert_array_equal(out[OTHER].iloc[:3], np.eye(3) * 123)


def test_pensions_and_withdrawals(cps):
    p, h = cps
    p["PEN_SC1"] = p["DST_SC1"] = range(1, 13)
    p[["PEN_VAL1", "DST_VAL1", "ANN_VAL"]] = [100, 10, 5]
    p.loc[10:12, ["PEN_SC2", "DST_SC2", "PEN_VAL2", "DST_VAL2"]] = [
        [3, 1, 20, 2],
        [6, 4, 20, 2],
        [8, 7, 20, 2],
    ]
    p["PNSN_VAL"] = p.PEN_VAL1 + p.PEN_VAL2
    p["DBTN_VAL"] = p.DST_VAL1 + p.DST_VAL2
    tables = pe.build_tables(p, h, POLICY)
    pe.check_income_conserved(p, tables)
    out = tables["person"]
    private = [105, 105, 27, 5, 5, 5, 15] + [115] * 5
    public = [20, 0, 100, 100, 100, 0, 100] + [0] * 5
    assert out.taxable_private_pension_income.tolist() == private
    assert out.taxable_public_pension_income.tolist() == public
    military = [0, 20, 0, 0, 0, 100] + [0] * 6
    assert out.military_retirement_pay.tolist() == military
    expected = np.eye(12, 6) * 10
    expected[0, 0] += 2
    expected[1, 3] += 2
    np.testing.assert_array_equal(out[WITHDRAWALS], expected)


def test_social_security(cps):
    p, h = cps
    p["SS_VAL"] = 123
    p["RESNSS1"] = [1, 2, 3, 4, 5, 6, 7, 9, 0, 0, 9, 0]
    p["RESNSS2"] = [2, 1, 0, 0, 0, 0, 0, 5, 1, 9, 0, 0]
    out = pe.build_tables(p, h, POLICY)["person"]
    codes = [0, 1, 2, 3, 2, 3, 3, 2, 0, 1, 0, 1]
    np.testing.assert_array_equal(out[SS], np.eye(4)[codes] * 123)


def test_conservation(cps):
    p, h = cps
    rng = np.random.default_rng(84)
    cols = list(PERSON_INCOME_COLUMNS) + "CAP_VAL TRDINT_VAL".split()
    cols += "PEN_VAL1 PEN_VAL2 DST_VAL1 DST_VAL2 DIS_VAL1 DIS_VAL2".split()
    p[cols] = rng.integers(100, 100000, (len(p), len(cols)))
    p["PNSN_VAL"] = p.PEN_VAL1 + p.PEN_VAL2
    p["DBTN_VAL"] = p.DST_VAL1 + p.DST_VAL2
    p["DSAB_VAL"] = p.DIS_VAL1 + p.DIS_VAL2
    p["INT_VAL"] += p.TRDINT_VAL
    p["PAW_TYP"] = [1, 2, 3] * 4
    p["DST_SC1"] = p["PEN_SC1"] = p["RESNSS1"] = range(1, 13)
    p["OI_OFF"] = [20, 12, 0] * 4
    tables = pe.build_tables(p, h, POLICY)
    pe.check_income_conserved(p, tables)
    for key, cols in [("person", INCOMES), ("spm_unit", [CASH])]:
        table = tables[key]
        for name in cols:
            for altered in (
                table.drop(columns=name),
                table.assign(**{name: table[name] * 2}),
                table.rename(columns={name: "farm_income"}),
            ):
                with pytest.raises(ValueError, match="PH_SEQ.*P_SEQ"):
                    pe.check_income_conserved(p, {**tables, key: altered})


def test_tolerance_and_diagnostics(cps):
    p, h = cps
    p["WSAL_VAL"] = 9876543
    tables = pe.build_tables(p, h, POLICY)
    income = tables["person"]
    income.loc[0, "employment_income"] += 1
    pe.check_income_conserved(p, tables)
    income.loc[[0, 1], "employment_income"] += [2, -3]
    with pytest.raises(ValueError) as exc:
        pe.check_income_conserved(p, tables)
    assert (
        str(exc.value) == "Income mismatch (PH_SEQ, P_SEQ): [(8, 1), (8, 2)]"
    )


def test_required_columns_and_assistance(cps):
    p, h = cps
    assert "SPM_BBSUBVAL" not in pe.CPS_PERSON_COLUMNS
    assert set(h) == set(pe.CPS_HOUSEHOLD_COLUMNS)
    for frame in cps:
        for col in list(frame):
            values = frame.pop(col)
            with pytest.raises(ValueError, match=col):
                pe.build_tables(p, h, POLICY)
            frame[col] = values
    p.loc[11, "PAW_TYP"] = 9
    with pytest.raises(ValueError, match="PAW_TYP"):
        pe.build_tables(p, h, POLICY)


def test_no_decimal_shares():
    source = Path(pe.__file__).read_text()
    for match in CODE_NUMBER.finditer(source):
        if "." in match["number"] or match["exponent"]:
            assert match.group() in ("0.0", "1.0")
