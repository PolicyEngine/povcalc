#!/usr/bin/env python3
"""Generate the synthetic UK unit bundles (no model, no microdata).

Draws about 400 households (about 520 benefit units) with a seeded
generator and writes, in the bundle schema of design section 3.5:

- ``tests/fixtures/uk/units_uk_fixture.json`` (the FYE 2025 bundle,
  uncompressed, with its own synthetic ``fixture_ref`` reference block);
- ``web/public/data/uk/units_uk_synthetic_{2024,2025,2026}.json.gz``.

Every number here is synthetic. The ``fixture_ref`` block (equivalence
weights, shares, lines, indices, budgets) is deliberately unlike the real
HBAI values, so no test can pass by matching a published statistic, and
the ``pe`` block is computed from it by the direct formulas of section 4.

The draws use ``random.Random`` (Mersenne Twister ``random()`` only),
whose stream Python guarantees across versions, so the same seed gives
byte-identical files on any machine.

Usage:
    python scripts/uk/make_uk_fixture.py [--check]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from povcalc.uk.bundle import (  # noqa: E402
    ADD_COLUMNS,
    CODES,
    EQUIVALISATION_SCALE,
    HOUSING_COLUMNS,
    MONEY_COLUMNS,
    REPORTED_COLUMNS,
    REPORTED_GROUPS,
    SCHEMA,
    SUBTRACT_COLUMNS,
    UK_BUNDLE_YEARS,
    additive_factor,
    allocate_rounded,
    bundle_bytes,
    bundle_filename,
    fiscal_year_label,
    inverse_cdf_median,
    read_bundle_file,
    validate_uk_bundle,
    verify_uk_bundle_identities,
    write_bundle_file,
)

SEED = 20261213
N_HOUSEHOLDS = 400
BASE_YEAR = UK_BUNDLE_YEARS[0]
FIRST_INDEX_YEAR = 2010
WEIGHT_SCALE = 100
FIXTURE_PATH = (
    REPO_ROOT / "tests" / "fixtures" / "uk" / "units_uk_fixture.json"
)
WEB_DIR = REPO_ROOT / "web" / "public" / "data" / "uk"
COMPONENT_GROUPS = (
    REPO_ROOT / "povcalc" / "uk" / "data" / "hbai_component_groups.json"
)
SYNTHETIC_SOURCE = (
    "Synthetic fixture value from scripts/uk/make_uk_fixture.py; not a "
    "published statistic and not a policyengine-uk parameter."
)

# Synthetic reference values. Each differs from the real HBAI value it
# stands in for, so a test that passes on the fixture cannot have matched
# a published figure by accident.
SYNTHETIC_METHODS = {
    "headline_median_share": 0.625,
    "deep_median_share_40": 0.45,
    "deep_median_share_50": 0.55,
    "broad_median_share_70": 0.72,
    "smc_median_share": 0.57,
    "smc_smoothing_years": 3,
    "mis_below_75_budget_share": 0.8,
    "energy_burden_share": 0.125,
    "weeks_per_year": 51.0,
    "median_convention": "inverse_cdf",
    "weight_scale": WEIGHT_SCALE,
}
SYNTHETIC_SCALES = {
    "modified_oecd": {
        "form": "additive",
        "bhc": {
            "first_adult": 0.62,
            "other_adult": 0.38,
            "child_14_plus": 0.31,
            "child_under_14": 0.19,
        },
        "ahc": {
            "first_adult": 0.56,
            "other_adult": 0.44,
            "child_14_plus": 0.36,
            "child_under_14": 0.18,
        },
    },
    "oecd_original": {
        "form": "additive",
        "any": {
            "first_adult": 1.0,
            "other_adult": 0.65,
            "child_14_plus": 0.65,
            "child_under_14": 0.45,
        },
    },
    "smc": {
        "form": "additive",
        "any": {
            "first_adult": 0.64,
            "other_adult": 0.36,
            "child_14_plus": 0.34,
            "child_under_14": 0.21,
        },
    },
    "square_root": {
        "form": "power",
        "exponent": 0.45,
        "any": {
            "first_adult": 1.0,
            "other_adult": 1.0,
            "child_14_plus": 1.0,
            "child_under_14": 1.0,
        },
    },
    "per_capita": {
        "form": "power",
        "exponent": 1.0,
        "any": {
            "first_adult": 1.0,
            "other_adult": 1.0,
            "child_14_plus": 1.0,
            "child_under_14": 1.0,
        },
    },
    "none": {
        "form": "power",
        "exponent": 0.0,
        "any": {
            "first_adult": 1.0,
            "other_adult": 1.0,
            "child_14_plus": 1.0,
            "child_under_14": 1.0,
        },
    },
}
# Annual growth ranges of the synthetic indices (outturn years, then the
# projection years).
INDEX_NAMES = ("hbai_deflator", "cpi", "cpih", "rpi", "hci", "awe")
INDEX_GROWTH = (0.005, 0.045)
PROJECTION_FROM = BASE_YEAR + 1
INDEX_START = 100.0
# Published medians sit a little above the model median, as a reminder
# that the two need not agree.
PUBLISHED_MEDIAN_UPLIFT = 1.03
FYE2011_REAL_GAP = 0.85
# Synthetic MIS budget (weekly pounds): a base for the first adult plus
# increments, and the destitution line as a share of it.
MIS_FIRST_ADULT = (310.0, 380.0)
MIS_OTHER_ADULT = (170.0, 230.0)
MIS_CHILD = (128.0, 190.0)
MIS_PENSIONER_DISCOUNT = 0.85
DESTITUTION_SHARE = (0.27, 0.32)

# Household draw parameters (annual pounds unless stated).
P_SECOND_BU = 0.22
P_THIRD_BU = 0.25
P_COUPLE = 0.55
P_PENSIONER_BU = 0.27
P_CHILDREN = 0.38
MAX_CHILDREN = 5
P_CHILD_UNDER_14 = 0.72
P_IN_WORK = 0.74
P_SELF_EMPLOYED = 0.12
P_TRADING_LOSS = 0.15
P_DISABLED = 0.16
P_CARER = 0.05
P_CARER_IF_DISABLED = 0.25
P_CONTRIB = 0.06
P_PRIVATE_PENSION = 0.55
P_TRANSFER = 0.08
P_STUDENT_LOAN = 0.12
P_MAINTENANCE_PAID = 0.04
P_REPORTED_ZERO = 0.15
WEIGHT_RANGE = (45_000.0, 105_000.0)
WORKING_AGE_HEAD = (22, 63)
PENSIONER_HEAD = (67, 94)
EARNINGS = (7_500.0, 58_000.0)
SELF_EMPLOYMENT = (2_000.0, 36_000.0)
TRADING_LOSS = (500.0, 9_000.0)
INVESTMENT = (0.0, 2_400.0)
PRIVATE_PENSION = (1_500.0, 21_000.0)
TRANSFERS = (300.0, 6_500.0)
STATE_PENSION = (8_200.0, 12_600.0)
CHILD_BENEFIT_FIRST = (1_150.0, 1_400.0)
CHILD_BENEFIT_OTHER = (720.0, 940.0)
SCP_PER_CHILD = (1_100.0, 1_450.0)
LOW_INCOME_TOPUP = (1_800.0, 14_500.0)
LOW_INCOME_LIMIT = 21_000.0
PENSION_CREDIT = (900.0, 5_650.0)
PENSION_CREDIT_LIMIT = 13_000.0
DISABILITY = (3_400.0, 11_800.0)
CARER = (3_600.0, 4_300.0)
CONTRIB = (1_200.0, 6_900.0)
WINTER_FUEL = (190.0, 310.0)
COUNCIL_TAX_SUPPORT = (450.0, 1_700.0)
INKIND_PER_CHILD = (90.0, 560.0)
TAX_ALLOWANCE = (11_000.0, 13_500.0)
TAX_RATE = (0.17, 0.22)
NI_RATE = (0.07, 0.09)
PENSION_CONTRIBUTION = (0.02, 0.06)
STUDENT_LOAN = (150.0, 2_300.0)
MAINTENANCE_PAID = (900.0, 5_200.0)
COUNCIL_TAX = (1_050.0, 2_900.0)
SOCIAL_RENT = (4_300.0, 7_900.0)
PRIVATE_RENT = (6_900.0, 16_500.0)
WATER = (340.0, 690.0)
MORTGAGE_INTEREST = (900.0, 7_800.0)
MORTGAGE_CAPITAL = (1_800.0, 9_400.0)
STRUCTURAL_INSURANCE = (90.0, 420.0)
SERVICE_CHARGES = (0.0, 1_150.0)
CHILDCARE = (1_400.0, 9_800.0)
ENERGY = (1_150.0, 3_350.0)
SAVINGS = (0.0, 38_000.0)
REPORTED_RATIO = (0.85, 1.12)
# Ties at the median: copies of the median household appended at the end.
MEDIAN_TIES = 5
# The household constructed to sit exactly on the FYE 2025 BHC line.
ON_LINE_CORRECTION = 1


class Draw:
    """Stable draws built on ``random.Random.random`` alone."""

    def __init__(self, seed: int):
        self.rng = random.Random(seed)

    def uniform(self, bounds: tuple[float, float]) -> float:
        low, high = bounds
        return low + (high - low) * self.rng.random()

    def money(self, bounds: tuple[float, float]) -> float:
        return round(self.uniform(bounds), 2)

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    def integer(self, low: int, high: int) -> int:
        """Integer in ``[low, high]``."""
        return low + int(self.rng.random() * (high - low + 1))

    def pick(self, options):
        return options[self.integer(0, len(options) - 1)]


def _region_country(region: str) -> str:
    countries = CODES["country"]
    return region if region in countries else countries[0]


def _new_bu(draw: Draw, *, adults, pensioner, children, region) -> dict:
    """Draw one benefit unit's composition and income (floats)."""
    n_adult = adults
    n_pen = n_adult if pensioner else 0
    n_u14 = sum(draw.chance(P_CHILD_UNDER_14) for _ in range(children))
    n_14p = children - n_u14
    head_age = draw.integer(
        *(PENSIONER_HEAD if pensioner else WORKING_AGE_HEAD)
    )
    in_work = [
        (not pensioner) and draw.chance(P_IN_WORK) for _ in range(n_adult)
    ]
    disabled = draw.chance(P_DISABLED)
    v = {name: 0.0 for name in MONEY_COLUMNS}
    for working in in_work:
        if working:
            v["emp"] += draw.money(EARNINGS)
    if not pensioner and draw.chance(P_SELF_EMPLOYED):
        v["semp"] += draw.money(SELF_EMPLOYMENT)
        if draw.chance(P_TRADING_LOSS):
            v["tloss"] += draw.money(TRADING_LOSS)
    v["inv"] += draw.money(INVESTMENT)
    if pensioner:
        for _ in range(n_adult):
            v["sp"] += draw.money(STATE_PENSION)
            if draw.chance(P_PRIVATE_PENSION):
                v["ppen"] += draw.money(PRIVATE_PENSION)
        v["othben"] += draw.money(WINTER_FUEL)
    if draw.chance(P_TRANSFER):
        v["ptrans"] += draw.money(TRANSFERS)
    if children:
        v["cb"] += draw.money(CHILD_BENEFIT_FIRST)
        for _ in range(children - 1):
            v["cb"] += draw.money(CHILD_BENEFIT_OTHER)
        for _ in range(children):
            v["inkind"] += draw.money(INKIND_PER_CHILD)
        if region == "SCOTLAND":
            for _ in range(children):
                v["scp"] += draw.money(SCP_PER_CHILD)
    market = v["emp"] + v["semp"] - v["tloss"] + v["ppen"]
    if not pensioner and market < LOW_INCOME_LIMIT:
        target = "uc" if draw.chance(P_IN_WORK) else "legacy"
        v[target] += draw.money(LOW_INCOME_TOPUP)
        v["cts"] += draw.money(COUNCIL_TAX_SUPPORT)
    if pensioner and market + v["sp"] < PENSION_CREDIT_LIMIT * n_adult:
        v["pc"] += draw.money(PENSION_CREDIT)
        v["cts"] += draw.money(COUNCIL_TAX_SUPPORT)
    if disabled:
        v["disab"] += draw.money(DISABILITY)
        if not pensioner and draw.chance(P_CARER_IF_DISABLED):
            v["carer"] += draw.money(CARER)
    elif not pensioner and draw.chance(P_CARER):
        v["carer"] += draw.money(CARER)
    if not pensioner and draw.chance(P_CONTRIB):
        v["contrib"] += draw.money(CONTRIB)
    taxable = v["emp"] + v["semp"] + v["ppen"] + v["sp"]
    allowance = draw.money(TAX_ALLOWANCE) * n_adult
    v["it"] += round(max(0.0, taxable - allowance) * draw.uniform(TAX_RATE), 2)
    v["ni"] += round(
        max(0.0, v["emp"] + v["semp"] - allowance) * draw.uniform(NI_RATE), 2
    )
    v["pencon"] += round(v["emp"] * draw.uniform(PENSION_CONTRIBUTION), 2)
    if not pensioner and draw.chance(P_STUDENT_LOAN):
        v["slr"] += draw.money(STUDENT_LOAN)
    if not pensioner and draw.chance(P_MAINTENANCE_PAID):
        v["maint"] += draw.money(MAINTENANCE_PAID)
    if children and any(in_work) and n_u14:
        v["childcare"] += draw.money(CHILDCARE)
    ratio = (
        0.0 if draw.chance(P_REPORTED_ZERO) else draw.uniform(REPORTED_RATIO)
    )
    return {
        "n_adult": n_adult,
        "n_pen": n_pen,
        "n_ch_u14": n_u14,
        "n_ch_14p": n_14p,
        "hage": head_age,
        "in_work": in_work,
        "any_dis": int(disabled),
        "money": v,
        "reported_ratio": ratio,
    }


