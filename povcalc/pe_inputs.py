"""Map CPS ASEC records to annual PolicyEngine US inputs.

The model starts from the benefits CPS records, checks who is eligible and
calculates how much. For some conditions CPS can't show, such as an SSI
disability finding, it takes reported receipt as proof.
"""

import numpy as np
import pandas as pd

from .asec import (
    PERSON_INCOME_COLUMNS,
    cannot_work,
    dependent_ancestors,
    unlisted_survivor_income,
)

_DISABILITY = "PEDISDRS PEDISEAR PEDISEYE PEDISOUT PEDISPHY PEDISREM".split()
CPS_HOUSEHOLD_COLUMNS = ("H_SEQ", "GESTFIPS", "GTCO", "HSUP_WGT")
# Whether children usually ate a school lunch, whether any got it free or at
# a reduced price, how many did, and whether the household got Summer EBT or
# SNAP. Only the benefit pass reads these. The 2025 survey added HESEBT_YN.
CPS_LUNCH_COLUMNS = ("HHOTLUN", "HFLUNCH", "HFLUNNO", "HESEBT_YN", "HFOODSP")
# What Census adds to SPM_SCHLUNCH for Summer EBT, by reference year. Its
# 2024 poverty report (P60-287, appendix B, "School Lunch Methodology" and
# endnote 3) gives the amount per child and says it goes to households that
# report Summer EBT but not SNAP in participating states, Oklahoma included.
# The report doesn't list the states. In the 2025 survey file, no such
# household has it in AL, AK, FL, GA, IA, SC, TX, UT or WY. The file doesn't
# settle ID, MS and SD, which are assumed not to have participated.
# To separate another year's, add its amount and states from Census's report.
SUMMER_EBT = {
    2024: dict(
        per_child=120,
        states_without=(1, 2, 12, 13, 16, 19, 28, 45, 46, 48, 49, 56),
    )
}
CPS_PERSON_COLUMNS = (
    *PERSON_INCOME_COLUMNS,
    *_DISABILITY,
    *"""PH_SEQ PF_SEQ P_SEQ A_LINENO A_SPOUSE A_AGE A_SEX TAX_ID DEP_STAT SPM_ID
    PEPAR1 PEPAR2 A_HSCOL A_FTPT RSNNOTW HRSWK WKSWORK TRDINT_VAL CAP_VAL
    PEN_SC1 PEN_SC2 PEN_VAL1 PEN_VAL2 DST_SC1 DST_SC2 DST_VAL1 DST_VAL2
    SUR_SC1 SUR_SC2 SUR_VAL1 SUR_VAL2
    RESNSS1 RESNSS2 RESNSSI1 RESNSSI2 PAW_TYP DIS_SC1 DIS_SC2 DIS_VAL1 DIS_VAL2
    OI_OFF PHIP_VAL PMED_VAL POTC_VAL CHSP_VAL SPM_CHILDCAREXPNS
    SPM_SNAPSUB SPM_WICVAL SPM_SCHLUNCH SPM_CAPHOUSESUB WICYN CAID""".split(),
)

_DIRECT = {
    "WSAL_VAL": "employment_income",
    "SEMP_VAL": "self_employment_income",
    "FRSE_VAL": "farm_operations_income",
    "UC_VAL": "unemployment_compensation",
    "VET_VAL": "veterans_benefits",
    "ED_VAL": "educational_assistance",
    "CSP_VAL": "child_support_received",
    "PHIP_VAL": "health_insurance_premiums_without_medicare_part_b",
    "PMED_VAL": "other_medical_expenses",
    "POTC_VAL": "over_the_counter_health_expenses",
    "CHSP_VAL": "child_support_expense",
}
_WITHDRAWALS = {
    1: "taxable_401k_distributions",
    2: "taxable_403b_distributions",
    3: "tax_exempt_ira_distributions",
    4: "taxable_ira_distributions",
    5: "keogh_distributions",
    6: "taxable_sep_distributions",
}
_SS = {
    "retirement": [1],
    "disability": [2],
    "survivors": [3, 5],
    "dependents": [4, 6, 7],
}


