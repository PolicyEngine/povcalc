"""Run synthetic CPS households through the pinned PolicyEngine US."""

from importlib.metadata import distributions
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from povcalc import pe_inputs as pe
from scripts import build_policyengine_overlays as build
from scripts.build_taxsim_overlays import _taxable_income

PINS = Path(__file__).parents[1] / "scripts/requirements-policyengine.txt"
INSTALLED = {f"{d.name}=={d.version}" for d in distributions()}
if not INSTALLED.issuperset(PINS.read_text().split()):
    pytest.skip("needs the pinned PolicyEngine US", allow_module_level=True)

from policyengine_us import Microsimulation
from policyengine_us.data.dataset_schema import USSingleYearDataset
from policyengine_us.system import system
from policyengine_us.tools.calculate_chunked import calculate_chunked

STATES = [f for f in range(1, 57) if f not in (3, 7, 14, 43, 52)]
CA_COUNTIES = (1, 13, 37, 41, 59, 65, 71, 75, 81, 85)
CHILD_SSI = 6_000
HOUSEHOLD_COLUMNS = [*pe.CPS_HOUSEHOLD_COLUMNS, *pe.CPS_LUNCH_COLUMNS]
# pe.CPS_LUNCH_COLUMNS: every child got a free lunch, with no Summer EBT.
FREE_LUNCH = (1, 1, 9, 2, 2)
FILER = dict(
    WSAL_VAL=30_000,
    FRSE_VAL=5_000,
    INT_VAL=3_000,
    TRDINT_VAL=1_000,
    PNSN_VAL=4_000,
    PEN_SC1=1,
    PEN_VAL1=2_500,
    PEN_SC2=3,
    PEN_VAL2=1_500,
    CAP_VAL=1_000,
)


def _single_source_filers(policy, year):
    # Give each single filer enough income to make Social Security taxable
    # even when it's their only income.
    ss = system.parameters.get_child("gov.irs.social_security.taxability")(
        f"{year}-01-01"
    )
    amount = int(
        ss.threshold.adjusted_base.main.SINGLE / ss.combined_income_ss_fraction
    )
    sources = {
        "own-ss": dict(SS_VAL=amount, RESNSS1=1),
        "child-ss": dict(SS_VAL=amount, RESNSS1=7),
    }
    totals = dict(
        PEN="PNSN_VAL", DST="DBTN_VAL", SUR="SRVS_VAL", DIS="DSAB_VAL"
    )
    for kind, total in totals.items():
        for code in range(11):
            sources[f"{kind}-{code}"] = {
                f"{kind}_SC1": code,
                f"{kind}_VAL1": amount,
                total: amount,
            }
    for code in range(21):
        sources[f"OI-{code}"] = dict(OI_VAL=amount, OI_OFF=code)
    age = policy["retirement_age"]
    return {
        f"{name}-{years}": dict(fields, A_AGE=years)
        for years in (age - 1, age + 1)
        for name, fields in sources.items()
    }


