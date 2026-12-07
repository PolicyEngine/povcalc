"""Vectorized measure-agnostic poverty evaluator.

Evaluates any :class:`povcalc.spec.PovertyMeasure` across atomic sharing-unit
rules, composable resources, tax/transfer model overlays, and modular threshold
components (including OPM, OPM+, SPM, Anchored SPM, Census NGA, No-MOOP,
HHS FPL, HIPM, Pilot PPM, and arbitrary custom combinations).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .reference import (
    inflation_factor,
    load_ce_components,
    load_fpl_guidelines,
    load_inflation_indices,
    load_ppm_benchmarks,
    load_spm_base_thresholds,
    lookup_fpl_guidelines,
    lookup_opm_thresholds,
    ppm_housing_size_scale,
    recover_acs_rent_index,
    tfp_unit_size_adjustment,
)
from .spec import PovertyMeasure

TENURE_CODE_TO_KEY: Dict[int, str] = {
    1: "owner_with_mortgage",
    2: "owner_without_mortgage",
    3: "renter",
}

TAX_OVERLAY_COLUMNS: Tuple[str, ...] = (
    "fedtax_bc",
    "eitc",
    "actc",
    "other_credits",
    "sttax",
    "fica",
)

TRANSFER_OVERLAY_COLUMNS: Tuple[str, ...] = (
    "ss",
    "ssi",
    "tanf",
    "ui",
    "wc",
    "csp_rec",
    "snap",
    "housing",
    "school_lunch",
    "liheap",
    "wic",
    "broadband",
)


def default_overlay_cache_dir() -> Path:
    env = os.environ.get("POVCALC_OVERLAY_CACHE")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "povcalc" / "overlays"


def load_cached_overlays(
    reference_year: int,
    cache_dir: Optional[Path] = None,
) -> Dict[str, pd.DataFrame]:
    """Load any precomputed TAXSIM / PolicyEngine overlays cached for ``reference_year``."""
    base = default_overlay_cache_dir() if cache_dir is None else Path(cache_dir)
    out: Dict[str, pd.DataFrame] = {}
    candidates = (
        ("taxsim", base / f"taxsim_{reference_year}.csv.gz"),
        ("policyengine_tax", base / f"policyengine_tax_{reference_year}.csv.gz"),
        ("policyengine_transfer", base / f"policyengine_transfer_{reference_year}.csv.gz"),
    )
    for key, path in candidates:
        if path.exists():
            out[key] = pd.read_csv(path)
    return out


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
    a = np.where((a == 0) & (k > 0), 1.0, a)
    ref = (2.0 + 0.5 * 2.0) ** 0.7  # 3^0.7 = 2.157669...
    raw = np.empty(len(a), dtype=np.float64)
    m1 = (a == 1) & (k == 0)
    raw[m1] = 1.0
    m2 = (a == 2) & (k == 0)
    raw[m2] = 1.41
    msp = (a == 1) & (k >= 1)
    raw[msp] = (1.0 + 0.8 + 0.5 * (k[msp] - 1.0)) ** 0.7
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
    if spec.pool_related_subfamilies:
        base_id = df["opm_unit_id"].to_numpy(dtype=np.int64)
    elif "split_unit_id" in df.columns:
        base_id = df["split_unit_id"].to_numpy(dtype=np.int64)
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
    spm_key = df["SPM_ID"].to_numpy(dtype=np.int64) + 10_000_000_000
    return pd.Series(np.where(merge_mask, spm_key, base_id), index=df.index)


def _unit_context(
    df: pd.DataFrame, spec: PovertyMeasure
) -> Dict[str, object]:
    """Return unit-aggregated demographics and resource columns for ``spec``."""
    if spec.is_full_cohabiting_unit:
        return {
            "mode": "cohabiting",
            "unit_id": df["SPM_ID"],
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
            "reported_snap": df["spm_reported_snap"].to_numpy(dtype=np.float64),
            "reported_liheap": df["spm_reported_liheap"].to_numpy(dtype=np.float64),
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
            "tfp": df["ppm_unit_tfp"].to_numpy(dtype=np.float64),
            "three_param_eq": df["SPM_EQUIVSCALE"].to_numpy(dtype=np.float64),
        }

    if spec.is_related_family_unit:
        nper = df["rec_opm_nper"].to_numpy(dtype=np.int64)
        kids = df["rec_opm_relu18"].to_numpy(dtype=np.int64)
        kids_raw = df["rec_opm_relu18_raw"].to_numpy(dtype=np.int64)
        adults = np.maximum(nper - kids_raw, 1)
        return {
            "mode": "related",
            "unit_id": df["opm_unit_id"],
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
            "reported_snap": df["opm_reported_snap"].to_numpy(dtype=np.float64),
            "reported_liheap": df["opm_reported_liheap"].to_numpy(dtype=np.float64),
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
            "tfp": df["opm_unit_tfp"].to_numpy(dtype=np.float64),
            "three_param_eq": _betson_three_parameter_scale(adults, kids_raw),
        }

    # Dynamic atomic unit aggregation for arbitrary partial pooling flags
    uid = _resolve_custom_unit_ids(df, spec)
    grp = df.groupby(uid, sort=False)
    nper = grp["P_SEQ"].transform("count").to_numpy(dtype=np.int64)
    if "A_FAMREL" in df.columns and (df["A_FAMTYP"] == 3).any():
        is_kid = ((df["A_AGE"].to_numpy() < 18) & (df["A_FAMREL"].to_numpy() == 3)).astype(np.int64)
        is_head = df["A_FAMREL"].isin([0, 1])
        hage = df["A_AGE"].where(is_head, -1).groupby(uid).transform("max").to_numpy(dtype=np.int64)
    else:
        is_kid = (df["A_AGE"].to_numpy() < 18).astype(np.int64)
        hage = grp["A_AGE"].transform("max").to_numpy(dtype=np.int64)
    kids_raw = (
        pd.Series(is_kid, index=df.index)
        .groupby(uid)
        .transform("sum")
        .to_numpy(dtype=np.int64)
    )
    kids = np.minimum(kids_raw, np.maximum(nper - 1, 0))
    adults = np.maximum(nper - kids_raw, 1)
    fed_ac = grp["FEDTAX_AC"].transform("sum").to_numpy(dtype=np.float64)
    fed_bc = grp["FEDTAX_BC"].transform("sum").to_numpy(dtype=np.float64)
    eitc = grp["EIT_CRED"].transform("sum").to_numpy(dtype=np.float64)
    actc = grp["ACTC_CRD"].transform("sum").to_numpy(dtype=np.float64)
    hh_nper = df.groupby("PH_SEQ")["P_SEQ"].transform("count").to_numpy(dtype=np.float64)
    u_share = nper.astype(np.float64) / np.where(hh_nper > 0, hh_nper, 1.0)
    rep_snap = np.round(df["HFDVAL"].to_numpy(dtype=np.float64) * u_share)
    rep_liheap = np.round(df["HENGVAL"].to_numpy(dtype=np.float64) * u_share)
    return {
        "mode": "custom",
        "unit_id": uid,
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
        "reported_snap": rep_snap,
        "reported_liheap": rep_liheap,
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
        "tfp": grp["ppm_person_tfp"].transform("sum").to_numpy(dtype=np.float64)
        * tfp_unit_size_adjustment(nper),
        "three_param_eq": _betson_three_parameter_scale(adults, kids_raw),
    }


def _align_and_sum_overlay(
    df: pd.DataFrame,
    overlay: pd.DataFrame,
    unit_id: pd.Series,
    columns: Sequence[str],
) -> Dict[str, np.ndarray]:
    """Align a person-level overlay DataFrame to ``df`` and sum by ``unit_id``."""
    if {"PH_SEQ", "P_SEQ"}.issubset(overlay.columns):
        merged = df[["PH_SEQ", "P_SEQ"]].merge(
            overlay, on=["PH_SEQ", "P_SEQ"], how="left", validate="one_to_one"
        )
    elif len(overlay) == len(df):
        merged = overlay.reset_index(drop=True)
    else:
        raise ValueError(
            "Overlay DataFrame must either match len(df) row-for-row or include "
            "('PH_SEQ', 'P_SEQ') person join keys."
        )
    out: Dict[str, np.ndarray] = {}
    for col in columns:
        if col in merged.columns:
            vals = merged[col].fillna(0.0).to_numpy(dtype=np.float64)
            out[col] = (
                pd.Series(vals, index=df.index)
                .groupby(unit_id)
                .transform("sum")
                .to_numpy(dtype=np.float64)
            )
    return out


def _resolve_tax_vectors(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Dict[str, object],
    overlays: Optional[Mapping[str, pd.DataFrame]],
) -> Dict[str, np.ndarray]:
    """Return unit-level tax vectors respecting ``tax_model``."""
    if not spec.uses_any_tax:
        return {}
    if spec.tax_model == "census_tax_model":
        return {k: ctx[k] for k in TAX_OVERLAY_COLUMNS}
    if spec.tax_model not in ("taxsim", "policyengine"):
        raise ValueError(
            f"Unknown tax_model {spec.tax_model!r}; expected "
            "'census_tax_model', 'taxsim', or 'policyengine'."
        )

    ov_df = None
    if overlays is not None:
        ov_df = overlays.get("tax")
        if ov_df is None:
            ov_df = overlays.get(f"{spec.tax_model}_tax")
        if ov_df is None:
            ov_df = overlays.get(spec.tax_model)
    else:
        cached = load_cached_overlays(int(df["reference_year"].iloc[0]))
        cand = cached.get(f"{spec.tax_model}_tax")
        if cand is None:
            cand = cached.get(spec.tax_model)
        if cand is not None and len(cand) == len(df):
            ov_df = cand
    if ov_df is None:
        raise ValueError(
            f"tax_model={spec.tax_model!r} is not bundled in CPS ASEC public-use files. "
            f"Pass overlays={{'tax': df_tax}} (or overlays={{{spec.tax_model!r}: df_tax}}) "
            f"with person-level columns {TAX_OVERLAY_COLUMNS}, or use tax_model='census_tax_model'."
        )
    aligned = _align_and_sum_overlay(df, ov_df, ctx["unit_id"], TAX_OVERLAY_COLUMNS)
    zeros = np.zeros(len(df), dtype=np.float64)
    return {k: aligned.get(k, zeros) for k in TAX_OVERLAY_COLUMNS}


def _resolve_transfer_vectors(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Dict[str, object],
    overlays: Optional[Mapping[str, pd.DataFrame]],
) -> Tuple[Dict[str, np.ndarray], Dict[str, np.ndarray]]:
    """Return (cash_vectors, inkind_vectors) respecting ``transfer_source``."""
    zeros = np.zeros(len(df), dtype=np.float64)
    reported_cash = {
        k: ctx[k] for k in ("ss", "ssi", "tanf", "ui", "wc", "csp_rec")
    }

    if spec.transfer_source == "reported_dollars_only":
        # Strictly survey-reported dollar amounts: cash + HFDVAL SNAP + HENGVAL LIHEAP;
        # $0 for yes/no-only programs (housing, school lunch, WIC, broadband)
        inkind = {
            "snap": ctx["reported_snap"],
            "housing": zeros,
            "school_lunch": zeros,
            "liheap": ctx["reported_liheap"],
            "wic": zeros,
            "broadband": zeros,
        }
        return reported_cash, inkind

    if spec.transfer_source == "reported_receipt":
        # Standard CPS ASEC reported receipt + Census dollar valuation of yes/no in-kind
        if spec.uses_any_inkind_transfer and not spec.is_full_cohabiting_unit:
            raise ValueError(
                "Census ASEC valuation of reported in-kind receipt is published only "
                "at the full cohabiting-unit level; enable all cohabiting pooling flags "
                "or switch transfer_source='reported_dollars_only'."
            )
        inkind = {
            "snap": df["SPM_SNAPSUB"].to_numpy(dtype=np.float64),
            "housing": df["SPM_CAPHOUSESUB"].to_numpy(dtype=np.float64),
            "school_lunch": df["SPM_SCHLUNCH"].to_numpy(dtype=np.float64),
            "liheap": df["SPM_ENGVAL"].to_numpy(dtype=np.float64),
            "wic": df["SPM_WICVAL"].to_numpy(dtype=np.float64),
            "broadband": df["SPM_BBSUBVAL"].to_numpy(dtype=np.float64),
        }
        return reported_cash, inkind

    if spec.transfer_source != "policyengine":
        raise ValueError(
            f"Unknown transfer_source {spec.transfer_source!r}; expected "
            "'reported_receipt', 'reported_dollars_only', or 'policyengine'."
        )

    ov_df = None
    if overlays is not None:
        ov_df = overlays.get("transfer")
        if ov_df is None:
            ov_df = overlays.get("policyengine_transfer")
        if ov_df is None:
            ov_df = overlays.get("policyengine")
    else:
        cached = load_cached_overlays(int(df["reference_year"].iloc[0]))
        cand = cached.get("policyengine_transfer")
        if cand is not None and len(cand) == len(df):
            ov_df = cand
    if ov_df is None:
        raise ValueError(
            "transfer_source='policyengine' is not bundled in CPS ASEC public-use files. "
            "Pass overlays={'transfer': df_transfers} (or overlays={'policyengine': df_transfers}) "
            f"with columns {TRANSFER_OVERLAY_COLUMNS}, or use "
            "transfer_source='reported_receipt' / 'reported_dollars_only'."
        )
    aligned = _align_and_sum_overlay(
        df, ov_df, ctx["unit_id"], TRANSFER_OVERLAY_COLUMNS
    )
    cash_out = {
        k: aligned.get(k, reported_cash[k])
        for k in ("ss", "ssi", "tanf", "ui", "wc", "csp_rec")
    }
    inkind_out = {
        k: aligned.get(k, zeros)
        for k in ("snap", "housing", "school_lunch", "liheap", "wic", "broadband")
    }
    return cash_out, inkind_out


def _fmr_housing_need(
    df: pd.DataFrame,
    nper: np.ndarray,
    reference_year: int,
    target_year: int,
    geographic_adjustment: str,
) -> np.ndarray:
    """HUD 2BR FMR housing need scaled by bedroom factor and tenure-invariant ACS MGI."""
    cfg = load_ppm_benchmarks()
    fmr_2br_annual = (
        float(cfg["years"][str(target_year)]["fmr_2br_monthly"]) * 12.0
    )
    h_scale = ppm_housing_size_scale(nper)
    if geographic_adjustment == "acs_rent_index":
        geoadj = recover_acs_rent_index(
            df["SPM_GEOADJ"].to_numpy(dtype=np.float64),
            df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64),
            reference_year,
        )
    elif geographic_adjustment == "alaska_hawaii":
        fips = df["GESTFIPS"].to_numpy(dtype=np.int64)
        geoadj = np.where(fips == 2, 1.25, np.where(fips == 15, 1.15, 1.0))
    else:
        geoadj = np.ones(len(df), dtype=np.float64)
    return fmr_2br_annual * h_scale * geoadj


def compute_resources(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, object]] = None,
    overlays: Optional[Mapping[str, pd.DataFrame]] = None,
) -> np.ndarray:
    """Compute unit-level resources for every person under ``spec``."""
    ref_year = int(df["reference_year"].iloc[0])
    if ctx is None:
        ctx = _unit_context(df, spec)

    if (
        (spec.deduct_work_and_childcare or spec.deduct_child_support_paid)
        and not spec.is_full_cohabiting_unit
    ):
        raise ValueError(
            "Work/childcare expenses and child support paid are published only "
            "at the full cohabiting-unit level in CPS ASEC; enable "
            "pool_cohabiting_partners, pool_foster_children, and "
            "pool_unrelated_children_under_15."
        )

    cash_vecs, inkind_vecs = _resolve_transfer_vectors(df, spec, ctx, overlays)
    tax_vecs = _resolve_tax_vectors(df, spec, ctx, overlays)

    total = ctx["cash"].copy()

    # Cash transfer sub-toggles (also swaps in modeled cash transfers if provided)
    for flag, key in (
        (spec.include_social_security, "ss"),
        (spec.include_ssi, "ssi"),
        (spec.include_tanf, "tanf"),
        (spec.include_unemployment_insurance, "ui"),
        (spec.include_workers_comp, "wc"),
        (spec.include_child_support_received, "csp_rec"),
    ):
        if flag:
            if cash_vecs[key] is not ctx[key]:
                total += cash_vecs[key] - ctx[key]
        else:
            total -= ctx[key]

    # Taxes & refundable credits (work on ANY sharing unit!)
    if spec.include_federal_income_tax:
        total -= tax_vecs["fedtax_bc"]
    if spec.include_eitc:
        total += tax_vecs["eitc"]
    if spec.include_refundable_ctc:
        total += tax_vecs["actc"]
    if spec.include_other_refundable_credits:
        total += tax_vecs["other_credits"]
    if spec.include_state_income_tax:
        total -= tax_vecs["sttax"]
    if spec.include_payroll_tax:
        total -= tax_vecs["fica"]
    if spec.deduct_medical_oop:
        total -= ctx["moop"]

    # In-kind transfers (reported, Census ASEC modeled, or external overlay)
    if spec.include_snap:
        total += inkind_vecs["snap"]
    if spec.include_housing_subsidies:
        total += inkind_vecs["housing"]
    if spec.include_school_lunch:
        total += inkind_vecs["school_lunch"]
    if spec.include_liheap:
        total += inkind_vecs["liheap"]
    if spec.include_wic:
        total += inkind_vecs["wic"]
    if spec.include_broadband_subsidies:
        total += inkind_vecs["broadband"]

    # Work/childcare and child support paid (cohabiting-unit ASEC columns)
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

    # Health-insurance benefit & homeowner net resource flow
    if spec.include_health_insurance_benefit:
        # Insured net HIB floored at 0 when actual premiums exceed SLCSP benchmark
        total += np.maximum(ctx["hib"] - ctx["prem"], 0.0) - ctx["nonprem_moop"]
    if spec.include_homeowner_net_flow:
        fmr_unit = _fmr_housing_need(
            df, ctx["nper"], ref_year, ref_year, spec.geographic_adjustment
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
    ctx: Dict[str, object], spec: PovertyMeasure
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
        return (1.0 + 0.35 * (ctx["nper"] - 1.0)) / (1.0 + 0.35 * 3.0)
    return ctx["three_param_eq"]


def _component_basket_2a2c(
    year: int, spec: PovertyMeasure
) -> Dict[str, object]:
    """Assemble exact 2-adult, 2-child component-basket dollar pieces for ``year``."""
    ce_all = load_ce_components()
    ce_yr = ce_all["years"][str(year)]
    p = ce_yr["pooled"]
    bt = ce_yr["by_tenure"]
    ppm_yr = load_ppm_benchmarks()["years"][str(year)]

    share = float(spec.ce_reference_share)
    mult = float(spec.other_needs_multiplier)
    inc_ik = bool(spec.ce_include_inkind)

    if spec.food_standard == "ce_expenditures":
        food_4p = share * (
            p["food"] + ((p["nslp"] + p["wic"]) if inc_ik else 0.0)
        )
    elif spec.food_standard == "usda_tfp":
        food_4p = float(ppm_yr["tfp_4p_monthly"]) * 12.0
    else:
        raise ValueError(f"Unknown food_standard {spec.food_standard!r}.")

    clothing_4p = share * p["clothing"] if spec.ce_include_clothing else 0.0
    telephone_4p = share * p["telephone"] if spec.ce_include_telephone else 0.0
    internet_4p = (
        share * (p["internet"] + (p["broadband"] if inc_ik else 0.0))
        if spec.ce_include_internet
        else 0.0
    )

    if spec.housing_standard == "ce_expenditures":
        housing_pooled_4p = share * (
            p["shelter"]
            + p["utilities"]
            + ((p["liheap"] + p["rental_assistance"]) if inc_ik else 0.0)
        )
        housing_by_tenure = {}
        for t_code, t_key in TENURE_CODE_TO_KEY.items():
            if spec.housing_tenure_split:
                housing_by_tenure[t_code] = share * (
                    bt[t_key]["shelter"]
                    + bt[t_key]["utilities"]
                    + (
                        (bt[t_key]["liheap"] + bt[t_key]["rental_assistance"])
                        if inc_ik
                        else 0.0
                    )
                )
            else:
                housing_by_tenure[t_code] = housing_pooled_4p
    elif spec.housing_standard == "hud_fmr":
        housing_pooled_4p = float(ppm_yr["fmr_2br_monthly"]) * 12.0
        housing_by_tenure = {1: housing_pooled_4p, 2: housing_pooled_4p, 3: housing_pooled_4p}
    else:
        raise ValueError(f"Unknown housing_standard {spec.housing_standard!r}.")

    core_pooled = (
        food_4p + clothing_4p + telephone_4p + internet_4p + housing_pooled_4p
    )
    other_4p = (mult - 1.0) * core_pooled
    non_food_non_housing_4p = clothing_4p + telephone_4p + internet_4p + other_4p
    non_housing_4p = food_4p + non_food_non_housing_4p

    total_by_tenure = {
        t_code: non_housing_4p + housing_by_tenure[t_code]
        for t_code in (1, 2, 3)
    }
    housing_share_by_tenure = {
        t_code: (
            housing_by_tenure[t_code] / total_by_tenure[t_code]
            if total_by_tenure[t_code] > 0.0
            else 0.0
        )
        for t_code in (1, 2, 3)
    }
    pub_082 = ce_yr["published_bls_thresholds_082"]
    default_bls_by_tenure = {
        t_code: float(pub_082[t_key])
        for t_code, t_key in TENURE_CODE_TO_KEY.items()
    }
    mix = ce_yr["tenure_mix"]
    default_bls_pooled = sum(
        float(mix[t_key]) * float(pub_082[t_key])
        for t_key in TENURE_CODE_TO_KEY.values()
    )
    return {
        "food_4p": food_4p,
        "non_food_non_housing_4p": non_food_non_housing_4p,
        "non_housing_4p": non_housing_4p,
        "housing_pooled_4p": housing_pooled_4p,
        "housing_by_tenure": housing_by_tenure,
        "housing_share_by_tenure": housing_share_by_tenure,
        "total_by_tenure": total_by_tenure,
        "default_bls_by_tenure": default_bls_by_tenure,
        "default_bls_pooled": default_bls_pooled,
        "tenure_mix": mix,
    }


def _is_default_bls_ce_basket(spec: PovertyMeasure) -> bool:
    return (
        spec.food_standard == "ce_expenditures"
        and spec.housing_standard == "ce_expenditures"
        and spec.ce_include_clothing
        and spec.ce_include_telephone
        and spec.ce_include_internet
        and spec.ce_include_inkind
        and abs(float(spec.ce_reference_share) - 0.82) < 1e-9
        and abs(float(spec.other_needs_multiplier) - 1.20) < 1e-9
    )


def compute_thresholds(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, object]] = None,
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

    # --- Base non-health threshold ---
    if spec.threshold_structure == "orshansky_food_multiplier":
        if anc_yr is None:
            base = lookup_opm_thresholds(
                ctx["nper"], ctx["kids"], ctx["hage"], ref_year
            )
        else:
            anc_base = lookup_opm_thresholds(
                ctx["nper"], ctx["kids"], ctx["hage"], anc_yr
            )
            base = np.round(anc_base * factor)
        if spec.geographic_adjustment != "none":
            base = np.round(
                base * _apply_geo_factor(df, spec.geographic_adjustment)
            )

    elif spec.threshold_structure == "administrative_guideline":
        base_yr = ref_year if anc_yr is None else anc_yr
        if spec.geographic_adjustment == "alaska_hawaii":
            base = lookup_fpl_guidelines(
                ctx["nper"], df["GESTFIPS"].to_numpy(), base_yr, multiplier=1.0
            )
        else:
            g = load_fpl_guidelines()[base_yr]["contiguous_48_dc"]
            size = np.maximum(ctx["nper"], 1)
            base = float(g["base_1"]) + float(g["increment"]) * (size - 1)
            if spec.geographic_adjustment == "acs_rent_index":
                base = base * df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
        if anc_yr is not None and anc_yr != ref_year:
            base = np.round(base * factor)

    elif spec.threshold_structure == "component_basket":
        target_yr = ref_year if anc_yr is None else anc_yr
        comp = _component_basket_2a2c(target_yr, spec)
        tenure = df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64)

        def _custom_basket_geo(housing_share_map: Dict[int, float]) -> np.ndarray:
            if spec.geographic_adjustment == "none":
                return np.ones(len(df), dtype=np.float64)
            if spec.geographic_adjustment == "alaska_hawaii":
                fips = df["GESTFIPS"].to_numpy(dtype=np.int64)
                return np.where(fips == 2, 1.25, np.where(fips == 15, 1.15, 1.0))
            mgi = recover_acs_rent_index(
                df["SPM_GEOADJ"].to_numpy(dtype=np.float64), tenure, ref_year
            )
            sh = np.empty(len(df), dtype=np.float64)
            for tc in (1, 2, 3):
                sh[tenure == tc] = float(housing_share_map[tc])
            return sh * mgi + (1.0 - sh)

        if (
            spec.food_standard == "ce_expenditures"
            and spec.housing_standard == "ce_expenditures"
        ):
            use_harmonized = spec.harmonize_ce_methodology or (
                not _is_default_bls_ce_basket(spec)
            )
            exact_census_ce = (
                not use_harmonized
                and spec.is_full_cohabiting_unit
                and spec.geographic_adjustment == "acs_rent_index"
                and spec.housing_tenure_split
                and spec.equivalence_scale == "three_parameter"
                and anc_yr is None
            )
            if exact_census_ce:
                base = df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64)
            elif use_harmonized:
                # Build directly from harmonized BLS CE component means (2019R-2025),
                # avoiding any 0.83/0.82 double-counting or 2019 pre-ITWG distortion.
                ref_base = np.empty(len(df), dtype=np.float64)
                for t_code in (1, 2, 3):
                    ref_base[tenure == t_code] = comp["total_by_tenure"][t_code]
                eq = _equivalence_scale_for_unit(ctx, spec)
                geo = _custom_basket_geo(comp["housing_share_by_tenure"])
                base = np.round(ref_base * factor * eq * geo)
            else:
                bases = load_spm_base_thresholds()
                mix = comp["tenure_mix"]
                asec_pooled = sum(
                    float(mix[t_key]) * bases[target_yr][t_code]
                    for t_code, t_key in TENURE_CODE_TO_KEY.items()
                )
                ref_base = np.empty(len(df), dtype=np.float64)
                for t_code in (1, 2, 3):
                    val = (
                        bases[target_yr][t_code]
                        if spec.housing_tenure_split
                        else asec_pooled
                    )
                    ref_base[tenure == t_code] = val
                ref_base = ref_base * factor

                if spec.is_full_cohabiting_unit and spec.geographic_adjustment in (
                    "acs_rent_index",
                    "none",
                ):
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

        elif spec.housing_standard == "ce_expenditures":
            # Hybrid: USDA TFP (person age-sex) food + CE housing/other
            eq = _equivalence_scale_for_unit(ctx, spec)
            ppm_all = load_ppm_benchmarks()["years"]
            tfp_scale = (
                float(ppm_all[str(target_yr)]["tfp_4p_monthly"])
                / float(ppm_all[str(ref_year)]["tfp_4p_monthly"])
            ) * factor
            food_unit = ctx["tfp"] * tfp_scale
            non_food_unit = comp["non_food_non_housing_4p"] * factor * eq
            h_4p = np.empty(len(df), dtype=np.float64)
            for t_code in (1, 2, 3):
                h_4p[tenure == t_code] = comp["housing_by_tenure"][t_code]
            if spec.geographic_adjustment == "acs_rent_index":
                mgi = recover_acs_rent_index(
                    df["SPM_GEOADJ"].to_numpy(dtype=np.float64), tenure, ref_year
                )
            elif spec.geographic_adjustment == "alaska_hawaii":
                fips = df["GESTFIPS"].to_numpy(dtype=np.int64)
                mgi = np.where(fips == 2, 1.25, np.where(fips == 15, 1.15, 1.0))
            else:
                mgi = np.ones(len(df), dtype=np.float64)
            housing_unit = h_4p * factor * eq * mgi
            base = np.round(food_unit + non_food_unit + housing_unit)

        else:
            # HUD FMR housing (via tenure-invariant inverted MGI) + USDA TFP (age-sex) or CE food + CE clothing/phone/internet/other
            eq = _equivalence_scale_for_unit(ctx, spec)
            if spec.food_standard == "usda_tfp":
                ppm_all = load_ppm_benchmarks()["years"]
                tfp_scale = (
                    float(ppm_all[str(target_yr)]["tfp_4p_monthly"])
                    / float(ppm_all[str(ref_year)]["tfp_4p_monthly"])
                ) * factor
                non_housing = (
                    ctx["tfp"] * tfp_scale
                    + comp["non_food_non_housing_4p"] * factor * eq
                )
            else:
                non_housing = comp["non_housing_4p"] * factor * eq
            housing = (
                _fmr_housing_need(
                    df, ctx["nper"], ref_year, target_yr, spec.geographic_adjustment
                )
                * factor
            )
            base = np.round(non_housing + housing)
    else:
        raise ValueError(
            f"Unknown threshold_structure {spec.threshold_structure!r}."
        )

    # --- Optional orthogonal Health Insurance Need (HIPM & Pilot PPM) ---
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

    def _col_rate(col: str) -> float:
        if col not in df.columns:
            return 0.0
        rm = df[col].to_numpy(dtype=np.int64)[mask] == 1
        return round(_weighted_rate(p[rm], w[rm]), 4)

    return {
        "all_pct": round(_weighted_rate(p, w), 4),
        "child_pct": round(_weighted_rate(p[child], w[child]), 4),
        "working_age_pct": round(_weighted_rate(p[working], w[working]), 4),
        "older_adult_pct": round(_weighted_rate(p[older], w[older]), 4),
        "white_pct": _col_rate("is_white_nh"),
        "black_pct": _col_rate("is_black_nh"),
        "hispanic_pct": _col_rate("is_hispanic"),
        "asian_pct": _col_rate("is_asian_nh"),
        "other_race_pct": _col_rate("is_other_nh"),
        "metro_pct": _col_rate("is_metro"),
        "nonmetro_pct": _col_rate("is_nonmetro"),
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
    df: pd.DataFrame,
    spec: PovertyMeasure,
    overlays: Optional[Mapping[str, pd.DataFrame]] = None,
) -> Dict[str, object]:
    """Evaluate any :class:`PovertyMeasure` on assembled ASEC microdata."""
    mask = (
        (df["POV_UNIV"] == 1).to_numpy()
        if spec.exclude_unrelated_children_under_15
        else np.ones(len(df), dtype=bool)
    )
    ctx = _unit_context(df, spec)
    resources = compute_resources(df, spec, ctx=ctx, overlays=overlays)
    thresholds, meta = compute_thresholds(df, spec, ctx=ctx)
    poor = (resources < thresholds).astype(np.int64)
    stats = summarize_poverty_flags(df, poor, mask)
    w_m = df["weight"].to_numpy(dtype=np.float64)[mask]
    r_m = resources[mask]
    t_m = thresholds[mask]
    deep_50 = (r_m < 0.5 * t_m).astype(np.float64)
    near_200 = (r_m < 2.0 * t_m).astype(np.float64)
    gap_norm = np.where(
        (t_m > 0.0) & (r_m < t_m),
        np.clip((t_m - np.maximum(r_m, 0.0)) / np.where(t_m > 0.0, t_m, 1.0), 0.0, 1.0),
        0.0,
    )
    stats["deep_50_pct"] = round(_weighted_rate(deep_50, w_m), 4)
    stats["near_200_pct"] = round(_weighted_rate(near_200, w_m), 4)
    stats["fgt1_pct"] = round(_weighted_rate(gap_norm, w_m), 4)
    return {
        "name": spec.name,
        "label": spec.label,
        "reference_year": int(df["reference_year"].iloc[0]),
        "threshold_structure": spec.threshold_structure,
        "food_standard": spec.food_standard,
        "housing_standard": spec.housing_standard,
        "tax_model": spec.tax_model,
        "transfer_source": spec.transfer_source,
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
