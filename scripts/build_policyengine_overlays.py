"""Build and check person-level PolicyEngine US overlays for CPS ASEC."""

import argparse
import json
import platform
import resource
import subprocess
import sys
import time
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from itertools import chain
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

import numpy as np
import pandas as pd

from povcalc import asec, engine
from povcalc import pe_inputs as pe

ROOT = Path(__file__).resolve().parents[1]
# Each run copies this list into its build record. After correcting it, run
# scripts/build_all_artifacts.py --limits-only to publish the new text. The
# record keeps the list its run had.
KNOWN_LIMITS = [
    "One-time state rebates count in the year paid. For 2022 the amounts are Census's. For other years we use TAXSIM with the payment year's income, since CPS lacks the earlier return that set eligibility.",
    "The PolicyEngine option counts New York's extra child credit payment of 2024 and the TAXSIM option doesn't. Oregon's kicker counts on the return year.",
    "For 2023, Census's tax notes count rebates in three states and its poverty report says four. TAXSIM counts payments in seven states besides Oregon.",
    "Without rent data, SNAP's shelter deduction covers at most utilities.",
    "Without asset data, everyone passes asset tests.",
    "The model starts from the benefits families report and checks who is eligible. Many who report a benefit get $0, because the model finds them ineligible or calculates no payment. SSI that includes payments for a child and cash assistance reported without TANF stay as reported.",
    "For some conditions CPS can't show, such as an SSI disability finding or a SNAP work exemption, the model takes the report as proof. Reported SNAP or TANF also meets the income tests for free school lunch and WIC, even when the model calculates no SNAP or TANF. Reported Medicaid meets WIC's for the person covered and sometimes for the whole unit.",
    "In a unit with a Census WIC value above $0, the model counts every eligible child under 5 as taking part. CPS counts the children in a household who got free or reduced-price school lunches but doesn't say which ones. In a unit with a Census lunch value above $0, the model's amount for eligible children aged 5 to 17 is multiplied by that count over the household's children aged 5 to 17, up to 1. If nobody got one, the unit gets no lunch amount.",
    "The transfer option keeps the Summer EBT in Census's lunch value, except in 2025 if a child in the household usually ate school lunches. Census's documentation for 2025 doesn't give the amount per child or the states covered.",
    "The model calculates no school lunch amount for anyone outside ages 5 to 17, including high school students aged 18.",
    "The model assumes people take part all year, subject to each program's rules. School lunch covers the school year.",
    "The model values a lunch at USDA's rate for a free or reduced-price lunch minus its rate for a full-price one, including lunches a state makes free for all students. Census counts the full reimbursement.",
    "Social Security received for a child counts as the payee's own income for SSI, which can lower SSI for the payee or the payee's spouse.",
    "TANF reported with other assistance counts as TANF.",
    "Roth 401(k) withdrawals count as taxable income: CPS has no code for them.",
    "Retirement contributions do not reduce taxable income.",
    "Interest, dividend and capital gain shares follow IRS totals through 2023; later years use 2023's.",
    "Both TAXSIM and PolicyEngine leave other income under OI_OFF codes 1, 2, 5, 6, 11 and 13 untaxed at the federal level.",
    "In the tax pass, PolicyEngine counts OI_OFF 5 and 6 as interest_income. This can change state tax in AL, AR, GA, MI, MS, NH, NM, OH and OK. CPS shows no weighted dollars in AL, AR or MS in 2018–2025 and about $0.17 million in NH in 2022.",
    "In 2024–2025, taxes and transfers run in separate PolicyEngine passes because tax and benefit rules count some CPS income differently. The two passes can give one person different SSI or TANF. The transfer option uses the benefit pass's amounts.",
    "The investment income limits for the EITC and some state credits count all of a filer's or spouse's estate and trust income. TAXSIM also counts it for the EITC. The law may count less, and CPS doesn't record how much.",
    "Some state credits with their own income tests, such as Michigan's and New Mexico's, leave out most untaxed other income. They count the part CPS files as private pensions, interest or dividends.",
    "Ohio SNAP counts savings interest that the state excludes (policyengine-us#12523).",
    "WIC, SSI and federal-framework TANF let negative rental income offset other unearned income (policyengine-us#10063).",
    "SNAP and school meals do not net rent under OI_OFF 7 against losses in RNT_VAL because the code also covers royalties.",
    "WIC omits military survivor annuities from countable income (policyengine-us#10890).",
    "The model assumes everyone eligible claims the EITC. The credit can still come to $0.",
    "An adult dependent who doesn't study counts as permanently and totally disabled if they get SSI or Social Security for a disability, or didn't work in the year because of illness or disability.",
    "Dependent relatives other than parents and grandparents may count as EITC qualifying children even when the relationship does not qualify.",
    "The model has no variable for dependents' own state income tax.",
    "Homes without a county code use the state's first county.",
    "The model excludes Minnesota's SSI supplement.",
    "Payroll tax includes state contributions, such as California's disability insurance. Census counts federal payroll tax only.",
]
KEYS = ["PH_SEQ", "P_SEQ"]
MEALS = ["free_school_meals", "reduced_price_school_meals"]
TRANSFER_COLUMNS = "SPM_HEAD SPM_NUMKIDS SPM_ENGVAL SPM_BBSUBVAL".split()