def _population(policy, year, mode="tax"):
    rows, homes = [], {}

    def home(name, *members, state=39, county=0, **reports):
        # Each household has one family, tax unit and SPM unit.
        h = len(homes) + 1
        homes[name] = (h, state, county, 250, *FREE_LUNCH)
        for line, member in enumerate(members, 1):
            row = dict(
                PH_SEQ=h,
                PF_SEQ=1,
                TAX_ID=h,
                SPM_ID=h,
                P_SEQ=line,
                A_LINENO=line,
                A_SEX=1,
                A_AGE=35,
            )
            rows.append(row | reports | member)

    def child(age, **fields):
        return dict(A_AGE=age, DEP_STAT=1, PEPAR1=1, **fields)

    older = dict(A_AGE=policy["aged"] + 5)
    schoolchild = child(9)
    parent = dict(PAW_VAL=2_000, PAW_TYP=1)
    mother = dict(A_SEX=2, WICYN=1)
    ssi = dict(SSI_VAL=5_000, RESNSSI1=1)
    for state in STATES:
        home(f"aged-{state}", older, state=state)
        home(f"disabled-{state}", dict(PEDISPHY=1), schoolchild, state=state)
        home(
            f"reports-{state}",
            mother | parent | ssi,
            child(policy["wic_child_age"] - 1, CAID=1),
            schoolchild,
            state=state,
            SPM_SNAPSUB=2_000,
            SPM_WICVAL=500,
            SPM_SCHLUNCH=500,
        )

    dc_age = system.parameters.get_child(
        "gov.states.dc.dhs.power.age_threshold.older"
    )(f"{year}-01-01")
    home(
        "grant-DC", dict(A_AGE=dc_age), schoolchild, state=11, SPM_SNAPSUB=500
    )
    wa_ages = system.parameters.get_child(
        "gov.states.wa.dshs.sfa.student_pathway.age_eligible"
    )(f"{year}-01-01")
    pupil = dict(A_AGE=wa_ages.thresholds[1], A_HSCOL=1, A_FTPT=1)
    home("grant-WA", pupil, state=53, SPM_SNAPSUB=500)
    for state in (8, 22, 25, 36):
        home(f"grant-{state}", older, state=state, SPM_SNAPSUB=500)
    for county in CA_COUNTIES:
        home(
            f"grant-CA-{county}",
            older,
            state=6,
            county=county,
            SPM_SNAPSUB=500,
        )

    home("younger", ssi | dict(PEDISEYE=2))
    home("single", older | ssi)
    for code in (5, 6):
        home(f"ssi-oi-{code}", older | ssi | dict(OI_OFF=code, OI_VAL=1_200))
    for state, age, amount in ((26, 40, 1_200), (29, older["A_AGE"], 60)):
        home(
            f"dependent-oi-{state}",
            dict(A_AGE=age, WSAL_VAL=4_000),
            child(16, OI_OFF=5, OI_VAL=amount),
            state=state,
        )
    home("tanf-oi", parent | dict(OI_OFF=6, OI_VAL=1_200), child(0))
    home(
        "tanf-interest",
        parent | dict(INT_VAL=1_200, TRDINT_VAL=1_200),
        child(0),
    )
    retired = older | dict(SS_VAL=12_000, RESNSS1=1)
    home("snap-oi", retired | dict(OI_OFF=5, OI_VAL=1_200), SPM_SNAPSUB=500)
    for code in (7, 8):
        home(
            f"rent-loss-{code}",
            retired | dict(OI_OFF=code, OI_VAL=1_200, RNT_VAL=-1_200),
            SPM_SNAPSUB=500,
        )
    for state in (39, 48):
        home(
            f"trust-loss-{state}",
            dict(
                WSAL_VAL=35_000,
                RNT_VAL=-8_000,
                SUR_SC1=8,
                SUR_VAL1=8_000,
                SRVS_VAL=8_000,
            ),
            schoolchild,
            state=state,
            SPM_SCHLUNCH=500,
        )
    trust = dict(SUR_SC1=8, SUR_VAL1=1_200, SRVS_VAL=1_200)
    home("il-trust", parent | trust, schoolchild, state=17)
    home("il-rent", parent | dict(RNT_VAL=1_200), schoolchild, state=17)
    estate = retired | trust
    home("estate", estate, SPM_SNAPSUB=500)
    home("estate-loss", estate | dict(RNT_VAL=-1_200), SPM_SNAPSUB=500)
    home(
        "couple",
        older | ssi | dict(A_SPOUSE=2),
        older | dict(A_SPOUSE=1, A_SEX=2),
    )
    for amount in (0, CHILD_SSI):
        adult = parent | dict(SSI_VAL=amount, RESNSSI1=3 if amount else 0)
        home(f"child-ssi-{amount}", adult, schoolchild, SPM_SNAPSUB=2_000)
    student = dict(A_HSCOL=2, A_FTPT=1)
    home("student", student | dict(A_AGE=21), SPM_SNAPSUB=1_000)
    home("childless", {}, SPM_SNAPSUB=1_000)
    home("pregnant", mother, SPM_WICVAL=400)
    home("mother", mother, child(0), SPM_WICVAL=400)
    home("lunch", {}, schoolchild, SPM_SCHLUNCH=500, SPM_CHILDCAREXPNS=750)
    home("alaska", dict(WSAL_VAL=FILER["WSAL_VAL"]), state=2)
    home("filer", FILER)
    ages = system.parameters.get_child("gov.irs.dependent.ineligible_age")(
        f"{year}-01-01"
    )
    earner = dict(A_AGE=45, WSAL_VAL=15_000, HRSWK=25, WKSWORK=48)
    for age in range(ages.non_student, ages.student):
        home(f"college-{age}", earner, child(age, **student))
        home(f"nonstudent-{age}", earner, child(age))
    for school in (1, 2):
        home(
            f"mi-student-{school}",
            dict(A_AGE=45, WSAL_VAL=50_000),
            child(ages.non_student, A_HSCOL=school, A_FTPT=1),
            state=26,
        )

    # The one-child phaseout starts above the childless credit's income limit.
    start = system.parameters.get_child(
        "gov.irs.credits.eitc.phase_out.start"
    )(f"{year}-01-01")
    worker = dict(A_AGE=50, WSAL_VAL=start.amounts[1])
    home("adult-dependent", worker, child(30, RSNNOTW=1))
    home("part-time", worker, child(21, A_HSCOL=2, A_FTPT=2))
    home(
        "disabled-parent",
        dict(A_AGE=30, WSAL_VAL=20_000, PEPAR1=2),
        dict(A_AGE=55, DEP_STAT=1, PEDISPHY=1),
    )
    for name, filer in _single_source_filers(policy, year).items():
        home(name, filer)

    # Exercise income and expense inputs that otherwise only carry zeros.
    income = {c: i * 100 for i, c in enumerate(pe.PERSON_INCOME_COLUMNS, 1)}
    income.update(
        SSI_VAL=0,
        PAW_TYP=2,
        PEN_SC1=6,
        PEN_VAL1=income["PNSN_VAL"],
        DST_VAL1=income["DBTN_VAL"],
        PHIP_VAL=350,
        PMED_VAL=200,
        POTC_VAL=50,
        CHSP_VAL=400,
        SPM_CAPHOUSESUB=900,
    )
    for code, reason in enumerate((12, 20, 99, 12, 20, 99), 1):
        sources = dict(DST_SC1=code, RESNSS1=code, OI_OFF=reason)
        home(f"income-{code}", older | income | sources)

    persons = (
        pd.DataFrame(rows, columns=pe.CPS_PERSON_COLUMNS).fillna(0).astype(int)
    )
    households = pd.DataFrame.from_dict(
        homes, orient="index", columns=HOUSEHOLD_COLUMNS
    )
    tables = pe.build_tables(persons, households, policy, mode=mode)
    pe.check_income_conserved(persons, tables, policy, mode=mode)
    return tables, households.index


class Model:
    def __init__(self, year, omit=None, mode="tax"):
        self.year = year
        self.mode = mode
        self.months = [f"{year}-{month:02d}" for month in range(1, 13)]
        self.policy = pe.read_policy(system, year)
        self.tables, self.homes = _population(self.policy, year, mode=mode)
        self.people = self.homes[self.tables["person"].person_household_id - 1]
        drop = [omit] if omit else []
        if omit == "grants":
            drop = list(self.policy["grants_off"])
        elif omit == "take-up":
            drop = [
                name
                for table in self.tables.values()
                for name in table
                if name.startswith("takes_up_")
            ]
        data = {
            entity: table.drop(columns=drop, errors="ignore")
            for entity, table in self.tables.items()
        }
        dataset = USSingleYearDataset(**data, time_period=year)
        self.sim = Microsimulation(dataset=dataset, dataset_end_year=year)

    def calculate(self, name, period):
        return np.asarray(self.sim.calculate(name, period, use_weights=False))

    def amounts(self, name, period=None):
        person = system.variables[name].entity.key == "person"
        return pd.Series(
            self.calculate(name, period or self.year),
            index=self.people if person else self.homes,
            name=name,
        )


@pytest.fixture(scope="module", params=[2024, 2025])
def model_pair(request):
    return Model(request.param, mode="tax"), Model(
        request.param, mode="benefit"
    )


@pytest.fixture(scope="module")
def model(model_pair):
    return model_pair[0]


@pytest.fixture(scope="module")
def benefit_model(model_pair):
    return model_pair[1]


def test_every_input_reaches_the_model(model, benefit_model):
    for m in (model, benefit_model):
        build.validate_names(m.tables, system)
        assert not build.check_inputs(m.sim, m.tables, m.year)


def _assert_zero(amounts):
    assert not amounts.empty
    assert (amounts == 0).all(), amounts[amounts != 0]


