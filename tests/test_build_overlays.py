"""Build synthetic overlays and exercise each check without PolicyEngine US."""

import hashlib
import json
import os
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from test_pe_inputs import POLICY

from povcalc import pe_inputs as pe
from povcalc.engine import (
    TAX_OVERLAY_COLUMNS,
    TRANSFER_OVERLAY_COLUMNS,
    _align_and_sum_overlay,
)
from scripts import build_all_artifacts as artifacts
from scripts import build_policyengine_overlays as build
from scripts.build_all_artifacts import check_overlays


def homes(p, lunch=(1, 1, 9, 2, 2)):
    """Household records. By default every child got a free school lunch."""
    h = pd.DataFrame(
        dict(H_SEQ=p.PH_SEQ.unique(), GESTFIPS=6, GTCO=1, HSUP_WGT=100)
    )
    h[list(pe.CPS_LUNCH_COLUMNS)] = lunch
    return h


def overlay(p, results, year, **kwargs):
    return build.overlay_frames(p, homes(p), results, year, **kwargs)


@pytest.fixture
def sample():
    # One SPM unit includes two tax units. Its head is the second person.
    extra = list(range(20, 50))
    cols = [*pe.CPS_PERSON_COLUMNS, "FILESTAT", "MARSUPWT"]
    cols += build.TRANSFER_COLUMNS
    p = pd.DataFrame(0, index=range(6 + len(extra)), columns=cols)
    p["state_rebates_paid"] = 0.0
    p["PH_SEQ"] = [8, 8, 8, 2, 2, 5, *extra]
    p["P_SEQ"] = p["A_LINENO"] = p.groupby("PH_SEQ").cumcount() + 1
    p["TAX_ID"] = [11, 11, 9, 3, 3, 4, *extra]
    p["SPM_ID"] = p.PH_SEQ * 10
    p["A_AGE"], p["MARSUPWT"], p["FILESTAT"] = 35, 100, 6
    p.loc[0, "A_AGE"] = 9
    p.loc[0, "DEP_STAT"] = 1
    p.loc[1, ["SPM_HEAD", "MARSUPWT"]] = [1, 700]
    p.loc[1, ["FILESTAT", "WSAL_VAL"]] = [2, 3000]
    p.loc[2, ["A_AGE", "FILESTAT", "FRSE_VAL"]] = [2, 4, 500]
    p.loc[:2, ["SPM_NUMKIDS", "SPM_SNAPSUB"]] = [1, 80]
    p.loc[:2, ["SPM_WICVAL", "SPM_SCHLUNCH"]] = [40, 20]
    p.loc[:2, ["SPM_CAPHOUSESUB", "SPM_BBSUBVAL", "SPM_ENGVAL"]] = [21, 22, 23]
    p.loc[1:2, ["PAW_VAL", "PAW_TYP"]] = [[200, 3], [35, 2]]
    p.loc[1:2, ["OI_OFF", "OI_VAL"]] = [[5, 100], [6, 200]]
    p.loc[0, "SSI_VAL"] = 105
    p.loc[3, ["SSI_VAL", "RESNSSI2"]] = [45, 4]
    p.loc[5, "A_AGE"] = POLICY["aged"]
    p.loc[5:, ["SSI_VAL", "RNT_VAL"]] = [90, 20]
    p.loc[4, ["INT_VAL", "TRDINT_VAL"]] = [15, 4]
    tables = pe.build_tables(p, homes(p), POLICY)
    q = pd.DataFrame(
        dict(
            employment_income=p.WSAL_VAL,
            farm_operations_income=p.FRSE_VAL,
            interest_income=tables["person"].interest_income,
            rental_income=p.RNT_VAL,
            general_assistance=tables["person"].general_assistance,
        )
    )
    variables = dict(
        income=list(q),
        credits=["eitc", "refundable_ctc", "cdcc"],
        ssi=["ssi", "supplement"],
    )
    q["dependent_income_tax"] = q["self_employment_tax"] = q["wic"] = 0.0
    q["employee_social_security_tax"] = np.float32(0)
    q["employee_medicare_tax"] = np.float32(0)
    q.loc[1:2, "self_employment_tax"] = [1.256, 14]
    q.loc[2, "wic"] = 53
    q["ssi"] = p.SSI_VAL.where(p.RESNSSI2 == 0, 0)
    q["supplement"] = q.ssi.gt(0) * 5
    t = tables["tax_unit"].assign(
        income_tax_before_refundable_credits=0.0,
        income_tax=0.0,
        eitc=0,
        refundable_ctc=0,
        cdcc=0,
        state_income_tax=0,
        additional_medicare_tax=0,
        employee_state_payroll_tax=0,
        employee_payroll_tax=0.0,
        tax_unit_is_joint=False,
    )
    t.loc[0] = [11, 100.236, 40.236, 10, 20, 30, -6, 94, 5, 99, True]
    t["state_income_tax_before_one_time_rebates"] = t.state_income_tax
    s = pd.DataFrame(
        0,
        index=tables["spm_unit"].index,
        columns=["tanf", "snap", *build.MEALS],
    )
    s.loc[0] = [32, 85, 20, 4]
    s["spm_unit_id"] = tables["spm_unit"].spm_unit_id
    r = build.Results(dict(person=q, tax_unit=t, spm_unit=s), variables, [])
    frames = overlay(p, r, 2024)
    return p, tables, r, frames