def model_variables(system, year, mode=None):
    """Group the requested outputs by the sums we need to reconcile."""
    if mode not in (None, "tax", "benefit"):
        raise ValueError(f"Unknown model_variables mode: {mode!r}")
    date = f"{year}-01-01"
    parameter = system.parameters.get_child
    sources = parameter("gov.household.census_money_income_sources")
    ssi = "supplemental_security_income"
    income = [
        name
        for key, group in sources.children.items()
        if key not in (ssi, "public_assistance")
        for name in group(date)
    ]
    variables = dict(
        income=[*income, "miscellaneous_income", "general_assistance"],
    )
    if mode in (None, "tax"):
        variables["credits"] = list(
            parameter("gov.irs.credits.refundable")(date)
        )
        variables[
            "tax"
        ] = """income_tax_before_refundable_credits income_tax state_income_tax_before_one_time_rebates
        employee_payroll_tax employee_social_security_tax employee_medicare_tax
        additional_medicare_tax employee_state_payroll_tax self_employment_tax
        dependent_income_tax tax_unit_is_joint""".split()
    if mode == "benefit" or (
        mode is None and year in engine.PE_TRANSFER_OVERLAY_YEARS
    ):
        variables["benefits"] = ["snap", "tanf", "wic", *MEALS]
        variables["ssi"] = []
        for name in sources.children[ssi](date):
            var = system.variables[name]
            if var.entity.key == "spm_unit" and len(var.adds or []) == 1:
                name = var.adds[0]
            if system.variables[name].entity.key != "person":
                raise ValueError(f"No person amount for SSI source {name}")
            variables["ssi"].append(name)
    return variables


def validate_names(tables, system):
    invalid = [
        f"{entity}.{name}"
        for entity, table in tables.items()
        for name in table
        if name not in system.variables
        or system.variables[name].entity.key != entity
    ]
    if invalid:
        raise ValueError(f"Invalid model inputs ({len(invalid)}): {invalid}")


def check_inputs(sim, tables, year):
    """Compare the inputs with what the simulation actually read."""
    problems = []
    months = [f"{year}-{m:02d}" for m in range(1, 13)]
    for table in tables.values():
        for name, column in table.items():
            if name.endswith("_id") and not name.startswith("parent_"):
                continue
            var = sim.tax_benefit_system.variables[name]
            monthly = var.definition_period == "month"
            expected = column.to_numpy()
            numeric = column.dtype.kind == "f"
            if numeric and monthly:
                expected = expected / 12
            for period in months if monthly else [year]:
                actual = np.asarray(
                    sim.calculate(name, period, use_weights=False)
                )
                if numeric:
                    same = np.isclose(actual, expected, rtol=1e-6, atol=0)
                elif column.dtype.kind in "biu":
                    same = actual == expected
                else:
                    same = actual.astype(str) == expected.astype(str)
                n = np.count_nonzero(~same)
                if n:
                    problems.append(f"Input changed {name} in {period}: {n}")
    return problems


class Results(NamedTuple):
    entities: dict
    variables: dict
    input_problems: list


def run_year(tables, year, variables, chunks):
    sys.setrecursionlimit(max(3000, sys.getrecursionlimit()))
    from policyengine_us import Microsimulation
    from policyengine_us.data.dataset_schema import USSingleYearDataset
    from policyengine_us.system import system
    from policyengine_us.tools.calculate_chunked import calculate_chunked

    validate_names(tables, system)
    dataset = USSingleYearDataset(**tables, time_period=year)
    assert int(dataset.time_period) == year
    problems = None

    def factory(chunk):
        nonlocal problems
        sim = Microsimulation(dataset=chunk, dataset_end_year=year)
        if problems is None:
            problems = check_inputs(
                sim, dict(zip(chunk.table_names, chunk.tables)), year
            )
        return sim

    names = list(dict.fromkeys(chain.from_iterable(variables.values())))
    result = calculate_chunked(
        factory,
        names,
        year,
        chunks,
        dataset=dataset,
        household_chunks=np.arange(len(dataset.household)) % chunks,
    )
    for entity, frame in result.entities.items():
        key = f"{entity}_id"
        assert np.array_equal(frame[key], tables[entity][key]), key
    return Results(result.entities, variables, problems)