def read_policy(system, year):
    """Read the parameters and grant entities used by build_tables."""

    def at(path, as_of=year):
        return system.parameters.get_child(path)(f"{as_of}-01-01")

    def share(first, second):
        # 2023 is the last year the IRS has published.
        as_of = min(year, 2023)
        a = at(f"calibration.gov.irs.soi.{first}", as_of)
        b = at(f"calibration.gov.irs.soi.{second}", as_of)
        return a / (a + b)

    shares = {
        "interest": share(
            "taxable_interest_income", "tax_exempt_interest_income"
        ),
        "dividends": share(
            "qualified_dividend_income", "non_qualified_dividend_income"
        ),
        "capital_gains": share(
            "long_term_capital_gains", "short_term_capital_gains"
        ),
    }
    grants = set(at("gov.usda.snap.income.sources.unearned_spm_unit"))
    grants.update(
        at("gov.household.census_money_income_sources.public_assistance")
    )
    grants -= {
        "tanf",
        "general_assistance",
        "snap_reported_unit_cash_assistance",
    }
    return {
        "aged": at("gov.ssa.ssi.eligibility.aged_threshold"),
        "retirement_age": at("gov.ssa.social_security.minimum_retirement_age"),
        "dependent_age": at("gov.irs.dependent.ineligible_age.non_student"),
        "student_age": at("gov.irs.dependent.ineligible_age.student"),
        "ssi_student_age": at(
            "gov.ssa.ssi.income.exclusions.blind_or_disabled_working_student.age_limit"
        ),
        "wic_child_age": at("gov.usda.wic.age_limit.child"),
        "shares": shares,
        "grants_off": {
            name: system.variables[name].entity.key for name in sorted(grants)
        },
    }