def _household_costs(draw: Draw, tenure: str, bu: dict) -> None:
    """Add household-level costs to the head's benefit unit (rule R13)."""
    v = bu["money"]
    v["ct"] += draw.money(COUNCIL_TAX)
    v["water"] += draw.money(WATER)
    v["energy"] += draw.money(ENERGY)
    v["liquid"] += draw.money(SAVINGS)
    if tenure in ("RENT_FROM_COUNCIL", "RENT_FROM_HA"):
        v["rent"] += draw.money(SOCIAL_RENT)
        v["svc"] += draw.money(SERVICE_CHARGES)
    elif tenure == "RENT_PRIVATELY":
        v["rent"] += draw.money(PRIVATE_RENT)
    else:
        v["strins"] += draw.money(STRUCTURAL_INSURANCE)
        if tenure == "OWNED_WITH_MORTGAGE":
            v["mortint"] += draw.money(MORTGAGE_INTEREST)
            v["mortcap"] += draw.money(MORTGAGE_CAPITAL)


def _draw_household(draw: Draw, index: int) -> dict:
    regions = CODES["region"]
    tenures = CODES["tenure"]
    # The first households walk every region and tenure; the rest draw.
    if index < len(regions) * len(tenures):
        region = regions[index % len(regions)]
        tenure = tenures[index % len(tenures)]
    else:
        region = draw.pick(regions)
        tenure = draw.pick(tenures)
    n_bu = 1
    if draw.chance(P_SECOND_BU):
        n_bu += 1
        if draw.chance(P_THIRD_BU):
            n_bu += 1
    bus = []
    for position in range(n_bu):
        pensioner = draw.chance(P_PENSIONER_BU)
        adults = 2 if (position == 0 and draw.chance(P_COUPLE)) else 1
        children = 0
        if position == 0 and not pensioner and draw.chance(P_CHILDREN):
            children = draw.integer(1, MAX_CHILDREN)
        bus.append(
            _new_bu(
                draw,
                adults=adults,
                pensioner=pensioner,
                children=children,
                region=region,
            )
        )
    _household_costs(draw, tenure, bus[0])
    return {
        "region": region,
        "tenure": tenure,
        "weight": draw.uniform(WEIGHT_RANGE),
        "bus": bus,
    }