def _first(ids, amounts):
    """Place unit amounts in order of first appearance in CPS."""
    values = pd.Series(0.0, index=ids.index)
    values.loc[~ids.duplicated()] = amounts.to_numpy(float)
    return values


def _has_filer(p):
    return (p.DEP_STAT == 0).groupby(p.TAX_ID, sort=False).any().to_numpy()


def _filers(dep_stat):
    return int((dep_stat == 0).sum())


def _on_filer(p, amounts):
    """Place tax-unit amounts on the unit's first nondependent, who files.

    A unit of only dependents uses its first member. A unit can span SPM
    units, so the filer's row decides whose resources the amounts change.
    """
    filer = p.DEP_STAT == 0
    candidate = filer | ~p.TAX_ID.map(filer.groupby(p.TAX_ID).any())
    first = candidate & ~p.TAX_ID.where(candidate).duplicated()
    units = pd.Series(np.asarray(amounts, float), index=p.TAX_ID.unique())
    return p.TAX_ID.map(units).where(first, 0.0)


def _round_tax(p, tax, fica):
    """Put each tax unit's rounding difference on its filer's row."""
    amounts = tax.drop(columns=KEYS)
    totals = amounts.groupby(p.TAX_ID, sort=False).sum()
    # The model's single-precision components can sum to a different cent
    # than its payroll total.
    totals["fica"] = fica
    rows = amounts.round(2)
    residual = totals.round(2) - rows.groupby(p.TAX_ID, sort=False).sum()
    for name in amounts:
        tax[name] = (rows[name] + _on_filer(p, residual[name])).round(2)


# New York paid this credit a year after the return that set eligibility.
NY_PAYMENT = (36, 2024, 2023, "ny_additional_ctc")


def ny_payment(persons, households, year, system):
    state, payment_year, law_year, variable = NY_PAYMENT
    amounts = pd.Series(0.0, index=persons.index)
    if year != payment_year:
        return amounts
    homes = households.loc[households.GESTFIPS == state].reset_index(drop=True)
    mask = persons.PH_SEQ.isin(homes.H_SEQ)
    people = persons.loc[mask].reset_index(drop=True)
    tables = pe.build_tables(
        people, homes, pe.read_policy(system, law_year), mode="tax"
    )
    results = run_year(tables, law_year, {"tax": [variable]}, 1)
    if results.input_problems:
        raise ValueError(results.input_problems)
    credit = results.entities["tax_unit"][variable].where(
        _has_filer(people), 0
    )
    amounts.loc[mask] = _on_filer(people, credit).to_numpy()
    if not (amounts * persons.MARSUPWT).sum() > 0:
        raise ValueError(f"No {variable} payments in {year}")
    return amounts


def with_rebates(persons, path):
    rebates = pd.read_csv(path, usecols=[*KEYS, "state_rebates_paid"])
    joined = persons.merge(rebates, on=KEYS, how="left", validate="1:1")
    if (
        len(joined) != len(rebates)
        or not np.isfinite(joined.state_rebates_paid).all()
    ):
        raise ValueError(f"State rebates do not match survey in {path}")
    return joined


