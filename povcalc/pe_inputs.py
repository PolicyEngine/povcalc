"""Map CPS ASEC public-use columns to PolicyEngine US input variables.

This module has no PolicyEngine import, so the mapping can be tested
offline. ``scripts/build_policyengine_overlays.py`` reads the IRS SOI
series from the raw YAML files of the pinned PolicyEngine US package,
builds the input arrays here, checks every name against the pinned system
and only then runs the simulation.

CPS codes follow the Census CPS ASEC public-use data dictionary, as used in
policyengine-us-data's ``datasets/cps/cps.py`` (archived 2026-07-02): RESNSS
reason codes 1 retired, 2 disabled, 3 widowed, 4 spouse, 5 surviving child,
6 dependent child, 7 on behalf of children, 8 other; OI_OFF 12 strike
benefits, 20 alimony; PAW_TYP 1 TANF, 2 other public assistance, 3 both;
DST_SC 1 401(k), 2 403(b), 3 Roth IRA, 4 regular IRA, 5 Keogh, 6 SEP,
7 other retirement account.

SOI splits. Each share comes from the observed values in PolicyEngine US's
raw SOI calibration YAML files, never from the processed parameter tree,
whose uprating appends projected years. A share uses the latest tax year
at or before the reference year that both its numerator and denominator
observe, so the capital gains share uses TY2022 (short-term gains end
there) even though long-term gains run to TY2023.

Pensions and retirement distributions. PNSN_VAL + ANN_VAL is split into
taxable and tax-exempt private pension income by the SOI pension share.
That split is an imputation: the SOI denominator (gross pensions and
annuities) includes nontaxable rollovers, which pull the ratio below the
taxable share of pensions paid out as income. Retirement account
distributions map by DST_SC code over the (DST_SC1, DST_VAL1) and
(DST_SC2, DST_VAL2) pairs, which make up DBTN_VAL: regular IRA, 401(k),
403(b), SEP and Keogh distributions are taxable and Roth IRA distributions
are tax-exempt, the statutory defaults (IRC 402(a), 403(b)(1) and
408(d)(1) include distributions from traditional accounts in income;
408A(d)(1) excludes qualified Roth IRA distributions, and every Roth IRA
distribution is treated as qualified). CPS does not identify designated
Roth 401(k) or 403(b) accounts, so their distributions count as taxable.
Distributions from "other" accounts (code 7) count in full as taxable
private pension income.
The early-withdrawal pairs (DST_SC1_YNG, DST_VAL1_YNG and DST_SC2_YNG,
DST_VAL2_YNG) stay out: Census leaves them out of money income, so leaving
them out keeps PolicyEngine US's tax base on the income basis of SPM
resources. The archived policyengine-us-data builder included them.

Retirement source totals. The distribution mapping works on the source
integers: each person's mapped distributions must sum to DST_VAL1 +
DST_VAL2 exactly, with no tolerance, and ``build_input_arrays`` fails
otherwise (``check_distribution_conservation``). The float32 inputs must
then sum to PNSN_VAL + ANN_VAL + DST_VAL1 + DST_VAL2 within the float32
rounding of the imputed pension split (``check_retirement_conservation``).
Census's DBTN_VAL should equal DST_VAL1 + DST_VAL2:
``dbtn_val_comparison`` compares them on the source integers, and the
input diagnostics record the persons and dollars that differ. A
difference does not stop the run, and the inputs follow DST_VAL1 and
DST_VAL2 either way.

Reported take-up and receipt. An SPM unit receives TANF when a member
reports PAW_VAL > 0 with PAW_TYP 1 (TANF) or 3 (TANF and other
assistance). CPS cannot split a PAW_TYP 3 amount, so the whole amount
counts as TANF. Other assistance only (PAW_VAL with PAW_TYP 2: general,
emergency or refugee cash assistance and the like) enters PolicyEngine US
as reported ``general_assistance`` income in both take-up modes, so its
SNAP, school meal and WIC income tests count the same income that SPM
resources keep. PolicyEngine US also computes some state and county cash
grants itself and counts them in full as SNAP unearned income (the
programs in ``gov.usda.snap.income.sources.unearned_spm_unit``). The
transfer runs set each of those that PolicyEngine US computes to 0 as an
input (scripts/build_policyengine_overlays.py), so SNAP counts reported
other assistance once, as ``general_assistance``.
Medicaid enrollment is CAID == 1; MCAID also counts CHIP
and other means-tested coverage. CPS reports WIC receipt (WICYN) only for
adult women, so a child under PolicyEngine US's WIC child age limit
(``gov.usda.wic.age_limit.child``) in an SPM unit with SPM_WICVAL > 0 is
assumed enrolled.

Entities and source structure. PolicyEngine Core holds entity ids as
32-bit integers, so every id must be non-negative and below 2**31. Persons
are PH_SEQ * 100 + P_SEQ, families PH_SEQ * 100 + PF_SEQ, tax units TAX_ID,
SPM units SPM_ID and households PH_SEQ. Marital units are dense ids from 1,
ranked by (PH_SEQ, the larger of A_LINENO and A_SPOUSE), so a couple shares
one unit and everyone else is alone. A dense id depends on which persons a
run holds, so outputs are mapped by person, never by marital unit id.
``check_source_structure`` checks that person keys are unique, that tax,
SPM, family and marital units stay within one household, that marital
units hold at most two persons and every spouse line exists in the
household, and that every id fits Core's integers.
"""

