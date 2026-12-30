"""Person amounts for the public-use approximation of Census's HIPM.

Census SEHSD-WP2023-17 describes coverage, need and benefits. For the
cost limits we also use SEHSD-WP2021-26 Table A1 and SEHSD-WP2024-05.
The public file lacks Census's insurance units. We group people by main
coverage within tax units, separating duals from other Medicare enrollees.
"""

import numpy as np
import pandas as pd

from .reference import (
    _guideline_amounts,
    load_fpl_guidelines,
    load_hipm_area_prices,
    load_hipm_benchmarks,
)

COVERAGE = ("MCARE", "MCAID", "GRP", "MIL", "DIR", "CHAMPVA", "VACARE")
MEDICARE, MEDICAID, EMPLOYER, DIRECT, VETERANS, UNINSURED, INFANT = range(7)


def main_coverage(frame):
    """Prefer reported coverage, then logical, hot-deck and unit imputations."""

    def score(kind):
        flag = frame["I_" + kind].clip(lower=0).to_numpy(dtype=int)
        return np.where(frame[kind] == 1, np.array([0, 2, 1, 3])[flag], 4)

    # argmin breaks ties in Census's order. Uninsured wins only if all
    # five scores are 4.
    scores = [
        score("MCARE"),
        score("MCAID"),
        np.minimum(score("GRP"), score("MIL")),
        score("DIR"),
        np.minimum(score("CHAMPVA"), score("VACARE")),
    ]
    cover = np.argmin(scores, axis=0)
    cover[np.min(scores, axis=0) == 4] = UNINSURED
    cover[frame["COV"] == 0] = INFANT
    return cover


def _area_prices(frame, year):
    """Use the most specific published location with a benchmark."""
    prices = load_hipm_area_prices()[str(year)]
    codes = frame[["GESTFIPS", "GTCO", "GTCBSA"]].fillna(0).astype(int)
    areas = codes.drop_duplicates()
    rows = []
    for state, county, metro in areas.itertuples(index=False, name=None):
        rows.append(
            (county > 0 and prices["county"].get(f"{state:02d}{county:03d}"))
            or (metro > 0 and prices["cbsa"].get(f"{state:02d}-{metro:05d}"))
            or prices["state"][f"{state:02d}"]
        )
    index = pd.MultiIndex.from_frame(areas)
    positions = index.get_indexer(pd.MultiIndex.from_frame(codes))
    return np.asarray(rows, dtype=float)[positions].T


def _need(frame, cfg, year, tax, cover, monthly):
    age = np.maximum(frame["A_AGE"].to_numpy() - 1, 0)
    factors = np.asarray(cfg["federal_age_factors"])
    annual = 12 * monthly
    need = annual * factors[np.minimum(age, len(factors) - 1)]
    rules = cfg["rules"]
    child = (age < rules["child_rating_age"]) & (cover != INFANT)
    adult = (age >= rules["child_rating_age"]) & (cover != INFANT)
    adults = _sum(adult, tax)
    children = _sum(child, tax)
    tiered = np.zeros(len(frame), dtype=bool)
    for state, tiers in cfg["family_tiers"].items():
        here = frame["GESTFIPS"].to_numpy() == int(state)
        tiered |= here
        share = np.where(
            adults == 1,
            tiers["one_adult_children"],
            tiers["two_adults_children"],
        )
        need[here] = annual[here]
        rated = here & child & (adults > 0)
        need[rated] *= share[rated] / children[rated]

    # Apply the federal child cap once, before any sharing-unit choices.
    eligible = child & ~tiered & (cover != MEDICARE)
    rank = (
        pd.Series(need)
        .where(eligible)
        .groupby(tax, sort=False)
        .rank(method="first", ascending=False)
    )
    need[rank > rules["max_rated_children"]] = 0
    need[cover == MEDICARE] = cfg["medicare_need"][str(year)]
    need[cover == INFANT] = 0
    return need


def _sum(values, groups):
    return (
        pd.Series(values)
        .groupby(groups, sort=False)
        .transform("sum")
        .to_numpy()
    )


def _capped(values, insurance, limit):
    """Distribute a unit's capped expense in proportion to each payment."""
    total = _sum(values, insurance)
    scale = np.divide(
        limit, total, out=np.ones_like(values), where=total > limit
    )
    return values * scale