def _edge_households(draw: Draw) -> list[dict]:
    """Households built to exercise the rules (design section 3.3)."""
    edges = []

    # Negative pre-reset BHC income: a trading loss above all income.
    h = _draw_household(draw, N_HOUSEHOLDS)
    h["bus"] = h["bus"][:1]
    v = h["bus"][0]["money"]
    for name in ADD_COLUMNS:
        v[name] = 0.0
    v["semp"] = draw.money(SELF_EMPLOYMENT) / 4
    v["tloss"] = v["semp"] + draw.money(TRADING_LOSS) + max(TRADING_LOSS)
    v["ct"] = draw.money(COUNCIL_TAX)
    h["bus"][0]["in_work"] = [False] * h["bus"][0]["n_adult"]
    h["edge"] = "negative_bhc"
    edges.append(h)

    # Housing costs above income: a low-income private renter.
    h = _draw_household(draw, N_HOUSEHOLDS)
    h["tenure"] = "RENT_PRIVATELY"
    h["bus"] = h["bus"][:1]
    v = h["bus"][0]["money"]
    for name in MONEY_COLUMNS:
        v[name] = 0.0
    v["legacy"] = draw.money(LOW_INCOME_TOPUP) / 2
    v["rent"] = max(PRIVATE_RENT) + v["legacy"]
    v["water"] = draw.money(WATER)
    h["edge"] = "housing_above_income"
    edges.append(h)

    # A three-benefit-unit household.
    h = _draw_household(draw, N_HOUSEHOLDS)
    while len(h["bus"]) < 3:
        h["bus"].append(
            _new_bu(
                draw,
                adults=1,
                pensioner=False,
                children=0,
                region=h["region"],
            )
        )
    h["edge"] = "three_benefit_units"
    edges.append(h)

    # Pensioner-only households: a single pensioner and a pensioner couple.
    for adults in (1, 2):
        region = draw.pick(CODES["region"])
        bu = _new_bu(
            draw, adults=adults, pensioner=True, children=0, region=region
        )
        h = {
            "region": region,
            "tenure": "OWNED_OUTRIGHT",
            "weight": draw.uniform(WEIGHT_RANGE),
            "bus": [bu],
            "edge": "pensioners_only",
        }
        _household_costs(draw, h["tenure"], bu)
        edges.append(h)

    # A working-age couple placed on the FYE 2025 BHC line later.
    region = draw.pick(CODES["region"])
    bu = _new_bu(draw, adults=2, pensioner=False, children=0, region=region)
    bu["in_work"] = [True, False]
    h = {
        "region": region,
        "tenure": "RENT_PRIVATELY",
        "weight": draw.uniform(WEIGHT_RANGE),
        "bus": [bu],
        "edge": "on_absolute_line",
    }
    _household_costs(draw, h["tenure"], bu)
    edges.append(h)
    return edges