def problems(sample, checks=None, h=None, year=2024):
    p, *rest = sample
    h = homes(p) if h is None else h
    checks = {} if checks is None else checks
    return build.check_year(p, h, year, *rest, POLICY, ["06001"], checks)


def test_rebates_follow_the_person_who_received_them(sample, tmp_path):
    p, _, results, _ = sample
    unit = results.entities["tax_unit"]
    unit.loc[0, "state_income_tax"] = -750
    unit.loc[0, "state_income_tax_before_one_time_rebates"] = 100
    path = tmp_path / "rebates.csv"
    amounts = p[build.KEYS].assign(state_rebates_paid=0)
    amounts.loc[1, "state_rebates_paid"] = 400
    amounts.iloc[::-1].to_csv(path, index=False)
    people = build.with_rebates(p.drop(columns="state_rebates_paid"), path)
    tax, _ = overlay(people, results, 2024)
    assert tax.sttax.tolist() == [0, -300] + [0] * (len(p) - 2)
    amounts.iloc[1:].to_csv(path, index=False)
    with pytest.raises(ValueError, match="rebates"):
        build.with_rebates(p.drop(columns="state_rebates_paid"), path)


def test_new_york_payment(sample, monkeypatch):
    p, _, _, _ = sample
    h = homes(p)
    h.loc[h.H_SEQ == 8, "GESTFIPS"] = 36
    monkeypatch.setattr(pe, "read_policy", lambda system, year: POLICY)

    def run(tables, year, variables, chunks):
        assert year == 2023 and variables == {"tax": ["ny_additional_ctc"]}
        assert len(tables["household"]) == 1
        return build.Results(
            {
                "tax_unit": tables["tax_unit"].assign(
                    ny_additional_ctc=[200, 0]
                )
            },
            variables,
            [],
        )

    monkeypatch.setattr(build, "run_year", run)
    for y in [2023, 2024, 2025]:
        amounts = build.ny_payment(p, h, y, None)
        assert amounts.sum() == amounts.iloc[1] == (200 if y == 2024 else 0)


def test_amounts_and_record(sample):
    p, _, r, (tax, transfer) = sample
    assert list(tax) == [*build.KEYS, *TAX_OVERLAY_COLUMNS]
    assert list(transfer) == [*build.KEYS, *TRANSFER_OVERLAY_COLUMNS]
    # Person 1 files the return that claims person 0.
    assert tax.iloc[:3, 2:].values.tolist() == [
        [0, 0, 0, 0, 0, 0],
        [100.24, 10, 20, 30, -6, 100.26],
        [0, 0, 0, 0, 0, 14],
    ]
    # Only reported general assistance carries over to the TANF column.
    assert r.entities["person"].interest_income[1:3].tolist() == [100, 200]
    assert r.entities["person"].general_assistance[1:3].tolist() == [0, 35]
    assert transfer.iloc[:4, 2:].values.tolist() == [
        [110, 32, 85, 21, 24, 23, 0, 22],
        [0] * 8,
        [0, 35, 0, 0, 0, 0, 53, 0],
        [45, 0, 0, 0, 0, 0, 0, 0],
    ]
    _, tr = overlay(p.drop(columns="SPM_BBSUBVAL"), r, 2025)
    assert not tr.broadband.any()
    assert overlay(p, r, 2023)[1] is None
    tax_only = build.Results(
        {k: v for k, v in r.entities.items() if k != "spm_unit"},
        {k: v for k, v in r.variables.items() if k != "ssi"},
        [],
    )
    with pytest.raises(ValueError, match="transfer_results is required"):
        overlay(p, tax_only, 2025)
    checks = {}
    assert problems(sample, checks) == []
    assert checks["joint"] == {"filing": 2, "mismatches": 0}
    assert checks["tax_units_across_spm_units"] == 0
    assert checks["state_payroll_tax_billions"] == 35 / 1e9
    snap = checks["programs"]["snap"]
    assert snap["groups"]["with_children"] == dict(
        reporters=1, paid=1, share=1
    )
    assert snap["cps_billions"] == 80 * 7 / 1e9
    assert snap["model_billions"] == 85 * 7 / 1e9
    assert checks["programs"]["wic"]["model_billions"] == 53 / 1e9


def test_dependent_tax_on_own_row(sample):
    p, tables, r, _ = sample
    p.loc[:1, "DEP_STAT"] = [0, 1]
    r.entities["person"].loc[1, "dependent_income_tax"] = 12.34
    tax, transfer = overlay(p, r, 2024)
    assert tax.iloc[:2, 2:].values.tolist() == [
        [100.24, 10, 20, 30, -6, 99],
        [12.34, 0, 0, 0, 0, 1.26],
    ]
    assert not problems((p, tables, r, (tax, transfer)))