def test_no_report_no_benefit(benefit_model):
    ssi = system.parameters.get_child(
        "gov.household.census_money_income_sources.supplemental_security_income"
    )(f"{benefit_model.year}-01-01")
    homes = benefit_model.homes[
        benefit_model.homes.str.startswith(("aged-", "disabled-"))
    ]
    for name in (
        "snap",
        "tanf",
        "wic",
        "free_school_meals",
        "reduced_price_school_meals",
        *ssi,
    ):
        _assert_zero(benefit_model.amounts(name).loc[homes])


def test_no_unreported_grants(benefit_model):
    homes = benefit_model.homes[benefit_model.homes.str.startswith("grant-")]
    for month in benefit_model.months:
        _assert_zero(
            benefit_model.amounts("snap_unearned_income", month).loc[homes]
        )


def test_reporters_are_paid(benefit_model, capsys):
    homes = [f"reports-{state}" for state in STATES]
    states = benefit_model.amounts("state_code").loc[homes]
    for name in ("snap", "ssi", "tanf", "wic", "free_school_meals"):
        paid = benefit_model.amounts(name).groupby(level=0).sum().loc[homes]
        if name in ("snap", "ssi"):
            assert (paid > 0).all(), states[paid <= 0]
        else:
            with capsys.disabled():
                print(
                    f"{benefit_model.year} {name} zero in "
                    f"{states[paid == 0].tolist()}"
                )
            assert (paid > 0).sum() > len(STATES) / 2


def test_ssi_status(benefit_model):
    ssi = benefit_model.amounts("ssi")
    assert ssi["younger"] > 0
    assert ssi["single"] > 0
    assert ssi["couple"].tolist() == [ssi["single"], 0]


def test_high_school_student_ssi_and_eitc():
    homes = []
    for age in range(17, 23):
        student = dict(
            A_AGE=age,
            A_HSCOL=1,
            A_FTPT=1,
            WSAL_VAL=6_000,
            SSI_VAL=5_000,
            RESNSSI1=1,
        )
        homes.append([student])
        homes.append([dict(A_AGE=45), student | dict(DEP_STAT=1, PEPAR1=1)])
    people, households = _cps(homes)
    tables = pe.build_tables(
        people, households, pe.read_policy(system, 2025), mode="benefit"
    )
    results = build.run_year(tables, 2025, dict(ssi=["ssi"]), 1)
    ssi = results.entities["person"].ssi[people.WSAL_VAL > 0]
    assert ssi.tolist() == [11_604] * 10 + [9_114] * 2

    # The 2021 childless EITC student rule concerns postsecondary study.
    tables = pe.build_tables(people, households, pe.read_policy(system, 2021))
    results = build.run_year(tables, 2021, dict(tax=["eitc"]), 1)
    independent = results.entities["tax_unit"].eitc.iloc[::2]
    assert independent.iloc[2:5].tolist() == [918] * 3


def test_other_interest_and_dividends(model, benefit_model):
    homes = ["ssi-oi-5", "ssi-oi-6"]
    ssi = benefit_model.amounts("ssi")
    assert (ssi.loc[homes] == ssi["single"]).all() and ssi["single"] > 0
    for name in (
        "irs_gross_income",
        "eitc_relevant_investment_income",
        "taxable_ss_magi",
        "medicaid_magi",
        "medicare_irmaa_tax_year_magi",
    ):
        _assert_zero(model.amounts(name).loc[homes])
    _assert_zero(benefit_model.amounts("ssi_unearned_income").loc[homes])
    # Pin the model's uniform interest treatment. Ohio excludes savings
    # interest from SNAP (OAC 5101:4-4-13), a distinction the model does
    # not make (policyengine-us#12523): this pins the model, not the law.
    for name in ("snap_unearned_income", "wic_countable_income"):
        income = benefit_model.amounts(name)
        assert (income.loc[homes] - income["single"] == 1_200).all()
    snap = benefit_model.amounts("snap")
    assert snap["snap-oi"] == snap["estate"] > 0
    tanf = benefit_model.amounts("tanf")
    assert tanf["tanf-oi"] == tanf["tanf-interest"] > 0


def test_dependent_interest_credit_income(model):
    assert model.amounts("mi_household_resources")["dependent-oi-26"] == 4_000
    assert model.amounts("mo_ptc_gross_income")["dependent-oi-29"] == 4_000


def test_snap_estate_with_rental_loss(model, benefit_model):
    homes = ["estate", "estate-loss", "rent-loss-7", "rent-loss-8"]
    for month in benefit_model.months:
        income = benefit_model.amounts("snap_unearned_income", month)
        assert (income.loc[homes] == (12_000 + 1_200) / 12).all()
    snap = benefit_model.amounts("snap").loc[homes]
    assert snap.eq(snap["estate"]).all() and snap["estate"] > 0
    # Tax pass: SUR 8 / OI 8 live in estate_income (separate from rental_income
    # in irs_gross_income, while AGI nets the rental loss).
    assert model.amounts("adjusted_gross_income").loc[homes].tolist() == [
        1_200,
        0,
        0,
        0,
    ]
    # Benefit pass: WIC and SSI still sum negative rental_income with other
    # unearned income (policyengine-us#10063).
    for name in ("ssi_unearned_income", "wic_countable_income"):
        assert (
            benefit_model.amounts(name).loc[homes].tolist()
            == [13_200] + [12_000] * 3
        )
    # Benefit pass: Illinois TANF treats SUR 8 as unearned, not rental earnings.
    tanf = benefit_model.amounts("tanf")
    assert tanf["il-trust"] < tanf["il-rent"]