def _bu_codes(bu: dict) -> dict:
    """Family type, work status and MIS type of one benefit unit."""
    adults, kids = bu["n_adult"], bu["n_ch_u14"] + bu["n_ch_14p"]
    famtypes = CODES["famtype"]
    if adults == 1:
        famtype = famtypes[2] if kids else famtypes[0]
    else:
        famtype = famtypes[3] if kids else famtypes[1]
    mis_labels = CODES["mis_type"]
    pensioners = bu["n_pen"]
    if kids:
        stem = "LONE_PARENT" if adults == 1 else "COUPLE"
        label = f"{stem}_{kids}"
    elif pensioners == adults:
        label = "SINGLE_PENSIONER" if adults == 1 else "COUPLE_PENSIONER"
    elif pensioners == 0:
        label = "SINGLE_WORKING_AGE" if adults == 1 else "COUPLE_WORKING_AGE"
    else:
        label = None
    mis = mis_labels.index(label) if label in mis_labels else -1
    return {
        "famtype": famtypes.index(famtype),
        "work": _work_code([bu["in_work"]], working_age=[adults - pensioners]),
        "mis_type": mis,
    }


def _work_code(in_work_lists, working_age) -> int:
    """HBAI-style work status over the unit's working-age adults."""
    work = CODES["work"]
    n_working_age = sum(working_age)
    n_working = sum(sum(flags) for flags in in_work_lists)
    if n_working_age == 0:
        return work.index("PENSIONER_HOUSEHOLD")
    if n_working == n_working_age:
        return work.index("ALL_ADULTS_WORKING")
    if n_working:
        return work.index("SOME_WORKING")
    return work.index("WORKLESS")