def test_return_on_filer_row_and_own_payroll_tax(sample):
    p, tables, r, _ = sample
    q = r.entities["person"]
    # Person 4 joins person 5's SPM unit but stays on person 3's return.
    p.loc[4, "SPM_ID"] = 50
    q.loc[0, ["employee_social_security_tax", "employee_medicare_tax"]] = [
        7,
        3,
    ]
    r.entities["tax_unit"].loc[0, "employee_payroll_tax"] += 10
    tax, transfer = overlay(p, r, 2024)
    assert tax.iloc[:2, 2:].values.tolist() == [
        [0, 0, 0, 0, 0, 10],
        [100.24, 10, 20, 30, -6, 100.26],
    ]
    checks = {}
    assert not problems((p, tables, r, (tax, transfer)), checks)
    assert checks["tax_units_across_spm_units"] == 1


def test_three_filers(sample):
    p, tables, r, _ = sample
    p.loc[0, "DEP_STAT"] = 0
    p.loc[2, "TAX_ID"] = 11
    t = r.entities["tax_unit"]
    r.entities["tax_unit"] = t.drop(index=1).reset_index(drop=True)
    frames = overlay(p, r, 2024)
    assert "Tax units with three filers: 1" in problems((p, tables, r, frames))


def test_only_dependents(sample):
    p, tables, r, _ = sample
    p.loc[:1, "DEP_STAT"] = 1
    p.loc[:1, "FILESTAT"] = 6
    r.entities["person"].loc[:1, "dependent_income_tax"] = [7, 13]
    tax, transfer = overlay(p, r, 2024)
    assert tax.iloc[:2, 2:].values.tolist() == [
        [7, 0, 0, 0, 0, 99],
        [13, 0, 0, 0, 0, 1.26],
    ]
    assert not problems((p, tables, r, (tax, transfer)))


def test_payroll_precision_on_dependent(sample):
    p, _, r, _ = sample
    q = r.entities["person"]
    q.loc[0, "employee_social_security_tax"] = 10_000
    q.loc[0, "employee_medicare_tax"] = np.float32(0.0051)
    r.entities["tax_unit"].loc[0, "employee_payroll_tax"] += 10_000.0051
    tax, _ = overlay(p, r, 2024)
    assert tax.fica[:2].tolist() == [10_000.01, 100.25]


def test_tax_rounding_on_filer(sample):
    p, _, r, _ = sample
    q = r.entities["person"]
    q.loc[:1, "self_employment_tax"] = [1.004, 2.004]
    p.loc[3:4, "DEP_STAT"] = 1
    q.loc[3:4, "dependent_income_tax"] = [3.006, 4.006]
    tax, _ = overlay(p, r, 2024)
    assert tax.fica[:2].tolist() == [1, 101.01]
    assert tax.fedtax_bc[3:5].tolist() == [3, 4.01]


def test_validate_inputs():
    var = SimpleNamespace(
        entity=SimpleNamespace(key="person"), definition_period="year"
    )
    system = SimpleNamespace(variables={"text": var})
    with pytest.raises(ValueError, match="household.text.*person.unknown"):
        build.validate_names(
            {"household": ["text"], "person": ["unknown"]}, system
        )
    sim = SimpleNamespace(
        tax_benefit_system=system, calculate=lambda *a, **kw: ["other"]
    )
    issues = build.check_inputs(
        sim, {"person": pd.DataFrame({"text": ["PAID"]})}, 2025
    )
    assert issues == ["Input changed text in 2025: 1"]


def test_counties_and_conservation(sample):
    _, tables, _, _ = sample
    homes = tables["household"]
    homes.loc[20:, "county_fips"] = ""
    homes.loc[0, "county_fips"] = "06999"
    checks = {}
    assert not problems(sample, checks)
    assert checks["county_fips"] == dict(coded=20, missing=1, codes=["06999"])
    homes.loc[1, "county_fips"] = "06999"
    tables["person"]["farm_operations_income"] = 0
    assert problems(sample) == [
        "Unknown county_fips: 2",
        "Input income mismatch: 1",
    ]


def test_full_take_up(sample):
    p, tables, r, _ = sample
    for entity, names in (
        ("person", ["wic", *r.variables["ssi"]]),
        ("spm_unit", ["tanf", "snap", *build.MEALS]),
    ):
        r.entities[entity][names] = 1
    tax, tr = overlay(p, r, 2024)
    assert tr.ssi[1] == 0 and tr.ssi[3] == 45
    found = problems((p, tables, r, (tax, tr)))
    assert {issue.split()[1] for issue in found} == {
        name + ":"
        for name in ("wic", "ssi", "supplement", "snap", "tanf", *build.MEALS)
    }


