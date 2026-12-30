"""Packaged reference tables for US poverty measurement (2018-2025).

Includes:
- 23 BLS/BEA inflation indices plus BLS's posted FCSUti price index and an
  approximate FCSUti composite (2005-2025)
- Official Census 48-cell OPM threshold matrices (2018-2025)
- Official HHS ASPE Federal Poverty Guidelines (48+DC, Alaska, Hawaii)
- BLS/Census SPM base thresholds & CE component means (2018, 2019R-2025)
- CMS area prices and health schedules for the public-use HIPM approximation
- Older state prices and Medicare benchmarks for Microcosm
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np

DATA_DIR = Path(__file__).resolve().parent / "data"
REFERENCE_YEARS: Tuple[int, ...] = (
    2018,
    2019,
    2020,
    2021,
    2022,
    2023,
    2024,
    2025,
)


@lru_cache(maxsize=1)
def load_inflation_indices() -> Dict[str, Dict[str, object]]:
    """Return all 25 packaged US inflation indices keyed by short name."""
    path = DATA_DIR / "inflation_indices.json"
    return json.loads(path.read_text(encoding="utf-8"))["indices"]


def inflation_factor(index_name: str, from_year: int, to_year: int) -> float:
    """Return ``index[to_year] / index[from_year]`` for a packaged index."""
    indices = load_inflation_indices()
    if index_name not in indices:
        raise ValueError(
            f"Unknown inflation index {index_name!r}; "
            f"choose from {sorted(indices)}"
        )
    vals = indices[index_name]["values"]
    for yr in (from_year, to_year):
        if vals.get(str(yr)) is None:
            covered = [
                str(y) for y in REFERENCE_YEARS if vals.get(str(y)) is not None
            ]
            raise ValueError(
                f"Index {index_name!r} has no annual value for {yr}. "
                f"povcalc covers {', '.join(covered) or 'no years'} with this index."
            )
    return float(vals[str(to_year)]) / float(vals[str(from_year)])


@lru_cache(maxsize=1)
def load_opm_threshold_matrices() -> Dict[
    int, Dict[Tuple[int, int, bool], int]
]:
    """Return official Census 48-cell OPM threshold matrices for 2019-2025."""
    path = DATA_DIR / "opm_thresholds_2021_2025.json"
    raw = json.loads(path.read_text(encoding="utf-8"))["years"]
    out: Dict[int, Dict[Tuple[int, int, bool], int]] = {}
    for yr_str, cells in raw.items():
        parsed: Dict[Tuple[int, int, bool], int] = {}
        for key, val in cells.items():
            nper_s, kids_s, eld_s = key.split("|")
            parsed[(int(nper_s), int(kids_s), bool(int(eld_s)))] = int(val)
        out[int(yr_str)] = parsed
    return out


@lru_cache(maxsize=1)
def load_fpl_guidelines() -> Dict[int, Dict[str, Dict[str, int]]]:
    """Return official HHS ASPE Federal Poverty Guidelines for 2019-2025."""
    path = DATA_DIR / "fpl_guidelines.json"
    raw = json.loads(path.read_text(encoding="utf-8"))["years"]
    return {int(yr): info for yr, info in raw.items()}


MEDICARE_ELIGIBILITY_AGE = "gov.hhs.medicare.eligibility.min_age"


@lru_cache(maxsize=1)
def load_pe_parameters() -> dict:
    """Return policy parameters generated from PolicyEngine US."""
    path = DATA_DIR / "pe_parameters.json"
    return json.loads(path.read_text(encoding="utf-8"))


def pe_parameter(path: str, year: int) -> int | float:
    """Return one PolicyEngine US parameter value for ``year``.

    The value comes from the generated ``pe_parameters.json``. An unknown
    path or a year outside the table raises ``ValueError``, so callers never
    fall back to a hand-typed value.
    """
    values = load_pe_parameters()["values"]
    if path not in values:
        raise ValueError(
            f"pe_parameters.json has no PolicyEngine US parameter {path!r}; "
            "add it to scripts/build_pe_parameters.py and rebuild."
        )
    years = values[path]
    if str(year) not in years:
        raise ValueError(
            f"PolicyEngine US parameter {path!r} has no value for {year}; "
            f"pe_parameters.json covers {', '.join(sorted(years))}."
        )
    return years[str(year)]


@lru_cache(maxsize=1)
def load_methods() -> dict:
    """Return povcalc's statistical defaults and their sources."""
    path = DATA_DIR / "methods.json"
    return json.loads(path.read_text(encoding="utf-8"))