from __future__ import annotations

import math
from numbers import Real
from typing import Dict, Mapping, Optional, Sequence, Tuple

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
    "SPM_HEAD",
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
    "DST_SC1",
    "DST_VAL1",
    "DST_SC2",
    "DST_VAL2",
    "DST_VAL1_YNG",
    "DST_VAL2_YNG",
    "SS_VAL",
    "RESNSS1",
    "RESNSS2",
    "SSI_VAL",
    "PAW_VAL",
    "PAW_TYP",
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
    "CAID",
    "WICYN",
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
# calibration.gov.irs.soi series (IRS SOI Publication 1304, Tables 1.4 and
# 1.4A), read from their raw YAML files under SOI_YAML_DIR.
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
# Package-relative folder of the raw SOI calibration YAML files.
SOI_YAML_DIR = "parameters/calibration/gov/irs/soi"
PENSION_SPLIT_NOTE = (
    "Imputation: PNSN_VAL + ANN_VAL is split by the IRS SOI ratio of "
    "taxable to total pensions and annuities. The SOI total includes "
    "nontaxable rollovers, which pull the ratio below the taxable share "
    "of pensions paid out as income."
)
SOI_SHARE_NOTES: Dict[str, str] = {"taxable_pension_share": PENSION_SPLIT_NOTE}

# Variables PolicyEngine US defines by month. The overlay writes them for
# all twelve months of the reference year.
MONTHLY_INPUTS = frozenset(
    {
        "receives_snap",
        "receives_tanf",
        "receives_ssi",
        "receives_wic",
        "takes_up_wic_if_eligible",
    }
)

# CPS ASEC PAW_TYP: 1 TANF, 2 other public assistance only, 3 both.
PAW_TYP_CODES: Tuple[int, ...] = (1, 2, 3)
PAW_TYP_TANF: Tuple[int, ...] = (1, 3)
PAW_TYP_OTHER_ONLY = 2

# Retirement income. PNSN_VAL + ANN_VAL is split by the SOI pension share;
# DST_VAL1 and DST_VAL2 (which make up DBTN_VAL) map by their DST_SC codes.
PENSION_COLS: Tuple[str, ...] = ("PNSN_VAL", "ANN_VAL")
DISTRIBUTION_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("DST_SC1", "DST_VAL1"),
    ("DST_SC2", "DST_VAL2"),
)
# Early withdrawals, which Census leaves out of money income.
EARLY_WITHDRAWAL_COLS: Tuple[str, ...] = ("DST_VAL1_YNG", "DST_VAL2_YNG")
DST_CODE_INPUTS: Dict[int, str] = {
    1: "taxable_401k_distributions",
    2: "taxable_403b_distributions",
    3: "tax_exempt_ira_distributions",
    4: "taxable_ira_distributions",
    5: "keogh_distributions",
    6: "taxable_sep_distributions",
    7: "taxable_private_pension_income",
}
RETIREMENT_INPUTS: Tuple[str, ...] = (
    "taxable_private_pension_income",
    "tax_exempt_private_pension_income",
    "taxable_ira_distributions",
    "tax_exempt_ira_distributions",
    "taxable_401k_distributions",
    "taxable_403b_distributions",
    "taxable_sep_distributions",
    "keogh_distributions",
)

INPUT_NOTES: Dict[str, str] = {
    "pension_split": PENSION_SPLIT_NOTE,
    "retirement_distributions": (
        "DST_VAL1 and DST_VAL2 map by DST_SC code: regular IRA, 401(k), "
        "403(b), SEP and Keogh distributions are taxable (IRC 402(a), "
        "403(b)(1), 408(d)(1)), Roth IRA distributions are tax-exempt and "
        "treated as qualified (408A(d)(1)), and other accounts count as "
        "taxable private pension income."
    ),
    "designated_roth": (
        "CPS does not identify designated Roth 401(k) or 403(b) accounts, "
        "so their distributions count as taxable."
    ),
    "early_withdrawals": (
        "DST_VAL1_YNG and DST_VAL2_YNG are left out because Census leaves "
        "them out of money income; the archived policyengine-us-data "
        "builder included them."
    ),
    "retirement_source_totals": (
        "Census's DBTN_VAL should equal DST_VAL1 + DST_VAL2. The run "
        "compares them on the source integers and records in "
        "dbtn_val_mismatch the persons whose amounts differ and the "
        "dollars by which they differ (DST_VAL1 + DST_VAL2 - DBTN_VAL), "
        "unweighted, plus the weighted absolute difference. The "
        "retirement inputs follow DST_VAL1 and DST_VAL2 by DST_SC code "
        "either way, and their mapping must conserve DST_VAL1 + DST_VAL2 "
        "exactly."
    ),
    "tanf_receipt": (
        "TANF receipt is PAW_VAL > 0 with PAW_TYP 1 or 3. CPS cannot split "
        "a PAW_TYP 3 (TANF and other) amount, so the whole amount counts "
        "as TANF."
    ),
    "general_assistance": (
        "Other assistance only (PAW_VAL with PAW_TYP 2: general, emergency "
        "or refugee cash assistance and the like) enters PolicyEngine US as "
        "reported general_assistance income, so its SNAP, school meal and "
        "WIC income tests count it, as SPM resources do."
    ),
    "medicaid_receipt": (
        "Medicaid enrollment is CAID == 1; MCAID also counts CHIP and "
        "other means-tested coverage."
    ),
    "wic_receipt": (
        "CPS reports WIC receipt (WICYN) only for adult women; a child "
        "under PolicyEngine US's WIC child age limit in an SPM unit with "
        "SPM_WICVAL > 0 is assumed enrolled."
    ),
}