def test_review_v3_regressions_fixed():
    """Verify all PR #56 review-v3 PolicyEngine regressions on 2025/2023 law."""
    # 1. NC TANF: OI 2 (pension) and SS reason 7 (child SS) both count ($2,232).
    # 2. SC TANF: SUR 8 and OI 8 are not offset by rental losses ($3,672).
    # 3. MI heating credit: SUR 8 / OI 8 not offset by rental loss, and OI 2
    #    does not trigger the $300 gift exclusion ($379.80).
    year = 2025
    policy = pe.read_policy(system, year)
    tanf_p = dict(A_AGE=30, PAW_VAL=2_000, PAW_TYP=1)
    infant = dict(A_AGE=0, DEP_STAT=1, PEPAR1=1)
    mi_p = dict(A_AGE=40, WSAL_VAL=4_000)
    mi_c = dict(A_AGE=16, DEP_STAT=1, PEPAR1=1)
    homes = [
        [tanf_p | dict(OI_OFF=2, OI_VAL=1_200), infant],
        [tanf_p | dict(SS_VAL=1_200, RESNSS1=7), infant],
        [
            tanf_p
            | dict(RNT_VAL=-1_200, SUR_SC1=8, SUR_VAL1=1_200, SRVS_VAL=1_200),
            infant,
        ],
        [tanf_p | dict(RNT_VAL=-1_200, OI_OFF=8, OI_VAL=1_200), infant],
        [
            mi_p
            | dict(RNT_VAL=-1_200, SUR_SC1=8, SUR_VAL1=1_200, SRVS_VAL=1_200),
            mi_c,
        ],
        [mi_p | dict(RNT_VAL=-1_200, OI_OFF=8, OI_VAL=1_200), mi_c],
        [mi_p | dict(OI_OFF=2, OI_VAL=1_200), mi_c],
    ]
    persons, households = _cps(homes)
    households["GESTFIPS"] = [37, 37, 45, 45, 26, 26, 26]
    # Benefit pass: NC and SC TANF
    btables = pe.build_tables(persons, households, policy, mode="benefit")
    pe.check_income_conserved(persons, btables, policy, mode="benefit")
    bresults = build.run_year(btables, year, dict(b=["tanf"]), 1)
    tanf = bresults.entities["spm_unit"]["tanf"].round(2).tolist()
    assert tanf[:4] == [2232.0, 2232.0, 3672.0, 3672.0]
    # Tax pass: MI home heating credit
    ttables = pe.build_tables(persons, households, policy, mode="tax")
    pe.check_income_conserved(persons, ttables, policy, mode="tax")
    tresults = build.run_year(
        ttables,
        year,
        dict(t=["mi_household_resources", "mi_home_heating_credit"]),
        1,
    )
    tu = tresults.entities["tax_unit"]
    assert tu["mi_household_resources"].iloc[4:7].round(2).tolist() == [
        5200.0,
        5200.0,
        5200.0,
    ]
    assert tu["mi_home_heating_credit"].iloc[4:7].astype(float).round(
        2
    ).tolist() == [
        379.8,
        379.8,
        379.8,
    ]
    # 4. MT 2023 disabled parent receives $2,960 (not $5,920) exemption.
    mt_policy = pe.read_policy(system, 2023)
    mt_p, mt_h = _cps(
        [
            [
                dict(A_AGE=30, WSAL_VAL=50_000, PEPAR1=2),
                dict(A_AGE=55, DEP_STAT=1, PEDISPHY=1),
            ]
        ]
    )
    mt_h["GESTFIPS"] = 30
    mt_tables = pe.build_tables(mt_p, mt_h, mt_policy, mode="tax")
    assert not mt_tables["person"]["is_permanently_and_totally_disabled"].any()
    mt_res = build.run_year(
        mt_tables,
        2023,
        dict(t=["mt_dependent_exemptions_person", "state_income_tax"]),
        1,
    )
    assert mt_res.entities["person"]["mt_dependent_exemptions_person"].iloc[
        1
    ] == pytest.approx(2960.0)
    assert mt_res.entities["tax_unit"]["state_income_tax"].iloc[
        0
    ] == pytest.approx(1644.40, abs=0.05)


def test_review_v4_regressions_fixed():
    """Verify Carbon v4 findings: PA/MI/NM child SS, SSI OI 19, TANF trusts, SNAP strike."""
    year = 2025
    policy = pe.read_policy(system, year)

    # 1. Tax pass: child SS (RESNSS1=7) stays off PA Tax Forgiveness, MI
    #    Home Heating Credit (no $300 gift exclusion), and NM LICTR.
    pa_p = dict(A_AGE=35, WSAL_VAL=15_000)
    child8 = dict(A_AGE=8, DEP_STAT=1, PEPAR1=1)
    mi_p = dict(A_AGE=40, WSAL_VAL=4_000)
    mi_c = dict(A_AGE=16, DEP_STAT=1, PEPAR1=1)
    tax_homes = [
        [pa_p | dict(SS_VAL=10_000, RESNSS1=3), child8],
        [pa_p | dict(SS_VAL=10_000, RESNSS1=7), child8],
        [mi_p | dict(SS_VAL=1_200, RESNSS1=7), mi_c],
        [pa_p | dict(SS_VAL=10_000, RESNSS1=7), child8],
    ]
    tp, th = _cps(tax_homes)
    th["GESTFIPS"] = [42, 42, 26, 35]
    ttables = pe.build_tables(tp, th, policy, mode="tax")
    pe.check_income_conserved(tp, ttables, policy, mode="tax")
    tres = build.run_year(
        ttables,
        year,
        dict(
            t=[
                "pa_eligibility_income",
                "mi_household_resources",
                "mi_home_heating_credit",
                "nm_modified_gross_income",
                "state_income_tax",
            ]
        ),
        1,
    )
    tu = tres.entities["tax_unit"]
    assert tu["pa_eligibility_income"].iloc[:2].round(2).tolist() == [
        15_000.0,
        15_000.0,
    ]
    assert tu["state_income_tax"].iloc[1] == pytest.approx(
        tu["state_income_tax"].iloc[0], abs=0.01
    )
    assert tu["mi_household_resources"].iloc[2] == pytest.approx(4_000.0)
    assert tu["mi_home_heating_credit"].iloc[2] == pytest.approx(405.0)
    assert tu["nm_modified_gross_income"].iloc[3] == pytest.approx(15_000.0)

    # 2. Benefit pass: OI 19 and OI 12 (strike pay) count for both SSI and
    #    SNAP; SUR 8 and OI 8 count for CO, DC, MA and NC TANF.
    ssi_snap = dict(A_AGE=67, SSI_VAL=5_000, RESNSSI1=1, SPM_SNAPSUB=2_000)
    tanf_p = dict(A_AGE=30, PAW_VAL=2_000, PAW_TYP=1)
    infant = dict(A_AGE=0, DEP_STAT=1, PEPAR1=1)
    sur8 = dict(SUR_SC1=8, SUR_VAL1=1_200, SRVS_VAL=1_200)
    oi8 = dict(OI_OFF=8, OI_VAL=1_200)
    ben_homes = [
        [ssi_snap],
        [ssi_snap | dict(OI_OFF=19, OI_VAL=2_400)],
        [ssi_snap | dict(OI_OFF=12, OI_VAL=2_400)],
    ]
    ben_states = [39, 39, 39]
    for st in (37, 8, 11, 25):
        for extra in ({}, sur8, oi8):
            ben_homes.append([tanf_p | extra, infant])
            ben_states.append(st)
    bp, bh = _cps(ben_homes)
    bh["GESTFIPS"] = ben_states
    btables = pe.build_tables(bp, bh, policy, mode="benefit")
    pe.check_income_conserved(bp, btables, policy, mode="benefit")
    bres = build.run_year(
        btables,
        year,
        dict(b=["ssi_unearned_income", "ssi", "snap", "tanf"]),
        1,
    )
    bq, bs = bres.entities["person"], bres.entities["spm_unit"]
    assert bq["ssi_unearned_income"].iloc[:3].round(2).tolist() == [
        0.0,
        2_400.0,
        2_400.0,
    ]
    # Both OI 19 and OI 12 reduce SSI identically and do not inflate SNAP.
    assert bq["ssi"].iloc[1] == pytest.approx(bq["ssi"].iloc[2])
    assert bq["ssi"].iloc[1] < bq["ssi"].iloc[0]
    assert bs["snap"].iloc[2] == pytest.approx(bs["snap"].iloc[1])
    assert bs["snap"].iloc[2] <= bs["snap"].iloc[0]
    # NC, CO, DC, and MA TANF all count SUR 8 and OI 8 identically.
    tanf = bs["tanf"].iloc[3:].astype(float).round(2).tolist()
    assert tanf == [
        2832.0,
        2232.0,
        2232.0,
        5592.0,
        4392.0,
        4392.0,
        7395.0,
        6195.0,
        6195.0,
        9641.0,
        8441.0,
        8441.0,
    ]