def test_younger_ssi(sample):
    """Person 0 can rightly get nothing: their unit has other income."""
    p, tables, r, _ = sample
    q = r.entities["person"]
    p.loc[7, "RNT_VAL"] = q.loc[7, "rental_income"] = 0
    rents = [
        "rental_income",
        "snap_rental_income",
        "school_meal_net_rental_income",
    ]
    tables["person"].loc[7, rents] = 0
    q.loc[p.A_AGE < POLICY["aged"], r.variables["ssi"]] = 0
    assert problems(sample) == [
        "No payments ssi below_aged: 31",
        "Unpaid SSI without other income: 1",
    ]
    q.loc[6, "ssi"] = 1
    assert problems(sample) == ["Unpaid SSI without other income: 1"]


@pytest.mark.parametrize(
    "lunch, census, amount, kept, group",
    [
        ((1, 1, 2, 2, 2), 20, 24, 0, "free_or_reduced"),
        ((1, 1, 1, 2, 2), 20, 12, 0, "free_or_reduced"),
        ((1, 1, 1, 1, 2), 260, 12, 240, "free_or_reduced"),
        ((1, 1, 1, 1, 1), 20, 12, 0, "free_or_reduced"),
        ((1, 2, 0, 2, 2), 20, 0, 0, "full_price"),
        ((1, 2, 0, 1, 2), 260, 0, 240, "full_price"),
        ((2, 0, 0, 1, 2), 240, 0, 240, "summer_ebt_only"),
    ],
)
@pytest.mark.parametrize("year", [2024, 2025])
def test_school_lunch_follows_household_answers(
    sample, year, lunch, census, amount, kept, group
):
    """The model pays $24 for two schoolchildren, who get $240 of Summer EBT."""
    p, tables, r, _ = sample
    p.loc[2, "A_AGE"] = 7
    p.loc[:2, "SPM_SCHLUNCH"] = census
    r.entities["person"].loc[2, "wic"] = 0
    if group != "free_or_reduced":
        r.entities["spm_unit"].loc[0, build.MEALS] = 0
    mixed = lunch[0] == lunch[3] == 1 and lunch[4] == 2
    if year == 2025 and mixed:
        # Census's 2025 amount isn't recorded, so it can't be separated.
        kept = 0
    h = homes(p, lunch)
    frames = build.overlay_frames(p, h, r, year)
    transfer = frames[1]
    total = amount + kept
    assert transfer.school_lunch.tolist() == [total] + [0] * (len(p) - 1)
    # The engine swaps SPM_SCHLUNCH, which repeats on every row of the unit,
    # for the unit's overlay total, so a kept amount leaves resources alone.
    swapped = _align_and_sum_overlay(p, transfer, p.SPM_ID, ["school_lunch"])
    assert swapped["school_lunch"][:3].tolist() == [total] * 3
    if group == "summer_ebt_only":
        assert (swapped["school_lunch"] == p.SPM_SCHLUNCH).all()

    checks = {}
    assert not problems((p, tables, r, frames), checks, h, year)

    # Person 1 heads the unit, with a weight of 7.
    def counted(dollars, units=1):
        return dict(units=units, cps_billions=dollars * 7 / 1e9)

    none = counted(0, units=0)
    # Without Census's rule for 2025, the record counts only the answers.
    both = "lunches_and_summer_ebt"
    if year == 2025:
        both = "lunches_and_reported_summer_ebt_without_snap"
    assert checks["census_school_lunch"] == {
        "free_or_reduced": none,
        "full_price": none,
        "summer_ebt_only": none,
        both: counted(census) if mixed else none,
        "kept": counted(kept) if kept else none,
        group: counted(census),
    }
    program = checks["programs"]["school_lunch"]
    modeled = group == "free_or_reduced"
    assert program["reporting_units"] == program["paid_units"] == modeled
    # The model replaces only the lunches.
    assert program["cps_billions"] == modeled * (census - kept) * 7 / 1e9
    assert program["model_billions"] == pytest.approx(amount * 7 / 1e9)


def test_summer_ebt_count_leaves_out_other_states(sample):
    """Census adds no 2024 Summer EBT where the state didn't take part."""
    p, *_ = sample
    p.loc[:2, "SPM_SCHLUNCH"] = 260
    # Both homes report free lunches and Summer EBT, and no SNAP.
    p.loc[3, "A_AGE"] = 9
    p.loc[3:4, "SPM_SCHLUNCH"] = 140
    h = homes(p, (1, 1, 1, 1, 2)).set_index("H_SEQ")
    california, florida = 6, 12
    h.loc[8, "GESTFIPS"] = california
    h.loc[2, "GESTFIPS"] = florida
    h = h.reset_index()

    # The Californian unit's head has a weight of 7, the Floridian's 1.
    groups = build.census_school_lunch(p, h, 2024)
    assert groups["free_or_reduced"] == dict(
        units=2, cps_billions=(260 * 7 + 140) / 1e9
    )
    assert groups["lunches_and_summer_ebt"] == dict(
        units=1, cps_billions=260 * 7 / 1e9
    )
    assert groups["kept"] == dict(units=1, cps_billions=120 * 7 / 1e9)

    # The 2025 states aren't known, so that count is of reports alone.
    groups = build.census_school_lunch(p, h, 2025)
    assert "lunches_and_summer_ebt" not in groups
    reported = groups["lunches_and_reported_summer_ebt_without_snap"]
    assert reported == groups["free_or_reduced"]
    assert groups["kept"] == dict(units=0, cps_billions=0)