def _income_and_expenses(p, shares, retirement_age, mode="tax"):
    if mode not in ("tax", "benefit"):
        raise ValueError(f"Unknown PolicyEngine input mode: {mode!r}")

    def paid(kind, *sources):
        return sum(
            p[f"{kind}_VAL{i}"].where(p[f"{kind}_SC{i}"].isin(sources), 0)
            for i in (1, 2)
        )

    income = {name: p[col] for col, name in _DIRECT.items()}
    # INT_VAL adds interest credited inside retirement accounts, which isn't
    # taxed until it is withdrawn.
    interest = p.TRDINT_VAL * shares["interest"]
    dividends = p.DIV_VAL * shares["dividends"]
    gains = p.CAP_VAL * shares["capital_gains"]
    income["taxable_interest_income"] = interest
    income["tax_exempt_interest_income"] = p.TRDINT_VAL - interest
    income["qualified_dividend_income"] = dividends
    income["non_qualified_dividend_income"] = p.DIV_VAL - dividends
    if mode == "benefit":
        # Benefits read interest_income and dividend_income directly, so each
        # OI_OFF investment code keeps its own statutory program treatment.
        income["interest_income"] = p.TRDINT_VAL + p.OI_VAL.where(
            p.OI_OFF == 5, 0
        )
        income["dividend_income"] = p.DIV_VAL + p.OI_VAL.where(
            p.OI_OFF == 6, 0
        )
    else:
        # Tax pass: benefits read the aggregate while federal tax reads the
        # two interest components, leaving OI_OFF 5 and 6 untaxed federally.
        income["interest_income"] = p.TRDINT_VAL + p.OI_VAL.where(
            p.OI_OFF.isin([5, 6]), 0
        )
    income["long_term_capital_gains"] = gains
    income["short_term_capital_gains"] = p.CAP_VAL - gains

    # Census taxes survivor payments according to their source.
    private = paid("SUR", 1, 9, 10)
    public = paid("SUR", 2, 4)
    military = paid("SUR", 3)
    railroad = paid("SUR", 5)
    sur_estates = paid("SUR", 8)
    oi_estates = p.OI_VAL.where(p.OI_OFF == 8, 0)
    oi_rent = p.OI_VAL.where(p.OI_OFF == 7, 0)
    oi_pension = p.OI_VAL.where(p.OI_OFF == 2, 0)
    oi_strike = p.OI_VAL.where(p.OI_OFF == 12, 0)
    oi_other = p.OI_VAL.where(~p.OI_OFF.isin([2, 5, 6, 7, 8, 12, 20]), 0)
    untaxed_pen_dst = sum(
        p[f"PEN_VAL{i}"].mask(p[f"PEN_SC{i}"].isin(range(1, 9)), 0)
        + p[f"DST_VAL{i}"].mask(p[f"DST_SC{i}"].isin(range(1, 8)), 0)
        for i in (1, 2)
    )
    income["survivor_benefits"] = (
        p.SUR_VAL1
        + p.SUR_VAL2
        - (private + public + military + railroad + sur_estates)
    )
    income["taxable_private_pension_income"] = (
        paid("PEN", 1, 2, 8)
        + p.ANN_VAL
        + paid("DST", 7)
        + private
        + unlisted_survivor_income(p)
    )
    income["taxable_public_pension_income"] = paid("PEN", 3, 4, 5) + public
    income["military_retirement_pay"] = paid("PEN", 6)
    income["military_retirement_pay_survivors"] = military
    for code, name in _WITHDRAWALS.items():
        income[name] = paid("DST", code)
    if mode == "tax":
        # Route estates and trusts (SUR 8, OI 8) to estate_income so federal
        # tax + NIIT apply without QBI, and Michigan floors Schedule E
        # business/trust lines separately from rental losses. OI_OFF 2
        # (private pensions) goes to tax_exempt_private_pension_income so it
        # stays untaxed federally while counting in Michigan resources without
        # the $300 gift exclusion.
        income["estate_income"] = sur_estates + oi_estates
        # The EITC's investment income limit counts the passive part, which
        # CPS doesn't record. Count all of it, as the TAXSIM option does.
        income["passive_estate_income"] = income["estate_income"]
        income["tax_exempt_private_pension_income"] = (
            untaxed_pen_dst + oi_pension
        )
    else:
        # Benefit pass: route estates/trusts (SUR 8, OI 8), strike pay
        # (OI 12) and remaining untaxed OI_OFF into
        # tax_exempt_private_pension_income (which feeds pension_income) so
        # SSI, SNAP, WIC, school meals and state TANF (including CO, DC, IL,
        # MA, MT, NC and SC without rental-loss netting) all count them.
        income["estate_income"] = pd.Series(0.0, index=p.index)
        income["passive_estate_income"] = pd.Series(0.0, index=p.index)
        income["tax_exempt_private_pension_income"] = (
            untaxed_pen_dst
            + oi_pension
            + sur_estates
            + oi_estates
            + oi_strike
            + oi_other
        )

    workers = paid("DIS", 1)
    rail_disability = paid("DIS", 6)
    disability = p.DSAB_VAL - workers - rail_disability
    employer = paid("DIS", 2, 3, 5)
    income["workers_compensation"] = p.WC_VAL + workers
    income["disability_benefits"] = disability
    income["tax_exempt_disability_benefits"] = (
        disability - employer - paid("DIS", 4, 9, 10)
    )
    income["disability_benefits_before_minimum_retirement_age"] = (
        employer.where(p.A_AGE < retirement_age, 0)
    )

    reasons = p[["RESNSS1", "RESNSS2"]]
    childrens = reasons.eq(7).any(axis=1) & reasons.isin([0, 7]).all(axis=1)
    ss = p.SS_VAL.mask(childrens, 0) if mode == "tax" else p.SS_VAL
    reason = p.RESNSS1.where(p.RESNSS1.isin(range(1, 8)), p.RESNSS2)
    reason = reason.where(
        reason.isin(range(1, 8)), np.where(p.A_AGE >= retirement_age, 1, 2)
    )
    for name, codes in _SS.items():
        income[f"social_security_{name}"] = ss.where(reason.isin(codes), 0)
    income["social_security_retirement"] += paid("PEN", 7)
    income["social_security_survivors"] += railroad
    income["social_security_disability"] += rail_disability

    # SNAP and school meals floor rent before counting royalties/rents (OI 7).
    income["rental_income"] = p.RNT_VAL + oi_rent
    program_rent = p.RNT_VAL.clip(lower=0) + oi_rent
    income["snap_rental_income"] = program_rent
    income["school_meal_net_rental_income"] = program_rent
    income["alimony_income"] = p.OI_VAL.where(p.OI_OFF == 20, 0)
    income["financial_assistance"] = p.FIN_VAL
    if mode == "tax":
        income["strike_benefits"] = oi_strike
        # Keep children's Social Security and remaining untaxed other income
        # off federal/state tax returns and state credits (PA SP, MI HHC,
        # NM LICTR) while conserving census_money_income.
        income["pfml_benefits"] = oi_other + p.SS_VAL.where(childrens, 0)
    else:
        # Strike pay is routed via tax_exempt_private_pension_income above so
        # SNAP and state TANF count it alongside SSI, WIC and school meals.
        income["strike_benefits"] = pd.Series(0.0, index=p.index)
        income["pfml_benefits"] = pd.Series(0.0, index=p.index)
    income["general_assistance"] = p.PAW_VAL.where(p.PAW_TYP == 2, 0)
    return pd.DataFrame(income, dtype=float)