def overlay_frames(persons, households, results, year, transfer_results=None):
    p = persons.reset_index(drop=True)
    q, t = results.entities["person"], results.entities["tax_unit"]
    before = t.income_tax_before_refundable_credits.astype(float)
    other = before - t.income_tax - t.eitc - t.refundable_ctc
    has_filer = _has_filer(p)

    def on_return(amount):
        return _on_filer(p, amount.where(has_filer, 0))

    # Each person's own Social Security and Medicare tax stay on their row;
    # the rest of the unit's payroll tax goes with its return.
    social_security = q.employee_social_security_tax.to_numpy(float)
    own = social_security + q.employee_medicare_tax.to_numpy(float)
    additional = t.additional_medicare_tax.to_numpy(float)
    rest = additional + t.employee_state_payroll_tax.to_numpy(float)
    self_employment = q.self_employment_tax.astype(float)
    fica = self_employment.groupby(p.TAX_ID, sort=False).sum()
    fica += t.employee_payroll_tax.to_numpy(float)

    tax = p[KEYS].assign(
        fedtax_bc=on_return(before) + q.dependent_income_tax,
        eitc=on_return(t.eitc),
        actc=on_return(t.refundable_ctc),
        other_credits=on_return(other),
        sttax=on_return(t.state_income_tax_before_one_time_rebates)
        - p.state_rebates_paid,
        fica=own + _on_filer(p, rest) + self_employment,
    )
    _round_tax(p, tax, fica)
    if year not in engine.PE_TRANSFER_OVERLAY_YEARS:
        return tax, None

    if transfer_results is None and (
        "spm_unit" not in results.entities or "ssi" not in results.variables
    ):
        raise ValueError(
            f"transfer_results is required for {year} when results omit "
            "benefit variables"
        )
    tr = results if transfer_results is None else transfer_results
    tq, s = tr.entities["person"], tr.entities["spm_unit"]
    first = ~p.SPM_ID.duplicated()
    ssi = tq[tr.variables["ssi"]].astype(float).sum(axis=1, skipna=False)
    lunch = pe.school_lunch(p, households, year)
    meals = s[MEALS].astype(float).sum(axis=1, skipna=False).to_numpy()
    meals = meals * lunch.share + lunch.kept
    transfer = p[KEYS].assign(
        ssi=ssi.where(p.SSI_VAL > 0, 0).mask(pe._child_ssi(p), p.SSI_VAL),
        tanf=_first(p.SPM_ID, s.tanf) + p.PAW_VAL.where(p.PAW_TYP == 2, 0),
        snap=_first(p.SPM_ID, s.snap),
        housing=p.SPM_CAPHOUSESUB.where(first, 0),
        school_lunch=_first(p.SPM_ID, meals),
        liheap=p.SPM_ENGVAL.where(first, 0),
        wic=tq.wic.astype(float),
        broadband=np.where(first, p.get("SPM_BBSUBVAL", 0), 0),
    )
    return tax, transfer.round(2)


def _unit_weights(p):
    """Each SPM unit's head's weight, or its first member's without a head."""
    weight = p.MARSUPWT / 100
    units = weight.where(p.SPM_HEAD == 1).groupby(p.SPM_ID, sort=False)
    first = weight.groupby(p.SPM_ID, sort=False).first()
    return units.first().fillna(first).to_numpy()


def _billions(amount, weights):
    total = float(np.dot(amount, weights)) / 1e9
    return total if np.isfinite(total) else None


def census_school_lunch(persons, households, year):
    """Count and sum what the Census lunch value paid for.

    The model replaces the lunches in the first two groups. The overlay keeps
    all of the third. The fourth overlaps the first two. In a year with
    Census's Summer EBT rule it holds the units whose value adds Summer EBT
    to lunches, and the overlay keeps that part. In other years it holds the
    units with a lunch value whose household reported Summer EBT and no SNAP.
    Census may have added nothing for them, so the name says only what the
    survey does.
    """
    p = persons.reset_index(drop=True)
    lunch = pe.school_lunch(p, households, year)
    if year in pe.SUMMER_EBT:
        both, name = lunch.rule > 0, "lunches_and_summer_ebt"
    else:
        both = lunch.summer_ebt
        name = "lunches_and_reported_summer_ebt_without_snap"
    weights = _unit_weights(p)
    census = lunch.census
    groups = {
        "free_or_reduced": census.where(lunch.modeled, 0),
        "full_price": census.where(lunch.ate & ~lunch.modeled, 0),
        "summer_ebt_only": census.where(~lunch.ate, 0),
        name: census.where(lunch.ate & both, 0),
        "kept": lunch.kept,
    }
    return {
        group: dict(
            units=int((amount > 0).sum()),
            cps_billions=_billions(amount, weights),
        )
        for group, amount in groups.items()
    }


def _check_childcare(tables, report):
    """CPS childcare is net of subsidies, so the tax pass must supply $0.

    Without the input, the model would subtract a subsidy of its own before
    2024.
    """
    spm = tables["spm_unit"]
    missing = pd.Series(np.nan, index=spm.index)
    subsidies = spm.get("child_care_subsidies", missing)
    report("Nonzero child_care_subsidies", subsidies.ne(0).fillna(True))