@pytest.mark.parametrize("subsidy", [None, 300, np.nan, pd.NA])
def test_childcare_subsidy_must_be_zero(sample, subsidy):
    p, tables, *_ = sample
    spm = tables["spm_unit"]
    if subsidy is None:
        del spm["child_care_subsidies"]
    else:
        if subsidy is pd.NA:
            amounts = spm["child_care_subsidies"].astype("Float64")
            spm["child_care_subsidies"] = amounts
        spm.loc[0, "child_care_subsidies"] = subsidy
    units = p.SPM_ID.nunique() if subsidy is None else 1
    assert problems(sample) == [f"Nonzero child_care_subsidies: {units}"]


@pytest.mark.parametrize(
    "lunch, census, due",
    [
        # The model pays $24 for the one schoolchild.
        ((1, 1, 1, 2, 2), 20, 24),
        ((1, 1, 1, 1, 2), 260, 144),
        ((1, 2, 0, 1, 2), 260, 120),
        ((1, 2, 0, 2, 2), 20, 0),
        ((2, 0, 0, 1, 2), 120, 120),
    ],
)
def test_final_lunch_payment_is_checked(sample, lunch, census, due):
    p, tables, r, _ = sample
    p.loc[:2, "SPM_SCHLUNCH"] = census
    if lunch[1] != 1:
        r.entities["spm_unit"].loc[0, build.MEALS] = 0
    h = homes(p, lunch)
    frames = build.overlay_frames(p, h, r, 2024)
    paid = frames[1].school_lunch
    assert paid.sum() == due
    assert not problems((p, tables, r, frames), h=h)

    def wrong(amounts, units):
        frames[1]["school_lunch"] = amounts
        expected = [f"Wrong school_lunch payment: {units}"] * bool(units)
        assert problems((p, tables, r, frames), h=h) == expected

    first = ~p.SPM_ID.duplicated()
    wrong(0.0, int(due > 0))
    wrong(np.where(first, 777.0, 0.0), int(first.sum()))
    wrong(777.0, int(first.sum()))
    wrong(paid.shift(3, fill_value=0.0), 2 * int(due > 0))
    wrong(paid + 0.01 * (paid.index == 0), 1)
    # A second row in the unit would double the amount.
    wrong(paid + paid.shift(1, fill_value=0.0), int(due > 0))

    # The engine matches rows by CPS key, so the index must not matter: the
    # right amounts pass and the reversed ones fail.
    frames[1].index = frames[1].index[::-1]
    wrong(paid.to_numpy(), 0)
    wrong(paid.to_numpy()[::-1], 2 * int(due > 0))


@pytest.mark.parametrize(
    "ate, model, paid",
    [
        # Three of four children: $600.26499939, just under half a cent.
        ((3, 4), np.float32(800.35333), 600.26),
        # One of five: $120.425, where the order of arithmetic decides.
        ((1, 5), np.float32(602.125), 120.43),
    ],
)
def test_lunch_check_rounds_as_the_overlay_does(ate, model, paid):
    fed, children = ate
    p = pd.DataFrame(
        dict(
            PH_SEQ=1,
            SPM_ID=10,
            A_AGE=[40] + [7] * children,
            SPM_SCHLUNCH=20,
        )
    )
    h = homes(p, (1, 1, fed, 2, 2))
    meals = pd.Series([float(model)], index=[10])
    split = pe.school_lunch(p, h, 2024)
    due = (meals.to_numpy() * split.share + split.kept).round(2).item()
    assert due == paid

    def wrong(amount):
        found = []
        transfer = pd.DataFrame(dict(school_lunch=[amount] + [0.0] * children))
        build._check_lunch_paid(
            p, h, 2024, meals, transfer, lambda _, bad: found.append(bad.sum())
        )
        return found == [1]

    assert not wrong(due)
    assert wrong(due + 0.01)
    assert wrong(due - 0.01)


@pytest.mark.parametrize(
    "column, value", [("share", 1.0), ("kept", 0.0), ("kept", 260.0)]
)
def test_lunch_check_does_not_trust_the_split(
    sample, monkeypatch, column, value
):
    """An error in pe.school_lunch itself reaches the overlay and the check."""
    p, tables, r, _ = sample
    p.loc[2, "A_AGE"] = 7
    p.loc[:2, "SPM_SCHLUNCH"] = 260
    r.entities["person"].loc[2, "wic"] = 0
    h = homes(p, (1, 1, 1, 1, 2))
    split = pe.school_lunch
    frames = build.overlay_frames(p, h, r, 2024)
    assert not problems((p, tables, r, frames), h=h)

    def broken(*args):
        lunch = split(*args)
        lunch.loc[lunch.census > 0, column] = value
        return lunch

    monkeypatch.setattr(pe, "school_lunch", broken)
    frames = build.overlay_frames(p, h, r, 2024)
    assert problems((p, tables, r, frames), h=h) == [
        "Wrong school_lunch payment: 1"
    ]