def _unit_rows(households: list[dict]) -> tuple[dict, dict, dict, dict]:
    """Return integer-free unit attributes and float money, by table."""
    hh_attr = {k: [] for k in _ATTRIBUTES}
    bu_attr = {k: [] for k in _ATTRIBUTES + ("hh",)}
    bu_money = {name: [] for name in MONEY_COLUMNS + REPORTED_COLUMNS}
    weights = []
    for h_index, h in enumerate(households):
        weight = int(round(h["weight"] * WEIGHT_SCALE))
        weights.append(weight)
        region_code = CODES["region"].index(h["region"])
        country_code = CODES["country"].index(_region_country(h["region"]))
        tenure_code = CODES["tenure"].index(h["tenure"])
        totals = {k: 0 for k in ("n_adult", "n_pen", "n_ch_u14", "n_ch_14p")}
        for bu in h["bus"]:
            codes = _bu_codes(bu)
            nper = bu["n_adult"] + bu["n_ch_u14"] + bu["n_ch_14p"]
            row = _attribute_row(
                bu,
                weight=weight,
                nper=nper,
                region=region_code,
                country=country_code,
                tenure=tenure_code,
                codes=codes,
                any_in_work=any(bu["in_work"]),
            )
            for key, value in row.items():
                bu_attr[key].append(value)
            bu_attr["hh"].append(h_index)
            for name, value in bu["money"].items():
                bu_money[name].append(value)
            for group in REPORTED_GROUPS:
                modelled = bu["money"][group]
                bu_money[f"mod_{group}"].append(modelled)
                bu_money[f"rep_{group}"].append(
                    round(modelled * bu["reported_ratio"], 2)
                )
            for key in totals:
                totals[key] += bu[key]
        head = h["bus"][0]
        nper = totals["n_adult"] + totals["n_ch_u14"] + totals["n_ch_14p"]
        if len(h["bus"]) == 1:
            codes = _bu_codes(head)
        else:
            codes = {
                "famtype": CODES["famtype"].index("MULTI_UNIT"),
                "work": _work_code(
                    [bu["in_work"] for bu in h["bus"]],
                    working_age=[
                        bu["n_adult"] - bu["n_pen"] for bu in h["bus"]
                    ],
                ),
                "mis_type": -1,
            }
        combined = dict(totals)
        combined["hage"] = head["hage"]
        combined["any_dis"] = int(any(bu["any_dis"] for bu in h["bus"]))
        row = _attribute_row(
            combined,
            weight=weight,
            nper=nper,
            region=region_code,
            country=country_code,
            tenure=tenure_code,
            codes=codes,
            any_in_work=any(any(bu["in_work"]) for bu in h["bus"]),
        )
        for key, value in row.items():
            hh_attr[key].append(value)
    return hh_attr, bu_attr, bu_money, {"weights": weights}


_ATTRIBUTES = (
    "w_all",
    "w_child",
    "w_wa",
    "w_pen",
    "w_dis",
    "w_inwork",
    "nper",
    "n_adult",
    "n_ch_u14",
    "n_ch_14p",
    "n_pen",
    "hage",
    "region",
    "country",
    "tenure",
    "famtype",
    "work",
    "any_dis",
    "mis_type",
)


def _attribute_row(
    unit, *, weight, nper, region, country, tenure, codes, any_in_work
) -> dict:
    children = unit["n_ch_u14"] + unit["n_ch_14p"]
    return {
        "w_all": weight * nper,
        "w_child": weight * children,
        "w_wa": weight * (unit["n_adult"] - unit["n_pen"]),
        "w_pen": weight * unit["n_pen"],
        "w_dis": weight * nper * unit["any_dis"],
        "w_inwork": weight * nper * int(any_in_work),
        "nper": nper,
        "n_adult": unit["n_adult"],
        "n_ch_u14": unit["n_ch_u14"],
        "n_ch_14p": unit["n_ch_14p"],
        "n_pen": unit["n_pen"],
        "hage": unit["hage"],
        "region": region,
        "country": country,
        "tenure": tenure,
        "famtype": codes["famtype"],
        "work": codes["work"],
        "any_dis": unit["any_dis"],
        "mis_type": codes["mis_type"],
    }