def _credit(cfg, year, state, need, insurance, income, pct, employer):
    rules = cfg["rules"]
    floor = np.where(
        np.isin(state, cfg["nonexpansion_fips"][str(year)]),
        rules["credit_floor_pct_nonexpansion"],
        rules["credit_floor_pct"],
    )
    eligible = (pct >= floor) & ~employer
    if year <= rules["credit_ceiling_last_year"]:
        eligible &= pct <= rules["credit_ceiling_pct"]

    # The first rate in a band can differ from the previous band's last.
    low, first, last = np.asarray(cfg["contribution_pct"][str(year)]).T
    band = np.searchsorted(low, pct, side="right") - 1
    width = np.diff(low, append=np.inf)
    rate = first[band] + (last - first)[band] * (pct - low[band]) / width[band]
    total = _sum(need, insurance)
    credit = np.maximum(total - rate / 100 * income, 0)
    return np.divide(
        need * credit,
        total,
        out=np.zeros_like(need),
        where=eligible & (total > 0),
    )


def health_amounts(frame: pd.DataFrame, year: int) -> pd.DataFrame:
    """Return unrounded annual need, gross benefit, premiums and other costs."""
    cfg = load_hipm_benchmarks()
    rules = cfg["rules"]
    cover = main_coverage(frame)
    present = cover != INFANT
    medicare = cover == MEDICARE
    medicaid = cover == MEDICAID
    dual = medicare & (frame["MCAID"].to_numpy() == 1)
    direct = cover == DIRECT
    tax = frame.groupby(["SPM_ID", "TAX_ID"], sort=False).ngroup().to_numpy()
    insurance = [tax, cover, dual]
    monthly, individual, family = _area_prices(frame, year)
    need = _need(frame, cfg, year, tax, cover, monthly)

    def dollars(column):
        return frame[column].fillna(0).to_numpy(dtype=float)

    state = frame["GESTFIPS"].to_numpy()
    income = np.maximum(_sum(dollars("PTOTVAL") * present, tax), 0)
    previous = load_fpl_guidelines().get(year - 1, cfg["fpl_2017"])
    line = _guideline_amounts(_sum(present, tax), state, previous)
    pct = 100 * income / line
    offer = ((frame["GRP"] == 1) | (frame["MIL"] == 1)) & present
    employer = offer.groupby(frame["PH_SEQ"]).transform("any").to_numpy()

    benefit = need.copy()
    benefit[cover == UNINSURED] = 0
    part_year = medicaid & (frame["MCAID_CYR"].to_numpy() == 2)
    benefit[part_year] *= rules["part_year_medicaid_share"]
    benefit[direct] = _credit(
        cfg, year, state, need, insurance, income, pct, employer
    )[direct]

    # Census's papers leave Medicare premiums open. We count Part B alone
    # for Medicare, adding reported premiums for duals (Table A1).
    reported = medicaid | dual | (cover == EMPLOYER) | (cover == VETERANS)
    premium = np.maximum(dollars("PHIP_VAL"), 0) * reported
    premium += np.maximum(dollars("PEMCPREM"), 0) * medicare
    public_cap = np.where(
        medicaid | dual,
        rules["public_income_cap_share"] * np.maximum(dollars("HTOTVAL"), 0),
        np.inf,
    )
    premium_cap = np.minimum(_sum(benefit, insurance), public_cap)

    costs = np.maximum(dollars("PMED_VAL"), 0) + np.maximum(
        dollars("POTC_VAL"), 0
    )
    costs[~present] = 0
    shared = _sum(present, insurance) >= 2
    plan = np.where(shared, family, individual)
    limits = np.asarray(cfg["csr"][str(year)])
    multiple = np.where(shared, 2, 1)
    cap = np.where(plan > 0, plan, limits[-1] * multiple)
    reduced = (direct | (cover == VETERANS)) & ~employer
    income_limit = limits[np.searchsorted(rules["csr_pct"], pct)] * multiple
    cap[reduced] = np.minimum(cap[reduced], income_limit[reduced])
    cap = np.minimum(cap, public_cap)
    cap[medicare & ~dual] = np.inf
    return pd.DataFrame(
        {
            "hin": need,
            "hib": benefit,
            "prem": _capped(premium, insurance, premium_cap),
            "nonprem_moop": _capped(costs, insurance, cap),
        },
        index=frame.index,
    )
