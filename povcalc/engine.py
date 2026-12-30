"""Vectorized measure-agnostic poverty evaluator.

Evaluates any :class:`povcalc.spec.PovertyMeasure` across atomic sharing-unit
rules, composable resources, tax/transfer model overlays, and modular threshold
components (including OPM, OPM+, SPM, Consistent 2026-Methodology SPM,
Anchored SPM, Census NGA, No-MOOP, HHS FPL, HIPM, and arbitrary custom
combinations).
"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .asec import (
    CORRECTED_SPM_EXTRACTS,
    FAMILY_CODE_COLUMNS,
    UNRECORDED_FAMILY_CODE,
    _id_values,
    _split_unit_ids,
    require_corrected_spm,
)
from .household import (
    SOURCE_SPM_ID,
    _betson_three_parameter_scale,
    build_household_frame,
)
from .housing import TENURE_CODE_TO_KEY, census_housing_inputs
from .reference import (
    CE_OTHER_NEEDS_MULTIPLIER,
    CE_REFERENCE_SHARE,
    REFERENCE_YEARS,
    alaska_hawaii_factors,
    census_geoadj_housing_shares,
    inflation_factor,
    linear_per_person_scale,
    load_ce_components,
    load_fpl_guidelines,
    load_hipm_benchmarks,
    load_inflation_indices,
    load_opm_threshold_matrices,
    load_pe_parameters,
    load_spm_all_tenure_bases,
    load_spm_base_thresholds,
    lookup_ce_choice_ratios,
    lookup_fpl_guidelines,
    lookup_opm_thresholds,
    recover_acs_rent_index,
)
from .spec import PovertyMeasure, _validate_threshold_multiplier

TAX_OVERLAY_COLUMNS: Tuple[str, ...] = (
    "fedtax_bc",
    "eitc",
    "actc",
    "other_credits",
    "sttax",
    "fica",
)

TRANSFER_OVERLAY_COLUMNS: Tuple[str, ...] = (
    "ssi",
    "tanf",
    "snap",
    "housing",
    "school_lunch",
    "liheap",
    "wic",
    "broadband",
)
UNSUPPORTED_TRANSFER_OVERLAY_COLUMNS = ("ss", "ui", "wc", "csp_rec")


def default_overlay_cache_dir() -> Path:
    env = os.environ.get("POVCALC_OVERLAY_CACHE")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "povcalc" / "overlays"


PE_TAX_OVERLAY_YEARS: Tuple[int, ...] = (2021, 2022, 2023, 2024, 2025)
PE_TRANSFER_OVERLAY_YEARS: Tuple[int, ...] = (2024, 2025)


def load_cached_overlays(
    reference_year: int,
    cache_dir: Optional[Path] = None,
) -> Dict[str, pd.DataFrame]:
    """Load supported precomputed TAXSIM / PolicyEngine overlays for ``reference_year``.

    TAXSIM 35 covers 2018-2025, PolicyEngine US tax overlays are gated to
    2021-2025 (when it covers income tax in DC and every state that has one),
    and PolicyEngine US transfer overlays are gated to 2024-2025.
    """
    base = (
        default_overlay_cache_dir() if cache_dir is None else Path(cache_dir)
    )
    out: Dict[str, pd.DataFrame] = {}
    candidates = [("taxsim", base / f"taxsim_{reference_year}.csv.gz")]
    if reference_year in PE_TAX_OVERLAY_YEARS:
        candidates.append(
            (
                "policyengine_tax",
                base / f"policyengine_tax_{reference_year}.csv.gz",
            )
        )
    if reference_year in PE_TRANSFER_OVERLAY_YEARS:
        candidates.append(
            (
                "policyengine_transfer",
                base / f"policyengine_transfer_{reference_year}.csv.gz",
            )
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
        base_id = _id_values(df["opm_unit_id"])
    elif "split_unit_id" in df.columns:
        base_id = _id_values(df["split_unit_id"])
    else:
        base_id = _split_unit_ids(df)
    merge_mask = np.zeros(len(df), dtype=bool)
    if spec.pool_cohabiting_partners:
        merge_mask |= df["SPM_WCOHABIT"].to_numpy() == 1
    if spec.pool_foster_children:
        merge_mask |= df["SPM_WFOSTER22"].to_numpy() == 1
    if spec.pool_unrelated_children_under_15:
        merge_mask |= df["SPM_WUI_LT15"].to_numpy() == 1
    # Family keys are nonnegative. Complementing maps every SPM ID,
    # including zero, to a distinct negative int64 without an offset.
    spm_key = ~_id_values(df["SPM_ID"])
    return pd.Series(np.where(merge_mask, spm_key, base_id), index=df.index)


def _frame_for_spec(df: pd.DataFrame, spec: PovertyMeasure) -> pd.DataFrame:
    if spec.is_household_unit:
        return build_household_frame(df)
    if df.attrs.get("povcalc_unit") == "household":
        raise ValueError(
            "A household frame requires a household specification."
        )
    return df


def _unit_mode(spec: PovertyMeasure) -> str:
    if spec.is_household_unit:
        return "household"
    if spec.is_full_cohabiting_unit:
        return "cohabiting"
    if spec.is_related_family_unit:
        return "related"
    return "custom"


def _custom_unit_head_inputs(
    df: pd.DataFrame, uid, pool_related: bool = False
) -> Tuple[np.ndarray, np.ndarray]:
    """Per person: 1 if they count as a child, and their age if they can head.

    A unit whose members all have recorded family codes takes its head from
    A_FAMREL 0 or 1 and counts its minors who are own children or other
    relatives (A_FAMREL 3 or 4). When related subfamilies pool with their
    primary family (``pool_related``), a minor parent or spouse in one
    (A_FAMTYP 3) is that family's child too, as in the official measure
    (#34). Any other unit counts everyone under 18 and takes its oldest
    member. Deciding per unit keeps one household's codes from changing
    another's threshold (#24). A missing column counts as unrecorded, as
    assemble_asec_microdata marks it.
    """
    codes = {}
    for col in FAMILY_CODE_COLUMNS:
        codes[col] = (
            pd.to_numeric(df[col], errors="coerce")
            .fillna(UNRECORDED_FAMILY_CODE)
            .to_numpy(dtype=np.int64)
            if col in df.columns
            else np.full(len(df), UNRECORDED_FAMILY_CODE, dtype=np.int64)
        )
    famrel = codes["A_FAMREL"]
    recorded = (
        pd.Series((codes["A_FAMTYP"] >= 0) & (famrel >= 0), index=df.index)
        .groupby(uid, sort=False)
        .transform("all")
        .to_numpy(dtype=bool)
    )
    age = df["A_AGE"].to_numpy(dtype=np.int64)
    relative = np.isin(famrel, (3, 4))
    if pool_related:
        relative |= codes["A_FAMTYP"] == 3
    is_kid = (age < 18) & (~recorded | relative)
    head_age = np.where(recorded & ~np.isin(famrel, (0, 1)), -1, age)
    return is_kid.astype(np.int64), head_age


def _unit_context(df: pd.DataFrame, spec: PovertyMeasure) -> Dict[str, object]:
    """Return unit-aggregated demographics and resource columns for ``spec``."""
    df = _frame_for_spec(df, spec)
    mode = _unit_mode(spec)
    if mode in ("household", "cohabiting"):
        return {
            "mode": mode,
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
            "reported_snap": df["spm_reported_snap"].to_numpy(
                dtype=np.float64
            ),
            "reported_liheap": df["spm_reported_liheap"].to_numpy(
                dtype=np.float64
            ),
            "fedtax_bc": df["SPM_FEDTAXBC"].to_numpy(dtype=np.float64),
            "eitc": df["SPM_EITC"].to_numpy(dtype=np.float64),
            "actc": df["SPM_ACTC"].to_numpy(dtype=np.float64),
            "other_credits": df["spm_other_credits"].to_numpy(
                dtype=np.float64
            ),
            "sttax": df["rec_spm_sttax"].to_numpy(dtype=np.float64),
            "fica": df["rec_spm_fica"].to_numpy(dtype=np.float64),
            "moop": df["SPM_MEDXPNS"].to_numpy(dtype=np.float64),
            "hin": df["hipm_unit_hin"].to_numpy(dtype=np.float64),
            "hib": df["hipm_unit_hib"].to_numpy(dtype=np.float64),
            "prem": df["hipm_unit_prem"].to_numpy(dtype=np.float64),
            "nonprem_moop": df["hipm_unit_nonprem_moop"].to_numpy(
                dtype=np.float64
            ),
            "three_param_eq": df["SPM_EQUIVSCALE"].to_numpy(dtype=np.float64),
        }

    if mode == "related":
        nper = df["rec_opm_nper"].to_numpy(dtype=np.int64)
        kids = df["rec_opm_relu18_raw"].to_numpy(dtype=np.int64)
        adults = np.maximum(nper - kids, 1)
        return {
            "mode": mode,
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
            "reported_snap": df["opm_reported_snap"].to_numpy(
                dtype=np.float64
            ),
            "reported_liheap": df["opm_reported_liheap"].to_numpy(
                dtype=np.float64
            ),
            "fedtax_bc": df["opm_fedtax_bc"].to_numpy(dtype=np.float64),
            "eitc": df["opm_eitc"].to_numpy(dtype=np.float64),
            "actc": df["opm_actc"].to_numpy(dtype=np.float64),
            "other_credits": df["opm_other_credits"].to_numpy(
                dtype=np.float64
            ),
            "sttax": df["opm_sttax"].to_numpy(dtype=np.float64),
            "fica": df["opm_fica"].to_numpy(dtype=np.float64),
            "moop": df["opm_moop"].to_numpy(dtype=np.float64),
            "hin": df["opm_unit_hin"].to_numpy(dtype=np.float64),
            "hib": df["opm_unit_hib"].to_numpy(dtype=np.float64),
            "prem": df["opm_unit_prem"].to_numpy(dtype=np.float64),
            "nonprem_moop": df["opm_unit_nonprem_moop"].to_numpy(
                dtype=np.float64
            ),
            "three_param_eq": _betson_three_parameter_scale(adults, kids),
        }

    # Dynamic atomic unit aggregation for arbitrary partial pooling flags
    uid = _resolve_custom_unit_ids(df, spec)
    grp = df.groupby(uid, sort=False)
    nper = grp["P_SEQ"].transform("count").to_numpy(dtype=np.int64)
    is_kid, head_age = _custom_unit_head_inputs(
        df, uid, spec.pool_related_subfamilies
    )
    hage = (
        pd.Series(head_age, index=df.index)
        .groupby(uid)
        .transform("max")
        .to_numpy(dtype=np.int64)
    )
    kids = (
        pd.Series(is_kid, index=df.index)
        .groupby(uid)
        .transform("sum")
        .to_numpy(dtype=np.int64)
    )
    # Someone heads every unit, even one whose members are all minors.
    kids = np.minimum(kids, nper - 1)
    # Family codes don't relate the members of different families. When
    # pooling joins them into a whole SPM unit, use its own count and head.
    whole_spm = (
        (grp["opm_unit_id"].transform("nunique").to_numpy() > 1)
        & (grp["SPM_ID"].transform("nunique").to_numpy() == 1)
        & (nper == df["SPM_NUMPER"].to_numpy())
    )
    kids = np.where(whole_spm, df["SPM_NUMKIDS"].to_numpy(np.int64), kids)
    hage = np.where(whole_spm, df["SPM_HAGE"].to_numpy(np.int64), hage)
    adults = np.maximum(nper - kids, 1)
    fed_ac = grp["FEDTAX_AC"].transform("sum").to_numpy(dtype=np.float64)
    fed_bc = grp["FEDTAX_BC"].transform("sum").to_numpy(dtype=np.float64)
    eitc = grp["EIT_CRED"].transform("sum").to_numpy(dtype=np.float64)
    actc = grp["ACTC_CRD"].transform("sum").to_numpy(dtype=np.float64)
    hh_nper = (
        df.groupby("PH_SEQ")["P_SEQ"]
        .transform("count")
        .to_numpy(dtype=np.float64)
    )
    u_share = nper.astype(np.float64) / np.where(hh_nper > 0, hh_nper, 1.0)
    rep_snap = np.round(df["HFDVAL"].to_numpy(dtype=np.float64) * u_share)
    rep_liheap = np.round(df["HENGVAL"].to_numpy(dtype=np.float64) * u_share)
    return {
        "mode": mode,
        "unit_id": uid,
        "nper": nper,
        "kids": kids,
        "adults": adults,
        "hage": hage,
        "cash": grp["raw21_income"]
        .transform("sum")
        .to_numpy(dtype=np.float64),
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
        "moop": grp["person_moop_total"]
        .transform("sum")
        .to_numpy(dtype=np.float64),
        "hin": grp["hipm_person_hin"].transform("sum").to_numpy(),
        "hib": grp["hipm_person_hib"].transform("sum").to_numpy(),
        "prem": grp["hipm_person_prem"]
        .transform("sum")
        .to_numpy(dtype=np.float64),
        "nonprem_moop": grp["hipm_person_nonprem_moop"]
        .transform("sum")
        .to_numpy(dtype=np.float64),
        "three_param_eq": _betson_three_parameter_scale(adults, kids),
    }


def _context_for_spec(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, object]],
) -> Dict[str, object]:
    if ctx is None:
        return _unit_context(df, spec)
    mode = _unit_mode(spec)
    if "mode" not in ctx and mode != "household":
        # A hand-built context without a mode keeps its earlier meaning:
        # the frame's own units. Household specs always need a household
        # context.
        return ctx
    if ctx.get("mode") != mode:
        raise ValueError(
            f"Unit context mode {ctx.get('mode')!r} does not match "
            f"spec mode {mode!r}."
        )
    return ctx


def _align_and_sum_overlay(
    df: pd.DataFrame,
    overlay: pd.DataFrame,
    unit_id: pd.Series,
    columns: Sequence[str],
) -> Dict[str, np.ndarray]:
    """Align a person overlay and round unit totals to whole dollars."""
    keys = ["PH_SEQ", "P_SEQ"]
    used = [col for col in columns if col in overlay]
    if set(keys).issubset(overlay.columns):
        overlay = df[keys].merge(
            overlay, on=keys, how="inner", validate="one_to_one"
        )
    missing = len(df) - len(overlay)
    if missing:
        problem = "missing" if missing > 0 else "extra"
        raise ValueError(
            f"Overlay for {', '.join(used or keys)} has {len(overlay)} rows "
            f"for {len(df)} people ({abs(missing)} {problem})."
        )
    # The browser pools the whole-dollar source SPM amounts in households.
    source_id = unit_id
    is_household = df.attrs.get("povcalc_unit") == "household"
    if is_household:
        source_id = df[SOURCE_SPM_ID]
        first_in_spm = ~source_id.duplicated()

    out: Dict[str, np.ndarray] = {}
    for col in used:
        vals = pd.to_numeric(overlay[col], errors="coerce").to_numpy(
            dtype=np.float64, na_value=np.nan
        )
        invalid = (~np.isfinite(vals)).sum()
        if invalid:
            raise ValueError(
                f"Overlay column {col} has missing or non-finite values "
                f"for {invalid} of {len(df)} people."
            )
        # A float sum can put an exact half dollar on the wrong side of
        # the tie. Add whole cents for taxes, preserving finer inputs.
        scale = 1
        if col in TAX_OVERLAY_COLUMNS:
            cents = np.rint(vals * 100)
            if np.array_equal(cents / 100, vals):
                vals = cents.astype(np.int64)
                scale = 100
        totals = (
            pd.Series(vals, index=df.index).groupby(source_id).transform("sum")
        )
        rounded = np.round(totals / scale)
        if is_household:
            rounded = rounded.where(first_in_spm, 0.0)
            rounded = rounded.groupby(unit_id).transform("sum")
        out[col] = rounded.to_numpy(dtype=np.float64)
    return out


def _check_resource_options(spec: PovertyMeasure) -> None:
    if (
        spec.requires_cohabiting_unit_columns
        and not spec.uses_spm_unit_columns
    ):
        if spec.deduct_work_and_childcare or spec.deduct_child_support_paid:
            raise ValueError(
                "Work/childcare expenses and child support paid are published only "
                "at the full cohabiting-unit level in CPS ASEC; enable "
                "pool_cohabiting_partners, pool_foster_children, and "
                "pool_unrelated_children_under_15."
            )
        raise ValueError(
            "Census ASEC valuation of reported in-kind receipt is published only "
            "at the full cohabiting-unit level; enable all cohabiting pooling flags "
            "or switch transfer_source='reported_dollars_only'."
        )
    if spec.transfer_source not in (
        "reported_receipt",
        "reported_dollars_only",
        "policyengine",
    ):
        raise ValueError(
            f"Unknown transfer_source {spec.transfer_source!r}; expected "
            "'reported_receipt', 'reported_dollars_only', or 'policyengine'."
        )
    if spec.uses_any_tax and spec.tax_model not in (
        "census_tax_model",
        "taxsim",
        "policyengine",
    ):
        raise ValueError(
            f"Unknown tax_model {spec.tax_model!r}; expected "
            "'census_tax_model', 'taxsim', or 'policyengine'."
        )


def _supported_years() -> tuple[int, ...]:
    """Intersect the same threshold tables as the browser's supportedAnchorYears."""
    tables = (
        load_opm_threshold_matrices(),
        load_fpl_guidelines(),
        load_spm_base_thresholds(),
    )
    string_tables = (
        load_ce_components()["years"],
        load_hipm_benchmarks()["years"],
        load_pe_parameters()["derived"]["ak_hi_ratio_4p"],
    )
    return tuple(
        year
        for year in REFERENCE_YEARS
        if all(table.get(year) is not None for table in tables)
        and all(table.get(str(year)) is not None for table in string_tables)
    )


def _check_threshold_options(
    spec: PovertyMeasure, reference_year: int
) -> tuple[float, float, Optional[Dict[object, float]]]:
    """Validate threshold inputs and return the multiplier, inflation factor and CE ratios."""
    multiplier = _validate_threshold_multiplier(spec.threshold_multiplier)
    if spec.threshold_structure not in (
        "orshansky_food_multiplier",
        "administrative_guideline",
        "component_basket",
    ):
        raise ValueError(
            f"Unknown threshold_structure {spec.threshold_structure!r}."
        )
    if spec.geographic_adjustment not in (
        "none",
        "acs_rent_index",
        "alaska_hawaii",
    ):
        raise ValueError(
            f"Unknown geographic_adjustment {spec.geographic_adjustment!r}."
        )

    years = _supported_years()
    anchor = spec.anchor_year
    base_year = reference_year if anchor is None else anchor
    for kind, year in (("reference", reference_year), ("anchor", base_year)):
        if year not in years:
            raise ValueError(
                f"Unsupported {kind} year {year}. "
                f"povcalc covers {', '.join(map(str, years)) or 'no years'}."
            )
    factor = (
        1.0
        if anchor is None
        else inflation_factor(spec.inflation_index, anchor, reference_year)
    )
    return multiplier, factor, ce_choice_ratios(base_year, spec)


def check_spec(spec: PovertyMeasure, reference_year: int) -> None:
    """Refuse unsupported specs before evaluating data or generating code."""
    _check_resource_options(spec)
    _check_threshold_options(spec, reference_year)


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
    if overlays is None:
        overlays = load_cached_overlays(int(df["reference_year"].iloc[0]))
    ov_df = overlays.get("tax")
    if ov_df is None:
        ov_df = overlays.get(f"{spec.tax_model}_tax")
    if ov_df is None:
        ov_df = overlays.get(spec.tax_model)
    if ov_df is None:
        raise ValueError(
            f"tax_model={spec.tax_model!r} is not bundled in CPS ASEC public-use files. "
            f"Pass overlays={{'tax': df_tax}} (or overlays={{{spec.tax_model!r}: df_tax}}) "
            f"with person-level columns {TAX_OVERLAY_COLUMNS}, or use tax_model='census_tax_model'."
        )
    aligned = _align_and_sum_overlay(
        df, ov_df, ctx["unit_id"], TAX_OVERLAY_COLUMNS
    )
    zeros = np.zeros(len(df), dtype=np.float64)
    return {k: aligned.get(k, zeros) for k in TAX_OVERLAY_COLUMNS}


def _validate_transfer_overlay(overlay: pd.DataFrame) -> None:
    unsupported = [
        col for col in UNSUPPORTED_TRANSFER_OVERLAY_COLUMNS if col in overlay
    ]
    if unsupported:
        raise ValueError(
            "PolicyEngine transfer overlay has unsupported columns "
            + ", ".join(unsupported)
            + ". Remove them to use the reported amounts."
        )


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
        year = df["reference_year"].iat[0]
        housing = "SPM_CAPHOUSESUB"
        if _corrected_resources(spec, year):
            require_corrected_spm(df, year)
            housing = "corrected_housing_subsidy"
        inkind = {
            "snap": df["SPM_SNAPSUB"].to_numpy(dtype=np.float64),
            "housing": df[housing].to_numpy(dtype=np.float64),
            "school_lunch": df["SPM_SCHLUNCH"].to_numpy(dtype=np.float64),
            "liheap": df["SPM_ENGVAL"].to_numpy(dtype=np.float64),
            "wic": df["SPM_WICVAL"].to_numpy(dtype=np.float64),
            "broadband": df["SPM_BBSUBVAL"].to_numpy(dtype=np.float64),
        }
        return reported_cash, inkind

    if overlays is None:
        overlays = load_cached_overlays(int(df["reference_year"].iloc[0]))
    ov_df = overlays.get("transfer")
    if ov_df is None:
        ov_df = overlays.get("policyengine_transfer")
    if ov_df is None:
        ov_df = overlays.get("policyengine")
    if ov_df is None:
        raise ValueError(
            "transfer_source='policyengine' is not bundled in CPS ASEC public-use files. "
            "Pass overlays={'transfer': df_transfers} (or overlays={'policyengine': df_transfers}) "
            f"with columns {TRANSFER_OVERLAY_COLUMNS}, or use "
            "transfer_source='reported_receipt' / 'reported_dollars_only'."
        )
    _validate_transfer_overlay(ov_df)
    aligned = _align_and_sum_overlay(
        df, ov_df, ctx["unit_id"], TRANSFER_OVERLAY_COLUMNS
    )
    cash_out = {
        k: aligned.get(k, reported) for k, reported in reported_cash.items()
    }
    inkind_out = {
        k: aligned.get(k, zeros)
        for k in (
            "snap",
            "housing",
            "school_lunch",
            "liheap",
            "wic",
            "broadband",
        )
    }
    return cash_out, inkind_out


def _scaled_health(amount, spec, year):
    """Move rounded need and gross benefits together, to the nearest dollar."""
    amount = np.round(amount)
    base = spec.anchor_year
    if base is None or base == year:
        return amount
    prices = load_hipm_benchmarks()["years"]
    ratio = (
        prices[str(base)]["aca_silver_40_monthly"]
        / prices[str(year)]["aca_silver_40_monthly"]
    )
    scale = ratio * inflation_factor(spec.inflation_index, base, year)
    return np.round(amount * scale)


def compute_resources(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, object]] = None,
    overlays: Optional[Mapping[str, pd.DataFrame]] = None,
) -> np.ndarray:
    """Compute unit-level resources for every person under ``spec``."""
    _check_resource_options(spec)
    df = _frame_for_spec(df, spec)
    ctx = _context_for_spec(df, spec, ctx)

    cash_vecs, inkind_vecs = _resolve_transfer_vectors(df, spec, ctx, overlays)
    tax_vecs = _resolve_tax_vectors(df, spec, ctx, overlays)

    total = ctx["cash"].copy()
    year = df["reference_year"].iat[0]
    if _corrected_resources(spec, year):
        total += df["corrected_other_resources"].to_numpy()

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
        housing = inkind_vecs["housing"]
        if _adjusts_housing_subsidy(spec, year) and not (
            spec.transfer_source == "reported_receipt"
            and _exact_corrected(replace(spec, anchor_year=None), year)
        ):
            housing = _recap_housing_subsidy(df, spec, ctx, inkind_vecs)
        total += housing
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
            total -= df["SPM_WKXPNS"].to_numpy(dtype=np.float64) + df[
                "SPM_CHILDCAREXPNS"
            ].to_numpy(dtype=np.float64)
    if spec.deduct_child_support_paid:
        total -= df["SPM_CHILDSUPPD"].to_numpy(dtype=np.float64)

    # A base year leaves premiums and other costs in the year's own dollars.
    if spec.include_health_insurance_benefit:
        total += (
            _scaled_health(ctx["hib"], spec, year)
            - np.round(ctx["prem"])
            - np.round(ctx["nonprem_moop"])
        )

    return total