def test_school_meals_with_rental_loss(benefit_model):
    homes = ["trust-loss-39", "trust-loss-48"]
    income = benefit_model.amounts("school_meal_countable_income")
    assert income.loc[homes].eq(43_000).all()
    for name in build.MEALS:
        _assert_zero(benefit_model.amounts(name).loc[homes])


def test_child_ssi_counts_for_snap_only(benefit_model):
    without, with_ssi = "child-ssi-0", f"child-ssi-{CHILD_SSI}"
    income = sum(
        benefit_model.amounts("snap_unearned_income", m).astype(float)
        for m in benefit_model.months
    )
    assert income[with_ssi] - income[without] == pytest.approx(
        CHILD_SSI, abs=0.01
    )
    tanf = benefit_model.amounts("tanf")
    assert tanf[with_ssi] == tanf[without] > 0


def test_snap_without_work(benefit_model):
    snap = benefit_model.amounts("snap")
    assert snap["student"] > 0
    assert snap["childless"] > 0


def test_wic(benefit_model):
    wic = benefit_model.amounts("wic")
    assert wic["reports-39"].iloc[1] > 0
    assert wic["mother"].iloc[0] > 0
    assert wic["pregnant"] > 0


def test_lunch_only(benefit_model):
    meals = system.parameters.get_child("gov.usda.school_meals")(
        f"{benefit_model.year}-01-01"
    )
    rates = meals.amount.nslp.CONTIGUOUS_US
    lunch = (rates.FREE - rates.PAID) * meals.school_days
    assert benefit_model.amounts("free_school_meals")[
        "lunch"
    ] == pytest.approx(lunch)
    assert benefit_model.amounts("reduced_price_school_meals")["lunch"] == 0


@pytest.mark.parametrize("year", [2024, 2025])
def test_school_lunch_families(year):
    """The model pays only for reported free and reduced-price lunches."""

    def child(age):
        # Someone of 17 or 18 can still be in high school.
        pupil = dict(A_HSCOL=1, A_FTPT=1) if age > 16 else {}
        return dict(A_AGE=age, DEP_STAT=1, PEPAR1=1) | pupil

    kids = [child(age) for age in (9, 7, 12)]
    adult = dict(SPM_SCHLUNCH=900)
    two = [adult, *kids[:2]]
    # Too much income for free or reduced-price lunches.
    rich = adult | dict(WSAL_VAL=300_000)
    all_free, one_free = (1, 1, 2, 2, 2), (1, 1, 1, 2, 2)
    minnesota = 27
    states = {"high income, free for all students": minnesota}
    # Census adds $120 of Summer EBT a child in 2024. Its 2025 amount isn't
    # recorded, so only a value with no lunches in it is kept.
    ebt = 240 if year == 2024 else 0
    families = {
        "both": (two, (1, 1, 2, 2, 2), 2, 0),
        "one": (two, (1, 1, 1, 2, 2), 1, 0),
        "full price": (two, (1, 2, 0, 2, 2), 0, 0),
        "summer ebt": (two, (2, 0, 0, 1, 2), 0, 900),
        "two of three": ([adult, *kids], (1, 1, 2, 2, 2), 2, 0),
        "more than the children": (two, (1, 1, 3, 2, 2), 2, 0),
        "both and summer ebt": (two, (1, 1, 2, 1, 2), 2, ebt),
        "full price and summer ebt": (two, (1, 2, 0, 1, 2), 0, ebt),
        "summer ebt and snap": (two, (1, 1, 2, 1, 1), 2, 0),
        "high income": ([rich, *kids[:2]], all_free, 0, 0),
        # Reported SNAP qualifies the children at any income.
        "high income and snap": (
            [rich | dict(SPM_SNAPSUB=2_000), *kids[:2]],
            (1, 1, 2, 2, 1),
            2,
            0,
        ),
        "high income, free for all students": (
            [rich, *kids[:2]],
            all_free,
            2,
            0,
        ),
        # The model pays for ages 5 to 17. A child outside them gets nothing
        # and doesn't dilute the share of a brother or sister inside them.
        "aged 4": ([adult, child(4)], one_free, 0, 0),
        "aged 5": ([adult, child(5)], one_free, 1, 0),
        "aged 17": ([adult, child(17)], one_free, 1, 0),
        "aged 18": ([adult, child(18)], one_free, 0, 0),
        "aged 4 and 9": ([adult, child(4), child(9)], one_free, 1, 0),
        "aged 18 and 9": ([adult, child(18), child(9)], one_free, 1, 0),
    }
    persons, households = _cps([members for members, *_ in families.values()])
    answers = [answers for _, answers, *_ in families.values()]
    households[list(pe.CPS_LUNCH_COLUMNS)] = answers
    households["GESTFIPS"] = [states.get(name, 39) for name in families]
    policy = pe.read_policy(system, year)
    tables = pe.build_tables(persons, households, policy, mode="benefit")
    variables = build.model_variables(system, year, mode="benefit")
    variables["test"] = ["is_in_k12_school"]
    benefits = build.run_year(tables, year, variables, 1)
    # The share divides by the children the model counts as in school.
    in_school = benefits.entities["person"].is_in_k12_school
    assert (in_school == pe.schoolchildren(persons)).all()
    tables = pe.build_tables(persons, households, policy, mode="tax")
    variables = build.model_variables(system, year, mode="tax")
    results = build.run_year(tables, year, variables, 1)
    _, transfer = build.overlay_frames(
        persons.assign(state_rebates_paid=0),
        households,
        results,
        year,
        transfer_results=benefits,
    )
    meals = system.parameters.get_child("gov.usda.school_meals")(
        f"{year}-01-01"
    )
    rates = meals.amount.nslp.CONTIGUOUS_US
    lunch = (rates.FREE - rates.PAID) * meals.school_days
    expected = [
        lunches * lunch + kept for *_, lunches, kept in families.values()
    ]
    paid = transfer.groupby(persons.PH_SEQ).school_lunch.sum()
    paid = dict(zip(families, paid))
    assert paid == pytest.approx(dict(zip(families, expected)), abs=0.01)