@pytest.mark.parametrize(
    "youngest, due",
    [
        # One of the two children aged 5 to 17 got lunches, so each unit gets
        # half the model's amount. Summer EBT also covers the 18-year-old.
        (5, [24 / 2 + 240, 30 / 2 + 120]),
        # A 4-year-old counts for neither.
        (4, [24 + 120, 30 + 120]),
    ],
)
def test_lunch_check_counts_children(sample, youngest, due):
    """Lunches are shared across the household, Summer EBT within the unit."""
    p, _, r, _ = sample
    # Two SPM units share a household.
    p.loc[3:4, "PH_SEQ"] = 8
    p.loc[3:4, "A_LINENO"] = [4, 5]
    p.loc[[0, 2, 3, 4], "A_AGE"] = [youngest, 18, 17, 19]
    p.loc[:2, "SPM_SCHLUNCH"] = 300
    p.loc[3:4, "SPM_SCHLUNCH"] = 200
    r.entities["person"].loc[2, "wic"] = 0
    r.entities["spm_unit"].loc[1, "free_school_meals"] = 30
    h = homes(p, (1, 1, 1, 1, 2))
    tables = pe.build_tables(p, h, POLICY)
    frames = build.overlay_frames(p, h, r, 2024)
    paid = frames[1].school_lunch.groupby(p.SPM_ID, sort=False).sum()
    assert paid.loc[[80, 20]].tolist() == due
    assert not problems((p, tables, r, frames), h=h)


def test_lunch_paid_to_units_that_did_not_report_it(sample):
    """Scaling an unreported amount to zero must not hide it."""
    p, tables, r, _ = sample
    h = homes(p, (1, 2, 0, 2, 2))
    frames = build.overlay_frames(p, h, r, 2024)
    assert not frames[1].school_lunch.any()
    assert problems((p, tables, r, frames), h=h) == [
        f"Unreported {name}: 1" for name in build.MEALS
    ]


@pytest.mark.parametrize(
    "lunch, census, state, year, expected",
    [
        # With no school lunch, Census has only Summer EBT to value, and none
        # of that for a household with SNAP.
        ((2, 0, 0, 2, 2), 120, 6, 2025, ["Kept"]),
        ((2, 0, 0, 1, 1), 120, 6, 2025, ["Kept"]),
        ((2, 0, 0, 2, 2), 120, 6, 2024, ["Kept", "Summer"]),
        # Census's 2024 rule: $120 for each child in a participating state.
        ((2, 0, 0, 1, 2), 120, 6, 2024, []),
        ((2, 0, 0, 1, 2), 240, 6, 2024, ["Summer"]),
        ((2, 0, 0, 1, 2), 0, 6, 2024, ["Summer"]),
        ((2, 0, 0, 1, 2), 0, 12, 2024, []),
        ((2, 0, 0, 1, 2), 120, 12, 2024, ["Summer"]),
        ((1, 2, 0, 1, 2), 249, 6, 2024, []),
        ((1, 2, 0, 1, 2), 100, 6, 2024, ["Summer"]),
        ((1, 2, 0, 1, 2), 100, 12, 2024, []),
        ((1, 2, 0, 1, 2), 100, 6, 2025, []),
    ],
)
def test_summer_ebt_must_fit_the_census_value(
    sample, lunch, census, state, year, expected
):
    p, tables, r, _ = sample
    p.loc[:2, "SPM_SCHLUNCH"] = census
    r.entities["spm_unit"].loc[0, build.MEALS] = 0
    h = homes(p, lunch)
    h["GESTFIPS"] = state
    frames = build.overlay_frames(p, h, r, year)
    labels = {
        "Kept": "Kept lunch value without Summer EBT: 1",
        "Summer": "Summer EBT unlike Census's rule: 1",
    }
    found = problems((p, tables, r, frames), h=h, year=year)
    assert found == [labels[key] for key in expected]


def test_school_lunch_without_children(sample):
    p, tables, r, _ = sample
    p.loc[:2, "SPM_SCHLUNCH"] = 0
    p.loc[6:, "SPM_SCHLUNCH"] = 20
    r.entities["spm_unit"][build.MEALS] = 0
    frames = overlay(p, r, 2024)
    checks = {}
    assert not problems((p, tables, r, frames), checks)
    groups = checks["programs"]["school_lunch"]["groups"]
    assert groups["without_children"] == dict(reporters=30, paid=0, share=0)
    p.loc[6:, "SPM_NUMKIDS"] = 1
    assert problems((p, tables, r, frames)) == [
        "No payments school_lunch with_children: 30"
    ]