def _apply_geo_factor(
    df: pd.DataFrame, geographic_adjustment: str, base_year: int
) -> np.ndarray:
    """Return the geographic factor; AK/HI ratios come from ``base_year``."""
    if geographic_adjustment == "none":
        return np.ones(len(df), dtype=np.float64)
    if geographic_adjustment == "acs_rent_index":
        return df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
    fips = df["GESTFIPS"].to_numpy(dtype=np.int64)
    return alaska_hawaii_factors(fips, base_year)


def _equivalence_scale_for_unit(
    ctx: Dict[str, object], spec: PovertyMeasure
) -> np.ndarray:
    scale = spec.effective_equivalence_scale
    if scale == "three_parameter":
        return ctx["three_param_eq"]
    if scale == "nas_two_parameter":
        return _nas_two_parameter_scale(
            ctx["adults"],
            ctx["kids"],
            spec.nas_child_weight,
            spec.nas_economy_scale,
        )
    if scale == "linear_per_person":
        return linear_per_person_scale(ctx["nper"])
    return ctx["three_param_eq"]


def _component_basket_2a2c(
    year: int, spec: PovertyMeasure
) -> Dict[str, object]:
    """Assemble CE components for a unit of two adults and two children."""
    ce_all = load_ce_components()
    ce_yr = ce_all["years"][str(year)]
    p = ce_yr["pooled"]
    bt = ce_yr["by_tenure"]

    share = float(spec.ce_reference_share)
    mult = float(spec.other_needs_multiplier)
    inc_ik = bool(spec.ce_include_inkind)

    food_4p = share * (p["food"] + ((p["nslp"] + p["wic"]) if inc_ik else 0.0))
    clothing_4p = share * p["clothing"]
    telephone_4p = share * p["telephone"]
    internet_4p = (
        share * (p["internet"] + (p["broadband"] if inc_ik else 0.0))
        if spec.ce_include_internet
        else 0.0
    )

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

    core_pooled = (
        food_4p + clothing_4p + telephone_4p + internet_4p + housing_pooled_4p
    )
    other_4p = (mult - 1.0) * core_pooled
    non_food_non_housing_4p = (
        clothing_4p + telephone_4p + internet_4p + other_4p
    )
    non_housing_4p = food_4p + non_food_non_housing_4p

    total_by_tenure = {
        t_code: non_housing_4p + housing_by_tenure[t_code]
        for t_code in (1, 2, 3)
    }
    housing_share_by_tenure = {
        t_code: (
            np.floor(
                housing_by_tenure[t_code] / total_by_tenure[t_code] * 1000
                + 0.5
            )
            / 1000
            if total_by_tenure[t_code] > 0.0
            else 0.0
        )
        for t_code in (1, 2, 3)
    }
    housing_by_tenure = {
        code: total_by_tenure[code] * share
        for code, share in housing_share_by_tenure.items()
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


def ce_choice_ratios(
    year: int, spec: PovertyMeasure
) -> Optional[Dict[object, float]]:
    """Return the CE choice ratios for threshold ``year``, or None at BLS's choices.

    The dict maps tenure codes 1-3 and ``"pooled"`` to the ratio that scales
    the measure's base threshold. It raises ``ValueError`` when the year or
    cell has none.
    """
    if not spec.uses_ce_choices:
        return None
    return lookup_ce_choice_ratios(
        year, spec.ce_choice_key, spec.housing_tenure_split
    )


def _ce_choice_scaled(
    value: float,
    ratios: Optional[Dict[object, float]],
    t_code: int,
    tenure_split: bool,
) -> float:
    """Scale a 2A2C base by its tenure's CE ratio, or the pooled one unsplit."""
    if ratios is None:
        return value
    return value * ratios[t_code if tenure_split else "pooled"]


def _is_default_bls_ce_basket(spec: PovertyMeasure) -> bool:
    return (
        spec.ce_include_internet
        and spec.ce_include_inkind
        and abs(float(spec.ce_reference_share) - CE_REFERENCE_SHARE) < 1e-9
        and abs(float(spec.other_needs_multiplier) - CE_OTHER_NEEDS_MULTIPLIER)
        < 1e-9
    )


def _corrected_basket(spec):
    return spec.threshold_structure == "component_basket" and (
        spec.harmonize_ce_methodology or not _is_default_bls_ce_basket(spec)
    )


def _corrected_resources(spec, year):
    return (
        year in CORRECTED_SPM_EXTRACTS
        and spec.transfer_source == "reported_receipt"
        and spec.uses_spm_unit_columns
        and _corrected_basket(spec)
    )


def _exact_corrected(spec, year):
    """Can we use Census's threshold directly? Omitted items cost $0 in 2018."""
    if not (
        _corrected_basket(spec)
        and spec.is_full_cohabiting_unit
        and not spec.uses_ce_choices
        and spec.anchor_year in (None, year)
        and spec.housing_tenure_split
        and spec.geographic_adjustment == "acs_rent_index"
        # The basket has no 48-cell matrix, so that choice gives Betson's scale.
        and spec.effective_equivalence_scale
        in ("three_parameter", "orshansky_48cell")
        and abs(spec.ce_reference_share - CE_REFERENCE_SHARE) < 1e-9
        and abs(spec.other_needs_multiplier - CE_OTHER_NEEDS_MULTIPLIER) < 1e-9
    ):
        return False
    omitted = set()
    if not spec.ce_include_inkind:
        omitted.update(
            ("nslp", "wic", "liheap", "rental_assistance", "broadband")
        )
    if not spec.ce_include_internet:
        omitted.update(("internet", "broadband"))
    row = load_ce_components()["years"][str(year)]
    return all(
        basket.get(key, 0) == 0
        for basket in (row["pooled"], *row["by_tenure"].values())
        for key in omitted
    )


def _adjusts_housing_subsidy(
    spec: PovertyMeasure, reference_year: int
) -> bool:
    """A base year, health need or cutoff multiple leaves the cap alone."""
    return (
        reference_year in REFERENCE_YEARS
        and spec.threshold_structure == "component_basket"
        and spec.include_housing_subsidies
        and spec.transfer_source != "reported_dollars_only"
        and (
            not spec.is_full_cohabiting_unit
            or spec.harmonize_ce_methodology
            or not _is_default_bls_ce_basket(spec)
            or spec.uses_ce_choices
            or not spec.housing_tenure_split
            or spec.geographic_adjustment != "acs_rent_index"
            or spec.effective_equivalence_scale
            in ("nas_two_parameter", "linear_per_person")
        )
    )


def _recap_housing_subsidy(df, spec, ctx, transfers):
    """Estimate the loss at the new cap, bounded by the fall in housing need.

    The public file does not tell us how much a higher cap would release. The
    cap follows the reference year's own basket even with a base year.
    """
    benefit = transfers["housing"]
    if not np.any(benefit > 0):
        return benefit
    year = df["reference_year"].iat[0]
    try:
        ratios = ce_choice_ratios(year, spec)
    except ValueError:
        # A measure with a base in another year can show a year without CE
        # choice ratios of its own. Keep the subsidies Census capped.
        if spec.anchor_year in (None, year):
            raise
        return benefit
    comp = _component_basket_2a2c(year, spec)
    shares = census_geoadj_housing_shares(year)
    custom = _corrected_basket(spec)
    corrected = _corrected_resources(spec, year)
    amounts = {}
    for code, key in TENURE_CODE_TO_KEY.items():
        if custom:
            amount = comp["housing_by_tenure"][code]
        else:
            # A rescaled published cutoff retains the unit's geographic
            # factor and housing share, even with a pooled national base.
            amount = _published_ce_base(year, spec, code) * shares[key]
        amounts[code] = _ce_choice_scaled(
            amount, ratios, code, spec.housing_tenure_split
        )

    tenure = df["SPM_TENMORTSTATUS"]
    geo = (
        recover_acs_rent_index(df["SPM_GEOADJ"], tenure, year)
        if spec.geographic_adjustment == "acs_rent_index"
        else _apply_geo_factor(df, spec.geographic_adjustment, year)
    )
    selected = tenure.map(amounts).to_numpy() * (
        _equivalence_scale_for_unit(ctx, spec) * geo
    )
    if spec.is_household_unit:
        # All three inputs have been summed once per source SPM unit.
        need = (
            "_household_corrected_need"
            if corrected
            else "_household_housing_need"
        )
        original = df[need].to_numpy()
        payment = df["_household_payment"].to_numpy()
    else:
        # A legal family carries the subsidy of its source SPM unit. Use
        # that unit's published scale and payment inputs for the old cap.
        original, payment = census_housing_inputs(df, corrected=corrected)

    fall = np.maximum(original - selected, 0)
    excess = np.maximum(benefit + payment - selected, 0)
    loss = np.minimum(np.maximum(benefit, 0), np.minimum(fall, excess))
    return benefit - loss


def _published_ce_base(year, spec, code):
    if spec.housing_tenure_split:
        return load_spm_base_thresholds()[year][code]
    return load_spm_all_tenure_bases()[year]


def _round_half_up(values: np.ndarray) -> np.ndarray:
    """Round threshold dollars as JavaScript's Math.round does."""
    lower = np.floor(values)
    return lower + (values - lower >= 0.5)


def poverty_line(
    base: np.ndarray,
    with_need: Optional[np.ndarray],
    multiplier: float,
    multiple: float = 1.0,
) -> np.ndarray:
    """Return the line at ``multiple`` times the poverty threshold.

    ``base`` is the threshold before any health insurance need and
    ``with_need`` the threshold including it, or None for a measure without
    one. Both the threshold multiplier and ``multiple`` scale only ``base``:
    a family needs one policy whatever the line, so the full need is added
    at every multiple (Census SEHSD-WP2025-14, pp. 9-10). Rounding to a
    millionth of a dollar drops the floating-point error that would put
    someone exactly on the line below it. povEngine.js does the same.
    """
    if with_need is None:
        return multiple * (base * multiplier)
    if multiple * multiplier == 1.0:
        return with_need
    return np.round(multiple * (base * multiplier) + (with_need - base), 6)


def poverty_gap(
    resources: np.ndarray,
    base: np.ndarray,
    with_need: Optional[np.ndarray],
    multiplier: float,
) -> np.ndarray:
    """Return each unit's gap as a share of its scaled non-health threshold.

    Census publishes no HIPM poverty gap, so this is povcalc's choice. With a
    health need, dividing by the non-health threshold makes a gap over 50%
    mean deep poverty, as it does for every other measure.
    """
    line = poverty_line(base, with_need, multiplier)
    scale = base * multiplier
    share = np.where(
        scale > 0.0,
        np.clip(
            (line - np.maximum(resources, 0.0))
            / np.where(scale > 0.0, scale, 1.0),
            0.0,
            1.0,
        ),
        0.0 if with_need is None else 1.0,
    )
    return np.where(resources < line, share, 0.0)


def compute_thresholds(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, object]] = None,
) -> Tuple[np.ndarray, Dict[str, object]]:
    """Compute modular unit-level thresholds and provenance metadata."""
    base, with_need, multiplier, meta = _threshold_parts(df, spec, ctx)
    return poverty_line(base, with_need, multiplier), meta