CE_REFERENCE_SHARE = load_methods()["ce_reference_share"]["value"]
CE_OTHER_NEEDS_MULTIPLIER = load_methods()["ce_other_needs_multiplier"][
    "value"
]
LINEAR_PER_PERSON_INCREMENT = load_methods()["linear_per_person_increment"][
    "value"
]


def alaska_hawaii_factors(fips: np.ndarray, year: int) -> np.ndarray:
    """Apply the HHS (originally OEO) AK/HI convention to non-HHS thresholds.

    ``year`` is the year whose threshold base the caller uses: the anchor
    year when the measure is anchored, otherwise the reference year. A year
    outside the generated table raises ``ValueError``.
    """
    table = load_pe_parameters()["derived"]["ak_hi_ratio_4p"]
    if str(year) not in table:
        raise ValueError(
            f"pe_parameters.json has no AK/HI guideline ratio for {year}; "
            f"it covers {', '.join(sorted(table))}."
        )
    ratios = table[str(year)]
    return np.where(
        fips == 2, ratios["AK"], np.where(fips == 15, ratios["HI"], 1.0)
    )


def linear_per_person_scale(nper: np.ndarray) -> np.ndarray:
    """Return povcalc's linear scale, normalized to a four-person unit."""
    increment = LINEAR_PER_PERSON_INCREMENT
    return (1.0 + increment * (nper - 1.0)) / (1.0 + increment * 3.0)


@lru_cache(maxsize=1)
def load_spm_all_tenure_bases() -> Dict[int, float]:
    """BLS all-tenure amounts for the thresholds Census used."""
    path = DATA_DIR / "spm_all_tenure_bases.json"
    raw = json.loads(path.read_text(encoding="utf-8"))["years"]
    return {int(year): float(base) for year, base in raw.items()}


@lru_cache(maxsize=1)
def load_spm_base_thresholds() -> Dict[int, Dict[int, float]]:
    """Return BLS/Census SPM base thresholds by tenure (1=mort, 2=nomort, 3=rent)."""
    path = DATA_DIR / "spm_base_thresholds.json"
    raw = json.loads(path.read_text(encoding="utf-8"))["years"]
    return {
        int(yr): {
            1: float(v["owner_with_mortgage"]),
            2: float(v["owner_without_mortgage"]),
            3: float(v["renter"]),
        }
        for yr, v in raw.items()
    }


@lru_cache(maxsize=1)
def load_hipm_benchmarks() -> Dict[str, object]:
    """Return ACA SLCSP and CMS Medicare schedules for the HIPM approximation."""
    path = DATA_DIR / "hipm_benchmarks.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_hipm_area_prices() -> dict:
    """Monthly silver benchmark and both out-of-pocket limits by area."""
    path = DATA_DIR / "hipm_area_prices.json"
    return json.loads(path.read_text(encoding="utf-8"))["years"]


@lru_cache(maxsize=1)
def load_ce_components() -> Dict[str, object]:
    """Return BLS CE 47th-53rd pct band component means (2018, 2019R-2025).

    2019R-2025 are backed out of BLS's published share and threshold tables;
    2018 is reconstructed to fit the earlier-method thresholds (note_2018).
    """
    path = DATA_DIR / "ce_components.json"
    components = json.loads(path.read_text(encoding="utf-8"))
    components["default_reference_share"] = CE_REFERENCE_SHARE
    components["default_other_needs_multiplier"] = CE_OTHER_NEEDS_MULTIPLIER
    return components