# The DBTN_VAL comparison's fields in the input diagnostics
# (``dbtn_val_comparison``): whole-dollar counts first, then the weighted
# absolute difference in billions.
DBTN_VAL_DIAGNOSTIC = "dbtn_val_mismatch"
DBTN_VAL_WHOLE_DOLLAR_FIELDS: Tuple[str, ...] = (
    "persons",
    "absolute_dollars",
    "net_dollars",
)
DBTN_VAL_WEIGHTED_FIELD = "weighted_absolute_billions"

# The fields ``input_diagnostics`` returns. Household chunks partition a
# year's persons, so every count and dollar total adds across chunks;
# ``input_notes`` is text that every chunk shares.
INPUT_DIAGNOSTIC_KEYS: Tuple[str, ...] = (
    "early_withdrawals_excluded_persons",
    "early_withdrawals_excluded_weighted_billions",
    "retirement_distributions_weighted_billions_by_dst_sc",
    DBTN_VAL_DIAGNOSTIC,
    "public_assistance_persons_by_paw_typ",
    "public_assistance_weighted_billions_by_paw_typ",
    "input_notes",
)

# Take-up and receipt inputs PolicyEngine US defines on the SPM unit; the
# rest are Person inputs.
SPM_UNIT_TAKEUP_INPUTS = frozenset(
    {
        "takes_up_snap_if_eligible",
        "receives_snap",
        "takes_up_tanf_if_eligible",
        "receives_tanf",
        "takes_up_school_meals_if_eligible",
    }
)

# PolicyEngine Core stores integer variables, entity ids among them, as
# 32-bit integers (policyengine-core 3.43.0 variables/config.py; the holder
# casts inputs with astype).
INT32_LIMIT = 2**31
# A marital unit is one person or a couple.
MAX_MARITAL_UNIT_SIZE = 2

RESNSS_RETIRED = (1,)
RESNSS_DISABLED = (2,)
RESNSS_SURVIVOR = (3, 5)
RESNSS_DEPENDENT = (4, 6, 7)
OI_OFF_STRIKE = 12
OI_OFF_ALIMONY = 20


def soi_values_from_yaml(text: str, name: str) -> Dict[int, float]:
    """Observed values by tax year in one raw SOI calibration YAML file.

    Only the ``values`` mapping is read. PolicyEngine US's uprating, named
    under ``metadata``, runs when the parameter tree is processed, so the
    projected years it appends never enter. Every date must be January 1
    of a tax year and every value a finite positive number.
    """
    import yaml

    doc = yaml.safe_load(text)
    values = doc.get("values") if isinstance(doc, dict) else None
    if not isinstance(values, dict) or not values:
        raise ValueError(f"{name}: the raw YAML has no values")
    out: Dict[int, float] = {}
    for key, raw in values.items():
        when = str(key)
        if not (
            len(when) == 10 and when[:4].isdigit() and when[4:] == "-01-01"
        ):
            raise ValueError(f"{name}: {when} is not January 1 of a tax year")
        if isinstance(raw, dict):
            raw = raw.get("value")
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(f"{name}: {when} has non-numeric value {raw!r}")
        value = float(raw)
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name}: {when} has value {value}")
        out[int(when[:4])] = value
    return out


def read_soi_series(root) -> Dict[str, Dict[int, float]]:
    """Each SOI split series' observed values by tax year.

    ``root`` is the folder (a ``pathlib.Path`` or an ``importlib.resources``
    traversable) holding ``<name>.yaml`` for every name in ``SOI_SPLITS``.
    """
    out: Dict[str, Dict[int, float]] = {}
    for pair in SOI_SPLITS.values():
        for name in pair:
            text = (root / f"{name}.yaml").read_text(encoding="utf-8")
            out[name] = soi_values_from_yaml(text, name)
    return out


def soi_shares(
    series: Mapping[str, Mapping[int, float]],
    tax_year: int,
    *,
    source: str,
) -> Dict[str, dict]:
    """Compute the SOI income splits for ``tax_year``.

    ``series`` maps each name in ``SOI_SPLITS`` to its observed values by
    tax year (``read_soi_series``). Each share uses the latest tax year at
    or before ``tax_year`` that both its numerator and denominator observe,
    and records that year, both YAML paths and ``source`` (for example
    "raw YAML at policyengine-us 2.184.2").
    """
    out: Dict[str, dict] = {}
    for share, (num_name, den_name) in SOI_SPLITS.items():
        num, den = series[num_name], series[den_name]
        years = sorted(y for y in set(num) & set(den) if y <= tax_year)
        if not years:
            raise ValueError(
                f"No IRS SOI year at or before {tax_year} observes both "
                f"{num_name} and {den_name}"
            )
        y = years[-1]
        n, d = float(num[y]), float(den[y])
        if not (math.isfinite(n) and math.isfinite(d) and n > 0 and d > 0):
            raise ValueError(f"Non-positive SOI value for {share} in {y}")
        out[share] = {
            "value": n / (n + d),
            "soi_tax_year": y,
            "numerator": f"policyengine_us/{SOI_YAML_DIR}/{num_name}.yaml",
            "denominator": f"policyengine_us/{SOI_YAML_DIR}/{den_name}.yaml",
            "source": source,
        }
        if share in SOI_SHARE_NOTES:
            out[share]["note"] = SOI_SHARE_NOTES[share]
    return out