def _lunch_due(p, households, year, meals):
    """What each SPM unit should get for lunches and Summer EBT.

    This works from the survey answers person by person and never calls
    pe.school_lunch, so that a mistake there or in overlay_frames shows up.
    meals holds the model's own amount by SPM_ID, before scaling.
    """
    home = p[["PH_SEQ"]].merge(
        households.drop_duplicates("H_SEQ"),
        how="left",
        left_on="PH_SEQ",
        right_on="H_SEQ",
    )
    value = p.SPM_ID.map(p.groupby("SPM_ID").SPM_SCHLUNCH.max())
    pupil = p.A_AGE.isin(range(5, 18)).astype(int)
    pupils = pupil.groupby(p.PH_SEQ).transform("sum")
    # Children beyond those the model pays for can't raise its amount.
    got = home.HFLUNNO.where(home.HFLUNCH == 1, 0)
    got = np.minimum(got, pupils).where(value > 0, 0)
    # Multiply in overlay_frames' order, so both round the same way.
    due = p.SPM_ID.map(meals) * (got / pupils.clip(lower=1))
    rule = pe.SUMMER_EBT.get(year, dict(per_child=0, states_without=()))
    eligible = (
        p.A_AGE.isin(range(5, 19))
        & (home.HESEBT_YN == 1)
        & (home.HFOODSP != 1)
        & ~home.GESTFIPS.isin(rule["states_without"])
    )
    added = (eligible * rule["per_child"]).groupby(p.SPM_ID).transform("sum")
    # Without a school lunch, Census's whole value is Summer EBT.
    due += np.minimum(added, value).where(home.HHOTLUN == 1, value)
    return due.groupby(p.SPM_ID).first()


def _check_lunch_paid(p, households, year, meals, transfer, report):
    """Compare each SPM unit's final payment with what it should get."""
    due = _lunch_due(p, households, year, meals)
    lunches = transfer.school_lunch.reset_index(drop=True).reindex(p.index)
    paid = lunches.groupby(p.SPM_ID).sum()
    # The overlay rounds to cents. A missing model amount compares as wrong.
    right = (paid - due.round(2)).abs() <= 1e-6
    report("Wrong school_lunch payment", ~right)


def _check_programs(p, lunch, results, policy, checks, report):
    q, s = results.entities["person"], results.entities["spm_unit"]
    units = p.groupby("SPM_ID", sort=False)
    weight = p.MARSUPWT / 100
    unit_weight = _unit_weights(p)
    kids = units.SPM_NUMKIDS.first().to_numpy() > 0
    young = p.A_AGE < policy["wic_child_age"]
    own = (p.SSI_VAL > 0) & ~pe._child_ssi(p)
    wic = (p.WICYN == 1) | (young & (units.SPM_WICVAL.transform("max") > 0))
    cash = p.PAW_VAL.where(p.PAW_TYP.isin([1, 3]), 0)
    programs = checks["programs"] = {}

    def program(name, raw, cps, reporters, scale=1.0, **groups):
        for column in raw:
            report(f"Unreported {column}", ~reporters & (raw[column] != 0))
        amount = raw.sum(axis=1, skipna=False) * scale
        paid = amount > 0
        shares = {}
        for label, group in groups.items():
            selected = reporters & group
            n, k = int(selected.sum()), int((selected & paid).sum())
            share = k / n if n else None
            shares[label] = dict(reporters=n, paid=k, share=share)
            # A student can be too old for the model's school meals.
            if name == "school_lunch" and label == "without_children":
                continue
            if n >= 30 and not k:
                report(f"No payments {name} {label}", selected)
        # CPS reports WIC dollars by SPM unit. The model pays each person.
        cps_weight = weight if name == "ssi" else unit_weight
        model_weight = weight if name in ("ssi", "wic") else unit_weight
        programs[name] = dict(
            reporting_units=int(reporters.sum()),
            paid_units=int(paid.sum()),
            cps_billions=_billions(cps, cps_weight),
            model_billions=_billions(amount, model_weight),
            groups=shares,
        )
        return paid

    groups = dict(with_children=kids, without_children=~kids)
    for name, columns, cps in (
        ("snap", ["snap"], units.SPM_SNAPSUB.max()),
        ("tanf", ["tanf"], cash.groupby(p.SPM_ID, sort=False).sum()),
    ):
        program(name, s[columns], cps, cps.to_numpy() > 0, **groups)
    program(
        "school_lunch",
        s[MEALS],
        (lunch.census - lunch.kept).where(lunch.modeled, 0),
        lunch.modeled.to_numpy(),
        lunch.share.to_numpy(),
        **groups,
    )
    census = lunch.census
    unexplained = (census > 0) & ~lunch.ate & ~lunch.summer_ebt
    report("Kept lunch value without Summer EBT", unexplained)
    # The rule has to give the whole value where no child ate a school lunch
    # and fit within it elsewhere. Years without a rule compare as false.
    unlike = (lunch.rule > census) | (~lunch.ate & (lunch.rule < census))
    report("Summer EBT unlike Census's rule", unlike)
    wic_cps = units.SPM_WICVAL.max()
    program("wic", q[["wic"]], wic_cps, wic, child=young, older=~young)
    aged = p.A_AGE >= policy["aged"]
    raw = q[results.variables["ssi"]]
    cps = p.SSI_VAL.where(own, 0)
    paid = program("ssi", raw, cps, own, below_aged=~aged, aged=aged)
    # SSI counts some of a spouse's or parent's income, so look at the unit's.
    other = p[list(asec.PERSON_INCOME_COLUMNS)].drop(columns="SSI_VAL")
    none = other.eq(0).all(axis=1).groupby(p.SPM_ID).transform("all")
    report("Unpaid SSI without other income", own & ~paid & none)