def _child_ssi(p):
    """SSI paid for a child, which CPS records on an adult."""
    return p.RESNSSI1.isin([3, 4]) | p.RESNSSI2.isin([3, 4])


def schoolchildren(p):
    """The ages the model counts as in school from kindergarten on."""
    return p.A_AGE.between(5, 17)


def _lunch_units(p, households):
    """Each SPM unit's Census lunch value and its household's answers."""
    units = p.groupby("SPM_ID", sort=False)
    home = units.PH_SEQ.first()
    answers = households.drop_duplicates("H_SEQ").set_index("H_SEQ")
    out = answers.reindex(home).set_axis(home.index)
    out["PH_SEQ"] = home
    out["census"] = units.SPM_SCHLUNCH.max().astype(float)
    # Units in a household where a child got a free or reduced-price lunch.
    out["modeled"] = (out.census > 0) & (out.HFLUNCH == 1)
    return out


def school_lunch(persons, households, year):
    """Split each SPM unit's Census school lunch value by what it pays for.

    SPM_SCHLUNCH values free, reduced-price and full-price lunches, and adds
    Summer EBT for households without SNAP. The model pays the value of free
    and reduced-price lunches above the paid rate, for every schoolchild in
    the unit, and has no Summer EBT. So:

    - modeled: units in a household where a child got a free or reduced-price
      lunch. The model's amount replaces the lunches in the Census value.
    - share: the share of the household's schoolchildren who got one, which
      scales the model's amount. HFLUNNO covers the household, so its SPM
      units get the same share.
    - kept: the Summer EBT in the Census value. That is all of it where no
      child usually ate a school lunch. Where one did, it is the amount
      SUMMER_EBT gives, or nothing in a year SUMMER_EBT leaves out.
    - rule: the amount SUMMER_EBT gives, for every unit, to check.
    """
    p, u = persons, _lunch_units(persons, households)
    children = u.PH_SEQ.map(schoolchildren(p).groupby(p.PH_SEQ).sum())
    share = (u.HFLUNNO / children.replace(0, np.nan)).clip(upper=1).fillna(0)
    ate = u.HHOTLUN == 1
    summer_ebt = (u.HESEBT_YN == 1) & (u.HFOODSP != 1)
    rule = pd.Series(np.nan, index=u.index)
    if year in SUMMER_EBT:
        census = SUMMER_EBT[year]
        # The survey asks about Summer EBT for children aged 5 to 18, and
        # Census counts each one, whether or not they ate a school lunch.
        young = p.A_AGE.between(5, 18).groupby(p.SPM_ID, sort=False).sum()
        pays = summer_ebt & ~u.GESTFIPS.isin(census["states_without"])
        rule = (census["per_child"] * young).where(pays, 0).astype(float)
    return u[["census", "modeled"]].assign(
        share=share.where(u.modeled, 0.0),
        kept=u.census.where(~ate, np.minimum(rule.fillna(0), u.census)),
        rule=rule,
        ate=ate,
        summer_ebt=summer_ebt,
    )


