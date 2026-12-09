"""Map CPS ASEC public-use columns to PolicyEngine US input variables.

This module has no PolicyEngine import, so the mapping can be tested
offline. ``scripts/build_policyengine_overlays.py`` reads the IRS SOI
splits from the pinned PolicyEngine US parameter tree, builds the input
arrays here, checks every name against the pinned system and only then
runs the simulation.

CPS codes follow the Census CPS ASEC public-use data dictionary, as used in
policyengine-us-data's ``datasets/cps/cps.py`` (archived 2026-07-02): RESNSS
reason codes 1 retired, 2 disabled, 3 widowed, 4 spouse, 5 surviving child,
6 dependent child, 7 on behalf of children, 8 other; OI_OFF 12 strike
benefits, 20 alimony.
"""

from __future__ import annotations

from typing import Dict, Mapping, Sequence, Tuple

import numpy as np
import pandas as pd

PERSON_COLS: Tuple[str, ...] = (
    "PH_SEQ",
    "PF_SEQ",
    "P_SEQ",
    "A_LINENO",
    "A_SPOUSE",
    "A_AGE",
    "A_SEX",
    "TAX_ID",
    "FILESTAT",
    "DEP_STAT",
    "SPM_ID",
    "SPM_TENMORTSTATUS",
    "SPM_CAPHOUSESUB",
    "SPM_SNAPSUB",
    "SPM_SCHLUNCH",
    "SPM_ENGVAL",
    "SPM_WICVAL",
    "SPM_BBSUBVAL",
    "SPM_CHILDCAREXPNS",
    "MARSUPWT",
    "WSAL_VAL",
    "SEMP_VAL",
    "FRSE_VAL",
    "INT_VAL",
    "DIV_VAL",
    "RNT_VAL",
    "PNSN_VAL",
    "ANN_VAL",
    "DBTN_VAL",
    "SS_VAL",
    "RESNSS1",
    "RESNSS2",
    "SSI_VAL",
    "PAW_VAL",
    "UC_VAL",
    "WC_VAL",
    "VET_VAL",
    "SRVS_VAL",
    "DSAB_VAL",
    "CSP_VAL",
    "CHSP_VAL",
    "FIN_VAL",
    "ED_VAL",
    "OI_VAL",
    "OI_OFF",
    "MCAID",
    "PHIP_VAL",
    "PMED_VAL",
    "POTC_VAL",
    "PEDISDRS",
    "PEDISEAR",
    "PEDISEYE",
    "PEDISOUT",
    "PEDISPHY",
    "PEDISREM",
    "CAP_VAL",
)
# Columns some survey years lack; they are zero-filled on load.
OPTIONAL_PERSON_COLS: Tuple[str, ...] = ("SPM_BBSUBVAL", "CAP_VAL")
HOUSEHOLD_COLS: Tuple[str, ...] = ("H_SEQ", "GESTFIPS", "HSUP_WGT", "GTCO")

TAKEUP_MODES: Tuple[str, ...] = ("reported", "full")

# Each share is numerator / (numerator + denominator) of two
# calibration.gov.irs.soi parameters (IRS SOI Publication 1304, Table 1.4).
SOI_SPLITS: Dict[str, Tuple[str, str]] = {
    "taxable_interest_share": (
        "taxable_interest_income",
        "tax_exempt_interest_income",
    ),
    "qualified_dividend_share": (
        "qualified_dividend_income",
        "non_qualified_dividend_income",
    ),
    "taxable_pension_share": (
        "taxable_pension_income",
        "tax_exempt_pension_income",
    ),
    "long_term_capital_gains_share": (
        "long_term_capital_gains",
        "short_term_capital_gains",
    ),
}
SOI_PARAMETER_PREFIX = "calibration.gov.irs.soi"

# Variables PolicyEngine US defines by month. The overlay writes them for
# all twelve months of the reference year.
MONTHLY_INPUTS = frozenset(
    {
        "receives_snap",
        "receives_tanf",
        "receives_ssi",
        "takes_up_wic_if_eligible",
    }
)

RESNSS_RETIRED = (1,)
RESNSS_DISABLED = (2,)
RESNSS_SURVIVOR = (3, 5)
RESNSS_DEPENDENT = (4, 6, 7)
OI_OFF_STRIKE = 12
OI_OFF_ALIMONY = 20
SS_FALLBACK_RETIREMENT_AGE = 62
SSI_DISABILITY_AGE_LIMIT = 65