def social_security_components(
    ss: np.ndarray,
    resnss1: np.ndarray,
    resnss2: np.ndarray,
    age: np.ndarray,
    ss_retirement_age: float,
) -> Dict[str, np.ndarray]:
    """Split SS_VAL by CPS reason codes and the minimum retirement age.

    A person with several codes gets the whole amount in the first of
    retirement, disability, survivors and dependents. A recipient with no
    informative code is a retiree at or above PolicyEngine US's
    ``gov.ssa.social_security.minimum_retirement_age`` and disabled below it.
    """

    def has(codes: Sequence[int]) -> np.ndarray:
        return np.isin(resnss1, codes) | np.isin(resnss2, codes)

    ret = has(RESNSS_RETIRED)
    dis = has(RESNSS_DISABLED) & ~ret
    srv = has(RESNSS_SURVIVOR) & ~ret & ~dis
    dep = has(RESNSS_DEPENDENT) & ~ret & ~dis & ~srv
    unclassified = (ss > 0) & ~(ret | dis | srv | dep)
    old = age >= ss_retirement_age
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


def source_integers(pp: pd.DataFrame, column: str) -> np.ndarray:
    """A CPS ASEC column as 64-bit integers, read without rounding.

    CPS ASEC public-use codes and amounts are whole numbers. An integer
    column passes as it is; a float column must hold only finite whole
    numbers, or the call fails rather than truncate one.
    """
    values = pp[column].to_numpy()
    if np.issubdtype(values.dtype, np.integer):
        return values.astype(np.int64)
    as_float = values.astype(np.float64)
    bad = ~np.isfinite(as_float) | (as_float != np.round(as_float))
    if bad.any():
        raise ValueError(
            f"{column} holds {int(bad.sum())} values that are not whole "
            "numbers"
        )
    return as_float.astype(np.int64)


def _first_person(pp: pd.DataFrame, bad: np.ndarray) -> str:
    first = pp.iloc[int(np.flatnonzero(bad)[0])]
    return f"PH_SEQ {int(first['PH_SEQ'])}, P_SEQ {int(first['P_SEQ'])}"


def distribution_components(pp: pd.DataFrame) -> Dict[str, np.ndarray]:
    """Each person's DST_VAL1 and DST_VAL2, by input, in whole dollars.

    Maps each (DST_SC, DST_VAL) pair through ``DST_CODE_INPUTS`` on the
    source integers (``source_integers``). A positive amount under a code
    outside the Census dictionary fails rather than being dropped, and
    the mapped amounts must conserve DST_VAL1 + DST_VAL2 exactly
    (``check_distribution_conservation``).
    """
    n = len(pp)
    out = {
        name: np.zeros(n, dtype=np.int64)
        for name in dict.fromkeys(DST_CODE_INPUTS.values())
    }
    for code_col, val_col in DISTRIBUTION_PAIRS:
        code = source_integers(pp, code_col)
        val = source_integers(pp, val_col)
        unknown = np.unique(
            code[(val != 0) & ~np.isin(code, [*DST_CODE_INPUTS])]
        )
        if unknown.size:
            raise ValueError(
                f"{val_col} is nonzero under {code_col} codes "
                f"{unknown.tolist()}, which the Census dictionary lacks"
            )
        for c, name in DST_CODE_INPUTS.items():
            out[name] += np.where(code == c, val, 0)
    check_distribution_conservation(pp, out)
    return out


def check_distribution_conservation(
    pp: pd.DataFrame, mapped: Mapping[str, np.ndarray]
) -> None:
    """Fail unless each person's mapped distributions sum to DST_VAL1 +
    DST_VAL2 exactly.

    ``mapped`` holds whole-dollar integer arrays
    (``distribution_components``). The sums are integers, so the check
    has no tolerance: a mapping that loses or adds one dollar fails.
    """
    got = np.zeros(len(pp), dtype=np.int64)
    for name, values in mapped.items():
        values = np.asarray(values)
        if not np.issubdtype(values.dtype, np.integer):
            raise TypeError(f"{name}: mapped distributions must be integers")
        got = got + values.astype(np.int64)
    want = sum(source_integers(pp, v) for _, v in DISTRIBUTION_PAIRS)
    bad = got != want
    if bad.any():
        raise ValueError(
            f"{int(bad.sum())} persons' mapped retirement distributions do "
            "not sum to DST_VAL1 + DST_VAL2 exactly (first: "
            f"{_first_person(pp, bad)}; mapped minus source "
            f"{int((got - want)[bad].sum())} dollars in all)"
        )