def test_adjusted_gross_income(model):
    agi = model.amounts("adjusted_gross_income")
    assert model.amounts("ak_permanent_fund_dividend")["alaska"] == 0
    assert agi["alaska"] == FILER["WSAL_VAL"]
    shares = model.policy["shares"]
    gains = FILER["CAP_VAL"] * shares["capital_gains"]
    assert model.amounts("long_term_capital_gains")["filer"] == pytest.approx(
        gains
    )
    expected = (
        FILER["WSAL_VAL"]
        + FILER["FRSE_VAL"]
        + FILER["PNSN_VAL"]
        + FILER["TRDINT_VAL"] * shares["interest"]
        + gains
        + model.amounts("short_term_capital_gains")["filer"]
        - model.amounts("self_employment_tax_ald")["filer"]
    )
    assert agi["filer"] == pytest.approx(expected, abs=0.01)


def test_college_dependents_count_for_eitc(model):
    counts = model.amounts("eitc_child_count")
    assert (counts[counts.index.str.startswith("college-")] == 1).all()
    assert (counts[counts.index.str.startswith("nonstudent-")] == 0).all()


def test_disabled_dependent_eitc(model):
    homes = ["adult-dependent", "part-time", "disabled-parent"]
    assert model.amounts("eitc_child_count").loc[homes].tolist() == [1, 0, 0]
    adult, student, parent = model.amounts("eitc").loc[homes]
    assert adult > 0
    assert student == parent == 0


@pytest.mark.parametrize("year", [2021, 2025])
def test_trust_income_counts_toward_eitc_investment_limit(year):
    """All of it counts, as in the TAXSIM option: CPS can't say how much is
    passive, which is what the law mostly counts."""
    limit = system.parameters.get_child(
        "gov.irs.credits.eitc.phase_out.max_investment_income"
    )(f"{year}-01-01")
    wages = 14_000
    child = dict(A_AGE=9, DEP_STAT=1, PEPAR1=1)
    amounts, homes = [], []
    for amount in (int(limit), int(limit) + 1):
        for source in (
            dict(SUR_SC1=8, SUR_VAL1=amount, SRVS_VAL=amount),
            dict(OI_OFF=8, OI_VAL=amount),
        ):
            amounts.append(amount)
            homes.append([dict(WSAL_VAL=wages) | source, child])
    persons, households = _cps(homes)
    households["GESTFIPS"] = 48
    policy = pe.read_policy(system, year)
    tables = pe.build_tables(persons, households, policy, mode="tax")
    pe.check_income_conserved(persons, tables, policy, mode="tax")
    names = [
        "adjusted_gross_income",
        "eitc_relevant_investment_income",
        "eitc",
    ]
    results = build.run_year(tables, year, dict(tax=names), 1)
    tax = results.entities["tax_unit"]
    # The passive amount classifies the trust income and adds none.
    expected = [wages + amount for amount in amounts]
    assert tax.adjusted_gross_income.tolist() == expected
    assert tax.eitc_relevant_investment_income.tolist() == amounts
    assert (tax.eitc[:2] > 0).all()
    assert tax.eitc[2:].tolist() == [0, 0]


def test_michigan_student_eitc(model):
    homes = ["mi-student-1", "mi-student-2"]
    assert model.amounts("eitc_child_count").loc[homes].tolist() == [1, 1]
    _assert_zero(
        model.amounts("mi_disabled_exemption_eligible_person").loc[homes]
    )
    school, college = model.amounts("mi_income_tax").loc[homes]
    assert school == college > 0


def test_taxsim_income_by_source(model):
    people = pd.DataFrame.from_dict(
        _single_source_filers(model.policy, model.year),
        orient="index",
        columns=pe.CPS_PERSON_COLUMNS,
    ).fillna(0)
    taxsim = _taxable_income(people, model.year)
    gross = model.amounts("irs_gross_income").loc[people.index]
    wrong = people.index[(gross > 0) != taxsim.gt(0).any(axis=1)]
    assert wrong.empty, wrong.tolist()
    for name in ("adjusted_earnings", "eitc_earned_income"):
        actual = model.amounts(name).loc[people.index]
        wrong = people.index[actual != taxsim.wages]
        assert wrong.empty, (name, wrong.tolist())


@pytest.mark.parametrize(
    "omit, name, group",
    [
        ("is_ssi_aged_blind_disabled", "ak_ssp", "aged-"),
        ("mn_msa_person", "mn_msa", "aged-"),
        ("grants", "snap_unearned_income", "grant-"),
        ("take-up", "snap", "disabled-"),
    ],
)
def test_removing_rule_breaks_zero_check(omit, name, group):
    model = Model(2024, omit, mode="benefit")
    homes = model.homes[model.homes.str.startswith(group)]
    if omit == "grants":
        assert any(
            (model.amounts(grant).loc[homes] > 0).any()
            for grant in model.policy["grants_off"]
        )
    amounts = model.amounts(name).loc[homes]
    assert (amounts > 0).any()
    with pytest.raises(AssertionError):
        _assert_zero(amounts)