# Spec fields for the five CE threshold choices, in the ratio file's key order.
CE_CHOICE_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("ce_years", "years"),
    ("ce_lag", "lag"),
    ("ce_price_index", "price_index"),
    ("ce_sample", "sample"),
    ("ce_band", "band"),
    ("ce_tenure", "tenure"),
)
# The ratio file's name for tenure codes 1 (owner with mortgage), 2 (owner
# without mortgage) and 3 (renter), and for the pooled threshold.
CE_RATIO_NAMES: Dict[object, str] = {
    1: "owner_with_mortgage",
    2: "owner_without_mortgage",
    3: "renter",
    "pooled": "pooled",
}


@lru_cache(maxsize=1)
def load_ce_choice_ratios() -> Dict[str, object]:
    """Return spm-calculator's CE choice ratios (threshold years 2019-2025).

    Each available cell holds the out-of-pocket CE replication's threshold
    under that cell's choices over its threshold under BLS's choices, by
    tenure and pooled. ``scripts/import_ce_choice_ratios.py`` writes the
    file from a pinned spm-calculator receipt.
    """
    path = DATA_DIR / "ce_choice_ratios.json"
    ratios = json.loads(path.read_text(encoding="utf-8"))
    keys = [key for _, key in CE_CHOICE_FIELDS]
    if ratios["key_order"] != keys:
        raise ValueError(
            f"ce_choice_ratios.json key order {ratios['key_order']} "
            f"differs from {keys}."
        )
    names = sorted(CE_RATIO_NAMES.values())
    if sorted(ratios["ratio_order"]) != names:
        raise ValueError(
            f"ce_choice_ratios.json ratio order {ratios['ratio_order']} "
            f"does not name {names}."
        )
    return ratios


def ce_choice_options() -> Dict[str, Tuple[str, ...]]:
    """Return each CE choice's option values, default first, by ratio key."""
    return {
        choice["key"]: tuple(option["value"] for option in choice["options"])
        for choice in load_ce_choice_ratios()["choices"]
    }


#: The first threshold year the CE choices apply to, under every basket:
#: the first year whose published CPS ASEC thresholds follow BLS's current
#: choices. The 2018 and 2019 thresholds Census applied in the CPS ASEC
#: follow BLS's original method (the 30th to 36th percentiles among its
#: differences).
FIRST_CE_CHOICE_YEAR = 2020


def lookup_ce_choice_ratios(
    year: int, key: str, tenure_split: bool = True
) -> Dict[object, Optional[float]]:
    """Return ``key``'s ratios for threshold ``year`` by tenure code and pooled.

    With ``tenure_split`` the three tenure ratios must exist; without it, the
    pooled ratio. A ratio the file suppresses is None. Raises ``ValueError``
    naming the reason when a needed ratio is missing, so no caller falls
    back to 1.
    """
    if year < FIRST_CE_CHOICE_YEAR:
        raise ValueError(
            "CE choices apply to threshold years from "
            f"{FIRST_CE_CHOICE_YEAR}, the first year whose published CPS "
            "ASEC thresholds follow BLS's current choices, so povcalc "
            f"cannot set {year} thresholds under these CE choices."
        )
    data = load_ce_choice_ratios()
    years = data["ratios"]
    if str(year) not in years:
        raise ValueError(
            "The CE choice ratio file has no ratios for threshold year "
            f"{year}, so povcalc cannot set thresholds under these CE "
            "choices."
        )
    cell = years[str(year)].get(key)
    if cell is None:
        raise ValueError(f"Unknown CE choice cell {key!r}.")
    if isinstance(cell, dict):
        raise ValueError(
            f"CE choices {key!r} are unavailable for {year}: "
            f"{cell['unavailable']}"
        )
    position = {name: i for i, name in enumerate(data["ratio_order"])}
    ratios = {
        code: None
        if cell[position[name]] is None
        else float(cell[position[name]])
        for code, name in CE_RATIO_NAMES.items()
    }
    needed = (1, 2, 3) if tenure_split else ("pooled",)
    if any(ratios[code] is None for code in needed):
        reason = data.get("suppressed", {}).get(str(year), {}).get(key, "")
        raise ValueError(
            f"CE choices {key!r} have no {year} "
            f"{'tenure' if tenure_split else 'pooled'} ratios: {reason}"
        )
    return ratios