def retirement_components(
    pp: pd.DataFrame, taxable_pension_share: float
) -> Dict[str, np.ndarray]:
    """Pension and retirement account distribution inputs for each person.

    PNSN_VAL + ANN_VAL is split by ``taxable_pension_share`` (an
    imputation; see ``PENSION_SPLIT_NOTE``). DST_VAL1 and DST_VAL2 map by
    their DST_SC codes through ``DST_CODE_INPUTS`` on the source integers
    (``distribution_components``, which checks the mapping exactly); code
    7 ("other") adds to taxable private pension income in full. The
    early-withdrawal pairs stay out.
    """
    n = len(pp)
    out = {name: np.zeros(n, dtype=np.float64) for name in RETIREMENT_INPUTS}
    pensions = sum(source_integers(pp, c) for c in PENSION_COLS).astype(
        np.float64
    )
    out["taxable_private_pension_income"] += pensions * taxable_pension_share
    out["tax_exempt_private_pension_income"] += pensions * (
        1 - taxable_pension_share
    )
    for name, amount in distribution_components(pp).items():
        out[name] += amount.astype(np.float64)
    return {k: v.astype(np.float32) for k, v in out.items()}


def check_retirement_conservation(
    pp: pd.DataFrame, arrays: Mapping[str, np.ndarray]
) -> None:
    """Fail unless each person's retirement inputs sum to the CPS amounts.

    The float32 pension and distribution inputs must add up to PNSN_VAL +
    ANN_VAL + DST_VAL1 + DST_VAL2 for every person, within float32
    rounding: at most one unit in the last float32 place of the person's
    total per input (``len(RETIREMENT_INPUTS)`` units, half a dollar for a
    total below 2**20 dollars). Only the imputed pension split rounds; the
    distribution mapping is checked exactly on the source integers
    (``check_distribution_conservation``). DBTN_VAL is compared with
    DST_VAL1 + DST_VAL2 only as a diagnostic (``dbtn_val_comparison``).
    """
    parts = [
        np.asarray(arrays[k], dtype=np.float64) for k in RETIREMENT_INPUTS
    ]
    got = sum(parts)
    want = sum(
        source_integers(pp, c)
        for c in (*PENSION_COLS, *(v for _, v in DISTRIBUTION_PAIRS))
    ).astype(np.float64)
    scale = np.maximum(sum(np.abs(p) for p in parts), np.abs(want))
    rounding = len(RETIREMENT_INPUTS) * np.spacing(
        scale.astype(np.float32)
    ).astype(np.float64)
    bad = ~(np.abs(got - want) <= rounding)
    if bad.any():
        raise ValueError(
            f"{int(bad.sum())} persons' pension and retirement distribution "
            "inputs do not sum to PNSN_VAL + ANN_VAL + DST_VAL1 + DST_VAL2 "
            f"(first: {_first_person(pp, bad)})"
        )


def dbtn_val_comparison(pp: pd.DataFrame) -> Dict[str, object]:
    """Census's DBTN_VAL against DST_VAL1 + DST_VAL2, on source integers.

    DBTN_VAL should equal the sum. Returns the persons whose amounts
    differ, the absolute and net (DST_VAL1 + DST_VAL2 - DBTN_VAL)
    differences in whole dollars, unweighted, and the absolute difference
    weighted by MARSUPWT / 100 in billions. Household chunks partition a
    year's persons, so each field adds across chunks. A difference is a
    diagnostic, not a failure: the inputs follow DST_VAL1 and DST_VAL2.
    """
    diff = sum(
        source_integers(pp, v) for _, v in DISTRIBUTION_PAIRS
    ) - source_integers(pp, "DBTN_VAL")
    w = pp["MARSUPWT"].to_numpy(dtype=np.float64) / 100.0
    persons, absolute, net = DBTN_VAL_WHOLE_DOLLAR_FIELDS
    return {
        persons: int((diff != 0).sum()),
        absolute: int(np.abs(diff).sum()),
        net: int(diff.sum()),
        DBTN_VAL_WEIGHTED_FIELD: float(
            np.dot(np.abs(diff).astype(np.float64), w) / 1e9
        ),
    }


def _public_assistance(pp: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray]:
    """PAW_VAL and PAW_TYP, failing on a payment with no assistance type."""
    amount = pp["PAW_VAL"].to_numpy(dtype=np.float64)
    kind = pp["PAW_TYP"].to_numpy(dtype=np.int64)
    untyped = np.unique(kind[(amount != 0) & ~np.isin(kind, PAW_TYP_CODES)])
    if untyped.size:
        raise ValueError(
            f"PAW_VAL is nonzero under PAW_TYP codes {untyped.tolist()}, "
            "which are neither TANF nor other assistance"
        )
    return amount, kind


def tanf_reporters(pp: pd.DataFrame) -> np.ndarray:
    """Persons reporting TANF: PAW_VAL > 0 with PAW_TYP 1 or 3."""
    amount, kind = _public_assistance(pp)
    return (amount > 0) & np.isin(kind, PAW_TYP_TANF)