def _cps(homes, interleave=False):
    """CPS person and household rows: one household, SPM and tax unit a home."""
    rows = [
        dict(
            PH_SEQ=h,
            TAX_ID=h,
            SPM_ID=h,
            PF_SEQ=1,
            P_SEQ=i,
            A_LINENO=i,
            A_AGE=35,
            A_SEX=1,
            FILESTAT=6,
            SPM_HEAD=int(i == 1),
            SPM_NUMKIDS=sum("DEP_STAT" in m for m in members),
            MARSUPWT=100 * h + 50,
        )
        | person
        for h, members in enumerate(homes, 1)
        for i, person in enumerate(members, 1)
    ]
    if interleave:
        # Interleave the last two tax units so neighbors need not file together.
        rows[-3], rows[-2] = rows[-2], rows[-3]
    columns = [*pe.CPS_PERSON_COLUMNS, "FILESTAT", "MARSUPWT"]
    columns += build.TRANSFER_COLUMNS
    persons = pd.DataFrame(rows, columns=columns).fillna(0).astype(int)
    ids = np.arange(1, len(homes) + 1)
    households = pd.DataFrame(
        dict(H_SEQ=ids, GESTFIPS=39, GTCO=0, HSUP_WGT=100 * ids + 50)
    )
    households[list(pe.CPS_LUNCH_COLUMNS)] = FREE_LUNCH
    return persons, households


def test_other_interest_state_tax():
    year = 2022
    policy = pe.read_policy(system, year)
    # The couple has enough ordinary investment income to owe tax in NH
    # and qualifies for Georgia's retirement exclusion.
    filer = dict(
        A_AGE=policy["aged"],
        A_SPOUSE=2,
        WSAL_VAL=80_000,
        TRDINT_VAL=6_000,
        INT_VAL=6_000,
        DIV_VAL=1_000,
    )
    spouse = dict(
        A_AGE=policy["aged"] + 3, A_SPOUSE=1, A_SEX=2, WSAL_VAL=15_000
    )
    persons, households = _cps(
        [
            [filer | dict(OI_OFF=code, OI_VAL=1_200 if code else 0), spouse]
            for _ in STATES
            for code in (0, 5, 6)
        ]
    )
    households["GESTFIPS"] = np.repeat(STATES, 3)
    tables = pe.build_tables(persons, households, policy)
    variables = [
        "taxable_income",
        "income_tax",
        "taxsim_state_taxable_income",
        "state_income_tax",
    ]
    results = build.run_year(tables, year, dict(tax=variables), 1)
    tax = results.entities["tax_unit"]

    def changed(name):
        base, interest, dividends = (
            tax[name].astype(float).round(2).to_numpy().reshape(-1, 3).T
        )
        np.testing.assert_array_equal(interest, dividends)
        return set(np.array(STATES)[interest != base])

    assert not changed("taxable_income")
    assert not changed("income_tax")
    # AL, AR, GA, MS and NH
    states = {1, 5, 13, 28, 33}
    assert changed("taxsim_state_taxable_income") <= states
    assert changed("state_income_tax") == states


def _childcare_tax(year, state, worker, ages, drop=()):
    """Tax for one parent, with OI_OFF 0, 5 and 6."""
    children = [dict(A_AGE=age, DEP_STAT=1, PEPAR1=1) for age in ages]
    persons, households = _cps(
        [
            [
                dict(HRSWK=40, WKSWORK=52)
                | worker
                | dict(OI_OFF=code, OI_VAL=1_200 if code else 0),
                *children,
            ]
            for code in (0, 5, 6)
        ]
    )
    households["GESTFIPS"] = state
    tables = pe.build_tables(persons, households, pe.read_policy(system, year))
    tables["spm_unit"] = tables["spm_unit"].drop(columns=list(drop))
    names = [
        "child_care_subsidies",
        "childcare_expenses",
        "cdcc",
        "income_tax",
        "state_income_tax",
    ]
    results = build.run_year(tables, year, dict(tax=names), 1)
    assert not results.input_problems
    return results.entities["spm_unit"], results.entities["tax_unit"]


@pytest.mark.parametrize(
    "year, state, worker, ages, credit",
    [
        # Alaska: a quarter of the one-child limit.
        (2022, 2, dict(WSAL_VAL=35_000, SPM_CHILDCAREXPNS=3_600), [3], 750),
        # Michigan in 2021: half of what the parent paid.
        (
            2021,
            26,
            dict(WSAL_VAL=20_000, SPM_CHILDCAREXPNS=6_000),
            [3, 5],
            3_000,
        ),
    ],
)
def test_reported_childcare_is_net_of_subsidies(
    year, state, worker, ages, credit
):
    """CPS records what parents paid, so no subsidy comes off it again."""
    spm, tax = _childcare_tax(year, state, worker, ages)
    paid = worker["SPM_CHILDCAREXPNS"]
    assert spm.childcare_expenses.tolist() == [paid] * 3
    assert tax.cdcc.tolist() == [credit] * 3
    # The model would otherwise subtract its own subsidy.
    subsidy = "child_care_subsidies"
    spm, tax = _childcare_tax(year, state, worker, ages, drop=[subsidy])
    assert spm[subsidy][0] > 0
    left = max(paid - spm[subsidy][0], 0)
    assert spm.childcare_expenses[0] == pytest.approx(left)
    assert tax.cdcc[0] < credit


@pytest.mark.parametrize("year", [2024, 2025])
def test_childcare_tax_from_2024_ignores_subsidies(year):
    """The model uses the reported payment itself from 2024."""
    worker = dict(WSAL_VAL=35_000, SPM_CHILDCAREXPNS=3_600)
    _, tax = _childcare_tax(year, 2, worker, [3])
    subsidy = "child_care_subsidies"
    spm, modeled = _childcare_tax(year, 2, worker, [3], drop=[subsidy])
    assert spm[subsidy][0] > 0
    pd.testing.assert_frame_equal(tax, modeled)