def build_tables(persons, households, policy, mode="tax"):
    """Keep people in source order and units in order of first appearance.

    policy["shares"] supplies the taxable, qualified and long-term fractions
    under interest, dividends and capital_gains, respectively.
    mode="tax" builds inputs for tax overlays; mode="benefit" builds inputs
    for transfer overlays (SNAP, TANF, SSI, WIC and school meals).
    """
    lunch_columns = CPS_LUNCH_COLUMNS if mode == "benefit" else ()
    for frame, columns in (
        (persons, CPS_PERSON_COLUMNS),
        (households, (*CPS_HOUSEHOLD_COLUMNS, *lunch_columns)),
    ):
        missing = set(columns) - set(frame)
        if missing:
            raise ValueError(f"Missing CPS columns: {sorted(missing)}")
    p = persons.reset_index(drop=True)
    if ((p.PAW_VAL > 0) & ~p.PAW_TYP.isin([1, 2, 3])).any():
        raise ValueError("Unknown PAW_TYP with positive PAW_VAL")

    person = _income_and_expenses(
        p, policy["shares"], policy["retirement_age"], mode=mode
    )
    base = p.PH_SEQ.astype(int) * 100
    person["person_id"] = base + p.A_LINENO.astype(int)
    for i in (1, 2):
        line = p[f"PEPAR{i}"]
        person[f"parent_{i}_id"] = (base + line).where(line > 0, 0).astype(int)
    spouse = np.maximum(p.A_LINENO, p.A_SPOUSE)
    links = {
        "household": p.PH_SEQ,
        "tax_unit": p.TAX_ID,
        "spm_unit": p.SPM_ID,
        "family": base + p.PF_SEQ,
        "marital_unit": (base + spouse).rank(method="dense"),
    }
    tables = {"person": person}
    for entity, ids in links.items():
        ids = ids.astype(int)
        person[f"person_{entity}_id"] = ids
        tables[entity] = pd.DataFrame({f"{entity}_id": ids.unique()})

    household = tables["household"]
    h = households.drop_duplicates("H_SEQ").set_index("H_SEQ")
    h = h.loc[household.household_id].reset_index(drop=True)
    state, county = h.GESTFIPS.astype(int), h.GTCO.astype(int)
    household["household_weight"] = h.HSUP_WGT / 100
    household["state_fips"] = state
    household["county_fips"] = (
        (state * 1000 + county).astype(str).str.zfill(5).where(county != 0, "")
    )

    child_ssi = _child_ssi(p)
    own = (p.SSI_VAL > 0) & ~child_ssi
    disability = own & (p.A_AGE < policy["aged"])
    person["age"] = p.A_AGE.astype(float)
    person["is_female"] = p.A_SEX == 2
    person["is_household_head"] = p.P_SEQ == 1
    # CPS names each unit's filers: 0, 1 or 2, and two always file jointly.
    # The model's age rule would skip filers under 18 and make a unit of
    # only dependents a return of its own.
    filer = p.DEP_STAT == 0
    rank = filer.groupby(p.TAX_ID).cumsum().where(filer, 0)
    person["is_tax_unit_head"] = rank == 1
    person["is_tax_unit_spouse"] = rank == 2
    person["is_tax_unit_dependent"] = p.DEP_STAT > 0
    parent, grandparent = dependent_ancestors(p)
    person["is_parent_of_filer_or_spouse"] = parent
    person["is_grandparent_of_filer_or_spouse"] = grandparent
    person["is_full_time_college_student"] = (p.A_HSCOL == 2) & (p.A_FTPT == 1)
    high_school = (p.A_HSCOL == 1) & (p.A_FTPT == 1)
    older = person.is_tax_unit_dependent & (p.A_AGE >= policy["dependent_age"])
    student_age = older & (p.A_AGE < policy["student_age"])
    # Preserve the model's K–12 imputation and extend it to older dependents
    # still in high school. Keep filers' student status unchanged.
    person["is_full_time_student"] = (
        schoolchildren(p)
        | person.is_full_time_college_student
        | (student_age & high_school)
    )
    # Parents and grandparents can qualify as relatives at any age.
    enrolled = person.is_full_time_student | (p.A_FTPT == 2)
    person["is_permanently_and_totally_disabled"] = (
        older
        & ~(parent | grandparent)
        & ~(student_age & enrolled)
        & cannot_work(p)
    )
    person["weekly_hours_worked_before_lsr"] = p.HRSWK.clip(0).astype(float)
    person["weeks_worked"] = p.WKSWORK.clip(0, 52).astype(int)
    person["is_disabled"] = p[_DISABILITY].eq(1).any(axis=1) | disability
    person["takes_up_ssi_if_eligible"] = own
    person["receives_ssi"] = own
    person["is_ssi_aged_blind_disabled"] = own
    person["meets_ssi_disability_criteria"] = disability
    # SSI counts high school for filers too. Keep the general student flag
    # unchanged for the 2021 EITC. CPS doesn't establish blindness, so use
    # the model's false default for is_blind. It stores eligibility as a float.
    person["is_ssi_blind_or_disabled_working_student_exclusion_eligible"] = (
        (person.get("is_blind", False) | disability)
        & (person.age < policy["ssi_student_age"])
        & (person.is_full_time_student | high_school)
    ).astype(float)
    person["ssi_section_1619a_continuing_recipient"] = disability
    person["medicaid_enrolled"] = p.CAID == 1

    spm = tables["spm_unit"]
    units = p.groupby("SPM_ID", sort=False)
    care = units.SPM_CHILDCAREXPNS.first().to_numpy(float)
    spm["spm_unit_pre_subsidy_childcare_expenses"] = care
    if mode == "tax":
        # CPS records what parents paid after any subsidy. Before 2024 the
        # model would subtract its own subsidy from that again.
        spm["child_care_subsidies"] = 0.0
    cash = p.SSI_VAL.where(child_ssi, 0).groupby(p.SPM_ID, sort=False).sum()
    spm["snap_reported_unit_cash_assistance"] = cash.to_numpy(float)
    tanf = (p.PAW_VAL > 0) & p.PAW_TYP.isin([1, 3])
    spm["receives_tanf"] = tanf.groupby(p.SPM_ID, sort=False).any().to_numpy()
    spm["takes_up_tanf_if_eligible"] = spm.receives_tanf
    snap_units = units.SPM_SNAPSUB.max() > 0
    snap = p.SPM_ID.map(snap_units)
    spm["receives_snap"] = snap_units.to_numpy()
    spm["takes_up_snap_if_eligible"] = spm.receives_snap
    # Taxes don't read school meals, so the tax pass skips the lunch answers.
    spm["takes_up_school_meals_if_eligible"] = (
        _lunch_units(p, households).modeled.to_numpy()
        if mode == "benefit"
        else units.SPM_SCHLUNCH.max().to_numpy() > 0
    )
    spm["receives_housing_assistance"] = (
        units.SPM_CAPHOUSESUB.max().to_numpy() > 0
    )
    person["is_snap_abawd_discretionary_exempt"] = snap
    person["is_snap_employment_training_or_work_incentive_student"] = snap
    young = p.A_AGE < policy["wic_child_age"]
    unit_wic = units.SPM_WICVAL.transform("max") > 0
    wic = (p.WICYN == 1) | (young & unit_wic)
    person["takes_up_wic_if_eligible"] = wic
    person["receives_wic"] = wic
    has_child = young.groupby(p.SPM_ID).transform("any")
    person["is_pregnant"] = (p.WICYN == 1) & ~has_child

    # The model would add these to what CPS already reports: state and county
    # grants, Minnesota's SSI supplement, and Alaska's dividend. Census's
    # school lunch value leaves out breakfast, which is worth nothing at the
    # paid rate.
    for name, entity in policy["grants_off"].items():
        tables[entity][name] = 0.0
    person["mn_msa_person"] = 0.0
    person["takes_up_ak_permanent_fund_dividend_if_eligible"] = False
    person["school_meal_child_breakfast_tier"] = "PAID"
    spm["school_meal_breakfast_tier"] = "PAID"
    return tables