def test_childless_snap_and_tanf_checked(sample):
    """Only school lunch excuses SPM units without children."""
    p = sample[0]
    p.loc[6:, "SPM_SNAPSUB"] = 50
    p.loc[6:, ["PAW_VAL", "PAW_TYP"]] = [60, 1]
    assert problems(sample) == [
        "No payments snap without_children: 30",
        "No payments tanf without_children: 30",
    ]


def test_missing_general_assistance(sample):
    p, tables, r, _ = sample
    r.entities["person"].loc[2, "general_assistance"] = 0
    frames = overlay(p, r, 2024)
    assert problems((p, tables, r, frames)) == ["Model money income: 1"]


def test_missing_farm_and_doubled_credit(sample):
    _, _, r, _ = sample
    r.entities["person"]["farm_operations_income"] = 0
    r.entities["tax_unit"]["cdcc"] *= 2
    assert problems(sample) == [
        "Model money income: 1",
        "Refundable other_credits: 1",
    ]


def test_shifted_tax_units(sample):
    p, tables, r, _ = sample
    r.entities["person"]["self_employment_tax"] = 0
    t = r.entities["tax_unit"]
    for name in t.drop(columns="tax_unit_id"):
        t[name] = np.roll(t[name], -1)
    shifted = overlay(p, r, 2024)
    assert problems((p, tables, r, shifted)) == [
        "Wrong fica: 2",
        "Wrong tax_unit_is_joint: 1",
    ]


def test_broken_frames(sample):
    _, _, _, (tax, transfer) = sample
    tax.drop(index=tax.index[-1], inplace=True)
    transfer.loc[2, "wic"] = np.inf
    tax.loc[0, "eitc"] = -1
    assert problems(sample) == [
        "tax CPS keys: 1",
        "Negative eitc: 1",
        "Nonfinite wic: 1",
    ]


COMMITTED = json.loads(
    (build.ROOT / "povcalc/data/policyengine_us_build.json").read_text()
)
ENV = dict(
    version="1", policyengine_core="2", python="3", povcalc_commit="abc"
)


def fake_year(year, out, chunks, taxsim_overlays):
    if year == 2024:
        raise RuntimeError("synthetic failure")
    source = out / f"input_{year}.zip"
    source.write_bytes(b"input")
    tax = pd.DataFrame(dict(PH_SEQ=[1], P_SEQ=[1], fica=[1.23]))
    frames = (
        tax,
        tax if year in build.engine.PE_TRANSFER_OVERLAY_YEARS else None,
    )
    issues = ["Wrong fica: 1"] if year == 2023 else []
    part = dict(
        checks={"pid": os.getpid()},
        failed_checks=issues,
        income_shares=POLICY["shares"],
        grants_set_to_zero=POLICY["grants_off"],
    )
    if year != 2021:
        commit = "def" if year == 2022 else ENV["povcalc_commit"]
        part["environment"] = ENV | dict(povcalc_commit=commit)
    build.write_year(year, out, source, frames, part, time.monotonic())


