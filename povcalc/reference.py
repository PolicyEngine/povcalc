"""Packaged reference tables for US poverty measurement (2019-2025).

Includes:
- 24 official BLS/BEA inflation indices (2005-2025)
- Official Census 48-cell OPM threshold matrices (2019-2025)
- Official HHS ASPE Federal Poverty Guidelines (48+DC, Alaska, Hawaii)
- BLS/Census SPM base thresholds matching CPS ASEC public-use releases
- Pilot Principal Poverty Measure (PPM) policy benchmarks (USDA TFP,
  HUD/NLIHC 2BR FMR, 51-state ACA SLCSP + Medicare benchmarks)
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, Tuple

import numpy as np

DATA_DIR = Path(__file__).resolve().parent / "data"
REFERENCE_YEARS: Tuple[int, ...] = (2019, 2020, 2021, 2022, 2023, 2024, 2025)


@lru_cache(maxsize=1)
def load_inflation_indices() -> Dict[str, Dict[str, object]]:
    """Return all 24 packaged US inflation indices keyed by short name."""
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
        if str(yr) not in vals:
            raise ValueError(
                f"Index {index_name!r} has no annual value for {yr}."
            )
    return float(vals[str(to_year)]) / float(vals[str(from_year)])


@lru_cache(maxsize=1)
def load_opm_threshold_matrices() -> Dict[int, Dict[Tuple[int, int, bool], int]]:
    """Return official Census 48-cell OPM threshold matrices for 2021-2025."""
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
    """Return official HHS ASPE Federal Poverty Guidelines for 2021-2025."""
    path = DATA_DIR / "fpl_guidelines.json"
    raw = json.loads(path.read_text(encoding="utf-8"))["years"]
    return {int(yr): info for yr, info in raw.items()}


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
def load_ppm_benchmarks() -> Dict[str, object]:
    """Return policy-based Pilot PPM benchmarks (2021-2025)."""
    path = DATA_DIR / "ppm_benchmarks.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_ce_components() -> Dict[str, object]:
    """Return official BLS CE 47th-53rd pct band component means (2021-2025)."""
    path = DATA_DIR / "ce_components.json"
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
        np.minimum(np.asarray(kids, dtype=np.int64), np.maximum(nper_c - 1, 0)),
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
    info = guidelines[reference_year]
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
    return (base + inc * (size - 1)) * float(multiplier)


def cms_aca_age_ratio_to_40(ages: np.ndarray) -> np.ndarray:
    """Statutory CMS 3:1 ACA age-rating curve normalized to age 40 (1.278)."""
    a = np.asarray(ages, dtype=np.int64)
    # Statutory CMS default age curve values (key anchor points, piecewise linear between)
    curve_ages = np.array(
        [0, 14, 15, 18, 20, 21, 25, 30, 35, 40, 45, 50, 55, 60, 64],
        dtype=np.float64,
    )
    curve_vals = np.array(
        [
            0.765,
            0.765,
            0.833,
            0.913,
            0.970,
            1.000,
            1.004,
            1.135,
            1.222,
            1.278,
            1.444,
            1.786,
            2.230,
            2.714,
            3.000,
        ],
        dtype=np.float64,
    )
    raw = np.interp(np.clip(a, 0, 64), curve_ages, curve_vals)
    return raw / 1.278


def lookup_state_aca_silver_annual(
    state_fips: np.ndarray,
    ages: np.ndarray,
    reference_year: int,
) -> np.ndarray:
    """Compute annual non-elderly ACA SLCSP benchmark by state FIPS and age.

    Uses 51-jurisdiction age-40 monthly SLCSP averages (PolicyEngine US / KFF)
    rated by the statutory CMS 3:1 age curve, with pure community rating in
    New York (FIPS 36: 0.412 under 21, 1.000 ages 21+) and Vermont (FIPS 50:
    1.000 for all ages).
    """
    cfg = load_ppm_benchmarks()
    yr_str = str(reference_year)
    fallback = float(cfg["years"][yr_str]["aca_silver_40_monthly"])
    st_table = cfg.get("state_aca_silver_40_monthly", {}).get(yr_str, {})
    fips = np.asarray(state_fips, dtype=np.int64)
    a = np.asarray(ages, dtype=np.int64)

    base_monthly = np.full(len(fips), fallback, dtype=np.float64)
    for fips_str, val in st_table.items():
        base_monthly[fips == int(fips_str)] = float(val)

    age_ratio = cms_aca_age_ratio_to_40(a)
    ny = fips == 36
    vt = fips == 50
    age_ratio = np.where(ny, np.where(a < 21, 0.412, 1.0), age_ratio)
    age_ratio = np.where(vt, 1.0, age_ratio)
    return base_monthly * 12.0 * age_ratio


def ppm_housing_size_scale(unit_size: np.ndarray) -> np.ndarray:
    """Housing-specific bedroom/unit-size scale for HUD FMR thresholds."""
    s = np.asarray(unit_size, dtype=np.int64)
    out = np.full(len(s), 1.40, dtype=np.float64)
    out[s <= 1] = 0.78
    out[s == 2] = 0.90
    out[(s == 3) | (s == 4)] = 1.00
    out[(s == 5) | (s == 6)] = 1.22
    return out