def check_year(
    persons,
    households,
    year,
    tables,
    results,
    frames,
    policy,
    counties,
    checks,
    benefit_tables=None,
    benefit_results=None,
):
    """Record aggregate diagnostics and return all failures without person data."""
    p = persons.reset_index(drop=True)
    problems = list(results.input_problems)
    if benefit_results is not None:
        problems.extend(benefit_results.input_problems)

    def report(label, bad, allowance=0):
        count = int(np.count_nonzero(bad))
        if count > allowance:
            problems.append(f"{label}: {count}")

    county = tables["household"].county_fips
    coded = county[county != ""]
    missing = ~coded.isin(counties)
    checks["county_fips"] = dict(
        coded=len(coded),
        missing=int(missing.sum()),
        codes=sorted(coded[missing].unique()),
    )
    report("Unknown county_fips", missing, len(coded) * 0.05)
    try:
        pe.check_income_conserved(p, tables, policy, mode="tax")
    except pe.IncomeMismatch as error:
        problems.append(f"Input income mismatch: {error.count}")
    if benefit_tables is not None:
        try:
            pe.check_income_conserved(
                p, benefit_tables, policy, mode="benefit"
            )
        except pe.IncomeMismatch as error:
            problems.append(f"Benefit input income mismatch: {error.count}")

    _check_childcare(tables, report)

    cps = p[list(asec.PERSON_INCOME_COLUMNS)].sum(axis=1)
    cps -= p.SSI_VAL + p.PAW_VAL.where(p.PAW_TYP != 2, 0)
    cps -= p.INT_VAL - p.TRDINT_VAL
    ids = dict(tax_unit=p.TAX_ID, household=p.PH_SEQ, spm_unit=p.SPM_ID)

    def check_money_income(res, label):
        actual = pd.Series(0.0, index=p.index)
        for entity, table in res.entities.items():
            names = table.columns.intersection(res.variables["income"])
            if len(names):
                amounts = table[names].sum(axis=1, skipna=False)
                if entity != "person":
                    amounts = _first(ids[entity], amounts)
                actual += amounts
        report(label, ~np.isclose(actual, cps, atol=1, rtol=0))

    check_money_income(results, "Model money income")
    if benefit_results is not None:
        check_money_income(benefit_results, "Benefit model money income")

    tr = results if benefit_results is None else benefit_results
    if "ssi" in tr.variables:
        lunch = pe.school_lunch(p, households, year)
        _check_programs(p, lunch, tr, policy, checks, report)
        checks["census_school_lunch"] = census_school_lunch(
            p, households, year
        )
        s = tr.entities["spm_unit"].set_index("spm_unit_id")
        meals = s[MEALS].astype(float).sum(axis=1, skipna=False)
        _check_lunch_paid(p, households, year, meals, frames[1], report)
    for kind, frame in zip(("tax", "transfer"), frames):
        if frame is None:
            continue
        keys = frame[KEYS].reset_index(drop=True)
        if len(keys) != len(p):
            problems.append(f"{kind} CPS keys: {abs(len(keys) - len(p))}")
        else:
            report(f"{kind} CPS keys", (keys != p[KEYS]).any(axis=1))
        for name, amount in frame.drop(columns=KEYS).items():
            report(f"Nonfinite {name}", ~np.isfinite(amount))
            if kind == "transfer" or name in ("eitc", "actc", "other_credits"):
                report(f"Negative {name}", amount < 0)

    t = results.entities["tax_unit"]
    tax = frames[0].reindex(p.index)
    rest = set(results.variables["credits"]) - {"eitc", "refundable_ctc"}
    total = t[sorted(rest)].sum(axis=1, skipna=False)
    delta = tax.other_credits - _on_filer(p, total.where(_has_filer(p), 0))
    # The model's amounts are single precision: 3 cents apart at $500,000.
    matches = delta.abs() <= 0.05
    report("Refundable other_credits", ~matches & tax.other_credits.notna())
    earned = p[list(asec.EARNINGS_COLUMNS)].ne(0).any(axis=1)
    units = p.groupby("TAX_ID", sort=False)
    # pe_inputs makes the first two filers head and spouse.
    report("Tax units with three filers", units.DEP_STAT.agg(_filers) > 2)
    checks["tax_units_across_spm_units"] = int(
        (units.SPM_ID.nunique() > 1).sum()
    )
    totals = tax.fica.groupby(p.TAX_ID, sort=False).sum().to_numpy()
    wages = units.WSAL_VAL.max().to_numpy() > 0
    earned = earned.groupby(p.TAX_ID, sort=False).any().to_numpy()
    report("Wrong fica", (~earned & (totals != 0)) | (wages & (totals <= 0)))
    # A dependent coded as a nonfiler can precede the filer.
    status = units.FILESTAT.min().reset_index(drop=True)
    filing = status != 6
    wrong = filing & (status.isin([1, 2, 3]) != t.tax_unit_is_joint)
    filers = int(filing.sum())
    checks["joint"] = dict(filing=filers, mismatches=int(wrong.sum()))
    report("Wrong tax_unit_is_joint", wrong, filers * 0.01)
    state = _on_filer(p, t.employee_state_payroll_tax)
    checks["state_payroll_tax_billions"] = (
        float(np.dot(state, p.MARSUPWT)) / 1e11
    )
    return problems


