"""Check the PolicyEngine inputs on synthetic CPS households."""

import json
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest
from test_no_policy_literals import CODE_NUMBER
from test_povcalc import _make_person

from povcalc import pe_inputs as pe
from povcalc.asec import PERSON_INCOME_COLUMNS
from scripts.build_taxsim_overlays import build_taxsim_inputs

POLICY = {
    "aged": 57,
    "retirement_age": 56,
    "dependent_age": 19,
    "student_age": 24,
    "ssi_student_age": 21,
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
rental_income estate_income unemployment_compensation veterans_benefits
survivor_benefits financial_assistance educational_assistance
child_support_received""".split()
SPLITS = """taxable_interest_income tax_exempt_interest_income qualified_dividend_income
non_qualified_dividend_income long_term_capital_gains short_term_capital_gains""".split()
WITHDRAWALS = """taxable_401k_distributions taxable_403b_distributions tax_exempt_ira_distributions
taxable_ira_distributions keogh_distributions taxable_sep_distributions""".split()
SS = """social_security_retirement social_security_disability social_security_survivors
social_security_dependents""".split()
OTHER = "alimony_income strike_benefits".split()
BENEFITS = """taxable_public_pension_income taxable_private_pension_income
tax_exempt_private_pension_income military_retirement_pay_survivors
military_retirement_pay general_assistance workers_compensation
disability_benefits pfml_benefits""".split()
INCOMES = DIRECT + SPLITS + WITHDRAWALS + SS + OTHER + BENEFITS
COMPONENTS = [
    "interest_income",
    "passive_estate_income",
    "snap_rental_income",
    "school_meal_net_rental_income",
    "tax_exempt_disability_benefits",
    "disability_benefits_before_minimum_retirement_age",
]
EXPENSES = """health_insurance_premiums_without_medicare_part_b
other_medical_expenses over_the_counter_health_expenses child_support_expense""".split()
CASH = "snap_reported_unit_cash_assistance"
CARE = "spm_unit_pre_subsidy_childcare_expenses"
SSI_STUDENT = "is_ssi_blind_or_disabled_working_student_exclusion_eligible"
SUBSIDY = "child_care_subsidies"
LUNCH = ["HHOTLUN", "HFLUNCH", "HFLUNNO", "HESEBT_YN", "HFOODSP"]
FLAGS = {
    "is_female": [0, 4],
    "is_household_head": [0, 6, 9],
    "is_tax_unit_head": [0, 4, 6, 7, 9],
    "is_tax_unit_spouse": [1, 5, 8, 10],
    "is_tax_unit_dependent": [2, 3],
    "is_parent_of_filer_or_spouse": [],
    "is_grandparent_of_filer_or_spouse": [],
    "is_full_time_college_student": [3],
    "is_full_time_student": [3],
    "is_permanently_and_totally_disabled": [],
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
    h[LUNCH] = [[1, 1, 1, 2, 2], [0] * 5, [0] * 5, [2, 0, 0, 2, 1]]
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
    unit_money = [CARE, CASH, SUBSIDY, "unit_grant"]
    schema(
        "spm_unit", [], unit_money, "school_meal_breakfast_tier", UNIT_FLAGS
    )
    ints = [f"person_{key}_id" for key in LINKS]
    ints += ["weeks_worked", "parent_1_id", "parent_2_id"]
    floats = (
        INCOMES + COMPONENTS + EXPENSES + ["mn_msa_person", "person_grant"]
    )
    floats += ["age", "weekly_hours_worked_before_lsr", SSI_STUDENT]
    schema("person", ints, floats, "school_meal_child_breakfast_tier", FLAGS)
    person, unit = tables["person"], tables["spm_unit"]
    assert person[["person_grant", "mn_msa_person"]].eq(0).all().all()
    assert unit.unit_grant.eq(0).all()
    assert person.school_meal_child_breakfast_tier.eq("PAID").all()
    assert unit.school_meal_breakfast_tier.eq("PAID").all()
    assert unit[CARE].tolist() == [456, 0, 0, 0]
    # What parents report paying is already net of subsidies.
    assert unit[SUBSIDY].eq(0).all()
    benefit = pe.build_tables(*cps, POLICY, mode="benefit")["spm_unit"]
    assert set(unit) - set(benefit) == {SUBSIDY}
    assert unit[CASH].tolist() == [0, 0, 990, 0]
    assert person.general_assistance.tolist() == [0] * 4 + [200] + [0] * 7


@pytest.mark.parametrize(
    "school, load, expected",
    [
        (0, 0, [False, True, True, True]),
        (1, 1, [False, False, False, True]),
        (2, 1, [False, False, False, True]),
        (1, 2, [False, False, False, True]),
        (2, 2, [False, False, False, True]),
    ],
)
def test_disabled_dependents(cps, school, load, expected):
    p, h = cps
    p["A_AGE"] = [18, 19, 23, 24] * 3
    p["DEP_STAT"] = [1] * 4 + [2] * 4 + [0] * 4
    p[["A_HSCOL", "A_FTPT"]] = [school, load]
    p[["RSNNOTW", "SS_VAL", "SSI_VAL"]] = 0
    assert not pe.build_tables(p, h, POLICY)[
        "person"
    ].is_permanently_and_totally_disabled.any()
    p["RSNNOTW"] = 1
    out = pe.build_tables(p, h, POLICY)["person"]
    disabled = out.is_permanently_and_totally_disabled.tolist()
    assert disabled == expected * 2 + [False] * 4
    college = school == 2 and load == 1
    assert out.is_full_time_college_student.eq(college).all()
    students = [1, 2, 5, 6] if (school, load) == (1, 1) else []
    if college:
        students = list(range(len(p)))
    assert np.flatnonzero(out.is_full_time_student).tolist() == students


def test_school_age_imputation(cps):
    p, h = cps
    p["A_AGE"] = [4, 5, 17, 18] * 3
    p["A_FTPT"] = 0
    out = pe.build_tables(p, h, POLICY)["person"]
    assert out.is_full_time_student.tolist() == [False, True, True, False] * 3


def test_ssi_student_exclusion(cps):
    p, h = cps
    p["A_AGE"] = [17, 18, 18, 19, 20, 21, 18, 18, 18, 18, 18, 18]
    p["DEP_STAT"] = [0, 0, 1, 1] + [0] * 8
    p["A_HSCOL"] = [0, 1, 1, 1, 1, 1, 1, 1, 2, 1, 2, 0]
    p["A_FTPT"] = [0, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 0]
    # Rows 6 and 7 report SSI for a child. Row 6 also reports poor vision.
    p["SSI_VAL"] = 100
    p.loc[p.index[6], "PEDISEYE"] = 1
    out = pe.build_tables(p, h, POLICY)["person"]
    assert np.flatnonzero(out[SSI_STUDENT]).tolist() == [0, 1, 2, 3, 4, 8]
    assert np.flatnonzero(out.is_full_time_student).tolist() == [0, 3, 8]


def test_disability_evidence_for_adult_dependents(cps):
    p, h = cps
    p = p.reset_index(drop=True)
    p.loc[:5, "DEP_STAT"] = 1
    p.loc[:5, "A_AGE"] = [30, 30, 30, 30, 67, 21]
    p.loc[
        :5, ["A_HSCOL", "A_FTPT", "SS_VAL", "SSI_VAL", "RSNNOTW", "RESNSSI2"]
    ] = 0
    p.loc[0, ["SSI_VAL", "RESNSSI1"]] = [500, 1]
    p.loc[1, ["SS_VAL", "RESNSS2"]] = [500, 2]
    p.loc[2, "RSNNOTW"] = 1
    p.loc[3, "WSAL_VAL"] = 20000
    p.loc[4, ["SSI_VAL", "RESNSSI1", "RSNNOTW"]] = [500, 5, 2]
    p.loc[5, ["A_HSCOL", "A_FTPT"]] = [2, 1]
    out = pe.build_tables(p, h, POLICY)["person"]
    assert out.is_tax_unit_dependent.iloc[:6].all()
    assert (
        out.is_permanently_and_totally_disabled.iloc[:6].tolist()
        == [True] * 3 + [False] * 3
    )


def test_dependent_ancestors(cps):
    p, h = cps
    p = p[p.PH_SEQ.isin([8, 2])].copy()
    # The spouse's parent files separately. Only the grandparent is on
    # the couple's return, along with the first filer's parent.
    p[["PEPAR1", "PEPAR2"]] = 0
    p.loc[10, "PEPAR1"] = 6
    p.loc[11, "PEPAR2"] = 9
    p.loc[14, "PEPAR1"] = 8
    p.loc[12:13, "A_AGE"] = [55, 80]
    # The same line in another household must not supply a grandparent.
    p.loc[16, ["A_LINENO", "PEPAR2"]] = [9, 6]
    p.loc[17, "A_LINENO"] = 6
    tables = pe.build_tables(p, h, POLICY)
    pe.check_income_conserved(p, tables, POLICY)
    person = tables["person"]
    for relation, row in (("parent", 2), ("grandparent", 3)):
        name = f"is_{relation}_of_filer_or_spouse"
        assert np.flatnonzero(person[name]).tolist() == [row]
        altered = person.assign(**{name: False})
        with pytest.raises(pe.IncomeMismatch):
            pe.check_income_conserved(p, dict(tables, person=altered), POLICY)
    sent = build_taxsim_inputs(p.assign(GESTFIPS=39), 2025)
    assert sent.loc[0, ["depx", "age1", "age2"]].tolist() == [2, 55, 80]


def test_disabled_parent_eitc_inputs(cps):
    p, h = cps
    p = p.iloc[:2].copy()
    p["A_LINENO"] = [1, 2]
    p[["A_SPOUSE", "PAW_TYP", "PAW_VAL", "SSI_VAL"]] = 0
    h["GESTFIPS"] = 39
    p["A_AGE"], p["DEP_STAT"] = [30, 55], [0, 1]
    p["PEPAR1"], p["WSAL_VAL"] = [2, 0], [20_000, 0]
    p["PEDISPHY"] = [0, 1]
    person = pe.build_tables(p, h, POLICY)["person"]
    assert person.is_parent_of_filer_or_spouse.tolist() == [False, True]
    assert not person.is_grandparent_of_filer_or_spouse.any()
    assert not person.is_permanently_and_totally_disabled[1]
    sent = build_taxsim_inputs(p.assign(GESTFIPS=39), 2025)
    assert sent.loc[0, ["depx", "age1"]].tolist() == [1, 55]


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
    pe.check_income_conserved(p, tables, POLICY)
    out = tables["person"]
    assert out[DIRECT].iloc[0].tolist() == [
        111,
        -22,
        -33,
        -44,
        0,
        55,
        66,
        0,
        88,
        99,
        12,
    ]
    assert out.taxable_private_pension_income.eq(77).all()
    assert out[EXPENSES].iloc[0].tolist() == [80, 70, 60, 50]
    assert out[SPLITS].iloc[0].tolist() == [80, 20, 140, 60, -180, -120]
    assert out.workers_compensation.tolist()[:4] == [110, 130, 150, 90]
    assert out.disability_benefits.tolist()[:4] == [40, 20, 0, 60]
    np.testing.assert_array_equal(out[OTHER].iloc[:3], np.eye(3, 2) * 123)
    assert out.financial_assistance.tolist()[:3] == [88, 88, 88]
    assert out.pfml_benefits.tolist()[:3] == [0, 0, 123]


@pytest.mark.parametrize("slot, other", [(1, 2), (2, 1)])
def test_pensions_and_withdrawals(cps, slot, other):
    p, h = cps
    p[f"PEN_SC{slot}"] = p[f"DST_SC{slot}"] = [*range(1, 12), 0]
    p[[f"PEN_VAL{slot}", f"DST_VAL{slot}", "ANN_VAL"]] = [100, 10, 5]
    p[["SS_VAL", "RESNSS1"]] = [40, 1]
    fields = [
        f"{col}{other}" for col in ("PEN_SC", "DST_SC", "PEN_VAL", "DST_VAL")
    ]
    p.loc[10:12, fields] = [
        [3, 1, 20, 2],
        [6, 4, 20, 2],
        [8, 7, 20, 2],
    ]
    p["PNSN_VAL"] = p.PEN_VAL1 + p.PEN_VAL2
    p["DBTN_VAL"] = p.DST_VAL1 + p.DST_VAL2
    tables = pe.build_tables(p, h, POLICY)
    pe.check_income_conserved(p, tables, POLICY)
    out = tables["person"]
    private = [105, 105, 27, 5, 5, 5, 15, 105] + [5] * 4
    public = [20, 0, 100, 100, 100] + [0] * 7
    exempt = [0] * 7 + [10] + [110] * 4
    assert out.taxable_private_pension_income.tolist() == private
    assert out.taxable_public_pension_income.tolist() == public
    assert out.tax_exempt_private_pension_income.tolist() == exempt
    retirement = [40] * 6 + [140] + [40] * 5
    assert out.social_security_retirement.tolist() == retirement
    military = [0, 20, 0, 0, 0, 100] + [0] * 6
    assert out.military_retirement_pay.tolist() == military
    expected = np.eye(12, 6) * 10
    expected[0, 0] += 2
    expected[1, 3] += 2
    np.testing.assert_array_equal(out[WITHDRAWALS], expected)


@pytest.mark.parametrize("slot, other", [(1, 2), (2, 1)])
@pytest.mark.parametrize("rent, snap", [(30, 30), (-30, 0)])
def test_survivor_benefits(cps, slot, other, rent, snap):
    p, h = cps
    p[f"SUR_SC{slot}"] = range(12)
    p[[f"SUR_VAL{slot}", "SRVS_VAL"]] = [100, 125]
    p[[f"SUR_SC{other}", f"SUR_VAL{other}"]] = [8, 20]
    p[["RNT_VAL", "SS_VAL", "RESNSS1"]] = [rent, 40, 3]
    tables = pe.build_tables(p, h, POLICY, mode="tax")
    pe.check_income_conserved(p, tables, POLICY, mode="tax")
    out = tables["person"]
    for name, base, codes in (
        ("taxable_private_pension_income", 5, [1, 9, 10]),
        ("taxable_public_pension_income", 0, [2, 4]),
        ("military_retirement_pay_survivors", 0, [3]),
        ("social_security_survivors", 40, [5]),
        ("estate_income", 20, [8]),
        ("passive_estate_income", 20, [8]),
        ("rental_income", rent, []),
        ("snap_rental_income", snap, []),
        ("school_meal_net_rental_income", snap, []),
        ("survivor_benefits", 0, [0, 6, 7, 11]),
    ):
        expected = base + 100 * np.isin(range(12), codes)
        np.testing.assert_array_equal(out[name], expected, err_msg=name)
    btables = pe.build_tables(p, h, POLICY, mode="benefit")
    pe.check_income_conserved(p, btables, POLICY, mode="benefit")
    bout = btables["person"]
    assert bout.estate_income.eq(0).all()
    assert bout.passive_estate_income.eq(0).all()
    for name in ("survivor_benefits", "taxable_private_pension_income"):
        np.testing.assert_array_equal(bout[name], out[name])
    expected_pen = 20 + 100 * (np.arange(12) == 8)
    np.testing.assert_array_equal(
        bout.tax_exempt_private_pension_income, expected_pen
    )


@pytest.mark.parametrize("offset", [-1, 0, 1])
@pytest.mark.parametrize("slot, other", [(1, 2), (2, 1)])
def test_disability_benefits(cps, offset, slot, other):
    p, h = cps
    codes = np.arange(12)
    p["A_AGE"] = POLICY["retirement_age"] + offset
    p[f"DIS_SC{slot}"] = codes
    p[[f"DIS_VAL{slot}", "DSAB_VAL"]] = [100, 125]
    p[[f"DIS_SC{other}", f"DIS_VAL{other}"]] = [2, 20]
    p[["WC_VAL", "SS_VAL", "RESNSS1"]] = [30, 40, 2]
    tables = pe.build_tables(p, h, POLICY)
    pe.check_income_conserved(p, tables, POLICY)
    out = tables["person"]
    assert (out.workers_compensation == 30 + 100 * (codes == 1)).all()
    assert (out.social_security_disability == 40 + 100 * (codes == 6)).all()
    benefits = 125 - 100 * np.isin(codes, [1, 6])
    exempt = 5 + 100 * np.isin(codes, [0, 7, 8, 11])
    earned = 20 + 100 * np.isin(codes, [2, 3, 5]) if offset < 0 else 0
    assert (out.disability_benefits == benefits).all()
    assert (out.tax_exempt_disability_benefits == exempt).all()
    assert (
        out.disability_benefits_before_minimum_retirement_age == earned
    ).all()


def test_social_security(cps):
    p, h = cps
    p["SS_VAL"] = 123
    p["RESNSS1"] = [1, 2, 3, 4, 5, 6, 7, 9, 0, 0, 9, 0]
    p["RESNSS2"] = [2, 1, 0, 0, 0, 0, 0, 5, 1, 9, 0, 0]
    out = pe.build_tables(p, h, POLICY)["person"]
    codes = [0, 1, 2, 3, 2, 3, 4, 2, 0, 1, 0, 1]
    fields = SS + ["pfml_benefits"]
    np.testing.assert_array_equal(out[fields], np.eye(5)[codes] * 123)


def test_social_security_only_for_children(cps):
    p, h = cps
    p["RESNSS1"] = [7, 0, 7, 0, 7, 1, 7, 8, 2, 3, 4, 6]
    p["RESNSS2"] = [0, 7, 7, 0, 1, 7, 8, 7, 7, 7, 7, 7]
    p[["SS_VAL", "FIN_VAL", "OI_VAL", "OI_OFF"]] = [100, 20, 10, 19]
    tables = pe.build_tables(p, h, POLICY, mode="tax")
    pe.check_income_conserved(p, tables, POLICY, mode="tax")
    out = tables["person"]
    assert out.financial_assistance.eq(20).all()
    assert out.pfml_benefits.tolist() == [110] * 3 + [10] * 9
    assert out[SS].sum(axis=1).tolist() == [0] * 3 + [100] * 9
    btables = pe.build_tables(p, h, POLICY, mode="benefit")
    pe.check_income_conserved(p, btables, POLICY, mode="benefit")
    bout = btables["person"]
    assert bout.financial_assistance.eq(20).all()
    assert bout.pfml_benefits.eq(0).all()
    assert "miscellaneous_income" not in bout
    assert bout.tax_exempt_private_pension_income.eq(10).all()
    assert bout[SS].sum(axis=1).eq(100).all()
    assert bout.social_security_dependents.tolist()[:3] == [100] * 3


@pytest.mark.parametrize("start", [0, 12])
def test_other_income(cps, start):
    p, h = cps
    codes = np.arange(len(p)) + start
    p["OI_OFF"] = codes
    p[["OI_VAL", "FIN_VAL", "PAW_TYP", "PAW_VAL"]] = [100, 30, 2, 40]
    p[["TRDINT_VAL", "INT_VAL", "DIV_VAL"]] = [50, 60, 70]
    p["RNT_VAL"] = np.where(np.isin(codes, [7, 8, 12]), -100, 20)
    tables = pe.build_tables(p, h, POLICY, mode="tax")
    pe.check_income_conserved(p, tables, POLICY, mode="tax")
    out = tables["person"]
    assert "miscellaneous_income" not in out
    assert (out.alimony_income == 100 * (codes == 20)).all()
    assert (out.strike_benefits == 100 * (codes == 12)).all()
    assert (out.tax_exempt_private_pension_income == 100 * (codes == 2)).all()
    assert (out.estate_income == 100 * (codes == 8)).all()
    assert (out.passive_estate_income == 100 * (codes == 8)).all()
    rent = p.RNT_VAL.to_numpy()
    oi_rent = 100 * (codes == 7)
    assert (out.rental_income == rent + oi_rent).all()
    for name in ("snap_rental_income", "school_meal_net_rental_income"):
        assert (out[name] == rent.clip(min=0) + oi_rent).all()
    assert (out.interest_income == 50 + 100 * np.isin(codes, [5, 6])).all()
    assert out.taxable_interest_income.eq(40).all()
    assert out.tax_exempt_interest_income.eq(10).all()
    assert out.general_assistance.eq(40).all()
    remaining = ~np.isin(codes, [2, 5, 6, 7, 8, 12, 20])
    assert out.financial_assistance.eq(30).all()
    assert (out.pfml_benefits == 100 * remaining).all()

    btables = pe.build_tables(p, h, POLICY, mode="benefit")
    pe.check_income_conserved(p, btables, POLICY, mode="benefit")
    bout = btables["person"]
    assert "miscellaneous_income" not in bout
    assert (bout.interest_income == 50 + 100 * (codes == 5)).all()
    assert (bout.dividend_income == 70 + 100 * (codes == 6)).all()
    assert bout.estate_income.eq(0).all()
    assert bout.passive_estate_income.eq(0).all()
    assert bout.strike_benefits.eq(0).all()
    assert bout.pfml_benefits.eq(0).all()
    assert bout.financial_assistance.eq(30).all()
    assert bout.survivor_benefits.eq(0).all()
    b_pen = ~np.isin(codes, [5, 6, 7, 20])
    assert (bout.tax_exempt_private_pension_income == 100 * b_pen).all()


@pytest.mark.parametrize(
    "ages, answers, value, expected",
    [
        # Answers: usually ate lunch, got it free or reduced, how many did,
        # Summer EBT, SNAP. Expected: modeled, share, and what the overlay
        # keeps for 2024 and for 2025.
        ([35, 9, 7], (1, 1, 2, 2, 2), 900, (True, 1, 0, 0)),
        ([35, 9, 7], (1, 1, 1, 2, 2), 900, (True, 1 / 2, 0, 0)),
        ([35, 9, 7], (1, 2, 0, 2, 2), 170, (False, 0, 0, 0)),
        ([35, 9, 7], (2, 0, 0, 1, 2), 240, (False, 0, 240, 240)),
        ([35, 9, 7, 5], (1, 1, 2, 2, 2), 900, (True, 2 / 3, 0, 0)),
        # HFLUNNO can count an 18-year-old, whom the model leaves out.
        ([35, 9, 18], (1, 1, 2, 2, 2), 900, (True, 1, 0, 0)),
        ([35, 18], (1, 1, 1, 2, 2), 450, (True, 0, 0, 0)),
        # Census adds $120 a child to 2024 lunches. Its amount for 2025 isn't
        # recorded here, so nothing is kept.
        ([35, 9, 7], (1, 1, 2, 1, 2), 1140, (True, 1, 240, 0)),
        ([35, 9, 7], (1, 2, 0, 1, 2), 410, (False, 0, 240, 0)),
        # Children who ate no lunch count, from 5 through 18.
        ([35, 9, 18, 4], (1, 1, 1, 1, 2), 690, (True, 1, 240, 0)),
        # It adds nothing for households with SNAP.
        ([35, 9, 7], (1, 1, 2, 1, 1), 900, (True, 1, 0, 0)),
        # The kept part never exceeds the Census value.
        ([35, 9, 7], (1, 2, 0, 1, 2), 100, (False, 0, 100, 0)),
        ([35, 9, 7], (2, 0, 0, 2, 2), 0, (False, 0, 0, 0)),
        ([35, 9, 7], (1, 1, 2, 2, 2), 0, (False, 0, 0, 0)),
    ],
    ids="""both one full-price summer-ebt two-of-three capped only-18
    both-and-ebt full-price-and-ebt ebt-ages ebt-and-snap ebt-above-value
    neither other-unit""".split(),
)
def test_school_lunch(cps, ages, answers, value, expected):
    p, h = cps
    p = p.iloc[[0] * len(ages)].reset_index(drop=True)
    p["A_AGE"] = ages
    p["P_SEQ"] = p["A_LINENO"] = range(1, len(p) + 1)
    p["A_SPOUSE"] = 0
    p["SPM_SCHLUNCH"] = value
    h.loc[h.H_SEQ == 8, LUNCH] = answers
    for year, kept in zip((2024, 2025), expected[2:]):
        lunch = pe.school_lunch(p, h, year)
        assert lunch.index.tolist() == [10]
        assert lunch.modeled[10] == expected[0]
        assert lunch.share[10] == pytest.approx(expected[1])
        assert lunch.kept[10] == kept
    takes_up = "takes_up_school_meals_if_eligible"
    unit = pe.build_tables(p, h, POLICY, mode="benefit")["spm_unit"]
    assert unit[takes_up].tolist() == [expected[0]]


def test_summer_ebt_states_and_units(cps):
    """Each SPM unit keeps its own children's Summer EBT, in states Census
    counts as participating."""
    p, h = cps
    p["A_AGE"] = [35, 35, 9, 7, 35, 8, 35, 9, 7, 35, 35, 35]
    p["SPM_SCHLUNCH"] = 1000
    h[LUNCH] = (1, 1, 3, 1, 2)
    # Household 8 has SPM units 10 and 6; household 2 has unit 3.
    for state, kept in ((6, 240), (40, 240), (12, 0), (56, 0)):
        h.loc[h.H_SEQ == 2, "GESTFIPS"] = state
        lunch = pe.school_lunch(p, h, 2024)
        assert lunch.kept[[10, 6, 3]].tolist() == [240, 120, kept], state


def test_summer_ebt_amount_is_census_published_amount():
    """The benchmark script reads it from Census's 2024 poverty report."""
    path = Path(pe.__file__).parent / "data" / "admin_benchmarks_2024.json"
    lunch = json.loads(path.read_text())["rows"]["school_lunch"]
    amount = pe.SUMMER_EBT[2024]["per_child"]
    assert amount == lunch["summer_ebt_per_child_dollars"]


def test_school_lunch_share_covers_the_household(cps):
    """HFLUNNO counts children across the household's SPM units."""
    p, h = cps
    p["A_AGE"] = [35, 35, 9, 7, 35, 8, 35, 9, 7, 35, 35, 35]
    p["SPM_SCHLUNCH"] = 100
    h.loc[h.H_SEQ == 8, LUNCH] = [1, 1, 1, 2, 2]
    h.loc[h.H_SEQ == 2, LUNCH] = [1, 1, 2, 2, 2]
    lunch = pe.school_lunch(p, h, 2024)
    assert lunch.index.tolist() == [10, 6, 3, 8]
    assert lunch.modeled.tolist() == [True, True, True, False]
    assert lunch.share.tolist() == pytest.approx([1 / 3, 1 / 3, 1, 0])
    # Nobody in the last household ate a school lunch.
    assert lunch.kept.tolist() == [0, 0, 0, 100]


def test_conservation(cps):
    p, h = cps
    p = pd.concat(
        [p, p.assign(A_LINENO=p.A_LINENO + 10, P_SEQ=p.P_SEQ + 10)],
        ignore_index=True,
    )
    rng = np.random.default_rng(84)
    cols = list(PERSON_INCOME_COLUMNS) + "CAP_VAL TRDINT_VAL".split()
    totals = dict(
        PEN="PNSN_VAL", DST="DBTN_VAL", SUR="SRVS_VAL", DIS="DSAB_VAL"
    )
    cols += [f"{kind}_VAL{i}" for kind in totals for i in (1, 2)]
    p[cols] = rng.integers(100, 100000, (len(p), len(cols)))
    for kind, total in totals.items():
        p[total] = p[f"{kind}_VAL1"] + p[f"{kind}_VAL2"]
        p[f"{kind}_SC1"] = range(len(p))
        p[f"{kind}_SC2"] = range(len(p))[::-1]
    p["INT_VAL"] += p.TRDINT_VAL
    p["PAW_TYP"] = [1, 2, 3] * 8
    p["RESNSS1"] = p["OI_OFF"] = range(len(p))
    tables = pe.build_tables(p, h, POLICY)
    pe.check_income_conserved(p, tables, POLICY)
    for key, cols in [("person", INCOMES + COMPONENTS), ("spm_unit", [CASH])]:
        table = tables[key]
        for name in cols:
            for altered in (
                table.drop(columns=name),
                table.assign(**{name: table[name] * 2}),
                table.rename(columns={name: "farm_income"}),
            ):
                with pytest.raises(ValueError, match="PH_SEQ.*P_SEQ"):
                    pe.check_income_conserved(
                        p, {**tables, key: altered}, POLICY
                    )


def test_disability_component_mismatches(cps):
    p, h = cps
    p[["A_AGE", "DIS_SC1", "DIS_VAL1", "DSAB_VAL"]] = [40, 2, 100, 100]
    tables = pe.build_tables(p, h, POLICY)
    pe.check_income_conserved(p, tables, POLICY)
    person = tables["person"]
    for altered in (
        person.drop(
            columns="disability_benefits_before_minimum_retirement_age"
        ),
        person.assign(tax_exempt_disability_benefits=100),
    ):
        with pytest.raises(pe.IncomeMismatch):
            pe.check_income_conserved(p, dict(tables, person=altered), POLICY)


def test_strike_pay_mismatches(cps):
    p, h = cps
    p[["OI_OFF", "OI_VAL", "RNT_VAL"]] = [12, 100, -100]
    tables = pe.build_tables(p, h, POLICY)
    pe.check_income_conserved(p, tables, POLICY)
    person = tables["person"]
    for altered in (
        person.assign(strike_benefits=0, financial_assistance=100),
        person.assign(miscellaneous_income=100),
        person.assign(strike_benefits=0, rental_income=0),
    ):
        with pytest.raises(pe.IncomeMismatch):
            pe.check_income_conserved(p, dict(tables, person=altered), POLICY)


def test_investment_income_mismatches(cps):
    p, h = cps
    p.loc[10:12, ["OI_OFF", "OI_VAL"]] = [[5, 100], [6, 100], [7, 100]]
    p.loc[12:13, "RNT_VAL"] = -100
    p.loc[13:14, ["SUR_SC2", "SUR_VAL2", "SRVS_VAL"]] = [8, 100, 100]
    tables = pe.build_tables(p, h, POLICY)
    pe.check_income_conserved(p, tables, POLICY)
    person = tables["person"]
    for row, changes in (
        (0, dict(interest_income=0, financial_assistance=100)),
        (0, dict(interest_income=0, general_assistance=100)),
        (1, dict(interest_income=0, financial_assistance=100)),
        (1, dict(interest_income=0, general_assistance=100)),
        (2, dict(snap_rental_income=0)),
        (2, dict(school_meal_net_rental_income=0)),
        (3, dict(estate_income=0, survivor_benefits=100)),
        (3, dict(passive_estate_income=0)),
        (4, dict(estate_income=0, survivor_benefits=100)),
        (4, dict(general_assistance=0, financial_assistance=200)),
        (
            0,
            dict(
                financial_assistance=100,
                tax_exempt_private_pension_income=100,
            ),
        ),
        (0, dict(pfml_benefits=100, financial_assistance=-100)),
    ):
        altered = person.copy()
        altered.loc[row, list(changes)] = list(changes.values())
        with pytest.raises(pe.IncomeMismatch):
            pe.check_income_conserved(p, dict(tables, person=altered), POLICY)


def test_tolerance_and_diagnostics(cps):
    p, h = cps
    p["WSAL_VAL"] = 9876543
    tables = pe.build_tables(p, h, POLICY)
    income = tables["person"]
    income.loc[0, "employment_income"] += 1
    pe.check_income_conserved(p, tables, POLICY)
    income.loc[[0, 1], "employment_income"] += [2, -3]
    with pytest.raises(ValueError) as exc:
        pe.check_income_conserved(p, tables, POLICY)
    assert (
        str(exc.value) == "Income mismatch (PH_SEQ, P_SEQ): [(8, 1), (8, 2)]"
    )


def test_required_columns_and_assistance(cps):
    p, h = cps
    assert "SPM_BBSUBVAL" not in pe.CPS_PERSON_COLUMNS
    assert set(h) == {*pe.CPS_HOUSEHOLD_COLUMNS, *pe.CPS_LUNCH_COLUMNS}
    assert set(LUNCH) == set(pe.CPS_LUNCH_COLUMNS)
    for frame in cps:
        for col in list(frame):
            values = frame.pop(col)
            with pytest.raises(ValueError, match=col):
                pe.build_tables(p, h, POLICY, mode="benefit")
            if col in LUNCH:
                # The 2022 to 2024 surveys have no HESEBT_YN, and their years
                # get only the tax pass.
                pe.build_tables(p, h, POLICY, mode="tax")
            frame[col] = values
    p.loc[11, "PAW_TYP"] = 9
    with pytest.raises(ValueError, match="PAW_TYP"):
        pe.build_tables(p, h, POLICY)


@pytest.mark.parametrize(
    "year, as_of", [(2021, 2021), (2023, 2023), (2025, 2023)]
)
def test_irs_shares(year, as_of):
    totals = dict(zip(SPLITS, [8, 2, 7, 3, 6, 4]))

    def get_child(path):
        def at(date):
            if path.startswith("calibration.gov.irs.soi."):
                assert date == f"{as_of}-01-01"
                return totals[path.split(".")[-1]]
            assert date == f"{year}-01-01"
            return []

        return at

    system = Mock()
    system.parameters.get_child.side_effect = get_child
    assert pe.read_policy(system, year)["shares"] == POLICY["shares"]


def test_no_decimal_shares():
    source = Path(pe.__file__).read_text()
    for match in CODE_NUMBER.finditer(source):
        if "." in match["number"] or match["exponent"]:
            assert match.group() in ("0.0", "1.0")
