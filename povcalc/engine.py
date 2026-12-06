"""Vectorized poverty measure evaluator (OPM, SPM, FPL, Pilot PPM, custom).

Computes unit-level resources, thresholds, poverty flags, and demographic
breakdowns (All, Child <18, Working-Age 18-64, Older Adult 65+, Homeowner vs.
Renter, Insured vs. Uninsured) directly on assembled CPS ASEC microdata.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .reference import (
    inflation_factor,
    load_inflation_indices,
    load_ppm_benchmarks,
    load_spm_base_thresholds,
    lookup_fpl_guidelines,
    lookup_opm_thresholds,
    ppm_housing_size_scale,
)
from .spec import PovertyMeasure


def _weighted_rate(poor: np.ndarray, weights: np.ndarray) -> float:
    total = float(weights.sum())
    if total == 0.0:
        return 0.0
    return float(np.dot(poor, weights) / total) * 100.0


def _ppm_fmr_unit(
    df: pd.DataFrame, reference_year: int, geographic_adjustment: bool
) -> np.ndarray:
    """Compute annual HUD FMR housing need per SPM unit."""
    cfg = load_ppm_benchmarks()
    fmr_2br_annual = float(cfg["years"][str(reference_year)]["fmr_2br_monthly"]) * 12.0
    h_scale = ppm_housing_size_scale(df["SPM_NUMPER"].to_numpy())
    if geographic_adjustment:
        geoadj = df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
    else:
        geoadj = np.ones(len(df), dtype=np.float64)
    return fmr_2br_annual * h_scale * geoadj


def compute_resources(
    df: pd.DataFrame, spec: PovertyMeasure
) -> np.ndarray:
    """Compute unit-level resources for every person row under ``spec``."""
    ref_year = int(df["reference_year"].iloc[0])
    if spec.unit == "opm":
        if spec.uses_spm_only_resources:
            raise ValueError(
                "In-kind transfers, taxes, expenses, and PPM health/homeowner "
                "flows are defined at the SPM-unit level; set unit='spm'."
            )
        total = df["rec_opm_raw21_sum"].to_numpy(dtype=np.float64).copy()
        prefix = "opm"
    elif spec.unit == "spm":
        total = df["rec_spm_totval"].to_numpy(dtype=np.float64).copy()
        prefix = "spm"
    else:
        raise ValueError(f"Unknown unit {spec.unit!r}; use 'opm' or 'spm'.")

    # Cash income exclusions (when a user turns off a cash safety-net program)
    for flag, short in (
        (spec.include_ss, "ss"),
        (spec.include_ssi, "ssi"),
        (spec.include_tanf, "tanf"),
        (spec.include_ui, "ui"),
        (spec.include_wc, "wc"),
        (spec.include_csp_received, "csp_rec"),
    ):
        if not flag:
            total -= df[f"{prefix}_{short}"].to_numpy(dtype=np.float64)

    if spec.unit == "opm":
        return total

    # In-kind transfers
    if spec.include_snap:
        total += df["SPM_SNAPSUB"].to_numpy(dtype=np.float64)
    if spec.include_housing:
        total += df["SPM_CAPHOUSESUB"].to_numpy(dtype=np.float64)
    if spec.include_school_lunch:
        total += df["SPM_SCHLUNCH"].to_numpy(dtype=np.float64)
    if spec.include_liheap:
        total += df["SPM_ENGVAL"].to_numpy(dtype=np.float64)
    if spec.include_wic:
        total += df["SPM_WICVAL"].to_numpy(dtype=np.float64)
    if spec.include_broadband:
        total += df["SPM_BBSUBVAL"].to_numpy(dtype=np.float64)

    # Taxes & refundable credits (split identically to -SPM_FEDTAX when all True)
    if spec.include_fedtax_bc:
        total -= df["SPM_FEDTAXBC"].to_numpy(dtype=np.float64)
    if spec.include_eitc:
        total += df["SPM_EITC"].to_numpy(dtype=np.float64)
    if spec.include_actc:
        total += df["SPM_ACTC"].to_numpy(dtype=np.float64)
    if spec.include_other_credits:
        total += df["spm_other_credits"].to_numpy(dtype=np.float64)
    if spec.include_sttax:
        total -= df["rec_spm_sttax"].to_numpy(dtype=np.float64)
    if spec.include_fica:
        total -= df["rec_spm_fica"].to_numpy(dtype=np.float64)

    # Nondiscretionary expenses
    if spec.include_work_cc:
        if spec.work_cc_capped:
            total -= df["SPM_CAPWKCCXPNS"].to_numpy(dtype=np.float64)
        else:
            total -= (
                df["SPM_WKXPNS"].to_numpy(dtype=np.float64)
                + df["SPM_CHILDCAREXPNS"].to_numpy(dtype=np.float64)
            )
    if spec.include_moop:
        total -= df["SPM_MEDXPNS"].to_numpy(dtype=np.float64)
    if spec.include_child_support_paid:
        total -= df["SPM_CHILDSUPPD"].to_numpy(dtype=np.float64)

    # Pilot PPM resource flows (Hyson, Korenman, & Ellen / NASEM 2023)
    if spec.include_ppm_health_benefit:
        # Add Health Insurance Benefit (HIB) for insured members; subtract
        # actual premiums paid (PHIP_VAL) and OOP-capped non-premium care
        total += (
            df["ppm_unit_hib"].to_numpy(dtype=np.float64)
            - df["ppm_unit_prem"].to_numpy(dtype=np.float64)
            - df["ppm_unit_nonprem_moop"].to_numpy(dtype=np.float64)
        )
    if spec.include_ppm_homeowner_flow:
        fmr_unit = _ppm_fmr_unit(df, ref_year, spec.geographic_adjustment)
        tenure = df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64)
        flow = np.zeros(len(df), dtype=np.float64)
        flow[tenure == 1] = fmr_unit[tenure == 1] * float(
            spec.ppm_owner_mortgage_flow_share
        )
        flow[tenure == 2] = fmr_unit[tenure == 2] * float(
            spec.ppm_owner_nomort_flow_share
        )
        total += flow

    return total


def _nas_equivalence_scale(
    df: pd.DataFrame, unit: str, p: float, f: float
) -> np.ndarray:
    """1995 NAS 2-parameter scale (A + p*K)^f normalized to 2A+2K reference."""
    if unit == "opm":
        nper = df["rec_opm_nper"].to_numpy(dtype=np.float64)
        kids = df["rec_opm_relu18_raw"].to_numpy(dtype=np.float64)
        adults = np.maximum(nper - kids, 1.0)
    else:
        adults = np.maximum(
            df["SPM_NUMADULTS"].to_numpy(dtype=np.float64), 0.0
        )
        kids = np.maximum(df["SPM_NUMKIDS"].to_numpy(dtype=np.float64), 0.0)
        # Ensure at least 1 adult-equivalent for child-only SPM units
        adults = np.where((adults == 0) & (kids > 0), 1.0, adults)
    ref_norm = (2.0 + 2.0 * p) ** f
    return ((adults + p * kids) ** f) / ref_norm


def compute_thresholds(
    df: pd.DataFrame, spec: PovertyMeasure
) -> Tuple[np.ndarray, Dict[str, object]]:
    """Compute unit-level poverty thresholds and provenance metadata."""
    ref_year = int(df["reference_year"].iloc[0])
    meta: Dict[str, object] = {}

    if spec.threshold_base == "opm":
        if spec.unit == "opm":
            nper = df["rec_opm_nper"].to_numpy()
            kids = df["rec_opm_relu18"].to_numpy()
            head_age = df["rec_opm_head_age"].to_numpy()
        else:
            nper = df["SPM_NUMPER"].to_numpy()
            kids = df["SPM_NUMKIDS"].to_numpy()
            head_age = df["SPM_HAGE"].to_numpy()

        if spec.anchor_year is None:
            base = lookup_opm_thresholds(nper, kids, head_age, ref_year)
        else:
            anchor_base = lookup_opm_thresholds(
                nper, kids, head_age, spec.anchor_year
            )
            factor = inflation_factor(
                spec.inflation_index, spec.anchor_year, ref_year
            )
            base = np.round(anchor_base * factor)
            meta["anchor_year"] = spec.anchor_year
            meta["inflation_index"] = spec.inflation_index
            meta["inflation_factor"] = round(factor, 6)
        return base * float(spec.multiplier), meta

    if spec.threshold_base == "fpl":
        size = (
            df["rec_opm_nper"].to_numpy()
            if spec.unit == "opm"
            else df["SPM_NUMPER"].to_numpy()
        )
        base_yr = ref_year if spec.anchor_year is None else spec.anchor_year
        base = lookup_fpl_guidelines(
            size, df["GESTFIPS"].to_numpy(), base_yr, multiplier=1.0
        )
        if spec.anchor_year is not None and spec.anchor_year != ref_year:
            factor = inflation_factor(
                spec.inflation_index, spec.anchor_year, ref_year
            )
            base = np.round(base * factor)
            meta["anchor_year"] = spec.anchor_year
            meta["inflation_index"] = spec.inflation_index
            meta["inflation_factor"] = round(factor, 6)
        return base * float(spec.multiplier), meta

    if spec.threshold_base == "spm":
        if spec.unit != "spm":
            raise ValueError("threshold_base='spm' requires unit='spm'.")
        # Exact path when all SPM defaults hold (preserves diff == 0 vs Census)
        is_exact_spm = (
            spec.geographic_adjustment
            and spec.tenure_adjustment
            and spec.equivalence_scale in ("default", "spm")
            and spec.anchor_year is None
        )
        if is_exact_spm:
            return (
                df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64)
                * float(spec.multiplier),
                meta,
            )

        bases = load_spm_base_thresholds()
        tenure = df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64)
        cur_base = np.empty(len(df), dtype=np.float64)
        for t_code in (1, 2, 3):
            cur_base[tenure == t_code] = bases[ref_year][t_code]

        if spec.anchor_year is None:
            target_base = (
                cur_base
                if spec.tenure_adjustment
                else np.full(len(df), bases[ref_year][3], dtype=np.float64)
            )
        else:
            factor = inflation_factor(
                spec.inflation_index, spec.anchor_year, ref_year
            )
            anc_base = np.empty(len(df), dtype=np.float64)
            if spec.tenure_adjustment:
                for t_code in (1, 2, 3):
                    anc_base[tenure == t_code] = bases[spec.anchor_year][t_code]
            else:
                anc_base[:] = bases[spec.anchor_year][3]
            target_base = anc_base * factor
            meta["anchor_year"] = spec.anchor_year
            meta["inflation_index"] = spec.inflation_index
            meta["inflation_factor"] = round(factor, 6)

        # Start from exact SPM_POVTHRESHOLD and apply exact multiplicative ratios
        thresh = df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64).copy()
        if not np.allclose(target_base, cur_base):
            thresh = thresh * (target_base / cur_base)
        if not spec.geographic_adjustment:
            geoadj = df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
            thresh = thresh / np.where(geoadj > 0, geoadj, 1.0)
        if spec.equivalence_scale == "nas":
            nas = _nas_equivalence_scale(
                df, "spm", spec.nas_child_weight, spec.nas_economy_scale
            )
            spm_eq = df["SPM_EQUIVSCALE"].to_numpy(dtype=np.float64)
            thresh = thresh * (nas / np.where(spm_eq > 0, spm_eq, 1.0))
        return np.round(thresh) * float(spec.multiplier), meta

    if spec.threshold_base == "ppm":
        if spec.unit != "spm":
            raise ValueError("threshold_base='ppm' requires unit='spm'.")
        cfg = load_ppm_benchmarks()
        yr_cfg = cfg["years"][str(ref_year)]
        anc_yr = spec.anchor_year
        anc_cfg = yr_cfg if anc_yr is None else cfg["years"][str(anc_yr)]
        factor = (
            1.0
            if anc_yr is None
            else inflation_factor(spec.inflation_index, anc_yr, ref_year)
        )
        eq_scale = (
            _nas_equivalence_scale(
                df, "spm", spec.nas_child_weight, spec.nas_economy_scale
            )
            if spec.equivalence_scale == "nas"
            else df["SPM_EQUIVSCALE"].to_numpy(dtype=np.float64)
        )
        # 1. Food need: USDA Thrifty Food Plan (4-person ref * equiv scale)
        food_need = (
            float(anc_cfg["tfp_4p_monthly"]) * 12.0 * factor * eq_scale
        )
        # 2. Housing need: HUD/NLIHC 2BR FMR * bedroom size scale * geoadj
        if anc_yr is None:
            housing_need = _ppm_fmr_unit(
                df, ref_year, spec.geographic_adjustment
            )
        else:
            housing_need = (
                _ppm_fmr_unit(df, anc_yr, spec.geographic_adjustment) * factor
            )
        # 3. Other basic needs (clothing, utilities/telecom, household supplies)
        other_need = float(anc_cfg["other_base_4p_annual"]) * factor * eq_scale
        # 4. Health insurance need (ACA Silver benchmark / Medicare by member age)
        h_scale = (
            1.0
            if anc_yr is None
            else (
                float(anc_cfg["aca_silver_40_monthly"])
                / float(yr_cfg["aca_silver_40_monthly"])
            )
            * factor
        )
        health_need = df["ppm_unit_hin"].to_numpy(dtype=np.float64) * h_scale
        total_thresh = food_need + housing_need + other_need + health_need
        if anc_yr is not None:
            meta["anchor_year"] = anc_yr
            meta["inflation_index"] = spec.inflation_index
            meta["inflation_factor"] = round(factor, 6)
        return np.round(total_thresh) * float(spec.multiplier), meta

    raise ValueError(f"Unknown threshold_base {spec.threshold_base!r}.")


def summarize_poverty_flags(
    df: pd.DataFrame,
    poor_flag: np.ndarray,
    universe_mask: Optional[np.ndarray] = None,
) -> Dict[str, float]:
    """Return weighted poverty rates (%) overall, by age, tenure, and insurance."""
    mask = (
        np.ones(len(df), dtype=bool)
        if universe_mask is None
        else np.asarray(universe_mask, dtype=bool)
    )
    p = np.asarray(poor_flag, dtype=np.float64)[mask]
    w = df["weight"].to_numpy(dtype=np.float64)[mask]
    age = df["A_AGE"].to_numpy(dtype=np.int64)[mask]
    ten = df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64)[mask]
    ins = df["is_insured"].to_numpy(dtype=np.int64)[mask]

    child = age < 18
    working = (age >= 18) & (age < 65)
    older = age >= 65
    owner_mort = ten == 1
    owner_nomort = ten == 2
    renter = ten == 3
    insured = ins == 1
    uninsured = ins == 0

    return {
        "all_pct": round(_weighted_rate(p, w), 4),
        "child_pct": round(_weighted_rate(p[child], w[child]), 4),
        "working_age_pct": round(_weighted_rate(p[working], w[working]), 4),
        "older_adult_pct": round(_weighted_rate(p[older], w[older]), 4),
        "owner_with_mortgage_pct": round(
            _weighted_rate(p[owner_mort], w[owner_mort]), 4
        ),
        "owner_without_mortgage_pct": round(
            _weighted_rate(p[owner_nomort], w[owner_nomort]), 4
        ),
        "renter_pct": round(_weighted_rate(p[renter], w[renter]), 4),
        "insured_pct": round(_weighted_rate(p[insured], w[insured]), 4),
        "uninsured_pct": round(_weighted_rate(p[uninsured], w[uninsured]), 4),
        "poor_thousands": round(float(np.dot(p, w)) / 1000.0, 2),
        "universe_thousands": round(float(w.sum()) / 1000.0, 2),
    }


def evaluate_measure(
    df: pd.DataFrame, spec: PovertyMeasure
) -> Dict[str, object]:
    """Evaluate any :class:`PovertyMeasure` on assembled ASEC microdata."""
    if spec.universe == "opm":
        mask = (df["POV_UNIV"] == 1).to_numpy()
    elif spec.universe == "all":
        mask = np.ones(len(df), dtype=bool)
    else:
        raise ValueError(f"Unknown universe {spec.universe!r}.")

    resources = compute_resources(df, spec)
    thresholds, meta = compute_thresholds(df, spec)
    poor = (resources < thresholds).astype(np.int64)
    stats = summarize_poverty_flags(df, poor, mask)
    return {
        "name": spec.name,
        "label": spec.label,
        "reference_year": int(df["reference_year"].iloc[0]),
        "unit": spec.unit,
        "universe": spec.universe,
        "threshold_base": spec.threshold_base,
        "multiplier": spec.multiplier,
        **meta,
        **stats,
    }


def evaluate_inflation_index_sweep(
    df: pd.DataFrame,
    base: str = "opm",
    anchor_year: int = 2021,
    index_names: Optional[Sequence[str]] = None,
) -> List[Dict[str, object]]:
    """Evaluate OPM or Anchored SPM across all 24 packaged inflation indices."""
    if base not in ("opm", "spm"):
        raise ValueError(f"base must be 'opm' or 'spm', got {base!r}")
    indices = load_inflation_indices()
    selected = list(index_names) if index_names is not None else list(indices)
    rows = []
    for idx_name in selected:
        info = indices[idx_name]
        spec = PovertyMeasure.from_base(
            base,
            name=f"{base}_{idx_name}_from_{anchor_year}",
            label=f"{base.upper()} ({anchor_year} base) uprated by {info['label']}",
            anchor_year=anchor_year,
            inflation_index=idx_name,
        )
        res = evaluate_measure(df, spec)
        res["official_id"] = info["official_id"]
        res["category"] = info["category"]
        rows.append(res)
    return rows