def cps_tanf_assistance(pp: pd.DataFrame) -> np.ndarray:
    """Each person's PAW_VAL when it counts as TANF (PAW_TYP 1 or 3).

    The CPS amount PolicyEngine US's TANF replaces in the transfer
    overlay; a PAW_TYP 3 amount counts wholly as TANF.
    """
    amount, kind = _public_assistance(pp)
    return np.where(np.isin(kind, PAW_TYP_TANF), amount, 0.0)


def cps_other_assistance(pp: pd.DataFrame) -> np.ndarray:
    """Each person's PAW_VAL when it is other assistance only (PAW_TYP 2).

    General assistance, emergency assistance, refugee cash assistance and
    similar payments that PolicyEngine US's TANF does not replace.
    """
    amount, kind = _public_assistance(pp)
    return np.where(kind == PAW_TYP_OTHER_ONLY, amount, 0.0)


def input_diagnostics(pp: pd.DataFrame) -> dict:
    """Weighted counts and dollars that document the input mapping.

    Person amounts use MARSUPWT. Reports the early withdrawals left out,
    retirement distributions by DST_SC code, Census's DBTN_VAL against
    DST_VAL1 + DST_VAL2 (``dbtn_val_comparison``), public assistance by
    PAW_TYP and the notes in ``INPUT_NOTES``.
    """
    w = pp["MARSUPWT"].to_numpy(dtype=np.float64) / 100.0
    early = sum(
        pp[c].to_numpy(dtype=np.float64) for c in EARLY_WITHDRAWAL_COLS
    )
    by_code = {}
    for c in DST_CODE_INPUTS:
        amount = sum(
            np.where(
                pp[code_col].to_numpy(dtype=np.int64) == c,
                pp[val_col].to_numpy(dtype=np.float64),
                0,
            )
            for code_col, val_col in DISTRIBUTION_PAIRS
        )
        by_code[str(c)] = float(np.dot(amount, w) / 1e9)
    paw, kind = _public_assistance(pp)
    return {
        "early_withdrawals_excluded_persons": int((early > 0).sum()),
        "early_withdrawals_excluded_weighted_billions": float(
            np.dot(early, w) / 1e9
        ),
        "retirement_distributions_weighted_billions_by_dst_sc": by_code,
        DBTN_VAL_DIAGNOSTIC: dbtn_val_comparison(pp),
        "public_assistance_persons_by_paw_typ": {
            str(t): int(((paw > 0) & (kind == t)).sum()) for t in PAW_TYP_CODES
        },
        "public_assistance_weighted_billions_by_paw_typ": {
            str(t): float(np.dot(np.where(kind == t, paw, 0), w) / 1e9)
            for t in PAW_TYP_CODES
        },
        "input_notes": dict(INPUT_NOTES),
    }


def marital_unit_ids(pp: pd.DataFrame) -> np.ndarray:
    """Dense marital unit ids from 1 for these persons.

    Each person's unit is (PH_SEQ, the larger of A_LINENO and A_SPOUSE):
    spouses share the larger of their two line numbers, and a person with
    no spouse keeps their own. Units are numbered in ascending order of
    that pair, so no id exceeds the number of persons.
    """
    ph = pp["PH_SEQ"].to_numpy(dtype=np.int64)
    line = np.maximum(
        pp["A_LINENO"].to_numpy(dtype=np.int64),
        pp["A_SPOUSE"].to_numpy(dtype=np.int64),
    )
    if not len(ph):
        return np.zeros(0, dtype=np.int64)
    _, inverse = np.unique(
        np.stack([ph, line], axis=1), axis=0, return_inverse=True
    )
    return inverse.reshape(-1).astype(np.int64) + 1


def entity_ids(pp: pd.DataFrame) -> Dict[str, np.ndarray]:
    """Each person's PolicyEngine US entity ids, by entity."""
    ph = pp["PH_SEQ"].to_numpy(dtype=np.int64)
    return {
        "person": ph * 100 + pp["P_SEQ"].to_numpy(dtype=np.int64),
        "family": ph * 100 + pp["PF_SEQ"].to_numpy(dtype=np.int64),
        "tax_unit": pp["TAX_ID"].to_numpy(dtype=np.int64),
        "spm_unit": pp["SPM_ID"].to_numpy(dtype=np.int64),
        "household": ph,
        "marital_unit": marital_unit_ids(pp),
    }