# Keep the income list independent so that a payment sent to a non-income
# variable fails the same check as a missing payment.
_PERSON_INCOMES = """
employment_income self_employment_income farm_operations_income rental_income
estate_income interest_income qualified_dividend_income
non_qualified_dividend_income long_term_capital_gains short_term_capital_gains
taxable_public_pension_income taxable_private_pension_income military_retirement_pay
military_retirement_pay_survivors tax_exempt_private_pension_income
taxable_401k_distributions taxable_403b_distributions tax_exempt_ira_distributions
taxable_ira_distributions keogh_distributions taxable_sep_distributions
social_security_retirement social_security_disability social_security_survivors
social_security_dependents general_assistance unemployment_compensation
workers_compensation disability_benefits pfml_benefits veterans_benefits
survivor_benefits financial_assistance educational_assistance alimony_income
strike_benefits child_support_received miscellaneous_income
""".split()
_BENEFIT_INCOMES = [
    name
    for name in _PERSON_INCOMES
    if name
    not in ("qualified_dividend_income", "non_qualified_dividend_income")
] + ["dividend_income"]


class IncomeMismatch(ValueError):
    def __init__(self, keys):
        self.count = len(keys)
        ids = keys.head().to_records(index=False)
        super().__init__(f"Income mismatch (PH_SEQ, P_SEQ): {ids.tolist()}")