def soi_shares(
    series: Mapping[str, Mapping[int, float]], tax_year: int
) -> Dict[str, dict]:
    """Compute the SOI income splits for ``tax_year``.

    ``series`` maps each parameter name in ``SOI_SPLITS`` to its values by
    tax year, as read from the pinned PolicyEngine US parameter tree. Each
    share uses the latest tax year at or before ``tax_year`` that both
    parameters cover, and records which year it used.
    """
    out: Dict[str, dict] = {}
    for share, (num_name, den_name) in SOI_SPLITS.items():
        num, den = series[num_name], series[den_name]
        years = sorted(y for y in set(num) & set(den) if y <= tax_year)
        if not years:
            raise ValueError(
                f"No IRS SOI year at or before {tax_year} for {share}"
            )
        y = years[-1]
        total = float(num[y]) + float(den[y])
        if total <= 0:
            raise ValueError(f"Non-positive SOI total for {share} in {y}")
        out[share] = {
            "value": float(num[y]) / total,
            "soi_tax_year": y,
            "numerator": f"{SOI_PARAMETER_PREFIX}.{num_name}",
            "denominator": f"{SOI_PARAMETER_PREFIX}.{den_name}",
        }
    return out


def social_security_components(
    ss: np.ndarray,
    resnss1: np.ndarray,
    resnss2: np.ndarray,
    age: np.ndarray,
) -> Dict[str, np.ndarray]:
    """Split SS_VAL by CPS reason codes, falling back to age 62.

    A person with several codes gets the whole amount in the first of
    retirement, disability, survivors and dependents. A recipient with no
    informative code is a retiree from age 62 and disabled below it.
    """

    def has(codes: Sequence[int]) -> np.ndarray:
        return np.isin(resnss1, codes) | np.isin(resnss2, codes)

    ret = has(RESNSS_RETIRED)
    dis = has(RESNSS_DISABLED) & ~ret
    srv = has(RESNSS_SURVIVOR) & ~ret & ~dis
    dep = has(RESNSS_DEPENDENT) & ~ret & ~dis & ~srv
    unclassified = (ss > 0) & ~(ret | dis | srv | dep)
    old = age >= SS_FALLBACK_RETIREMENT_AGE
    zero = np.zeros_like(ss)
    return {
        "social_security_retirement": np.where(
            ret | (unclassified & old), ss, zero
        ),
        "social_security_disability": np.where(
            dis | (unclassified & ~old), ss, zero
        ),
        "social_security_survivors": np.where(srv, ss, zero),
        "social_security_dependents": np.where(dep, ss, zero),
    }


def county_fips_codes(state: np.ndarray, gtco: np.ndarray) -> np.ndarray:
    """Five-character county FIPS where CPS identifies the county, else ''.

    PolicyEngine US joins ``county_fips`` against state-plus-county codes
    and falls back to the first county in the state for ''.
    """
    state = np.asarray(state, dtype=np.int64)
    gtco = np.asarray(gtco, dtype=np.int64)
    return np.array(
        [
            f"{s:02d}{c:03d}" if c > 0 else ""
            for s, c in zip(state.tolist(), gtco.tolist())
        ],
        dtype="S5",
    )


def _unit_first_rows(ids: np.ndarray) -> np.ndarray:
    """Row positions of the first person in each unit, in id order."""
    return (
        pd.Series(np.arange(len(ids), dtype=np.int64))
        .groupby(ids, sort=True)
        .first()
        .to_numpy(dtype=np.int64)
    )


def _unit_any(ids: np.ndarray, flag: np.ndarray) -> np.ndarray:
    """Whether any member of each unit (in id order) has ``flag``."""
    return (
        pd.Series(np.asarray(flag, dtype=bool))
        .groupby(ids, sort=True)
        .any()
        .to_numpy(dtype=bool)
    )