@pytest.mark.parametrize("folder", ["povcalc", "scripts"])
def test_output_under_source(tmp_path, monkeypatch, capsys, folder):
    monkeypatch.setattr(build, "ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(build, "_environment", pytest.fail)
    with pytest.raises(SystemExit, match="2"):
        build.main(
            ["--taxsim-overlays", "overlays", "--out", f"{folder}/staging"]
        )
    assert "Choose an output directory outside" in capsys.readouterr().err
    assert not (tmp_path / folder).exists()


def test_nonempty_output(tmp_path, monkeypatch, capsys):
    existing = tmp_path / ".keep"
    existing.write_text("keep")
    monkeypatch.setattr(build, "_environment", pytest.fail)
    with pytest.raises(SystemExit, match="2"):
        build.main(["--taxsim-overlays", "overlays", "--out", str(tmp_path)])
    assert "--out must be a new or empty directory" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [existing]
    assert existing.read_text() == "keep"


def test_claimed_output(tmp_path, monkeypatch, capsys):
    claim = tmp_path / "build.pending"
    claim.touch()
    monkeypatch.setattr(build, "_environment", pytest.fail)
    with pytest.raises(SystemExit, match="2"):
        build.main(["--taxsim-overlays", "overlays", "--out", str(tmp_path)])
    assert "Another build has claimed --out" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [claim]


@pytest.mark.parametrize("option", ["--limits-only", "--historical-only"])
def test_published_limits_are_current(tmp_path, monkeypatch, option):
    receipt, folder = artifacts.RECEIPT_OUT, artifacts.WEB_DATA_DIR
    published = json.loads(receipt.read_text())
    summary = json.loads((folder / "summary.json").read_text())
    history = {artifacts.HISTORICAL_KEY: summary["historical_series"]}
    assert summary == {**published, **history}
    versions = published["versions"]
    # Run build_all_artifacts.py --limits-only after correcting the list.
    assert versions["policyengine_us_known_limits"] == build.KNOWN_LIMITS
    assert "known_limits" not in versions["policyengine_us_build"]

    # That option changes the list and nothing else, and --historical-only
    # doesn't lose it. Both keep the 2009-2017 series and leave the reference
    # tables alone even when today's code would write different ones.
    old = {**versions, "policyengine_us_known_limits": ["Old limit."]}
    old["policyengine_us_build"] = {
        **versions["policyengine_us_build"],
        "known_limits": ["Old limit."],
    }
    monkeypatch.setattr(artifacts, "RECEIPT_OUT", tmp_path / "receipt.json")
    monkeypatch.setattr(artifacts, "WEB_DATA_DIR", tmp_path)
    monkeypatch.setattr(artifacts, "load_asec_microdata", pytest.fail)
    for name, extra in (("receipt.json", {}), ("summary.json", history)):
        text = json.dumps({**published, "versions": old, **extra})
        (tmp_path / name).write_text(text)
    reference = tmp_path / "reference.json"
    reference.write_text("An earlier build's tables.")
    monkeypatch.setattr("sys.argv", ["build_all_artifacts.py", option])
    artifacts.main()
    assert reference.read_text() == "An earlier build's tables."
    assert {path.name for path in tmp_path.iterdir()} == {
        "receipt.json",
        "summary.json",
        "reference.json",
    }
    for name, source in (
        ("receipt.json", receipt),
        ("summary.json", folder / "summary.json"),
    ):
        assert (tmp_path / name).read_bytes() == source.read_bytes(), name


@pytest.fixture
def fake_build(monkeypatch):
    monkeypatch.setattr(build, "_environment", lambda: ENV)
    monkeypatch.setattr(build, "_release_record", lambda version: {})
    monkeypatch.setattr(build, "build_year", fake_year)


def test_the_build_keeps_the_release_facts_of_the_same_version():
    record = build._release_record(COMMITTED["version"])
    assert record["published_to_pypi_on"] == COMMITTED["published_to_pypi_on"]
    assert record["parameter_pin"] == COMMITTED["parameter_pin"]
    with pytest.raises(SystemExit, match="0.0.0"):
        build._release_record("0.0.0")


def test_failed_years(tmp_path, fake_build, capsys):
    args = [
        "--taxsim-overlays",
        "overlays",
        "--out",
        str(tmp_path),
        "--years",
        "2021",
        "2023",
        "2024",
        "2025",
    ]
    assert build.main(args) == 1
    assert "2024" in capsys.readouterr().err
    record = json.loads((tmp_path / "policyengine_us_build.json").read_text())
    assert record["failed_checks"] == [
        "2021 built from other code",
        "2023 Wrong fica: 1",
        "2024 build failed",
    ]
    workers = {v["pid"] for v in record["checks"].values()}
    assert len(workers) == 2 and os.getpid() not in workers
    assert record["take_up"] == "reported"
    assert record["version"] == "1" and record["chunks"] == 16
    assert any(
        "dependents' own state income tax" in s for s in record["known_limits"]
    )
    limits = " ".join(record["known_limits"])
    assert "OI_OFF codes 1, 2, 5, 6, 11 and 13 untaxed" in limits
    assert "AL, AR, GA, MI, MS, NH, NM, OH and OK" in limits
    assert "childcare subsidies" not in limits
    assert "except in 2025 if a child in the household" in limits
    assert "separate PolicyEngine passes" in limits
    assert "Ohio SNAP" in limits
    assert "policyengine-us#12523" in limits
    assert "North Dakota" not in limits
    assert "Missouri and Wyoming TANF" not in limits
    assert "Illinois TANF" not in limits
    assert "policyengine-us#10063" in limits
    assert "OI_OFF 7" in limits
    assert "parents and grandparents" in limits
    assert "policyengine-us#10890" in limits
    assert set(record["overlays"]) == {
        "policyengine_tax_2023.csv.gz",
        "policyengine_tax_2025.csv.gz",
        "policyengine_transfer_2025.csv.gz",
    }
    assert record["inputs"] == {
        f"input_{year}.zip": hashlib.sha256(b"input").hexdigest()
        for year in (2023, 2025)
    }
    for name, digest in record["overlays"].items():
        data = (tmp_path / name).read_bytes()
        assert data[4:8] == bytes(4)
        assert hashlib.sha256(data).hexdigest() == digest
    for key in (
        "minutes",
        "peak_memory_gb",
        "checks",
        "income_shares",
        "grants_set_to_zero",
    ):
        assert set(record[key]) == {"2023", "2025"}
    with pytest.raises(ValueError, match="overlay checks failed"):
        check_overlays(tmp_path, record)


@pytest.mark.parametrize(
    "year, issues",
    [
        (2022, ["2022 built from other code"]),
        (2023, ["2023 Wrong fica: 1"]),
        (2025, []),
    ],
)
def test_new_output(tmp_path, fake_build, year, issues):
    out = tmp_path / "new"
    args = [
        "--taxsim-overlays",
        "overlays",
        "--out",
        str(out),
        "--years",
        str(year),
    ]
    assert build.main(args) == int(bool(issues))
    record = json.loads((out / "policyengine_us_build.json").read_text())
    assert record["failed_checks"] == issues
    assert not (out / "build.pending").exists()