def check_source_structure(pp: pd.DataFrame, hh: pd.DataFrame) -> dict:
    """Check that CPS ASEC persons nest in households as PolicyEngine needs.

    Fails, listing every problem found, unless (PH_SEQ, P_SEQ) and
    (PH_SEQ, A_LINENO) are unique; person ids are unique; every family, tax
    unit, SPM unit and marital unit lies within one household; no marital
    unit holds more than two persons; every A_SPOUSE line is a person in
    the same household; H_SEQ is unique in ``hh`` and holds every PH_SEQ;
    and every entity id is non-negative and below 2**31. Household chunks
    are only independent of each other when units never cross households.
    Returns counts for the run's diagnostics.
    """
    problems = []
    ph = pp["PH_SEQ"].to_numpy(dtype=np.int64)
    line = pp["A_LINENO"].to_numpy(dtype=np.int64)
    spouse = pp["A_SPOUSE"].to_numpy(dtype=np.int64)
    for cols in (("PH_SEQ", "P_SEQ"), ("PH_SEQ", "A_LINENO")):
        dup = int(pp.duplicated(list(cols)).sum())
        if dup:
            problems.append(f"{dup} duplicate ({', '.join(cols)}) rows")
    ids = entity_ids(pp)
    for name, values in ids.items():
        if len(values) and (values.min() < 0 or values.max() >= INT32_LIMIT):
            problems.append(
                f"{name} ids run from {int(values.min())} to "
                f"{int(values.max())}, outside 0 to 2**31 - 1"
            )
    dup_person = int(pd.Series(ids["person"]).duplicated().sum())
    if dup_person:
        problems.append(f"{dup_person} duplicate person ids")
    households = pd.Series(ph)
    for name in ("family", "tax_unit", "spm_unit", "marital_unit"):
        spans = households.groupby(ids[name]).nunique()
        crossing = spans.index[spans > 1]
        if len(crossing):
            problems.append(
                f"{len(crossing)} {name} ids span households (first: "
                f"{int(crossing[0])})"
            )
    sizes = pd.Series(ids["marital_unit"]).value_counts()
    too_big = int((sizes > MAX_MARITAL_UNIT_SIZE).sum())
    if too_big:
        problems.append(
            f"{too_big} marital units hold more than "
            f"{MAX_MARITAL_UNIT_SIZE} persons"
        )
    persons = pd.MultiIndex.from_arrays([ph, line])
    has_spouse = spouse > 0
    spouse_keys = pd.MultiIndex.from_arrays(
        [ph[has_spouse], spouse[has_spouse]]
    )
    dangling = int((~spouse_keys.isin(persons)).sum())
    if dangling:
        problems.append(
            f"{dangling} persons name an A_SPOUSE line absent from their "
            "household"
        )
    # Spouse pointers that the named spouse does not return.
    spouse_of = pd.Series(spouse, index=persons)
    spouse_of = spouse_of[~spouse_of.index.duplicated()]
    back = spouse_of.reindex(spouse_keys).to_numpy()
    one_way = int((back != line[has_spouse]).sum())
    h_seq = hh["H_SEQ"].to_numpy(dtype=np.int64)
    dup_h = int(pd.Series(h_seq).duplicated().sum())
    if dup_h:
        problems.append(f"{dup_h} duplicate H_SEQ rows in the household file")
    no_hh = np.setdiff1d(np.unique(ph), h_seq)
    if no_hh.size:
        problems.append(
            f"{no_hh.size} PH_SEQ values have no household record (first: "
            f"{int(no_hh[0])})"
        )
    if problems:
        raise ValueError(
            "CPS ASEC source structure fails: " + "; ".join(problems)
        )
    return {
        "persons": int(len(pp)),
        "households": int(len(np.unique(ph))),
        "household_records": int(len(h_seq)),
        **{
            label: int(len(np.unique(ids[name])))
            for name, label in (
                ("family", "families"),
                ("tax_unit", "tax_units"),
                ("spm_unit", "spm_units"),
                ("marital_unit", "marital_units"),
            )
        },
        "couples": int((sizes == MAX_MARITAL_UNIT_SIZE).sum()),
        "one_way_spouse_pointers": one_way,
        "max_ids": {
            name: int(values.max()) if len(values) else None
            for name, values in ids.items()
        },
    }