def _threshold_parts(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, object]] = None,
) -> Tuple[np.ndarray, Optional[np.ndarray], float, Dict[str, object]]:
    """Return ``poverty_line``'s base, with_need and multiplier, and metadata."""
    ref_year = df["reference_year"].iat[0]
    multiplier, factor, ce_ratios = _check_threshold_options(spec, ref_year)
    df = _frame_for_spec(df, spec)
    ctx = _context_for_spec(df, spec, ctx)
    meta: Dict[str, object] = {}
    anc_yr = spec.anchor_year
    if anc_yr is not None:
        meta["anchor_year"] = anc_yr
        meta["inflation_index"] = spec.inflation_index
        meta["inflation_factor"] = round(factor, 6)
    # A base year equal to the reference year inflates nothing.
    if anc_yr == ref_year:
        anc_yr = None
    # The base threshold, and the AK/HI ratio applied to a non-HHS one,
    # come from the anchor year when anchored, otherwise the reference year.
    base_yr = ref_year if anc_yr is None else anc_yr
    scale = spec.effective_equivalence_scale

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
            base = _round_half_up(anc_base * factor)
        if spec.geographic_adjustment != "none":
            adjusted = base * _apply_geo_factor(
                df, spec.geographic_adjustment, base_yr
            )
            base = (
                np.round(adjusted)
                if anc_yr is None
                else _round_half_up(adjusted)
            )

    elif spec.threshold_structure == "administrative_guideline":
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
        if anc_yr is not None:
            base = _round_half_up(base * factor)

    else:  # component_basket
        comp = _component_basket_2a2c(base_yr, spec)
        if ce_ratios is not None:
            meta["ce_choices"] = spec.ce_choice_key
            meta["ce_choice_ratios"] = {
                str(k): v for k, v in ce_ratios.items()
            }
        tenure = df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64)

        def _custom_basket_geo(
            housing_share_map: Dict[int, float],
        ) -> np.ndarray:
            if spec.geographic_adjustment in ("none", "alaska_hawaii"):
                return _apply_geo_factor(
                    df, spec.geographic_adjustment, base_yr
                )
            mgi = recover_acs_rent_index(
                df["SPM_GEOADJ"].to_numpy(dtype=np.float64), tenure, ref_year
            )
            sh = np.empty(len(df), dtype=np.float64)
            for tc in (1, 2, 3):
                sh[tenure == tc] = float(housing_share_map[tc])
            return sh * mgi + (1.0 - sh)

        use_harmonized = _corrected_basket(spec)
        exact_census_ce = (
            not use_harmonized
            and ce_ratios is None
            and spec.uses_spm_unit_columns
            and spec.geographic_adjustment == "acs_rent_index"
            and spec.housing_tenure_split
            and scale == "three_parameter"
            and anc_yr is None
        )
        exact_corrected = _exact_corrected(spec, ref_year)
        if exact_corrected and ref_year in CORRECTED_SPM_EXTRACTS:
            require_corrected_spm(df, ref_year)
            base = df["corrected_spm_threshold"].to_numpy(dtype=np.float64)
        elif exact_census_ce or exact_corrected:
            base = df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64)
        elif use_harmonized:
            # The component totals already apply the selected share. Use
            # them directly to avoid counting it twice or mixing the original
            # 2019 Census bases with BLS's revised 2019 components.
            ref_base = np.empty(len(df), dtype=np.float64)
            for t_code in (1, 2, 3):
                ref_base[tenure == t_code] = _ce_choice_scaled(
                    comp["total_by_tenure"][t_code],
                    ce_ratios,
                    t_code,
                    spec.housing_tenure_split,
                )
            eq = _equivalence_scale_for_unit(ctx, spec)
            geo = _custom_basket_geo(comp["housing_share_by_tenure"])
            base = np.round(ref_base * factor * eq * geo)
        else:
            bases = load_spm_base_thresholds()
            ref_base = np.empty(len(df), dtype=np.float64)
            for t_code in (1, 2, 3):
                val = _published_ce_base(base_yr, spec, t_code)
                ref_base[tenure == t_code] = _ce_choice_scaled(
                    val, ce_ratios, t_code, spec.housing_tenure_split
                )
            ref_base = ref_base * factor

            if spec.uses_spm_unit_columns and spec.geographic_adjustment in (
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
                if scale != "three_parameter":
                    alt_eq = _equivalence_scale_for_unit(ctx, spec)
                    spm_eq = df["SPM_EQUIVSCALE"].to_numpy(dtype=np.float64)
                    t = t * (alt_eq / np.where(spm_eq > 0, spm_eq, 1.0))
                base = np.round(t)
            else:
                eq = _equivalence_scale_for_unit(ctx, spec)
                geo = _apply_geo_factor(
                    df, spec.geographic_adjustment, base_yr
                )
                base = np.round(ref_base * eq * geo)

    # --- Optional orthogonal Health Insurance Need (HIPM) ---
    with_need = None
    if spec.include_health_insurance_need:
        with_need = np.round(base + _scaled_health(ctx["hin"], spec, ref_year))

    return base, with_need, multiplier, meta


def summarize_poverty_flags(
    df: pd.DataFrame,
    poor_flag: np.ndarray,
    universe_mask: Optional[np.ndarray] = None,
    health_need: bool = False,
) -> Dict[str, float]:
    """Return weighted poverty rates (%) overall, by age, tenure, and insurance.

    The coverage question skips infants born after the reference year, so
    their COV is 0. Census's P60 reports count them as not insured under the
    official measure and the SPM (P60-287, Table B-4, whose official column
    adds unrelated children under 15 to the universe used here). Its HIPM tables leave them out of both insurance
    groups (SEHSD-WP2025-14, p. 15), as this does with ``health_need``.
    """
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
    if health_need:
        uninsured &= df["COV"].to_numpy(dtype=np.int64)[mask] != 0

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
    check_spec(spec, df["reference_year"].iat[0])
    df = _frame_for_spec(df, spec)
    mask = (
        (df["POV_UNIV"] == 1).to_numpy()
        if spec.exclude_unrelated_children_under_15
        else np.ones(len(df), dtype=bool)
    )
    ctx = _unit_context(df, spec)
    resources = compute_resources(df, spec, ctx=ctx, overlays=overlays)
    base, with_need, multiplier, meta = _threshold_parts(df, spec, ctx=ctx)

    def below(multiple: float) -> np.ndarray:
        return resources < poverty_line(base, with_need, multiplier, multiple)

    poor = below(1.0).astype(np.int64)
    stats = summarize_poverty_flags(
        df, poor, mask, spec.include_health_insurance_need
    )
    w_m = df["weight"].to_numpy(dtype=np.float64)[mask]
    deep_50 = below(0.5)[mask].astype(np.float64)
    near_200 = below(2.0)[mask].astype(np.float64)
    gap_norm = poverty_gap(resources, base, with_need, multiplier)[mask]
    stats["deep_50_pct"] = round(_weighted_rate(deep_50, w_m), 4)
    stats["near_200_pct"] = round(_weighted_rate(near_200, w_m), 4)
    stats["fgt1_pct"] = round(_weighted_rate(gap_norm, w_m), 4)
    return {
        "name": spec.name,
        "label": spec.label,
        "reference_year": int(df["reference_year"].iloc[0]),
        "threshold_structure": spec.threshold_structure,
        "tax_model": spec.tax_model,
        "transfer_source": spec.transfer_source,
        "threshold_multiplier": spec.threshold_multiplier,
        **meta,
        **stats,
    }


def evaluate_inflation_index_sweep(
    df: pd.DataFrame,
    preset: str | PovertyMeasure = "opm",
    anchor_year: int = 2021,
    index_names: Optional[Sequence[str]] = None,
) -> List[Dict[str, object]]:
    """Evaluate a preset or specification across the selected indices."""
    if isinstance(preset, PovertyMeasure):
        base, label = preset, preset.label
    else:
        base, label = PovertyMeasure.from_preset(preset), preset.upper()
    df = _frame_for_spec(df, base)
    indices = load_inflation_indices()
    selected = list(index_names) if index_names is not None else list(indices)
    rows = []
    for idx_name in selected:
        info = indices[idx_name]
        spec = replace(
            base,
            name=f"{base.name}_{idx_name}_from_{anchor_year}",
            label=f"{label} ({anchor_year} base) uprated by {info['label']}",
            anchor_year=anchor_year,
            inflation_index=idx_name,
        )
        res = evaluate_measure(df, spec)
        res["official_id"] = info["official_id"]
        res["category"] = info["category"]
        rows.append(res)
    return rows
