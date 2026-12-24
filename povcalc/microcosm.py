"""Microcosm US calculated microdata loader and evaluator for povcalc.

Microcosm fuses CPS ASEC, IRS PUF, ACS, SIPP, and SCF with calibrated
administrative take-up draws. Because PUF replicates do not carry survey-reported
Census transfers or Census Tax Model liabilities, all taxes and transfers in
Microcosm bundles are calculated via PolicyEngine US.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np

from .engine import (
    _ce_choice_scaled,
    _is_default_bls_ce_basket,
    _pooled_base,
    _round_half_up,
    ce_choice_ratios,
    poverty_gap,
    poverty_line,
)
from .reference import (
    alaska_hawaii_factors,
    inflation_factor,
    linear_per_person_scale,
    load_ce_components,
    load_fpl_guidelines,
    load_hipm_benchmarks,
    load_spm_base_thresholds,
    lookup_opm_thresholds,
    recover_acs_rent_index,
)
from .spec import PovertyMeasure, _validate_threshold_multiplier

MICROCOSM_YEARS = (2024, 2025)
MICROCOSM_RELEASE = "microcosm-us-2024-national"
MICROCOSM_BUILD = "populace-us-2024-spm-20260915"

_TENURE_CODE_TO_KEY = {
    1: "owner_with_mortgage",
    2: "owner_without_mortgage",
    3: "renter",
}


def _default_bundle_paths(year: int) -> list[Path]:
    repo_data = Path(__file__).resolve().parents[1] / "web/public/data"
    cache_dir = Path.home() / ".cache/povcalc/microcosm"
    return [
        cache_dir / f"units_microcosm_{year}.json.gz",
        repo_data / f"units_microcosm_{year}.json.gz",
    ]


def load_microcosm_bundle(
    reference_year: int,
    bundle_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Load a precomputed Microcosm US unit bundle for ``reference_year``."""
    if bundle_path is not None:
        path = Path(bundle_path)
    else:
        candidates = _default_bundle_paths(reference_year)
        path = next((p for p in candidates if p.exists()), candidates[0])
    if not path.exists():
        raise FileNotFoundError(
            f"Microcosm bundle for {reference_year} not found at {path}. "
            "Run scripts/build_microcosm_bundles.py to generate it."
        )
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        data = json.load(fh)
    if "reference_year" not in data and "year" in data:
        data["reference_year"] = int(data["year"])
    return data


def _betson_three_param(adults: np.ndarray, kids: np.ndarray) -> np.ndarray:
    a = np.where((adults == 0) & (kids > 0), 1.0, np.maximum(adults, 0.0))
    k = np.maximum(kids, 0.0)
    ref = 3.0**0.7
    return np.where(
        (a == 1) & (k == 0),
        1.0 / ref,
        np.where(
            (a == 2) & (k == 0),
            1.41 / ref,
            np.where(
                (a == 1) & (k >= 1),
                ((1.0 + 0.8 + 0.5 * (k - 1.0)) ** 0.7) / ref,
                ((a + 0.5 * k) ** 0.7) / ref,
            ),
        ),
    )


def microcosm_uses_cohabiting_unit(spec: PovertyMeasure) -> bool:
    """Whether Microcosm evaluates ``spec`` on the cohabiting (SPM) unit.

    The browser's evaluateBundle makes the same choice for a Microcosm
    bundle: pooling cohabiting partners, foster children or unrelated
    children under 15, any in-kind benefit, or a work and childcare or
    child support deduction selects the cohabiting unit (#25).
    """
    return bool(
        spec.pool_cohabiting_partners
        or spec.pool_foster_children
        or spec.pool_unrelated_children_under_15
        or spec.uses_any_inkind_transfer
        or spec.deduct_work_and_childcare
        or spec.deduct_child_support_paid
    )