def build_input_arrays(
    pp: pd.DataFrame,
    hh: pd.DataFrame,
    shares: Mapping[str, Mapping[str, float]],
    takeup: str = "reported",
) -> Dict[str, np.ndarray]:
    """Build PolicyEngine US inputs for one CPS ASEC reference year.

    ``pp`` holds ``PERSON_COLS`` and ``hh`` holds ``HOUSEHOLD_COLS`` for the
    persons and households being simulated (a whole year or one household
    chunk). ``shares`` is ``soi_shares``'s output. ``takeup`` is "reported"
    (program take-up and receipt follow what CPS ASEC reports) or "full"
    (no take-up inputs, so PolicyEngine US's defaults of full take-up
    apply).

    Entity arrays (tax units, SPM units, households, families, marital
    units) come in ascending id order, which is the order PolicyEngine US
    assigns when it reads the ids.
    """
    if takeup not in TAKEUP_MODES:
        raise ValueError(f"takeup must be one of {TAKEUP_MODES}")
    col = {c: pp[c].to_numpy() for c in pp.columns}
    f32 = {
        c: pp[c].to_numpy(dtype=np.float32)
        for c in pp.columns
        if c.endswith("_VAL") or (c.startswith("SPM_") and c != "SPM_ID")
    }
    age = col["A_AGE"].astype(np.float32)

    person_id = col["PH_SEQ"].astype(np.int64) * 100 + col["P_SEQ"].astype(
        np.int64
    )
    family_id = col["PH_SEQ"].astype(np.int64) * 100 + col["PF_SEQ"].astype(
        np.int64
    )
    tax_id = col["TAX_ID"].astype(np.int64)
    spm_id = col["SPM_ID"].astype(np.int64)
    raw_mu = col["PH_SEQ"].astype(np.int64) * 1_000_000 + np.maximum(
        col["A_LINENO"].astype(np.int64), col["A_SPOUSE"].astype(np.int64)
    )
    hh_used = (
        hh[hh["H_SEQ"].isin(np.unique(col["PH_SEQ"]))]
        .drop_duplicates("H_SEQ")
        .sort_values("H_SEQ")
    )
    spm_first = _unit_first_rows(spm_id)

    dis_cols = [
        "PEDISDRS",
        "PEDISEAR",
        "PEDISEYE",
        "PEDISOUT",
        "PEDISPHY",
        "PEDISREM",
    ]
    is_disabled = (pp[dis_cols] == 1).any(axis=1).to_numpy(dtype=bool)
    reported_ssi = f32["SSI_VAL"] > 0
    # SSI requires recipients under 65 to be disabled or blind; CPS
    # disability items miss some of them.
    is_disabled = is_disabled | (
        reported_ssi & (age < SSI_DISABILITY_AGE_LIMIT)
    )

    tenure = (
        pd.Series(col["SPM_TENMORTSTATUS"][spm_first])
        .map({1: "OWNER_WITH_MORTGAGE", 2: "OWNER_WITHOUT_MORTGAGE"})
        .fillna("RENTER")
        .to_numpy(dtype="S24")
    )

    interest = f32["INT_VAL"]
    dividends = f32["DIV_VAL"]
    pensions = f32["PNSN_VAL"] + f32["ANN_VAL"] + f32["DBTN_VAL"]
    gains = f32["CAP_VAL"]

    def share(name: str) -> np.float32:
        return np.float32(shares[name]["value"])

    oi = f32["OI_VAL"]
    oi_off = col["OI_OFF"]
    alimony = oi_off == OI_OFF_ALIMONY
    strike = oi_off == OI_OFF_STRIKE

    arrays: Dict[str, np.ndarray] = {
        "person_id": person_id,
        "person_household_id": col["PH_SEQ"].astype(np.int64),
        "person_family_id": family_id,
        "person_tax_unit_id": tax_id,
        "person_spm_unit_id": spm_id,
        "person_marital_unit_id": raw_mu,
        "household_id": hh_used["H_SEQ"].to_numpy(dtype=np.int64),
        "family_id": np.unique(family_id),
        "tax_unit_id": np.unique(tax_id),
        "spm_unit_id": np.unique(spm_id),
        "marital_unit_id": np.unique(raw_mu),
        "household_weight": hh_used["HSUP_WGT"].to_numpy(dtype=np.float32)
        / 100.0,
        "state_fips": hh_used["GESTFIPS"].to_numpy(dtype=np.int32),
        "county_fips": county_fips_codes(
            hh_used["GESTFIPS"].to_numpy(), hh_used["GTCO"].to_numpy()
        ),
        "is_household_head": col["P_SEQ"] == 1,
        "age": age,
        "is_female": col["A_SEX"] == 2,
        "is_blind": col["PEDISEYE"] == 1,
        "is_disabled": is_disabled,
        "is_tax_unit_dependent": col["DEP_STAT"] > 0,
        "employment_income": f32["WSAL_VAL"],
        "self_employment_income": f32["SEMP_VAL"],
        "farm_operations_income": f32["FRSE_VAL"],
        "taxable_interest_income": interest * share("taxable_interest_share"),
        "tax_exempt_interest_income": interest
        * (1 - share("taxable_interest_share")),
        "qualified_dividend_income": dividends
        * share("qualified_dividend_share"),
        "non_qualified_dividend_income": dividends
        * (1 - share("qualified_dividend_share")),
        "rental_income": f32["RNT_VAL"],
        "long_term_capital_gains": gains
        * share("long_term_capital_gains_share"),
        "short_term_capital_gains": gains
        * (1 - share("long_term_capital_gains_share")),
        "taxable_private_pension_income": pensions
        * share("taxable_pension_share"),
        "tax_exempt_private_pension_income": pensions
        * (1 - share("taxable_pension_share")),
        **social_security_components(
            f32["SS_VAL"],
            col["RESNSS1"],
            col["RESNSS2"],
            age,
        ),
        "unemployment_compensation": f32["UC_VAL"],
        "workers_compensation": f32["WC_VAL"],
        "veterans_benefits": f32["VET_VAL"],
        "survivor_benefits": f32["SRVS_VAL"],
        "disability_benefits": f32["DSAB_VAL"],
        "child_support_received": f32["CSP_VAL"],
        "child_support_expense": f32["CHSP_VAL"],
        "financial_assistance": f32["FIN_VAL"],
        "educational_assistance": f32["ED_VAL"],
        "alimony_income": np.where(alimony, oi, 0).astype(np.float32),
        "strike_benefits": np.where(strike, oi, 0).astype(np.float32),
        "miscellaneous_income": np.where(alimony | strike, 0, oi).astype(
            np.float32
        ),
        "health_insurance_premiums_without_medicare_part_b": f32["PHIP_VAL"],
        "over_the_counter_health_expenses": f32["POTC_VAL"],
        "other_medical_expenses": f32["PMED_VAL"],
        "spm_unit_pre_subsidy_childcare_expenses": f32["SPM_CHILDCAREXPNS"][
            spm_first
        ],
        "spm_unit_energy_subsidy": f32["SPM_ENGVAL"][spm_first],
        "spm_unit_tenure_type": tenure,
    }
    if len(arrays["household_id"]) != len(np.unique(col["PH_SEQ"])):
        raise ValueError("Every person's household must be in the hh table")

    if takeup == "reported":
        snap = f32["SPM_SNAPSUB"][spm_first] > 0
        tanf = _unit_any(spm_id, f32["PAW_VAL"] > 0)
        wic_unit = f32["SPM_WICVAL"][spm_first] > 0
        # Broadcast each SPM unit's WIC receipt to its members.
        spm_pos = np.searchsorted(np.unique(spm_id), spm_id)
        arrays.update(
            {
                "takes_up_snap_if_eligible": snap,
                "receives_snap": snap,
                "takes_up_tanf_if_eligible": tanf,
                "receives_tanf": tanf,
                "takes_up_ssi_if_eligible": reported_ssi,
                "receives_ssi": reported_ssi,
                "takes_up_wic_if_eligible": wic_unit[spm_pos],
                "takes_up_school_meals_if_eligible": (
                    f32["SPM_SCHLUNCH"][spm_first] > 0
                ),
                "takes_up_medicaid_if_eligible": col["MCAID"] == 1,
            }
        )
    return arrays


def household_chunk(
    person_household_ids: np.ndarray, index: int, count: int
) -> np.ndarray:
    """Boolean mask of persons in household chunk ``index`` of ``count``.

    Chunk ``i`` of ``K`` holds the households (in order of first
    appearance) at positions ``floor(i*n/K)`` to ``floor((i+1)*n/K)``, so
    chunks ``2i`` and ``2i+1`` of ``2K`` together equal chunk ``i`` of
    ``K``. Tax units and SPM units never cross households, so simulating a
    chunk gives the same person results as simulating the whole year.
    """
    if not 0 <= index < count:
        raise ValueError("chunk index out of range")
    order = pd.unique(np.asarray(person_household_ids))
    n = len(order)
    lo, hi = (index * n) // count, ((index + 1) * n) // count
    return np.isin(person_household_ids, order[lo:hi])