@lru_cache(maxsize=1)
def load_trend_comparability() -> Dict[str, object]:
    """Return what a reader needs to compare poverty rates across years.

    ``measures`` maps each 2009-2017 series to its key in the historical
    receipt and to the 2018-2025 summary series it ``continues``. ``breaks``
    lists changes between two consecutive years. A true ``line_break`` marks
    a year Census published both ways, before and after the change, so the
    chart doesn't join the two years. ``year_notes`` lists cautions about
    one year, ``custom_measures`` says how a reader's own measure behaves, and
    ``sources`` holds the citations.
    """
    path = DATA_DIR / "trend_comparability.json"
    return json.loads(path.read_text(encoding="utf-8"))


def lookup_opm_thresholds(
    nper: np.ndarray,
    kids: np.ndarray,
    head_age: np.ndarray,
    reference_year: int,
) -> np.ndarray:
    """Look up official Census OPM 48-cell thresholds for arrays of units."""
    matrices = load_opm_threshold_matrices()
    if reference_year not in matrices:
        raise ValueError(
            f"No OPM threshold matrix for reference year {reference_year}."
        )
    table = matrices[reference_year]
    nper_c = np.clip(np.asarray(nper, dtype=np.int64), 1, 9)
    kids_c = np.clip(
        np.minimum(
            np.asarray(kids, dtype=np.int64), np.maximum(nper_c - 1, 0)
        ),
        0,
        8,
    )
    elderly = (nper_c <= 2) & (np.asarray(head_age, dtype=np.int64) >= 65)
    result = np.empty(len(nper_c), dtype=np.float64)
    for (n_k, k_k, e_k), thresh in table.items():
        mask = (nper_c == n_k) & (kids_c == k_k) & (elderly == e_k)
        result[mask] = float(thresh)
    return result


def lookup_fpl_guidelines(
    unit_size: np.ndarray,
    state_fips: np.ndarray,
    reference_year: int,
    multiplier: float = 1.0,
) -> np.ndarray:
    """Compute official HHS Federal Poverty Guidelines (48+DC, AK, HI)."""
    guidelines = load_fpl_guidelines()
    if reference_year not in guidelines:
        raise ValueError(
            f"No HHS FPL guidelines for reference year {reference_year}."
        )
    return _guideline_amounts(
        unit_size, state_fips, guidelines[reference_year]
    ) * float(multiplier)


def _guideline_amounts(unit_size, state_fips, info):
    size = np.maximum(np.asarray(unit_size, dtype=np.int64), 1)
    fips = np.asarray(state_fips, dtype=np.int64)
    base = np.full(
        len(size), float(info["contiguous_48_dc"]["base_1"]), dtype=np.float64
    )
    inc = np.full(
        len(size),
        float(info["contiguous_48_dc"]["increment"]),
        dtype=np.float64,
    )
    ak = fips == 2
    hi = fips == 15
    base[ak] = float(info["alaska"]["base_1"])
    inc[ak] = float(info["alaska"]["increment"])
    base[hi] = float(info["hawaii"]["base_1"])
    inc[hi] = float(info["hawaii"]["increment"])
    return base + inc * (size - 1)


def cms_aca_age_ratio_to_40(ages: np.ndarray) -> np.ndarray:
    """Microcosm's statutory CMS age-rating curve normalized to age 40."""
    cfg = load_hipm_benchmarks()
    lut = np.asarray(cfg["aca_age_curves_to_40"]["default"], dtype=np.float64)
    a = np.clip(np.asarray(ages, dtype=np.int64), 0, len(lut) - 1)
    return lut[a]


