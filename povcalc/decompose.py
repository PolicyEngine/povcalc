"""Decompositions of the OPM-to-SPM level gap and over-time trend divergence.

Provides:
1. Exact 10-step sequential OPM -> SPM bridge (``diff == 0`` at both ends)
2. Exact order-independent Shapley decomposition across policy/measurement
   dimensions (unit/universe domain step + 64-coalition exact Shapley over
   in-kind transfers, refundable credits, taxes, work/childcare/child support,
   MOOP, and SPM thresholds)
3. Over-time trend divergence decomposition (``ΔSPM - ΔOPM`` between any two
   reference years, both sequential and Shapley)
4. Census Table 5 marginal element effects (add/remove one component from SPM)
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .engine import summarize_poverty_flags
from .reference import (
    load_ce_components,
    load_spm_base_thresholds,
    lookup_opm_thresholds,
)
from .spec import PovertyMeasure

DECOMP_GROUPS: Tuple[str, ...] = (
    "all",
    "child",
    "working_age",
    "older_adult",
    "white",
    "black",
    "hispanic",
    "asian",
    "other_race",
)


def _group_masks(df: pd.DataFrame) -> Tuple[np.ndarray, ...]:
    age = df["A_AGE"].to_numpy(dtype=np.int64)
    n = len(df)
    z = np.zeros(n, dtype=bool)
    return (
        np.ones(n, dtype=bool),
        age < 18,
        (age >= 18) & (age < 65),
        age >= 65,
        df["is_white_nh"].to_numpy(dtype=np.int64) == 1
        if "is_white_nh" in df.columns
        else z,
        df["is_black_nh"].to_numpy(dtype=np.int64) == 1
        if "is_black_nh" in df.columns
        else z,
        df["is_hispanic"].to_numpy(dtype=np.int64) == 1
        if "is_hispanic" in df.columns
        else z,
        df["is_asian_nh"].to_numpy(dtype=np.int64) == 1
        if "is_asian_nh" in df.columns
        else z,
        df["is_other_nh"].to_numpy(dtype=np.int64) == 1
        if "is_other_nh" in df.columns
        else z,
    )


def _weighted_rates_groups(
    poor: np.ndarray,
    w: np.ndarray,
    masks: Tuple[np.ndarray, ...],
) -> np.ndarray:
    p = poor.astype(np.float64)
    out = np.zeros(len(masks), dtype=np.float64)
    for i, m in enumerate(masks):
        tot = float(w[m].sum())
        out[i] = float(np.dot(p[m], w[m]) / tot) * 100.0 if tot > 0.0 else 0.0
    return out


def _require_official_units(
    df: pd.DataFrame, spec: Optional[PovertyMeasure]
) -> None:
    if (spec is not None and spec.is_household_unit) or (
        df.attrs.get("povcalc_unit") == "household"
    ):
        raise ValueError(
            "Official SPM decompositions do not support household units."
        )
    if spec is not None:
        raise ValueError(
            "Official SPM decompositions use fixed measure specifications."
        )


def compute_opm_to_spm_bridge(
    df: pd.DataFrame, spec: Optional[PovertyMeasure] = None
) -> Dict[str, object]:
    """Compute the exact 10-step sequential bridge from OPM to SPM."""
    _require_official_units(df, spec)
    ref_year = int(df["reference_year"].iloc[0])
    in_u = (df["POV_UNIV"] == 1).to_numpy()
    all_u = np.ones(len(df), dtype=bool)

    spm_opm_thresh = lookup_opm_thresholds(
        df["SPM_NUMPER"].to_numpy(),
        df["SPM_NUMKIDS"].to_numpy(),
        df["SPM_HAGE"].to_numpy(),
        ref_year,
    )
    bases = load_spm_base_thresholds()[ref_year]
    ce_mix = load_ce_components()["years"][str(ref_year)]["tenure_mix"]
    asec_pooled = (
        float(ce_mix["owner_with_mortgage"]) * bases[1]
        + float(ce_mix["owner_without_mortgage"]) * bases[2]
        + float(ce_mix["renter"]) * bases[3]
    )
    tenure = df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64)
    cur_base = np.empty(len(df), dtype=np.float64)
    for t_code in (1, 2, 3):
        cur_base[tenure == t_code] = bases[t_code]
    geoadj = df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
    spm_thresh = df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64)
    # Strip geoadj for tenure-only SPM threshold; use tenure-weighted pooled base for Step 8
    spm_thresh_no_geo = np.round(
        spm_thresh / np.where(geoadj > 0, geoadj, 1.0)
    )
    spm_thresh_unified_no_geo = np.round(
        spm_thresh_no_geo * (asec_pooled / cur_base)
    )

    r_cash = df["rec_spm_totval"].to_numpy(dtype=np.float64)
    r_inkind = r_cash + df["spm_inkind_total"].to_numpy(dtype=np.float64)
    r_credits = r_inkind + df["spm_refundable_credits"].to_numpy(
        dtype=np.float64
    )
    r_taxes = (
        r_credits
        - df["SPM_FEDTAXBC"].to_numpy(dtype=np.float64)
        - df["rec_spm_sttax"].to_numpy(dtype=np.float64)
        - df["rec_spm_fica"].to_numpy(dtype=np.float64)
    )
    r_work_csp = (
        r_taxes
        - df["SPM_CAPWKCCXPNS"].to_numpy(dtype=np.float64)
        - df["SPM_CHILDSUPPD"].to_numpy(dtype=np.float64)
    )
    r_spm = r_work_csp - df["SPM_MEDXPNS"].to_numpy(dtype=np.float64)

    if (
        float(
            np.max(
                np.abs(r_spm - df["SPM_RESOURCES"].to_numpy(dtype=np.float64))
            )
        )
        != 0.0
    ):
        raise AssertionError(
            "Terminal bridge resources diverge from SPM_RESOURCES"
        )

    steps_spec = (
        (
            "opm_official",
            "1. Official Poverty Measure (OPM)",
            df["rec_opm_poor"].to_numpy(dtype=np.int64),
            in_u,
        ),
        (
            "unit_and_universe",
            "2. Expand universe & pool into SPM units",
            (r_cash < spm_opm_thresh).astype(np.int64),
            all_u,
        ),
        (
            "inkind_transfers",
            "3. Add in-kind transfers (OPM+: SNAP, housing, lunch, LIHEAP, WIC, ACP)",
            (r_inkind < spm_opm_thresh).astype(np.int64),
            all_u,
        ),
        (
            "refundable_credits",
            "4. Add refundable federal tax credits (EITC, ACTC, 2021 EIP/CDCC)",
            (r_credits < spm_opm_thresh).astype(np.int64),
            all_u,
        ),
        (
            "taxes",
            "5. Subtract pre-credit federal tax, state tax, and FICA",
            (r_taxes < spm_opm_thresh).astype(np.int64),
            all_u,
        ),
        (
            "work_and_child_support",
            "6. Subtract capped work/childcare expenses and child support paid",
            (r_work_csp < spm_opm_thresh).astype(np.int64),
            all_u,
        ),
        (
            "moop",
            "7. Subtract medical out-of-pocket expenses (MOOP)",
            (r_spm < spm_opm_thresh).astype(np.int64),
            all_u,
        ),
        (
            "threshold_level",
            "8. Swap to unified national SPM threshold (FCSUti, no tenure/geo)",
            (r_spm < spm_thresh_unified_no_geo).astype(np.int64),
            all_u,
        ),
        (
            "threshold_tenure",
            "9. Apply SPM housing tenure split (mortgage / no mortgage / renter)",
            (r_spm < spm_thresh_no_geo).astype(np.int64),
            all_u,
        ),
        (
            "spm_official",
            "10. Apply SPM geographic adjustment -> Official SPM",
            (r_spm < spm_thresh).astype(np.int64),
            all_u,
        ),
    )

    steps_out = []
    prev = None
    for key, label, flags, mask in steps_spec:
        stats = summarize_poverty_flags(df, flags, mask)
        entry = {"key": key, "label": label, **stats}
        if prev is None:
            for g in DECOMP_GROUPS:
                entry[f"delta_{g}_pp"] = 0.0
        else:
            for g in DECOMP_GROUPS:
                k_pct = f"{g}_pct"
                entry[f"delta_{g}_pp"] = round(stats[k_pct] - prev[k_pct], 4)
        steps_out.append(entry)
        prev = stats

    return {
        "reference_year": ref_year,
        "opm_official_diff_count": int(
            (
                df.loc[in_u, "rec_opm_poor"]
                != (
                    df.loc[in_u, "opm_ftotval"] < df.loc[in_u, "opm_fpovcut"]
                ).astype(np.int64)
            ).sum()
        ),
        "opm_pumf_perlis_disclosure_diffs": int(
            (
                (
                    df.loc[in_u, "opm_ftotval"] < df.loc[in_u, "opm_fpovcut"]
                ).astype(np.int64)
                != (df.loc[in_u, "PERLIS"] == 1).astype(np.int64)
            ).sum()
        ),
        "spm_official_diff_count": int(
            ((r_spm < spm_thresh).astype(np.int64) != df["SPM_POOR"]).sum()
        ),
        "steps": steps_out,
    }


SHAPLEY_PLAYERS: Tuple[Tuple[str, str], ...] = (
    (
        "inkind_transfers",
        "In-kind transfers (SNAP, housing, lunch, LIHEAP, WIC, ACP)",
    ),
    (
        "refundable_credits",
        "Refundable federal tax credits (EITC, ACTC, 2021 EIP/CDCC)",
    ),
    ("taxes", "Pre-credit federal tax, state tax, and FICA"),
    (
        "work_and_child_support",
        "Work/childcare expenses and child support paid",
    ),
    ("moop", "Medical out-of-pocket expenses (MOOP)"),
    (
        "spm_threshold",
        "SPM threshold (FCSUti + tenure + geographic adjustment)",
    ),
)


def compute_shapley_opm_to_spm(
    df: pd.DataFrame, spec: Optional[PovertyMeasure] = None
) -> Dict[str, object]:
    """Compute exact order-independent Shapley attribution of SPM - OPM.

    Separates the exact domain shift (OPM family/universe -> SPM unit/universe)
    and then computes exact Shapley values over all 2^6 = 64 coalitions of the
    six resource and threshold blocks on the unified SPM-unit domain. The sum
    of the domain shift plus all six Shapley contributions equals
    ``SPM - OPM`` exactly to floating-point precision.
    """
    _require_official_units(df, spec)
    ref_year = int(df["reference_year"].iloc[0])
    in_u = (df["POV_UNIV"] == 1).to_numpy()
    w = df["weight"].to_numpy(dtype=np.float64)
    masks_all = _group_masks(df)
    masks_in_u = tuple(m[in_u] for m in masks_all)
    n_g = len(DECOMP_GROUPS)

    opm_rates = _weighted_rates_groups(
        df["rec_opm_poor"].to_numpy()[in_u],
        w[in_u],
        masks_in_u,
    )

    spm_opm_thresh = lookup_opm_thresholds(
        df["SPM_NUMPER"].to_numpy(),
        df["SPM_NUMKIDS"].to_numpy(),
        df["SPM_HAGE"].to_numpy(),
        ref_year,
    )
    spm_thresh = df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64)

    cash = df["rec_spm_totval"].to_numpy(dtype=np.float64)
    delta_vecs = [
        df["spm_inkind_total"].to_numpy(dtype=np.float64),
        df["spm_refundable_credits"].to_numpy(dtype=np.float64),
        -(
            df["SPM_FEDTAXBC"].to_numpy(dtype=np.float64)
            + df["rec_spm_sttax"].to_numpy(dtype=np.float64)
            + df["rec_spm_fica"].to_numpy(dtype=np.float64)
        ),
        -(
            df["SPM_CAPWKCCXPNS"].to_numpy(dtype=np.float64)
            + df["SPM_CHILDSUPPD"].to_numpy(dtype=np.float64)
        ),
        -df["SPM_MEDXPNS"].to_numpy(dtype=np.float64),
    ]

    n_players = len(SHAPLEY_PLAYERS)  # 6
    n_coalitions = 1 << n_players  # 64
    v = np.empty((n_coalitions, n_g), dtype=np.float64)

    for mask in range(n_coalitions):
        res = cash.copy()
        for i in range(5):
            if mask & (1 << i):
                res += delta_vecs[i]
        thresh = spm_thresh if (mask & (1 << 5)) else spm_opm_thresh
        v[mask] = _weighted_rates_groups(res < thresh, w, masks_all)

    # Exact Shapley weights: |S|! * (n - |S| - 1)! / n!
    fact = [math.factorial(k) for k in range(n_players + 1)]
    shapley = np.zeros((n_players, n_g), dtype=np.float64)
    for i in range(n_players):
        bit = 1 << i
        for mask in range(n_coalitions):
            if mask & bit:
                continue
            s_size = mask.bit_count()
            wt = (fact[s_size] * fact[n_players - s_size - 1]) / fact[
                n_players
            ]
            shapley[i] += wt * (v[mask | bit] - v[mask])

    unit_shift = v[0] - opm_rates
    spm_rates = v[n_coalitions - 1]

    components = [
        {
            "key": "unit_and_universe",
            "label": "Unit & universe pooling (OPM family -> SPM unit)",
            **{
                f"{g}_pp": round(float(unit_shift[idx]), 4)
                for idx, g in enumerate(DECOMP_GROUPS)
            },
        }
    ]
    for i, (key, label) in enumerate(SHAPLEY_PLAYERS):
        components.append(
            {
                "key": key,
                "label": label,
                **{
                    f"{g}_pp": round(float(shapley[i, idx]), 4)
                    for idx, g in enumerate(DECOMP_GROUPS)
                },
            }
        )

    return {
        "reference_year": ref_year,
        "opm_pct": {
            g: round(float(opm_rates[idx]), 4)
            for idx, g in enumerate(DECOMP_GROUPS)
        },
        "spm_pct": {
            g: round(float(spm_rates[idx]), 4)
            for idx, g in enumerate(DECOMP_GROUPS)
        },
        "total_gap_pp": {
            g: round(float(spm_rates[idx] - opm_rates[idx]), 4)
            for idx, g in enumerate(DECOMP_GROUPS)
        },
        "components": components,
    }


def compute_trend_divergence(
    shapley_start: Dict[str, object], shapley_end: Dict[str, object]
) -> Dict[str, object]:
    """Decompose ``ΔSPM(start->end) - ΔOPM(start->end)`` using Shapley values."""
    y0 = int(shapley_start["reference_year"])
    y1 = int(shapley_end["reference_year"])
    c0 = {c["key"]: c for c in shapley_start["components"]}
    c1 = {c["key"]: c for c in shapley_end["components"]}
    groups = [g for g in DECOMP_GROUPS if g in shapley_end["opm_pct"]]

    drivers = []
    for c in shapley_end["components"]:
        k = c["key"]
        drivers.append(
            {
                "key": k,
                "label": c["label"],
                **{
                    f"{g}_pp": round(c1[k][f"{g}_pp"] - c0[k][f"{g}_pp"], 4)
                    for g in groups
                },
            }
        )

    opm_delta = {
        g: round(shapley_end["opm_pct"][g] - shapley_start["opm_pct"][g], 4)
        for g in groups
    }
    spm_delta = {
        g: round(shapley_end["spm_pct"][g] - shapley_start["spm_pct"][g], 4)
        for g in groups
    }
    divergence = {g: round(spm_delta[g] - opm_delta[g], 4) for g in groups}
    return {
        "from_year": y0,
        "to_year": y1,
        "opm_change_pp": opm_delta,
        "spm_change_pp": spm_delta,
        "divergence_pp": divergence,
        "drivers": drivers,
    }


def compute_marginal_element_effects(
    df: pd.DataFrame, spec: Optional[PovertyMeasure] = None
) -> List[Dict[str, object]]:
    """Census Table 5 style marginal effect of each element on official SPM."""
    _require_official_units(df, spec)
    ref_year = int(df["reference_year"].iloc[0])
    w = df["weight"].to_numpy(dtype=np.float64)
    masks_all = _group_masks(df)

    res = df["rec_spm_resources"].to_numpy(dtype=np.float64)
    thresh = df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64)
    base = _weighted_rates_groups(res < thresh, w, masks_all)

    # (key, label, direction, column, sign_in_resources)
    elements = (
        ("ss", "Social Security", "addition", "spm_ss", 1.0),
        (
            "ssi",
            "Supplemental Security Income (SSI)",
            "addition",
            "spm_ssi",
            1.0,
        ),
        ("tanf", "Public Assistance / TANF", "addition", "spm_tanf", 1.0),
        ("ui", "Unemployment Insurance", "addition", "spm_ui", 1.0),
        ("snap", "SNAP", "addition", "SPM_SNAPSUB", 1.0),
        (
            "housing",
            "Housing subsidies (capped)",
            "addition",
            "SPM_CAPHOUSESUB",
            1.0,
        ),
        ("school_lunch", "School lunch", "addition", "SPM_SCHLUNCH", 1.0),
        ("liheap", "LIHEAP energy assistance", "addition", "SPM_ENGVAL", 1.0),
        ("wic", "WIC", "addition", "SPM_WICVAL", 1.0),
        (
            "broadband",
            "Broadband subsidy (ACP)",
            "addition",
            "SPM_BBSUBVAL",
            1.0,
        ),
        ("eitc", "EITC", "addition", "SPM_EITC", 1.0),
        ("actc", "Refundable CTC (ACTC)", "addition", "SPM_ACTC", 1.0),
        (
            "other_credits",
            "Other refundable credits (2020-21 EIP/CDCC)",
            "addition",
            "spm_other_credits",
            1.0,
        ),
        (
            "fedtax_bc",
            "Federal income tax (before credits)",
            "subtraction",
            "SPM_FEDTAXBC",
            -1.0,
        ),
        ("sttax", "State income tax", "subtraction", "rec_spm_sttax", -1.0),
        ("fica", "FICA payroll tax", "subtraction", "rec_spm_fica", -1.0),
        (
            "work_cc",
            "Work and childcare expenses (capped)",
            "subtraction",
            "SPM_CAPWKCCXPNS",
            -1.0,
        ),
        (
            "moop",
            "Medical out-of-pocket expenses (MOOP)",
            "subtraction",
            "SPM_MEDXPNS",
            -1.0,
        ),
        (
            "csp_paid",
            "Child support paid",
            "subtraction",
            "SPM_CHILDSUPPD",
            -1.0,
        ),
    )

    rows = []
    for key, label, direction, col, sign in elements:
        without = _weighted_rates_groups(
            (res - sign * df[col].to_numpy(dtype=np.float64)) < thresh,
            w,
            masks_all,
        )
        rows.append(
            {
                "reference_year": ref_year,
                "key": key,
                "label": label,
                "direction": direction,
                **{
                    f"effect_{g}_pp": round(float(base[idx] - without[idx]), 4)
                    for idx, g in enumerate(DECOMP_GROUPS)
                },
            }
        )
    return rows