def person_takeup_flags(
    pp: pd.DataFrame, arrays: Mapping[str, np.ndarray]
) -> pd.DataFrame:
    """Each person's take-up and receipt inputs, keyed by (PH_SEQ, P_SEQ).

    SPM-unit inputs (``SPM_UNIT_TAKEUP_INPUTS``) are given to every member
    of the unit, so runs over different household chunks can be compared
    person by person.
    """
    units = np.asarray(arrays["spm_unit_id"])
    pos = np.searchsorted(units, np.asarray(arrays["person_spm_unit_id"]))
    out = {
        "PH_SEQ": pp["PH_SEQ"].to_numpy(dtype=np.int64),
        "P_SEQ": pp["P_SEQ"].to_numpy(dtype=np.int64),
    }
    for name in sorted(arrays):
        if not name.startswith(("takes_up_", "receives_")):
            continue
        values = np.asarray(arrays[name], dtype=bool)
        if name in SPM_UNIT_TAKEUP_INPUTS:
            if len(values) != len(units):
                raise ValueError(f"{name} is not one value per SPM unit")
            values = values[pos]
        elif len(values) != len(pp):
            raise ValueError(f"{name} is not one value per person")
        out[name] = values
    return pd.DataFrame(out)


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
    wic_child_age_limit: Optional[float] = None,
    *,
    ss_retirement_age: Optional[float] = None,
    ssi_aged_threshold: Optional[float] = None,
) -> Dict[str, np.ndarray]:
    """Build PolicyEngine US inputs for one CPS ASEC reference year.

    ``pp`` holds ``PERSON_COLS`` and ``hh`` holds ``HOUSEHOLD_COLS`` for the
    persons and households being simulated (a whole year or one household
    chunk). ``shares`` is ``soi_shares``'s output. ``takeup`` is "reported"
    (program take-up and receipt follow what CPS ASEC reports) or "full"
    (no take-up inputs, so PolicyEngine US's defaults of full take-up
    apply). Reported take-up needs ``wic_child_age_limit``, PolicyEngine
    US's ``gov.usda.wic.age_limit.child`` for the year.
    Both modes need positive, finite PolicyEngine US ages for the year:
    ``ss_retirement_age`` (``gov.ssa.social_security.minimum_retirement_age``)
    and ``ssi_aged_threshold`` (``gov.ssa.ssi.eligibility.aged_threshold``).

    Entity arrays (tax units, SPM units, households, families, marital
    units) come in ascending id order, which is the order PolicyEngine US
    assigns when it reads the ids (``entity_ids``; marital unit ids are
    dense, so they fit Core's 32-bit integers). The function fails unless
    every person's pension and distribution inputs sum to PNSN_VAL +
    ANN_VAL + DST_VAL1 + DST_VAL2 (``check_retirement_conservation``,
    after ``distribution_components`` checks the distribution mapping
    exactly).
    """
    if takeup not in TAKEUP_MODES:
        raise ValueError(f"takeup must be one of {TAKEUP_MODES}")
    for name, value in (
        ("ss_retirement_age", ss_retirement_age),
        ("ssi_aged_threshold", ssi_aged_threshold),
    ):
        if not (
            isinstance(value, Real) and math.isfinite(value) and value > 0
        ):
            raise ValueError(f"{name} must be finite and positive")
    if takeup == "reported" and not (
        wic_child_age_limit is not None
        and math.isfinite(wic_child_age_limit)
        and wic_child_age_limit > 0
    ):
        raise ValueError(
            "Reported take-up needs PolicyEngine US's WIC child age limit"
        )
    col = {c: pp[c].to_numpy() for c in pp.columns}
    f32 = {
        c: pp[c].to_numpy(dtype=np.float32)
        for c in pp.columns
        if c.endswith("_VAL") or (c.startswith("SPM_") and c != "SPM_ID")
    }
    age = col["A_AGE"].astype(np.float32)

    ids = entity_ids(pp)
    person_id, family_id = ids["person"], ids["family"]
    tax_id, spm_id = ids["tax_unit"], ids["spm_unit"]
    marital_id = ids["marital_unit"]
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
    # SSI requires disability or blindness below PolicyEngine US's
    # gov.ssa.ssi.eligibility.aged_threshold. CPS misses some of these cases.
    is_disabled = is_disabled | (reported_ssi & (age < ssi_aged_threshold))

    tenure = (
        pd.Series(col["SPM_TENMORTSTATUS"][spm_first])
        .map({1: "OWNER_WITH_MORTGAGE", 2: "OWNER_WITHOUT_MORTGAGE"})
        .fillna("RENTER")
        .to_numpy(dtype="S24")
    )

    interest = f32["INT_VAL"]
    dividends = f32["DIV_VAL"]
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
        "person_marital_unit_id": marital_id,
        "household_id": hh_used["H_SEQ"].to_numpy(dtype=np.int64),
        "family_id": np.unique(family_id),
        "tax_unit_id": np.unique(tax_id),
        "spm_unit_id": np.unique(spm_id),
        "marital_unit_id": np.unique(marital_id),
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
        **retirement_components(
            pp, float(shares["taxable_pension_share"]["value"])
        ),
        **social_security_components(
            f32["SS_VAL"],
            col["RESNSS1"],
            col["RESNSS2"],
            age,
            ss_retirement_age,
        ),
        "unemployment_compensation": f32["UC_VAL"],
        "workers_compensation": f32["WC_VAL"],
        "veterans_benefits": f32["VET_VAL"],
        "survivor_benefits": f32["SRVS_VAL"],
        "disability_benefits": f32["DSAB_VAL"],
        "child_support_received": f32["CSP_VAL"],
        "child_support_expense": f32["CHSP_VAL"],
        "financial_assistance": f32["FIN_VAL"],
        # Other assistance only (PAW_TYP 2), which SPM resources keep.
        "general_assistance": cps_other_assistance(pp).astype(np.float32),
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

    check_retirement_conservation(pp, arrays)

    if takeup == "reported":
        snap = f32["SPM_SNAPSUB"][spm_first] > 0
        tanf = _unit_any(spm_id, tanf_reporters(pp))
        # WICYN identifies adult women who receive WIC. A child under the
        # WIC child age limit in a unit that reports WIC value is assumed
        # enrolled; other members are not.
        wic_unit = f32["SPM_WICVAL"][spm_first] > 0
        spm_pos = np.searchsorted(np.unique(spm_id), spm_id)
        wic = (col["WICYN"] == 1) | (
            (age < wic_child_age_limit) & wic_unit[spm_pos]
        )
        medicaid = col["CAID"] == 1
        arrays.update(
            {
                "takes_up_snap_if_eligible": snap,
                "receives_snap": snap,
                "takes_up_tanf_if_eligible": tanf,
                "receives_tanf": tanf,
                "takes_up_ssi_if_eligible": reported_ssi,
                "receives_ssi": reported_ssi,
                "takes_up_wic_if_eligible": wic,
                "receives_wic": wic,
                "takes_up_school_meals_if_eligible": (
                    f32["SPM_SCHLUNCH"][spm_first] > 0
                ),
                "takes_up_medicaid_if_eligible": medicaid,
                "receives_medicaid": medicaid,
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