def _assert_net_federal_tax(tax, persons, results):
    """The overlay's SPM net federal tax is the model's."""
    net = tax.fedtax_bc - tax.eitc - tax.actc - tax.other_credits
    spm = results.entities["spm_unit"].set_index("spm_unit_id")
    np.testing.assert_allclose(
        net.groupby(persons.SPM_ID).sum().loc[spm.index],
        spm.spm_unit_federal_tax,
        rtol=0,
        atol=0.05,
    )


def test_tax_unit_roles_2021():
    """CPS decides who files: in 2021 the rebate shows a return the model adds."""
    year = 2021
    wages = FILER["WSAL_VAL"]
    persons, households = _cps(
        [
            [dict(A_AGE=18, DEP_STAT=1, WSAL_VAL=wages)],
            [dict(A_AGE=17, FILESTAT=5, WSAL_VAL=wages)],
        ]
    )
    tables = pe.build_tables(persons, households, pe.read_policy(system, year))
    variables = build.model_variables(system, year)
    variables["test"] = ["spm_unit_federal_tax"]
    results = build.run_year(tables, year, variables, 1)
    tax, transfer = build.overlay_frames(
        persons.assign(state_rebates_paid=0), households, results, year
    )
    assert transfer is None
    _assert_net_federal_tax(tax, persons, results)


@pytest.mark.parametrize("year", [2021, 2025])
@pytest.mark.parametrize(
    "wages, spouse_wages",
    [(95_007, 20_533), (125_481, 124_560), (51_402, 51_402)],
)
def test_joint_payroll_tax(year, wages, spouse_wages):
    couple = [
        dict(FILESTAT=1, A_SPOUSE=2, WSAL_VAL=wages),
        dict(FILESTAT=1, A_SPOUSE=1, A_SEX=2, WSAL_VAL=spouse_wages),
    ]
    persons, households = _cps([couple])
    tables = pe.build_tables(persons, households, pe.read_policy(system, year))
    variables = build.model_variables(system, year)
    results = build.run_year(tables, year, variables, 1)
    tax, _ = build.overlay_frames(
        persons.assign(state_rebates_paid=0), households, results, year
    )
    q, t = results.entities["person"], results.entities["tax_unit"]
    assert t.tax_unit_is_joint.item()
    expected = t.employee_payroll_tax.item() + sum(q.self_employment_tax)
    assert round(tax.fica.sum(), 2) == round(expected, 2)


def test_chunked_overlays():
    year = 2025
    policy = pe.read_policy(system, year)
    irs = system.parameters.get_child("gov.irs")(f"{year}-01-01")
    deduction = irs.deductions.standard.amount.SINGLE
    child = dict(A_AGE=9, DEP_STAT=1, PEPAR1=1)
    earner = child | dict(
        A_AGE=irs.dependent.ineligible_age.non_student - 1,
        WSAL_VAL=2 * deduction,
    )
    ssi = dict(SSI_VAL=5_000, RESNSSI1=1)
    homes = [
        [FILER | dict(FILESTAT=4)],
        [dict(PAW_VAL=2_000, PAW_TYP=1), child],
        [ssi],
        [dict(A_SEX=2, WICYN=1, SPM_WICVAL=400)],
        [dict(SPM_SCHLUNCH=500), child],
        [dict(SPM_SNAPSUB=1_000)],
        [
            dict(FILESTAT=1, A_SPOUSE=2, WSAL_VAL=50_000),
            dict(FILESTAT=1, A_SPOUSE=1, A_SEX=2),
        ],
        [ssi | dict(A_AGE=policy["aged"] + 5)],
        [dict(PAW_VAL=400, PAW_TYP=2)],
        [dict(A_AGE=policy["aged"])],
        [dict(PEDISPHY=1), child],
        [{}],
        # A unit of only dependents files no return of its own, so gets no
        # EITC, and a filer under 18 heads one.
        [dict(A_AGE=30, DEP_STAT=1, WSAL_VAL=deduction // 2)],
        [dict(A_AGE=17, FILESTAT=5, WSAL_VAL=2 * deduction)],
        [dict(FILESTAT=4, WSAL_VAL=4 * deduction), earner],
        [FILER | dict(FILESTAT=4), child],
    ]
    persons, households = _cps(homes, interleave=True)
    tables = pe.build_tables(persons, households, policy, mode="tax")
    benefit_tables = pe.build_tables(
        persons, households, policy, mode="benefit"
    )
    variables = build.model_variables(system, year, mode="tax")
    variables["test"] = ["spm_unit_federal_tax"]
    bvariables = build.model_variables(system, year, mode="benefit")
    earlier = build.model_variables(system, 2021)
    assert "cdcc" in earlier["credits"]
    assert "general_assistance" in earlier["income"]
    assert not {"ssi", "benefits"}.intersection(earlier)
    weights = households.set_index("H_SEQ").HSUP_WGT / 100
    people = tables["person"]
    overlays = []
    for chunks in (2, 3):
        with patch(
            "policyengine_us.tools.calculate_chunked.calculate_chunked",
            wraps=calculate_chunked,
        ) as calculate:
            results = build.run_year(tables, year, variables, chunks)
            bresults = build.run_year(benefit_tables, year, bvariables, chunks)
        np.testing.assert_array_equal(
            calculate.call_args.kwargs["household_chunks"],
            np.arange(len(homes)) % chunks,
        )
        for entity, frame in results.entities.items():
            key = f"{entity}_id"
            link = key if entity == "person" else f"person_{key}"
            owner = people.groupby(link).person_household_id.first()
            expected = frame[key].map(owner).map(weights)
            np.testing.assert_array_equal(
                frame.weight, expected, err_msg=entity
            )

        frames = build.overlay_frames(
            persons.assign(state_rebates_paid=0),
            households,
            results,
            year,
            transfer_results=bresults,
        )
        overlays.append(frames)
        problems = build.check_year(
            persons,
            households,
            year,
            tables,
            results,
            frames,
            policy,
            [],
            {},
            benefit_tables=benefit_tables,
            benefit_results=bresults,
        )
        assert not problems
        tax, transfer = frames
        for home, name in enumerate(
            ("tanf", "ssi", "wic", "school_lunch", "snap"), 2
        ):
            assert transfer.loc[persons.PH_SEQ == home, name].sum() > 0, name
        assert tax.fica.max() > 0
        assert results.entities["person"].dependent_income_tax.max() > 0
        _assert_net_federal_tax(tax, persons, results)
    for a, b in zip(*overlays):
        pd.testing.assert_frame_equal(a, b, check_exact=True)