def _integer_tables(households, *, growth, base_year: bool):
    """Round the float money columns into the two integer tables."""
    hh_attr, bu_attr, bu_money, _ = _unit_rows(households)
    link = np.asarray(bu_attr["hh"], dtype=np.int64)
    n_hh = len(households)
    money_names = list(MONEY_COLUMNS)
    if base_year:
        money_names += REPORTED_COLUMNS
    floats = {
        name: np.asarray(bu_money[name], dtype=np.float64) * growth[name]
        for name in money_names
    }
    hh_int, bu_int = {}, {}
    for name in money_names:
        hh_int[name], bu_int[name] = allocate_rounded(floats[name], link, n_hh)
    bu_pre = sum(floats[c] for c in ADD_COLUMNS) - sum(
        floats[c] for c in SUBTRACT_COLUMNS
    )
    hh_pre = np.bincount(link, weights=bu_pre, minlength=n_hh)
    for table, pre in ((hh_int, hh_pre), (bu_int, bu_pre)):
        integer_sum = sum(table[c] for c in ADD_COLUMNS) - sum(
            table[c] for c in SUBTRACT_COLUMNS
        )
        table["resid_bhc"] = np.rint(pre).astype(np.int64) - integer_sum
    household = {k: [int(x) for x in v] for k, v in hh_attr.items()}
    # Copies of one household share its number, as clones of a survey
    # household do in the real bundles.
    household["src"] = [h.get("src", i) for i, h in enumerate(households)]
    benefit_unit = {k: [int(x) for x in v] for k, v in bu_attr.items()}
    for name, values in hh_int.items():
        household[name] = [int(x) for x in values]
    for name, values in bu_int.items():
        benefit_unit[name] = [int(x) for x in values]
    return household, benefit_unit


