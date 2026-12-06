"""Vectorized measure-agnostic poverty evaluator.

Evaluates any :class:`povcalc.spec.PovertyMeasure` across atomic sharing-unit
rules, composable resources, and modular threshold components (including OPM,
OPM+, SPM, Anchored SPM, Census NGA, No-MOOP, HHS FPL, HIPM, Pilot PPM, and
arbitrary custom combinations).
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .reference import (
    inflation_factor,
    load_fpl_guidelines,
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


def _betson_three_parameter_scale(
    adults: np.ndarray, kids: np.ndarray
) -> np.ndarray:
    """Betson 3-parameter equivalence scale normalized to 2 adults + 2 children."""
    a = np.maximum(np.asarray(adults, dtype=np.float64), 0.0)
    k = np.maximum(np.asarray(kids, dtype=np.float64), 0.0)
    # Child-only units treated as 1 adult-equivalent
    a = np.where((a == 0) & (k > 0), 1.0, a)
    ref = (2.0 + 0.5 * 2.0) ** 0.7  # 3^0.7 = 2.157669...
    raw = np.empty(len(a), dtype=np.float64)
    # 1 adult, 0 kids -> 1.0^0.7 = 1.0
    m1 = (a == 1) & (k == 0)
    raw[m1] = 1.0
    # 2 adults, 0 kids -> 1.41
    m2 = (a == 2) & (k == 0)
    raw[m2] = 1.41
    # Single parent (1 adult, k >= 1): (1 + 0.8 + 0.5*(k - 1))^0.7
    msp = (a == 1) & (k >= 1)
    raw[msp] = (1.0 + 0.8 + 0.5 * (k[msp] - 1.0)) ** 0.7
    # All other families: (A + 0.5*K)^0.7
    moth = ~(m1 | m2 | msp)
    raw[moth] = (a[moth] + 0.5 * k[moth]) ** 0.7
    return raw / ref


def _nas_two_parameter_scale(
    adults: np.ndarray, kids: np.ndarray, p: float, f: float
) -> np.ndarray:
    """1995 NAS 2-parameter scale (A + p*K)^f normalized to 2A + 2K."""
    a = np.maximum(np.asarray(adults, dtype=np.float64), 0.0)
    k = np.maximum(np.asarray(kids, dtype=np.float64), 0.0)
    a = np.where((a == 0) & (k > 0), 1.0, a)
    ref = (2.0 + 2.0 * p) ** f
    return ((a + p * k) ** f) / ref


def _resolve_custom_unit_ids(
    df: pd.DataFrame, spec: PovertyMeasure
) -> pd.Series:
    """Construct exact sharing-unit IDs for arbitrary atomic pooling flags."""
    # Base unit: primary+related subfamily if pool_related_subfamilies, else own family
    if spec.pool_related_subfamilies:
        base_id = df["opm_unit_id"].to_numpy(dtype=np.int64)
    else:
        base_id = (
            df["PH_SEQ"].to_numpy(dtype=np.int64) * 100
            + df["PF_SEQ"].to_numpy(dtype=np.int64)
        )
    merge_mask = np.zeros(len(df), dtype=bool)
    if spec.pool_cohabiting_partners:
        merge_mask |= df["SPM_WCOHABIT"].to_numpy() == 1
    if spec.pool_foster_children:
        merge_mask |= df["SPM_WFOSTER22"].to_numpy() == 1
    if spec.pool_unrelated_children_under_15:
        merge_mask |= df["SPM_WUI_LT15"].to_numpy() == 1
    # Offset SPM_ID to avoid any integer collision with PH_SEQ*100 + FFPOS
    spm_key = df["SPM_ID"].to_numpy(dtype=np.int64) + 10_000_000_000
    return pd.Series(np.where(merge_mask, spm_key, base_id), index=df.index)


def _unit_context(
    df: pd.DataFrame, spec: PovertyMeasure
) -> Dict[str, np.ndarray]:
    """Return unit-aggregated demographics and resource columns for ``spec``."""
    if spec.is_full_cohabiting_unit:
        return {
            "mode": "cohabiting",
            "nper": df["SPM_NUMPER"].to_numpy(dtype=np.int64),
            "kids": df["SPM_NUMKIDS"].to_numpy(dtype=np.int64),
            "adults": df["SPM_NUMADULTS"].to_numpy(dtype=np.int64),
            "hage": df["SPM_HAGE"].to_numpy(dtype=np.int64),
            "cash": df["rec_spm_totval"].to_numpy(dtype=np.float64),
            "ss": df["spm_ss"].to_numpy(dtype=np.float64),
            "ssi": df["spm_ssi"].to_numpy(dtype=np.float64),
            "tanf": df["spm_tanf"].to_numpy(dtype=np.float64),
            "ui": df["spm_ui"].to_numpy(dtype=np.float64),
            "wc": df["spm_wc"].to_numpy(dtype=np.float64),
            "csp_rec": df["spm_csp_rec"].to_numpy(dtype=np.float64),
            "fedtax_bc": df["SPM_FEDTAXBC"].to_numpy(dtype=np.float64),
            "eitc": df["SPM_EITC"].to_numpy(dtype=np.float64),
            "actc": df["SPM_ACTC"].to_numpy(dtype=np.float64),
            "other_credits": df["spm_other_credits"].to_numpy(dtype=np.float64),
            "sttax": df["rec_spm_sttax"].to_numpy(dtype=np.float64),
            "fica": df["rec_spm_fica"].to_numpy(dtype=np.float64),
            "moop": df["SPM_MEDXPNS"].to_numpy(dtype=np.float64),
            "hin": df["ppm_unit_hin"].to_numpy(dtype=np.float64),
            "hib": df["ppm_unit_hib"].to_numpy(dtype=np.float64),
            "prem": df["ppm_unit_prem"].to_numpy(dtype=np.float64),
            "nonprem_moop": df["ppm_unit_nonprem_moop"].to_numpy(dtype=np.float64),
            "three_param_eq": df["SPM_EQUIVSCALE"].to_numpy(dtype=np.float64),
        }

    if spec.is_related_family_unit:
        nper = df["rec_opm_nper"].to_numpy(dtype=np.int64)
        kids = df["rec_opm_relu18"].to_numpy(dtype=np.int64)
        kids_raw = df["rec_opm_relu18_raw"].to_numpy(dtype=np.int64)
        adults = np.maximum(nper - kids_raw, 1)
        return {
            "mode": "related",
            "nper": nper,
            "kids": kids,
            "adults": adults,
            "hage": df["rec_opm_head_age"].to_numpy(dtype=np.int64),
            "cash": df["rec_opm_raw21_sum"].to_numpy(dtype=np.float64),
            "ss": df["opm_ss"].to_numpy(dtype=np.float64),
            "ssi": df["opm_ssi"].to_numpy(dtype=np.float64),
            "tanf": df["opm_tanf"].to_numpy(dtype=np.float64),
            "ui": df["opm_ui"].to_numpy(dtype=np.float64),
            "wc": df["opm_wc"].to_numpy(dtype=np.float64),
            "csp_rec": df["opm_csp_rec"].to_numpy(dtype=np.float64),
            "fedtax_bc": df["opm_fedtax_bc"].to_numpy(dtype=np.float64),
            "eitc": df["opm_eitc"].to_numpy(dtype=np.float64),
            "actc": df["opm_actc"].to_numpy(dtype=np.float64),
            "other_credits": df["opm_other_credits"].to_numpy(dtype=np.float64),
            "sttax": df["opm_sttax"].to_numpy(dtype=np.float64),
            "fica": df["opm_fica"].to_numpy(dtype=np.float64),
            "moop": df["opm_moop"].to_numpy(dtype=np.float64),
            "hin": df["opm_unit_hin"].to_numpy(dtype=np.float64),
            "hib": df["opm_unit_hib"].to_numpy(dtype=np.float64),
            "prem": df["opm_unit_prem"].to_numpy(dtype=np.float64),
            "nonprem_moop": df["opm_unit_nonprem_moop"].to_numpy(dtype=np.float64),
            "three_param_eq": _betson_three_parameter_scale(adults, kids_raw),
        }

    # Dynamic atomic unit aggregation for arbitrary partial pooling flags
    uid = _resolve_custom_unit_ids(df, spec)
    grp = df.groupby(uid, sort=False)
    nper = grp["P_SEQ"].transform("count").to_numpy(dtype=np.int64)
    is_kid = (df["A_AGE"].to_numpy() < 18).astype(np.int64)
    kids_raw = pd.Series(is_kid, index=df.index).groupby(uid).transform("sum").to_numpy(dtype=np.int64)
    kids = np.minimum(kids_raw, np.maximum(nper - 1, 0))
    adults = np.maximum(nper - kids_raw, 1)
    hage = grp["A_AGE"].transform("max").to_numpy(dtype=np.int64)
    fed_ac = grp["FEDTAX_AC"].transform("sum").to_numpy(dtype=np.float64)
    fed_bc = grp["FEDTAX_BC"].transform("sum").to_numpy(dtype=np.float64)
    eitc = grp["EIT_CRED"].transform("sum").to_numpy(dtype=np.float64)
    actc = grp["ACTC_CRD"].transform("sum").to_numpy(dtype=np.float64)
    return {
        "mode": "custom",
        "nper": nper,
        "kids": np.minimum(kids, 9),
        "adults": adults,
        "hage": hage,
        "cash": grp["raw21_income"].transform("sum").to_numpy(dtype=np.float64),
        "ss": grp["SS_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "ssi": grp["SSI_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "tanf": grp["PAW_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "ui": grp["UC_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "wc": grp["WC_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "csp_rec": grp["CSP_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "fedtax_bc": fed_bc,
        "eitc": eitc,
        "actc": actc,
        "other_credits": (fed_bc - fed_ac) - eitc - actc,
        "sttax": grp["STATETAX_A"].transform("sum").to_numpy(dtype=np.float64),
        "fica": grp["FICA"].transform("sum").to_numpy(dtype=np.float64),
        "moop": grp["person_moop_total"].transform("sum").to_numpy(dtype=np.float64),
        "hin": grp["ppm_person_hin"].transform("sum").to_numpy(dtype=np.float64),
        "hib": grp["ppm_person_hib"].transform("sum").to_numpy(dtype=np.float64),
        "prem": grp["ppm_person_prem"].transform("sum").to_numpy(dtype=np.float64),
        "nonprem_moop": grp["ppm_person_nonprem_moop"].transform("sum").to_numpy(dtype=np.float64),
        "three_param_eq": _betson_three_parameter_scale(adults, kids_raw),
    }


def _fmr_housing_need(
    df: pd.DataFrame,
    nper: np.ndarray,
    reference_year: int,
    geographic_adjustment: str,
) -> np.ndarray:
    cfg = load_ppm_benchmarks()
    fmr_2br_annual = (
        float(cfg["years"][str(reference_year)]["fmr_2br_monthly"]) * 12.0
    )
    h_scale = ppm_housing_size_scale(nper)
    if geographic_adjustment == "acs_rent_index":
        geoadj = df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
    elif geographic_adjustment == "alaska_hawaii":
        fips = df["GESTFIPS"].to_numpy(dtype=np.int64)
        geoadj = np.where(fips == 2, 1.25, np.where(fips == 15, 1.15, 1.0))
    else:
        geoadj = np.ones(len(df), dtype=np.float64)
    return fmr_2br_annual * h_scale * geoadj


def compute_resources(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, np.ndarray]] = None,
) -> np.ndarray:
    """Compute unit-level resources for every person under ``spec``."""
    ref_year = int(df["reference_year"].iloc[0])
    if ctx is None:
        ctx = _unit_context(df, spec)

    if spec.requires_cohabiting_unit_columns and not spec.is_full_cohabiting_unit:
        raise ValueError(
            "In-kind transfers, work/childcare expenses, and child support paid "
            "are published only at the full cohabiting-unit level in CPS ASEC; "
            "enable pool_cohabiting_partners, pool_foster_children, and "
            "pool_unrelated_children_under_15."
        )

    total = ctx["cash"].copy()

    # Cash income sub-toggles
    for flag, key in (
        (spec.include_social_security, "ss"),
        (spec.include_ssi, "ssi"),
        (spec.include_tanf, "tanf"),
        (spec.include_unemployment_insurance, "ui"),
        (spec.include_workers_comp, "wc"),
        (spec.include_child_support_received, "csp_rec"),
    ):
        if not flag:
            total -= ctx[key]

    # Taxes, refundable credits, and MOOP work on ANY sharing unit
    if spec.include_federal_income_tax:
        total -= ctx["fedtax_bc"]
    if spec.include_eitc:
        total += ctx["eitc"]
    if spec.include_refundable_ctc:
        total += ctx["actc"]
    if spec.include_other_refundable_credits:
        total += ctx["other_credits"]
    if spec.include_state_income_tax:
        total -= ctx["sttax"]
    if spec.include_payroll_tax:
        total -= ctx["fica"]
    if spec.deduct_medical_oop:
        total -= ctx["moop"]

    # Cohabiting-unit-only ASEC components (in-kind transfers, work/cc, child support paid)
    if spec.include_snap:
        total += df["SPM_SNAPSUB"].to_numpy(dtype=np.float64)
    if spec.include_housing_subsidies:
        total += df["SPM_CAPHOUSESUB"].to_numpy(dtype=np.float64)
    if spec.include_school_lunch:
        total += df["SPM_SCHLUNCH"].to_numpy(dtype=np.float64)
    if spec.include_liheap:
        total += df["SPM_ENGVAL"].to_numpy(dtype=np.float64)
    if spec.include_wic:
        total += df["SPM_WICVAL"].to_numpy(dtype=np.float64)
    if spec.include_broadband_subsidies:
        total += df["SPM_BBSUBVAL"].to_numpy(dtype=np.float64)
    if spec.deduct_work_and_childcare:
        if spec.cap_work_and_childcare:
            total -= df["SPM_CAPWKCCXPNS"].to_numpy(dtype=np.float64)
        else:
            total -= (
                df["SPM_WKXPNS"].to_numpy(dtype=np.float64)
                + df["SPM_CHILDCAREXPNS"].to_numpy(dtype=np.float64)
            )
    if spec.deduct_child_support_paid:
        total -= df["SPM_CHILDSUPPD"].to_numpy(dtype=np.float64)

    # Health-insurance benefit & homeowner net resource flow (work on ANY sharing unit!)
    if spec.include_health_insurance_benefit:
        total += ctx["hib"] - ctx["prem"] - ctx["nonprem_moop"]
    if spec.include_homeowner_net_flow:
        fmr_unit = _fmr_housing_need(
            df, ctx["nper"], ref_year, spec.geographic_adjustment
        )
        tenure = df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64)
        flow = np.zeros(len(df), dtype=np.float64)
        flow[tenure == 1] = fmr_unit[tenure == 1] * float(
            spec.homeowner_mortgage_flow_share
        )
        flow[tenure == 2] = fmr_unit[tenure == 2] * float(
            spec.homeowner_free_and_clear_flow_share
        )
        total += flow

    return total


def _apply_geo_factor(
    df: pd.DataFrame, geographic_adjustment: str
) -> np.ndarray:
    if geographic_adjustment == "none":
        return np.ones(len(df), dtype=np.float64)
    if geographic_adjustment == "acs_rent_index":
        return df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
    if geographic_adjustment == "alaska_hawaii":
        fips = df["GESTFIPS"].to_numpy(dtype=np.int64)
        return np.where(fips == 2, 1.25, np.where(fips == 15, 1.15, 1.0))
    raise ValueError(
        f"Unknown geographic_adjustment {geographic_adjustment!r}."
    )


def _equivalence_scale_for_unit(
    ctx: Dict[str, np.ndarray], spec: PovertyMeasure
) -> np.ndarray:
    if spec.equivalence_scale == "three_parameter":
        return ctx["three_param_eq"]
    if spec.equivalence_scale == "nas_two_parameter":
        return _nas_two_parameter_scale(
            ctx["adults"],
            ctx["kids"],
            spec.nas_child_weight,
            spec.nas_economy_scale,
        )
    if spec.equivalence_scale == "linear_per_person":
        # Normalized to 4-person reference family
        return (1.0 + 0.35 * (ctx["nper"] - 1.0)) / (1.0 + 0.35 * 3.0)
    # Default fallback for 4-person normalized baskets
    return ctx["three_param_eq"]


def compute_thresholds(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, np.ndarray]] = None,
) -> Tuple[np.ndarray, Dict[str, object]]:
    """Compute modular unit-level thresholds and provenance metadata."""
    ref_year = int(df["reference_year"].iloc[0])
    if ctx is None:
        ctx = _unit_context(df, spec)
    meta: Dict[str, object] = {}
    anc_yr = spec.anchor_year
    factor = (
        1.0
        if anc_yr is None
        else inflation_factor(spec.inflation_index, anc_yr, ref_year)
    )
    if anc_yr is not None:
        meta["anchor_year"] = anc_yr
        meta["inflation_index"] = spec.inflation_index
        meta["inflation_factor"] = round(factor, 6)

    # --- Base non-health basket ---
    if spec.threshold_basket == "orshansky_food":
        if anc_yr is None or (anc_yr == 2021 and spec.inflation_index == "cpi_u"):
            base = lookup_opm_thresholds(
                ctx["nper"], ctx["kids"], ctx["hage"], ref_year
            )
        else:
            anc_base = lookup_opm_thresholds(
                ctx["nper"], ctx["kids"], ctx["hage"], anc_yr
            )
            base = np.round(anc_base * factor)
        if spec.geographic_adjustment != "none":
            base = np.round(base * _apply_geo_factor(df, spec.geographic_adjustment))

    elif spec.threshold_basket == "hhs_administrative":
        base_yr = ref_year if anc_yr is None else anc_yr
        if spec.geographic_adjustment == "alaska_hawaii":
            base = lookup_fpl_guidelines(
                ctx["nper"], df["GESTFIPS"].to_numpy(), base_yr, multiplier=1.0
            )
        else:
            # Contiguous 48 schedule (+ optional ACS rent index)
            g = load_fpl_guidelines()[base_yr]["contiguous_48_dc"]
            size = np.maximum(ctx["nper"], 1)
            base = float(g["base_1"]) + float(g["increment"]) * (size - 1)
            if spec.geographic_adjustment == "acs_rent_index":
                base = base * df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
        if anc_yr is not None and anc_yr != ref_year:
            base = np.round(base * factor)

    elif spec.threshold_basket == "consumer_expenditure_fcsuti":
        exact_census_ce = (
            spec.is_full_cohabiting_unit
            and spec.geographic_adjustment == "acs_rent_index"
            and spec.housing_tenure_split
            and spec.equivalence_scale == "three_parameter"
            and anc_yr is None
        )
        if exact_census_ce:
            base = df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64)
        else:
            bases = load_spm_base_thresholds()
            tenure = df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64)
            target_yr = ref_year if anc_yr is None else anc_yr
            ref_base = np.empty(len(df), dtype=np.float64)
            if spec.housing_tenure_split:
                for t_code in (1, 2, 3):
                    ref_base[tenure == t_code] = bases[target_yr][t_code]
            else:
                ref_base[:] = bases[target_yr][3]
            ref_base = ref_base * factor

            if spec.is_full_cohabiting_unit and spec.geographic_adjustment in (
                "acs_rent_index",
                "none",
            ):
                # Preserve exact Census SPM_POVTHRESHOLD scaling ratios
                cur_base = np.empty(len(df), dtype=np.float64)
                for t_code in (1, 2, 3):
                    cur_base[tenure == t_code] = bases[ref_year][t_code]
                t = df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64) * (
                    ref_base / cur_base
                )
                if spec.geographic_adjustment == "none":
                    g = df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
                    t = t / np.where(g > 0, g, 1.0)
                if spec.equivalence_scale != "three_parameter":
                    alt_eq = _equivalence_scale_for_unit(ctx, spec)
                    spm_eq = df["SPM_EQUIVSCALE"].to_numpy(dtype=np.float64)
                    t = t * (alt_eq / np.where(spm_eq > 0, spm_eq, 1.0))
                base = np.round(t)
            else:
                eq = _equivalence_scale_for_unit(ctx, spec)
                geo = _apply_geo_factor(df, spec.geographic_adjustment)
                base = np.round(ref_base * eq * geo)

    elif spec.threshold_basket == "policy_standards":
        cfg = load_ppm_benchmarks()
        target_yr = ref_year if anc_yr is None else anc_yr
        t_cfg = cfg["years"][str(target_yr)]
        eq = _equivalence_scale_for_unit(ctx, spec)
        food_need = float(t_cfg["tfp_4p_monthly"]) * 12.0 * factor * eq
        housing_need = (
            _fmr_housing_need(df, ctx["nper"], target_yr, spec.geographic_adjustment)
            * factor
        )
        other_need = float(t_cfg["other_base_4p_annual"]) * factor * eq
        base = np.round(food_need + housing_need + other_need)
    else:
        raise ValueError(
            f"Unknown threshold_basket {spec.threshold_basket!r}."
        )

    # --- Optional orthogonal Health Insurance Need (unlocks HIPM & Pilot PPM!) ---
    if spec.include_health_insurance_need:
        cfg = load_ppm_benchmarks()
        yr_cfg = cfg["years"][str(ref_year)]
        if anc_yr is None:
            h_scale = 1.0
        else:
            anc_cfg = cfg["years"][str(anc_yr)]
            h_scale = (
                float(anc_cfg["aca_silver_40_monthly"])
                / float(yr_cfg["aca_silver_40_monthly"])
            ) * factor
        base = np.round(base + ctx["hin"] * h_scale)

    return base * float(spec.threshold_multiplier), meta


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
    mask = (
        (df["POV_UNIV"] == 1).to_numpy()
        if spec.exclude_unrelated_children_under_15
        else np.ones(len(df), dtype=bool)
    )
    ctx = _unit_context(df, spec)
    resources = compute_resources(df, spec, ctx=ctx)
    thresholds, meta = compute_thresholds(df, spec, ctx=ctx)
    poor = (resources < thresholds).astype(np.int64)
    stats = summarize_poverty_flags(df, poor, mask)
    return {
        "name": spec.name,
        "label": spec.label,
        "reference_year": int(df["reference_year"].iloc[0]),
        "threshold_basket": spec.threshold_basket,
        "threshold_multiplier": spec.threshold_multiplier,
        **meta,
        **stats,
    }


def evaluate_inflation_index_sweep(
    df: pd.DataFrame,
    preset: str = "opm",
    anchor_year: int = 2021,
    index_names: Optional[Sequence[str]] = None,
) -> List[Dict[str, object]]:
    """Evaluate any preset anchored to ``anchor_year`` across all 24 indices."""
    indices = load_inflation_indices()
    selected = list(index_names) if index_names is not None else list(indices)
    rows = []
    for idx_name in selected:
        info = indices[idx_name]
        spec = PovertyMeasure.from_preset(
            preset,
            name=f"{preset}_{idx_name}_from_{anchor_year}",
            label=f"{preset.upper()} ({anchor_year} base) uprated by {info['label']}",
            anchor_year=anchor_year,
            inflation_index=idx_name,
        )
        res = evaluate_measure(df, spec)
        res["official_id"] = info["official_id"]
        res["category"] = info["category"]
        rows.append(res)
    return rows