def read_survey(year):
    """Return the CPS ASEC file's path, people and households."""
    source = asec.ensure_asec_zip(year)
    columns = {*pe.CPS_PERSON_COLUMNS, "FILESTAT", "MARSUPWT"}
    if year in engine.PE_TRANSFER_OVERLAY_YEARS:
        columns.update(TRANSFER_COLUMNS)
    with ZipFile(source) as archive:

        def read(prefix, wanted):
            survey = asec.ASEC_RELEASES[year]["survey_year"]
            name = f"{prefix}pub{survey % 100:02d}.csv"
            with archive.open(asec.find_zip_member(archive, name)) as f:
                return pd.read_csv(f, usecols=lambda c: c in wanted)

        persons = read("pp", columns)
        households = read(
            "hh", (*pe.CPS_HOUSEHOLD_COLUMNS, *pe.CPS_LUNCH_COLUMNS)
        )
    return source, persons, households


def build_year(year, out, chunks, taxsim_overlays):
    start = time.monotonic()
    part = dict(checks={}, environment=_environment())
    from policyengine_us.system import system
    from policyengine_us.tools.geography import county_helpers

    source, persons, households = read_survey(year)
    taxsim_path = taxsim_overlays / f"taxsim_{year}.csv.gz"
    part["inputs"] = {taxsim_path.name: asec._sha256_file(taxsim_path)}
    persons = with_rebates(persons, taxsim_path)
    if year == NY_PAYMENT[1]:
        extra = ny_payment(persons, households, year, system)
        persons["state_rebates_paid"] += extra
        part["ny_additional_ctc_billions"] = float(
            extra @ persons.MARSUPWT / 1e11
        )
    policy = pe.read_policy(system, year)
    tables = pe.build_tables(persons, households, policy, mode="tax")
    results = run_year(
        tables, year, model_variables(system, year, mode="tax"), chunks
    )
    benefit_tables = benefit_results = None
    if year in engine.PE_TRANSFER_OVERLAY_YEARS:
        benefit_tables = pe.build_tables(
            persons, households, policy, mode="benefit"
        )
        benefit_results = run_year(
            benefit_tables,
            year,
            model_variables(system, year, mode="benefit"),
            chunks,
        )
    frames = overlay_frames(
        persons, households, results, year, transfer_results=benefit_results
    )
    counties = county_helpers.load_county_fips_dataset().county_fips
    part["failed_checks"] = check_year(
        persons,
        households,
        year,
        tables,
        results,
        frames,
        policy,
        counties,
        part["checks"],
        benefit_tables=benefit_tables,
        benefit_results=benefit_results,
    )
    part["income_shares"] = policy["shares"]
    part["grants_set_to_zero"] = policy["grants_off"]
    if _environment() != part["environment"]:
        raise SystemExit(f"povcalc or its packages changed during {year}")
    write_year(year, out, source, frames, part, start)