def _bhc_ahc(household: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pre = sum(np.asarray(household[c]) for c in ADD_COLUMNS) - sum(
        np.asarray(household[c]) for c in SUBTRACT_COLUMNS
    )
    pre = pre + np.asarray(household["resid_bhc"])
    bhc = np.maximum(pre, 0)
    ahc = bhc - sum(np.asarray(household[c]) for c in HOUSING_COLUMNS)
    return pre, bhc, ahc


def _factors(household: dict) -> dict[str, np.ndarray]:
    scale = SYNTHETIC_SCALES["modified_oecd"]
    return {b: additive_factor(household, scale[b]) for b in ("bhc", "ahc")}


def _median_week(household: dict, basis: str) -> float:
    _, bhc, ahc = _bhc_ahc(household)
    income = bhc if basis == "bhc" else ahc
    eq = income / _factors(household)[basis]
    return (
        inverse_cdf_median(eq, household["w_all"])
        / SYNTHETIC_METHODS["weeks_per_year"]
    )


def _index_series(draw: Draw) -> dict:
    years = range(FIRST_INDEX_YEAR, max(UK_BUNDLE_YEARS) + 1)
    out = {}
    for name in INDEX_NAMES:
        variants = ("bhc", "ahc") if name == "hbai_deflator" else ("bhc",)
        series = {}
        for variant in variants:
            level = INDEX_START
            values = {}
            for year in years:
                if year > FIRST_INDEX_YEAR:
                    level *= 1 + draw.uniform(INDEX_GROWTH)
                values[str(year)] = round(level, 3)
            series[variant] = values
        if "ahc" not in series:
            series["ahc"] = dict(series["bhc"])
        out[name] = {
            "bhc": series["bhc"],
            "ahc": series["ahc"],
            "projection_from": PROJECTION_FROM,
            "source": SYNTHETIC_SOURCE,
        }
    return out


def _ratio(indices: dict, name: str, variant: str, to_year, from_year):
    series = indices[name][variant]
    return series[str(to_year)] / series[str(from_year)]


def _growth(indices: dict, year: int) -> dict:
    """Per-column uprating from the base year to ``year``."""
    earnings = _ratio(indices, "awe", "bhc", year, BASE_YEAR)
    prices = _ratio(indices, "cpi", "bhc", year, BASE_YEAR)
    private = {"emp", "semp", "tloss", "inv", "ppen", "ptrans", "it", "ni"}
    private |= {"pencon", "slr", "maint", "liquid"}
    names = MONEY_COLUMNS + REPORTED_COLUMNS
    return {n: earnings if n in private else prices for n in names}


def _budgets(draw: Draw, indices: dict) -> tuple[dict, dict]:
    """Budget tables by family type, and the rule per adult and child."""
    base = {}
    first = draw.uniform(MIS_FIRST_ADULT)
    other = draw.uniform(MIS_OTHER_ADULT)
    child = draw.uniform(MIS_CHILD)
    for label in CODES["mis_type"]:
        adults = 2 if label.startswith("COUPLE") else 1
        kids = int(label.rsplit("_", 1)[1]) if label[-1].isdigit() else 0
        amount = first + other * (adults - 1) + child * kids
        if "PENSIONER" in label:
            amount *= MIS_PENSIONER_DISCOUNT
        base[label] = amount
    share = draw.uniform(DESTITUTION_SHARE)
    out = {"mis": {}, "destitution": {}}
    rules = {}
    for year in UK_BUNDLE_YEARS:
        ratio = _ratio(indices, "cpi", "bhc", year, BASE_YEAR)
        out["mis"][str(year)] = {
            k: round(v * ratio, 2) for k, v in base.items()
        }
        out["destitution"][str(year)] = {
            k: round(v * ratio * share, 2) for k, v in base.items()
        }
        rules[str(year)] = {
            "first_adult": round(first * ratio * share, 2),
            "additional_adult": round(other * ratio * share, 2),
            "child": round(child * ratio * share, 2),
        }
    out["source"] = SYNTHETIC_SOURCE
    return out, {"destitution": rules, "source": SYNTHETIC_SOURCE}


def _component_groups() -> dict:
    groups = json.loads(COMPONENT_GROUPS.read_text())["groups"]
    return {
        name: {
            "flag": entry["flag"],
            "sign": entry["sign"],
            "variables": entry["variables"],
        }
        for name, entry in groups.items()
    }


def _record(value) -> dict:
    return {"value": value, "source": SYNTHETIC_SOURCE}


def _place_on_line(households: list[dict], weeks: float) -> int:
    """Trim the on-line household's earnings to a whole weekly line.

    Returns the weekly FYE 2025 BHC line, in whole pounds, at which that
    couple (factor 1) sits exactly. Earnings move by whole pounds, so the
    integer residual is unchanged.
    """
    index = next(
        i
        for i, h in enumerate(households)
        if h.get("edge") == "on_absolute_line"
    )
    target = SYNTHETIC_METHODS["headline_median_share"] * _median_week(
        _integer_tables(households, growth=_unit_growth(), base_year=True)[0],
        "bhc",
    )
    bu = households[index]["bus"][0]
    v = bu["money"]
    # Earnings that put BHC income near the target, then whole pounds off
    # so the annual income is a whole number of weeks.
    other = sum(v[c] for c in ADD_COLUMNS if c != "emp") - sum(
        v[c] for c in SUBTRACT_COLUMNS
    )
    v["emp"] = round(target * weeks - other, 2) + ON_LINE_CORRECTION
    household, _ = _integer_tables(
        households, growth=_unit_growth(), base_year=True
    )
    bhc = int(_bhc_ahc(household)[1][index])
    v["emp"] -= bhc % int(weeks)
    household, _ = _integer_tables(
        households, growth=_unit_growth(), base_year=True
    )
    bhc = int(_bhc_ahc(household)[1][index])
    assert bhc % int(weeks) == 0, "on-line household did not land on a week"
    return bhc // int(weeks)


def _unit_growth() -> dict:
    return {n: 1.0 for n in MONEY_COLUMNS + REPORTED_COLUMNS}


def _add_median_ties(households: list[dict]) -> None:
    """Append copies of the BHC median household (ties at the median)."""
    household, _ = _integer_tables(
        households, growth=_unit_growth(), base_year=True
    )
    _, bhc, _ = _bhc_ahc(household)
    eq = bhc / _factors(household)["bhc"]
    median = inverse_cdf_median(eq, household["w_all"])
    index = int(np.flatnonzero(eq == median)[0])
    source = households[index]
    source["src"] = index
    for _ in range(MEDIAN_TIES):
        copy = json.loads(json.dumps(source))
        copy["edge"] = "median_tie"
        households.append(copy)


def _fixture_ref(draw: Draw, households, line_week_bhc: int) -> dict:
    indices = _index_series(draw)
    base = _integer_tables(households, growth=_unit_growth(), base_year=True)
    share = SYNTHETIC_METHODS["headline_median_share"]
    published = {
        b: round(_median_week(base[0], b) * PUBLISHED_MEDIAN_UPLIFT, 2)
        for b in ("bhc", "ahc")
    }
    anchor = {"fye2025": BASE_YEAR, "fye2011": FIRST_INDEX_YEAR}
    published_2010 = {
        b: round(
            published[b]
            * _ratio(indices, "hbai_deflator", b, FIRST_INDEX_YEAR, BASE_YEAR)
            * FYE2011_REAL_GAP,
            2,
        )
        for b in ("bhc", "ahc")
    }
    lines = {"fye2025": {}, "fye2011": {}}
    for basis in ("bhc", "ahc"):
        base_line = (
            float(line_week_bhc)
            if basis == "bhc"
            else float(round(share * published[basis]))
        )
        lines["fye2025"][basis] = {
            str(y): base_line
            * _ratio(indices, "hbai_deflator", basis, y, BASE_YEAR)
            for y in UK_BUNDLE_YEARS
        }
        lines["fye2011"][basis] = {
            str(y): share
            * published_2010[basis]
            * _ratio(indices, "hbai_deflator", basis, y, FIRST_INDEX_YEAR)
            for y in UK_BUNDLE_YEARS
        }
    budgets, budget_formulas = _budgets(draw, indices)
    return {
        "synthetic": True,
        "note": SYNTHETIC_SOURCE,
        "methods": {k: _record(v) for k, v in SYNTHETIC_METHODS.items()},
        "equivalence_scales": {
            name: dict(entry, source=SYNTHETIC_SOURCE)
            for name, entry in SYNTHETIC_SCALES.items()
        },
        "medians_and_lines": {
            "published_median_week": {
                b: {
                    str(FIRST_INDEX_YEAR): published_2010[b],
                    str(BASE_YEAR): published[b],
                }
                for b in ("bhc", "ahc")
            },
            "absolute_line_week": lines,
            "anchor_year": anchor,
            "source": SYNTHETIC_SOURCE,
        },
        "inflation_indices": indices,
        "budgets": budgets,
        "budget_formulas": budget_formulas,
        "component_groups": _component_groups(),
    }


def _pe_block(household: dict, ref: dict, year: int) -> dict:
    pre, bhc, ahc = _bhc_ahc(household)
    factors = _factors(household)
    weeks = ref["methods"]["weeks_per_year"]["value"]
    share = ref["methods"]["headline_median_share"]["value"]
    lines = ref["medians_and_lines"]["absolute_line_week"]
    eq = {"bhc": bhc / factors["bhc"], "ahc": ahc / factors["ahc"]}
    pe = {
        "bhc_pre": [int(x) for x in pre],
        "bhc": [int(x) for x in bhc],
        "ahc": [int(x) for x in ahc],
    }
    for basis in ("bhc", "ahc"):
        pe[f"eq_{basis}_1e4"] = [
            int(x) for x in np.rint(factors[basis] * EQUIVALISATION_SCALE)
        ]
        median = inverse_cdf_median(eq[basis], household["w_all"])
        pe[f"median_{basis}"] = median
        pe[f"rel_poor_{basis}"] = [int(x) for x in eq[basis] < share * median]
        for prefix, anchor in (("abs", "fye2025"), ("abs11", "fye2011")):
            line = lines[anchor][basis][str(year)] * weeks
            pe[f"{prefix}_line_{basis}"] = line
            pe[f"{prefix}_poor_{basis}"] = [int(x) for x in eq[basis] < line]
    return pe


def build_bundles() -> dict[int, dict]:
    """Return the synthetic bundle for every year in ``UK_BUNDLE_YEARS``."""
    draw = Draw(SEED)
    households = [_draw_household(draw, i) for i in range(N_HOUSEHOLDS)]
    households.extend(_edge_households(draw))
    weeks = SYNTHETIC_METHODS["weeks_per_year"]
    line_week_bhc = _place_on_line(households, weeks)
    _add_median_ties(households)
    ref = _fixture_ref(draw, households, line_week_bhc)
    edges = [h.get("edge") for h in households]
    bundles = {}
    for year in UK_BUNDLE_YEARS:
        growth = (
            _unit_growth()
            if year == BASE_YEAR
            else _growth(ref["inflation_indices"], year)
        )
        household, benefit_unit = _integer_tables(
            households, growth=growth, base_year=year == BASE_YEAR
        )
        bundle = {
            "schema": SCHEMA,
            "country": "uk",
            "year": year,
            "fiscal_year_label": fiscal_year_label(year),
            "dataset": "synthetic",
            "release": None,
            "build": None,
            "policyengine_uk_version": None,
            "synthetic": True,
            "calculated_only": True,
            "weight_scale": WEIGHT_SCALE,
            "base_year": BASE_YEAR,
            "generator": {
                "script": "scripts/uk/make_uk_fixture.py",
                "seed": SEED,
                "households_drawn": N_HOUSEHOLDS,
            },
            "codes": CODES,
            "household": household,
            "benefit_unit": benefit_unit,
            "pe": _pe_block(household, ref, year),
            "edge_cases": {
                name: [i for i, e in enumerate(edges) if e == name]
                for name in sorted({e for e in edges if e})
            },
            "fixture_ref": ref,
        }
        validate_uk_bundle(bundle)
        audit = verify_uk_bundle_identities(bundle)
        if not audit.ok:
            raise AssertionError(f"synthetic {year}: {audit.problems}")
        bundle["audit"] = audit.to_dict()
        bundles[year] = bundle
    return bundles


def _outputs(bundles: dict[int, dict]) -> dict[Path, dict]:
    out = {FIXTURE_PATH: bundles[BASE_YEAR]}
    for year, bundle in bundles.items():
        out[WEB_DIR / bundle_filename(year, synthetic=True)] = bundle
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if a committed file differs from a fresh build.",
    )
    args = parser.parse_args(argv)
    outputs = _outputs(build_bundles())
    if args.check:
        stale = [
            str(path.relative_to(REPO_ROOT))
            for path, bundle in outputs.items()
            if not path.exists()
            or bundle_bytes(read_bundle_file(path)) != bundle_bytes(bundle)
        ]
        if stale:
            print("Stale synthetic UK bundles: " + ", ".join(stale))
            return 1
        print("Synthetic UK bundles are up to date.")
        return 0
    for path, bundle in outputs.items():
        write_bundle_file(bundle, path)
        n_hh = len(bundle["household"]["w_all"])
        n_bu = len(bundle["benefit_unit"]["w_all"])
        print(f"wrote {path.relative_to(REPO_ROOT)} ({n_hh} hh, {n_bu} bu)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