def check_income_conserved(persons, tables, policy, mode="tax"):
    """Reconcile individual income, family links and child SSI pooled for SNAP."""
    if mode not in ("tax", "benefit"):
        raise ValueError(f"Unknown PolicyEngine input mode: {mode!r}")
    p = persons.reset_index(drop=True)
    # CPS totals include the source amounts for pensions, withdrawals,
    # survivor and disability benefits, and interest. Count each amount once.
    expected = p[list(PERSON_INCOME_COLUMNS)].sum(axis=1) + p.CAP_VAL
    expected -= p.INT_VAL - p.TRDINT_VAL
    expected -= p.PAW_VAL.where(p.PAW_TYP.isin([1, 3]), 0)
    expected -= p.SSI_VAL
    person = tables["person"]
    cols = _BENEFIT_INCOMES if mode == "benefit" else _PERSON_INCOMES
    mapped = person.reindex(columns=cols, fill_value=0)
    actual = mapped.sum(axis=1, skipna=False)
    bad = ~np.isclose(actual, expected, atol=1, rtol=0)

    # Totals alone miss equal-dollar swaps and overlapping program inputs.
    earned = sur_estates = untaxed_pen_dst = 0
    exempt = p.DSAB_VAL.copy()
    for i in (1, 2):
        code, amount = p[f"DIS_SC{i}"], p[f"DIS_VAL{i}"]
        earned += amount.where(code.isin([2, 3, 5]), 0)
        exempt -= amount.where(code.isin([1, 2, 3, 4, 5, 6, 9, 10]), 0)
        sur_estates += p[f"SUR_VAL{i}"].where(p[f"SUR_SC{i}"] == 8, 0)
        untaxed_pen_dst += p[f"PEN_VAL{i}"].mask(
            p[f"PEN_SC{i}"].isin(range(1, 9)), 0
        ) + p[f"DST_VAL{i}"].mask(p[f"DST_SC{i}"].isin(range(1, 8)), 0)
    earned = earned.where(p.A_AGE < policy["retirement_age"], 0)
    taxable = p.TRDINT_VAL * policy["shares"]["interest"]
    div_qual = p.DIV_VAL * policy["shares"]["dividends"]
    oi_pension = p.OI_VAL.where(p.OI_OFF == 2, 0)
    oi_rent = p.OI_VAL.where(p.OI_OFF == 7, 0)
    oi_estates = p.OI_VAL.where(p.OI_OFF == 8, 0)
    oi_strike = p.OI_VAL.where(p.OI_OFF == 12, 0)
    oi_other = p.OI_VAL.where(~p.OI_OFF.isin([2, 5, 6, 7, 8, 12, 20]), 0)
    reasons = p[["RESNSS1", "RESNSS2"]]
    childrens = reasons.eq(7).any(axis=1) & reasons.isin([0, 7]).all(axis=1)
    program_rent = p.RNT_VAL.clip(lower=0) + oi_rent
    parent, grandparent = dependent_ancestors(p)
    checks = [
        ("disability_benefits_before_minimum_retirement_age", earned),
        ("tax_exempt_disability_benefits", exempt),
        ("taxable_interest_income", taxable),
        ("tax_exempt_interest_income", p.TRDINT_VAL - taxable),
        ("qualified_dividend_income", div_qual),
        ("non_qualified_dividend_income", p.DIV_VAL - div_qual),
        ("general_assistance", p.PAW_VAL.where(p.PAW_TYP == 2, 0)),
        ("financial_assistance", p.FIN_VAL),
        ("rental_income", p.RNT_VAL + oi_rent),
        ("snap_rental_income", program_rent),
        ("school_meal_net_rental_income", program_rent),
        ("is_parent_of_filer_or_spouse", parent),
        ("is_grandparent_of_filer_or_spouse", grandparent),
    ]
    if mode == "tax":
        investment = p.OI_VAL.where(p.OI_OFF.isin([5, 6]), 0)
        checks.extend(
            [
                ("interest_income", p.TRDINT_VAL + investment),
                ("estate_income", sur_estates + oi_estates),
                # Classifies estate_income, so _PERSON_INCOMES leaves it out.
                ("passive_estate_income", sur_estates + oi_estates),
                (
                    "tax_exempt_private_pension_income",
                    untaxed_pen_dst + oi_pension,
                ),
                ("strike_benefits", oi_strike),
                ("pfml_benefits", oi_other + p.SS_VAL.where(childrens, 0)),
            ]
        )
    else:
        zeros = pd.Series(0.0, index=p.index)
        checks.extend(
            [
                (
                    "interest_income",
                    p.TRDINT_VAL + p.OI_VAL.where(p.OI_OFF == 5, 0),
                ),
                (
                    "dividend_income",
                    p.DIV_VAL + p.OI_VAL.where(p.OI_OFF == 6, 0),
                ),
                ("estate_income", zeros),
                ("passive_estate_income", zeros),
                ("strike_benefits", zeros),
                ("pfml_benefits", zeros),
                (
                    "tax_exempt_private_pension_income",
                    untaxed_pen_dst
                    + oi_pension
                    + sur_estates
                    + oi_estates
                    + oi_strike
                    + oi_other,
                ),
            ]
        )
    bad |= person.get("miscellaneous_income", 0) != 0
    for name, amount in checks:
        bad |= person.get(name, np.nan) != amount

    child = p.SSI_VAL.where(_child_ssi(p), 0)
    totals = child.groupby(p.SPM_ID).sum()
    spm = tables["spm_unit"].set_index("spm_unit_id").reindex(totals.index)
    cash = spm.get("snap_reported_unit_cash_assistance", 0)
    wrong = ~np.isclose(cash, totals, atol=1, rtol=0)
    reporters = (child > 0) | (p.SPM_ID.map(totals) == 0)
    bad = bad | (reporters & p.SPM_ID.isin(totals.index[wrong]))
    if bad.any():
        raise IncomeMismatch(p.loc[bad, ["PH_SEQ", "P_SEQ"]])