def _environment():
    git = ["git", "-C", ROOT]
    if subprocess.check_output(
        [*git, "status", "--porcelain", "-u", "--", "povcalc", "scripts"]
    ):
        raise SystemExit("Uncommitted changes in povcalc/ or scripts/")
    pins = Path(__file__).with_name("requirements-policyengine.txt")
    required = dict(pin.split("==") for pin in pins.read_text().split())
    try:
        installed = {name: version(name) for name in required}
    except PackageNotFoundError as error:
        raise SystemExit(str(error)) from error
    if required != installed:
        raise SystemExit(f"Install the versions in {pins.name}")
    commit = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True)
    return dict(
        version=installed["policyengine-us"],
        policyengine_core=installed["policyengine-core"],
        python=platform.python_version(),
        povcalc_commit=commit.strip(),
    )


def _release_record(version):
    """The parameter files' version, and the PyPI date if still the same."""
    data = ROOT / "povcalc" / "data"
    pinned = json.loads((data / "pe_parameters.json").read_text())
    last = json.loads((data / "policyengine_us_build.json").read_text())
    if last["version"] != version:
        raise SystemExit(
            f"Record version {version} and its PyPI date in "
            "povcalc/data/policyengine_us_build.json first"
        )
    return dict(
        published_to_pypi_on=last["published_to_pypi_on"],
        parameter_pin=pinned["policyengine_us"],
    )


def write_year(year, out, source, frames, part, start):
    overlays = {}
    for kind, frame in zip(("tax", "transfer"), frames):
        if frame is not None:
            path = out / f"policyengine_{kind}_{year}.csv.gz"
            compression = dict(method="gzip", mtime=0)
            frame.to_csv(path, index=False, compression=compression)
            overlays[path.name] = asec._sha256_file(path)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    scale = 1 if sys.platform == "darwin" else 1024
    part.update(
        inputs={
            **part.get("inputs", {}),
            source.name: asec._sha256_file(source),
        },
        overlays=overlays,
        peak_memory_gb=round(peak * scale / 1e9, 3),
        minutes=round((time.monotonic() - start) / 60, 2),
    )
    (out / f"year_{year}.json").write_text(json.dumps(part, indent=2) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--taxsim-overlays", type=Path, required=True)
    years = engine.PE_TAX_OVERLAY_YEARS
    parser.add_argument(
        "--years", type=int, nargs="+", choices=years, default=years
    )
    parser.add_argument("--chunks", type=int, default=16)
    args = parser.parse_args(argv)
    out = args.out.resolve()
    if args.chunks < 1:
        parser.error("--chunks must be positive")
    for folder in (
        engine.default_overlay_cache_dir(),
        ROOT / "povcalc",
        ROOT / "scripts",
    ):
        if out.is_relative_to(folder.resolve()):
            parser.error(f"Choose an output directory outside {folder}")
    if out.exists() and not out.is_dir():
        parser.error("--out must be a new or empty directory")
    out.mkdir(parents=True, exist_ok=True)
    # Claim the folder before looking in it, so two builds can't share it.
    pending = out / "build.pending"
    try:
        pending.touch(exist_ok=False)
    except FileExistsError:
        parser.error("Another build has claimed --out")
    if any(path != pending for path in out.iterdir()):
        pending.unlink()
        parser.error("--out must be a new or empty directory")
    try:
        environment = _environment()
        release = _release_record(environment["version"])
    except BaseException:
        pending.unlink()
        raise
    record = dict(
        **environment,
        **release,
        chunks=args.chunks,
        generated_by="scripts/build_policyengine_overlays.py",
        take_up="reported",
        known_limits=KNOWN_LIMITS,
        inputs={},
        overlays={},
        failed_checks=[],
    )
    spawn = get_context("spawn").Process
    for year in dict.fromkeys(args.years):
        path = out / f"year_{year}.json"
        worker = spawn(
            target=build_year,
            args=(year, out, args.chunks, args.taxsim_overlays),
        )
        worker.start()
        worker.join()
        if worker.exitcode or not path.is_file():
            record["failed_checks"].append(f"{year} build failed")
            continue
        part = json.loads(path.read_text())
        if part.pop("environment", None) != environment:
            record["failed_checks"].append(f"{year} built from other code")
            continue
        for key in ("inputs", "overlays"):
            record[key].update(part.pop(key))
        for problem in part.pop("failed_checks"):
            record["failed_checks"].append(f"{year} {problem}")
        for key, value in part.items():
            record.setdefault(key, {})[year] = value
    record["built_at"] = datetime.now(UTC).isoformat()
    manifest = out / "policyengine_us_build.json"
    manifest.write_text(json.dumps(record, indent=2) + "\n")
    pending.unlink()
    for problem in record["failed_checks"]:
        print(problem, file=sys.stderr)
    return int(bool(record["failed_checks"]))


if __name__ == "__main__":
    raise SystemExit(main())