def evaluate_microcosm_measure(
    reference_year: int,
    spec: PovertyMeasure,
    bundle: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate any ``PovertyMeasure`` spec on a Microcosm US unit bundle.

    Always uses PolicyEngine US calculated taxes & transfers (with Microcosm's
    calibrated administrative take-up) because survey-reported values do not
    exist on PUF replicates.

    Microcosm approximates partial pooling with the full cohabiting unit, as
    the browser does. In-kind benefits, work and childcare expenses, and
    child support paid also select the cohabiting unit.
    """
    mult = _validate_threshold_multiplier(spec.threshold_multiplier)
    if spec.is_household_unit:
        raise ValueError("Household units are not built for Microcosm US yet.")
    b = bundle if bundle is not None else load_microcosm_bundle(reference_year)
    yr = int(b.get("reference_year", b.get("year", reference_year)))
    yr_str = str(yr)

    if not spec.pool_related_subfamilies:
        raise ValueError(
            "Microcosm US does not separately track related subfamilies "
            "(A_FAMTYP == 3); set pool_related_subfamilies=True."
        )
    use_cohab = microcosm_uses_cohabiting_unit(spec)
    u = b["cohabiting"] if use_cohab else b["related"]

    w_all = np.asarray(u["w_all"], dtype=np.float64)
    w_child = np.asarray(u["w_child"], dtype=np.float64)
    w_work = np.asarray(u["w_work"], dtype=np.float64)
    w_old = np.asarray(u["w_old"], dtype=np.float64)
    w_ins = np.asarray(u["w_ins"], dtype=np.float64)
    w_unins = np.asarray(u["w_unins"], dtype=np.float64)
    if spec.include_health_insurance_need and "w_cov0" in u:
        # A CPS bundle's infants without a coverage answer, whom the HIPM
        # leaves out. See summarize_poverty_flags.
        w_unins = w_unins - np.asarray(u["w_cov0"], dtype=np.float64)
    w_white = np.asarray(
        u.get("w_white", np.zeros_like(w_all)), dtype=np.float64
    )
    w_black = np.asarray(
        u.get("w_black", np.zeros_like(w_all)), dtype=np.float64
    )
    w_hisp = np.asarray(
        u.get("w_hisp", np.zeros_like(w_all)), dtype=np.float64
    )
    w_asian = np.asarray(
        u.get("w_asian", np.zeros_like(w_all)), dtype=np.float64
    )
    w_other = np.asarray(
        u.get("w_other", np.zeros_like(w_all)), dtype=np.float64
    )
    ten = np.asarray(u["ten"], dtype=np.int64)
    fips = np.asarray(u["fips"], dtype=np.int64)
    nper = np.asarray(u["nper"], dtype=np.int64)
    kids = np.asarray(u["kids"], dtype=np.int64)
    adults = np.asarray(u["adults"], dtype=np.int64)
    hage = np.asarray(u["hage"], dtype=np.int64)
    geo = np.asarray(u["geo10k"], dtype=np.float64) / 10000.0

    # 1. Resources (PolicyEngine US calculated + calibrated take-up)
    res = np.asarray(u["cash"], dtype=np.float64).copy()
    if not spec.include_social_security:
        res -= np.asarray(u["ss"], dtype=np.float64)
    if not spec.include_ssi:
        res -= np.asarray(u["ssi"], dtype=np.float64)
    if not spec.include_tanf:
        res -= np.asarray(u["tanf"], dtype=np.float64)
    if not spec.include_unemployment_insurance:
        res -= np.asarray(u["ui"], dtype=np.float64)
    if not spec.include_workers_comp:
        res -= np.asarray(u["wc"], dtype=np.float64)
    if not spec.include_child_support_received:
        res -= np.asarray(u["csp_rec"], dtype=np.float64)

    if use_cohab:
        if spec.include_snap:
            res += np.asarray(u["snap"], dtype=np.float64)
        if spec.include_housing_subsidies:
            res += np.asarray(u["house"], dtype=np.float64)
        if spec.include_school_lunch:
            res += np.asarray(u["lunch"], dtype=np.float64)
        if spec.include_liheap:
            res += np.asarray(u["liheap"], dtype=np.float64)
        if spec.include_wic:
            res += np.asarray(u["wic"], dtype=np.float64)
        if spec.include_broadband_subsidies:
            res += np.asarray(u["bb"], dtype=np.float64)

    if spec.include_federal_income_tax:
        res -= np.asarray(u["fedtax_bc"], dtype=np.float64)
    if spec.include_eitc:
        res += np.asarray(u["eitc"], dtype=np.float64)
    if spec.include_refundable_ctc:
        res += np.asarray(u["actc"], dtype=np.float64)
    if spec.include_other_refundable_credits:
        res += np.asarray(u["oth_cred"], dtype=np.float64)
    if spec.include_state_income_tax:
        res -= np.asarray(u["sttax"], dtype=np.float64)
    if spec.include_payroll_tax:
        res -= np.asarray(u["fica"], dtype=np.float64)

    if use_cohab:
        if spec.deduct_work_and_childcare:
            res -= np.asarray(
                u["wkcc_cap"]
                if spec.cap_work_and_childcare
                else u["wkcc_uncap"],
                dtype=np.float64,
            )
        if spec.deduct_child_support_paid:
            res -= np.asarray(u["csp_paid"], dtype=np.float64)

    if spec.include_health_insurance_benefit:
        hib = np.asarray(u["hib"], dtype=np.float64)
        prem = np.asarray(u["prem"], dtype=np.float64)
        nonprem = np.asarray(u["nonprem"], dtype=np.float64)
        res += (hib - prem) - nonprem
    if spec.deduct_medical_oop:
        res -= np.asarray(u["moop"], dtype=np.float64)

    # 2. Thresholds
    anc_yr = spec.anchor_year
    target_yr = anc_yr if anc_yr is not None else yr
    target_yr_str = str(target_yr)
    inf_fac = (
        inflation_factor(spec.inflation_index, anc_yr, yr)
        if anc_yr is not None
        else 1.0
    )

    hipm_cfg = load_hipm_benchmarks()
    hipm_cur = hipm_cfg["years"][yr_str]
    hipm_target = hipm_cfg["years"][target_yr_str]
    ce_comp = load_ce_components()
    ce_bases = load_spm_base_thresholds()

    # Historical bundles predate the metadata and use fixed district shares.
    shares = b.get(
        "geoadj_housing_share", ce_comp["microcosm_geoadj_housing_share"]
    )
    mgi = recover_acs_rent_index(geo, ten, yr, factor_shares=shares)
    if spec.geographic_adjustment == "none":
        geo_mult = np.ones_like(geo)
    elif spec.geographic_adjustment == "acs_rent_index":
        geo_mult = geo
    else:
        # The AK/HI ratio comes from the year the threshold base uses.
        geo_mult = alaska_hawaii_factors(fips, target_yr)

    scale = spec.effective_equivalence_scale
    if scale == "three_parameter":
        eq = (
            np.asarray(u["eq10k"], dtype=np.float64) / 10000.0
            if use_cohab
            else _betson_three_param(adults, kids)
        )
    elif scale == "nas_two_parameter":
        ad = np.where((adults == 0) & (kids > 0), 1.0, np.maximum(adults, 0.0))
        nas_p = float(spec.nas_child_weight)
        nas_f = float(spec.nas_economy_scale)
        eq = ((ad + nas_p * kids) ** nas_f) / ((2.0 + 2.0 * nas_p) ** nas_f)
    elif scale == "linear_per_person":
        eq = linear_per_person_scale(nper)
    else:
        eq = (
            np.asarray(u["eq10k"], dtype=np.float64) / 10000.0
            if use_cohab
            else _betson_three_param(adults, kids)
        )

    use_harmonized = spec.harmonize_ce_methodology or (
        not _is_default_bls_ce_basket(spec)
    )
    ce_ratios = (
        ce_choice_ratios(target_yr, spec)
        if spec.threshold_structure == "component_basket"
        else None
    )
    is_exact_pe_spm = (
        spec.threshold_structure == "component_basket"
        and not use_harmonized
        and ce_ratios is None
        and use_cohab
        and spec.geographic_adjustment == "acs_rent_index"
        and spec.housing_tenure_split
        and scale == "three_parameter"
        and anc_yr is None
    )

    if spec.threshold_structure == "orshansky_food_multiplier":
        if (
            not use_cohab
            and anc_yr is None
            and spec.geographic_adjustment == "none"
        ):
            thresh = np.asarray(u["orsh_thresh"], dtype=np.float64)
        else:
            thresh = lookup_opm_thresholds(nper, kids, hage, target_yr)
            if anc_yr is not None:
                thresh = _round_half_up(thresh * inf_fac)
            if spec.geographic_adjustment != "none":
                adjusted = thresh * geo_mult
                thresh = (
                    np.round(adjusted)
                    if anc_yr in (None, yr)
                    else _round_half_up(adjusted)
                )
    elif spec.threshold_structure == "administrative_guideline":
        fpl = load_fpl_guidelines()[target_yr]
        c48 = fpl["contiguous_48_dc"]
        ak = fpl["alaska"]
        hi = fpl["hawaii"]
        base_1 = np.full(len(nper), float(c48["base_1"]))
        inc = np.full(len(nper), float(c48["increment"]))
        if spec.geographic_adjustment == "alaska_hawaii":
            base_1 = np.where(
                fips == 2,
                float(ak["base_1"]),
                np.where(fips == 15, float(hi["base_1"]), base_1),
            )
            inc = np.where(
                fips == 2,
                float(ak["increment"]),
                np.where(fips == 15, float(hi["increment"]), inc),
            )
        thresh = base_1 + inc * np.maximum(nper - 1, 0)
        if spec.geographic_adjustment == "acs_rent_index":
            thresh = thresh * geo_mult
        if anc_yr is not None and anc_yr != yr:
            thresh = _round_half_up(thresh * inf_fac)
    elif is_exact_pe_spm:
        thresh = np.asarray(u["ce_thresh"], dtype=np.float64)
    else:
        ce_yr = ce_comp["years"][target_yr_str]
        p = ce_yr["pooled"]
        bt = ce_yr["by_tenure"]
        share = float(spec.ce_reference_share)
        omult = float(spec.other_needs_multiplier)
        inc_ik = bool(spec.ce_include_inkind)

        food4p = share * (
            p["food"] + (p["nslp"] + p["wic"] if inc_ik else 0.0)
        )
        cloth4p = share * p["clothing"]
        tel4p = share * p["telephone"]
        net4p = (
            share * (p["internet"] + (p["broadband"] if inc_ik else 0.0))
            if spec.ce_include_internet
            else 0.0
        )

        h_pool = share * (
            p["shelter"]
            + p["utilities"]
            + (p["liheap"] + p["rental_assistance"] if inc_ik else 0.0)
        )
        h_by_ten = {}
        for tc, tk in _TENURE_CODE_TO_KEY.items():
            if spec.housing_tenure_split:
                h_by_ten[tc] = share * (
                    bt[tk]["shelter"]
                    + bt[tk]["utilities"]
                    + (
                        bt[tk]["liheap"] + bt[tk]["rental_assistance"]
                        if inc_ik
                        else 0.0
                    )
                )
            else:
                h_by_ten[tc] = h_pool

        core_pool = food4p + cloth4p + tel4p + net4p + h_pool
        other4p = (omult - 1.0) * core_pool
        non_food_non_h4p = cloth4p + tel4p + net4p + other4p
        non_housing4p = food4p + non_food_non_h4p
        total_by_ten = {tc: non_housing4p + h_by_ten[tc] for tc in (1, 2, 3)}
        h_share_by_ten = {
            tc: (
                h_by_ten[tc] / total_by_ten[tc]
                if total_by_ten[tc] > 0
                else 0.0
            )
            for tc in (1, 2, 3)
        }

        if use_harmonized:
            ref_base = np.empty(len(ten), dtype=np.float64)
            sh_arr = np.empty(len(ten), dtype=np.float64)
            for tc in (1, 2, 3):
                ref_base[ten == tc] = (
                    _ce_choice_scaled(
                        total_by_ten[tc],
                        ce_ratios,
                        tc,
                        spec.housing_tenure_split,
                    )
                    * inf_fac
                )
                sh_arr[ten == tc] = h_share_by_ten[tc]
            geo_h = (
                sh_arr * mgi + (1.0 - sh_arr)
                if spec.geographic_adjustment == "acs_rent_index"
                else geo_mult
            )
            thresh = np.round(ref_base * eq * geo_h)
        else:
            mix = ce_yr["tenure_mix"]
            base_c = ce_bases[yr]
            base_t = ce_bases[target_yr]
            asec_pool = _pooled_base(
                [
                    mix[_TENURE_CODE_TO_KEY[tc]] * base_t[tc]
                    for tc in (1, 2, 3)
                ],
                ce_ratios,
            )
            ref_base = np.empty(len(ten), dtype=np.float64)
            cur_base = np.empty(len(ten), dtype=np.float64)
            for tc in (1, 2, 3):
                val = (
                    _ce_choice_scaled(
                        base_t[tc] if spec.housing_tenure_split else asec_pool,
                        ce_ratios,
                        tc,
                        spec.housing_tenure_split,
                    )
                    * inf_fac
                )
                ref_base[ten == tc] = val
                cur_base[ten == tc] = base_c[tc]
            if use_cohab and spec.geographic_adjustment in (
                "acs_rent_index",
                "none",
            ):
                t_arr = np.asarray(u["ce_thresh"], dtype=np.float64) * (
                    ref_base / cur_base
                )
                if spec.geographic_adjustment == "none":
                    t_arr = np.where(geo > 0, t_arr / geo, t_arr)
                if scale != "three_parameter":
                    spm_eq = np.asarray(u["eq10k"], dtype=np.float64) / 10000.0
                    t_arr = np.where(spm_eq > 0, t_arr * (eq / spm_eq), t_arr)
                thresh = np.round(t_arr)
            else:
                thresh = np.round(ref_base * eq * geo_mult)

    with_need = None
    if spec.include_health_insurance_need:
        health_scale = (
            (
                float(hipm_target["aca_silver_40_monthly"])
                / float(hipm_cur["aca_silver_40_monthly"])
            )
            * inf_fac
            if anc_yr is not None
            else 1.0
        )
        with_need = np.round(
            thresh + np.asarray(u["hin"], dtype=np.float64) * health_scale
        )

    poor = res < poverty_line(thresh, with_need, mult)
    deep_50 = res < poverty_line(thresh, with_need, mult, 0.5)
    near_200 = res < poverty_line(thresh, with_need, mult, 2.0)
    gap_norm = poverty_gap(res, thresh, with_need, mult)

    def _pct(w_sub: np.ndarray, flag: np.ndarray = poor) -> float:
        tot = float(np.sum(w_sub))
        return float(np.sum(w_sub * flag) / tot * 100.0) if tot > 0 else 0.0

    return {
        "reference_year": yr,
        "dataset": "microcosm",
        "release": b.get("release", MICROCOSM_RELEASE),
        "build": b.get("build", MICROCOSM_BUILD),
        "n_units": int(len(w_all)),
        "all_pct": _pct(w_all),
        "child_pct": _pct(w_child),
        "working_age_pct": _pct(w_work),
        "older_adult_pct": _pct(w_old),
        "white_pct": _pct(w_white),
        "black_pct": _pct(w_black),
        "hispanic_pct": _pct(w_hisp),
        "asian_pct": _pct(w_asian),
        "other_race_pct": _pct(w_other),
        "owner_with_mortgage_pct": _pct(np.where(ten == 1, w_all, 0.0)),
        "owner_without_mortgage_pct": _pct(np.where(ten == 2, w_all, 0.0)),
        "renter_pct": _pct(np.where(ten == 3, w_all, 0.0)),
        "insured_pct": _pct(w_ins),
        "uninsured_pct": _pct(w_unins),
        "deep_50_pct": _pct(w_all, deep_50),
        "near_200_pct": _pct(w_all, near_200),
        "fgt1_pct": _pct(w_all, gap_norm),
        "poor_thousands": float(np.sum(w_all[poor]) / 100000.0),
        "universe_thousands": float(np.sum(w_all) / 100000.0),
    }