def lookup_state_aca_silver_annual(
    state_fips: np.ndarray,
    ages: np.ndarray,
    reference_year: int,
) -> np.ndarray:
    """Compute Microcosm's annual ACA benchmark by state FIPS and age.

    Uses 51-jurisdiction age-40 monthly SLCSP averages (unweighted means of
    PolicyEngine US rating-area premiums, taken to age 40 with each state's own
    curve where it has one) rated at other ages by the exact 65-age CMS 3:1
    default curve or the Massachusetts (FIPS 25, 2:1) or DC (FIPS 11) curve.
    The Alabama, Minnesota, Mississippi, Oregon and Utah curves set only those
    states' age-40 benchmarks. New York and Vermont rate by family tier, not
    age; this approximates them per person: New York (FIPS 36) at 0.412 under
    21 and 1.000 from 21, Vermont (FIPS 50) at 1.000 at all ages.
    """
    cfg = load_hipm_benchmarks()
    yr_str = str(reference_year)
    fallback = float(cfg["years"][yr_str]["aca_silver_40_monthly"])
    st_table = cfg.get("state_aca_silver_40_monthly", {}).get(yr_str, {})
    curves = cfg["aca_age_curves_to_40"]
    lut_def = np.asarray(curves["default"], dtype=np.float64)
    lut_ma = np.asarray(curves["ma"], dtype=np.float64)
    lut_dc = np.asarray(curves["dc"], dtype=np.float64)

    fips = np.asarray(state_fips, dtype=np.int64)
    a = np.asarray(ages, dtype=np.int64)
    a_c = np.clip(a, 0, len(lut_def) - 1)

    base_monthly = np.full(len(fips), fallback, dtype=np.float64)
    for fips_str, val in st_table.items():
        base_monthly[fips == int(fips_str)] = float(val)

    age_ratio = lut_def[a_c].copy()
    ma = fips == 25
    dc = fips == 11
    ny = fips == 36
    vt = fips == 50
    age_ratio = np.where(ma, lut_ma[a_c], age_ratio)
    age_ratio = np.where(dc, lut_dc[a_c], age_ratio)
    age_ratio = np.where(ny, np.where(a < 21, 0.412, 1.0), age_ratio)
    age_ratio = np.where(vt, 1.0, age_ratio)
    return base_monthly * 12.0 * age_ratio


@lru_cache(maxsize=1)
def _census_shares() -> dict:
    path = DATA_DIR / "census_geoadj_housing_shares.json"
    return json.loads(path.read_text(encoding="utf-8"))["years"]


def census_geoadj_housing_shares(year: int) -> Dict[str, float]:
    """Shares Census used to construct SPM_GEOADJ, at Census precision."""
    return _census_shares()[str(year)]


def recover_acs_rent_index(
    spm_geoadj: np.ndarray,
    tenure_code: np.ndarray,
    reference_year: int,
    *,
    factor_shares: Optional[Dict[str, float]] = None,
) -> np.ndarray:
    """Undo the income reference year's composite factor before pricing a new basket.

    Microcosm supplies the shares used by its PolicyEngine model.
    """
    shares = factor_shares
    if shares is None:
        # Census rounds even the 2018 and 2025 threshold shares to
        # thousandths when forming the public-use geographic factors.
        shares = {
            key: round(value, 3)
            for key, value in census_geoadj_housing_shares(
                reference_year
            ).items()
        }
    ten = np.asarray(tenure_code, dtype=np.int64)
    geo = np.asarray(spm_geoadj, dtype=np.float64)
    s_h = np.where(
        ten == 1,
        shares["owner_with_mortgage"],
        np.where(ten == 2, shares["owner_without_mortgage"], shares["renter"]),
    )
    return np.clip(1.0 + (geo - 1.0) / s_h, 0.4, 3.0)
