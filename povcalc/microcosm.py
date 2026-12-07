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

from .reference import (
    inflation_factor,
    load_ce_components,
    load_fpl_guidelines,
    load_ppm_benchmarks,
    load_spm_base_thresholds,
    lookup_opm_thresholds,
    recover_acs_rent_index,
)
from .spec import PovertyMeasure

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
    ref = 3.0 ** 0.7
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


def _housing_size_scale(nper: np.ndarray) -> np.ndarray:
    lut = np.array([0.78, 0.78, 0.90, 1.00, 1.00, 1.22, 1.22], dtype=np.float64)
    return np.where(nper <= 6, lut[np.clip(nper, 0, 6)], 1.40)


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


def evaluate_microcosm_measure(
    reference_year: int,
    spec: PovertyMeasure,
    bundle: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate any ``PovertyMeasure`` spec on a Microcosm US unit bundle.

    Always uses PolicyEngine US calculated taxes & transfers (with Microcosm's
    calibrated administrative take-up) because survey-reported values do not
    exist on PUF replicates.
    """
    b = bundle if bundle is not None else load_microcosm_bundle(reference_year)
    yr = int(b.get("reference_year", b.get("year", reference_year)))
    yr_str = str(yr)

    if not spec.pool_related_subfamilies:
        raise ValueError(
            "Microcosm US does not separately track related subfamilies "
            "(A_FAMTYP == 3); set pool_related_subfamilies=True."
        )
    uses_inkind = any(
        [
            spec.include_snap,
            spec.include_housing_subsidies,
            spec.include_school_lunch,
            spec.include_liheap,
            spec.include_wic,
            spec.include_broadband_subsidies,
        ]
    )
    if (
        (uses_inkind or spec.deduct_work_and_childcare or spec.deduct_child_support_paid)
        and not spec.is_full_cohabiting_unit
    ):
        raise ValueError(
            "In-kind benefits, work/childcare expenses, and child support paid "
            "require the full cohabiting (SPM) unit on Microcosm US."
        )
    use_cohab = spec.is_full_cohabiting_unit
    u = b["cohabiting"] if use_cohab else b["related"]

    w_all = np.asarray(u["w_all"], dtype=np.float64)
    w_child = np.asarray(u["w_child"], dtype=np.float64)
    w_work = np.asarray(u["w_work"], dtype=np.float64)
    w_old = np.asarray(u["w_old"], dtype=np.float64)
    w_ins = np.asarray(u["w_ins"], dtype=np.float64)
    w_unins = np.asarray(u["w_unins"], dtype=np.float64)
    w_white = np.asarray(u.get("w_white", np.zeros_like(w_all)), dtype=np.float64)
    w_black = np.asarray(u.get("w_black", np.zeros_like(w_all)), dtype=np.float64)
    w_hisp = np.asarray(u.get("w_hisp", np.zeros_like(w_all)), dtype=np.float64)
    w_asian = np.asarray(u.get("w_asian", np.zeros_like(w_all)), dtype=np.float64)
    w_other = np.asarray(u.get("w_other", np.zeros_like(w_all)), dtype=np.float64)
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
                u["wkcc_cap"] if spec.cap_work_and_childcare else u["wkcc_uncap"],
                dtype=np.float64,
            )
        if spec.deduct_child_support_paid:
            res -= np.asarray(u["csp_paid"], dtype=np.float64)

    if spec.include_health_insurance_benefit:
        hib = np.asarray(u["hib"], dtype=np.float64)
        prem = np.asarray(u["prem"], dtype=np.float64)
        nonprem = np.asarray(u["nonprem"], dtype=np.float64)
        res += np.maximum(hib - prem, 0.0) - nonprem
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
    mult = float(spec.threshold_multiplier)

    ppm_cfg = load_ppm_benchmarks()
    ppm_cur = ppm_cfg["years"][yr_str]
    ppm_target = ppm_cfg["years"][target_yr_str]
    ce_comp = load_ce_components()
    ce_bases = load_spm_base_thresholds()
    fmr_cur = float(ppm_cur["fmr_2br_monthly"]) * 12.0
    fmr_target = float(ppm_target["fmr_2br_monthly"]) * 12.0 * inf_fac

    mgi = recover_acs_rent_index(geo, ten, yr)
    if spec.geographic_adjustment == "none":
        geo_mult = np.ones_like(geo)
        fmr_geo = np.ones_like(geo)
    elif spec.geographic_adjustment == "acs_rent_index":
        geo_mult = geo
        fmr_geo = mgi
    else:
        geo_mult = np.where(fips == 2, 1.25, np.where(fips == 15, 1.15, 1.0))
        fmr_geo = geo_mult

    if spec.include_homeowner_net_flow:
        fmr_unit = fmr_cur * _housing_size_scale(nper) * fmr_geo
        net_flow = np.where(
            ten == 1,
            float(spec.homeowner_mortgage_flow_share) * fmr_unit,
            np.where(
                ten == 2,
                float(spec.homeowner_free_and_clear_flow_share) * fmr_unit,
                0.0,
            ),
        )
        res += net_flow

    if spec.equivalence_scale == "three_parameter":
        eq = (
            np.asarray(u["eq10k"], dtype=np.float64) / 10000.0
            if use_cohab
            else _betson_three_param(adults, kids)
        )
    elif spec.equivalence_scale == "nas_two_parameter":
        ad = np.where((adults == 0) & (kids > 0), 1.0, np.maximum(adults, 0.0))
        nas_p = float(spec.nas_child_weight)
        nas_f = float(spec.nas_economy_scale)
        eq = ((ad + nas_p * kids) ** nas_f) / ((2.0 + 2.0 * nas_p) ** nas_f)
    elif spec.equivalence_scale == "linear_per_person":
        eq = (1.0 + 0.35 * (nper - 1.0)) / (1.0 + 0.35 * 3.0)
    else:
        eq = (
            np.asarray(u["eq10k"], dtype=np.float64) / 10000.0
            if use_cohab
            else _betson_three_param(adults, kids)
        )

    use_harmonized = spec.harmonize_ce_methodology or (not _is_default_bls_ce_basket(spec))
    is_exact_pe_spm = (
        spec.threshold_structure == "component_basket"
        and not use_harmonized
        and use_cohab
        and spec.geographic_adjustment == "acs_rent_index"
        and spec.housing_tenure_split
        and spec.equivalence_scale == "three_parameter"
        and anc_yr is None
    )

    if spec.threshold_structure == "orshansky_food_multiplier":
        if not use_cohab and anc_yr is None and spec.geographic_adjustment == "none":
            thresh = np.asarray(u["orsh_thresh"], dtype=np.float64)
        else:
            base_orsh = lookup_opm_thresholds(nper, kids, hage, target_yr)
            thresh = np.round(base_orsh * inf_fac * geo_mult)
    elif spec.threshold_structure == "administrative_guideline":
        fpl = load_fpl_guidelines()[target_yr]
        c48 = fpl["contiguous_48_dc"]
        ak = fpl["alaska"]
        hi = fpl["hawaii"]
        base_1 = np.full(len(nper), float(c48["base_1"]))
        inc = np.full(len(nper), float(c48["increment"]))
        if spec.geographic_adjustment == "alaska_hawaii":
            base_1 = np.where(fips == 2, float(ak["base_1"]), np.where(fips == 15, float(hi["base_1"]), base_1))
            inc = np.where(fips == 2, float(ak["increment"]), np.where(fips == 15, float(hi["increment"]), inc))
        thresh = (base_1 + inc * np.maximum(nper - 1, 0)) * inf_fac
        if spec.geographic_adjustment == "acs_rent_index":
            thresh = thresh * geo_mult
    elif is_exact_pe_spm:
        thresh = np.asarray(u["ce_thresh"], dtype=np.float64)
    else:
        ce_yr = ce_comp["years"][target_yr_str]
        p = ce_yr["pooled"]
        bt = ce_yr["by_tenure"]
        share = float(spec.ce_reference_share)
        omult = float(spec.other_needs_multiplier)
        inc_ik = bool(spec.ce_include_inkind)

        food4p = (
            float(ppm_target["tfp_4p_monthly"]) * 12.0
            if spec.food_standard == "usda_tfp"
            else share * (p["food"] + (p["nslp"] + p["wic"] if inc_ik else 0.0))
        )
        cloth4p = share * p["clothing"] if spec.ce_include_clothing else 0.0
        tel4p = share * p["telephone"] if spec.ce_include_telephone else 0.0
        net4p = (
            share * (p["internet"] + (p["broadband"] if inc_ik else 0.0))
            if spec.ce_include_internet
            else 0.0
        )

        if spec.housing_standard == "hud_fmr":
            h_pool = float(ppm_target["fmr_2br_monthly"]) * 12.0
            h_by_ten = {1: h_pool, 2: h_pool, 3: h_pool}
        else:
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
                        + (bt[tk]["liheap"] + bt[tk]["rental_assistance"] if inc_ik else 0.0)
                    )
                else:
                    h_by_ten[tc] = h_pool

        core_pool = food4p + cloth4p + tel4p + net4p + h_pool
        other4p = (omult - 1.0) * core_pool
        non_food_non_h4p = cloth4p + tel4p + net4p + other4p
        non_housing4p = food4p + non_food_non_h4p
        total_by_ten = {tc: non_housing4p + h_by_ten[tc] for tc in (1, 2, 3)}
        h_share_by_ten = {
            tc: (h_by_ten[tc] / total_by_ten[tc] if total_by_ten[tc] > 0 else 0.0)
            for tc in (1, 2, 3)
        }

        if spec.food_standard == "ce_expenditures" and spec.housing_standard == "ce_expenditures":
            if use_harmonized:
                ref_base = np.empty(len(ten), dtype=np.float64)
                sh_arr = np.empty(len(ten), dtype=np.float64)
                for tc in (1, 2, 3):
                    ref_base[ten == tc] = total_by_ten[tc] * inf_fac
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
                asec_pool = sum(mix[_TENURE_CODE_TO_KEY[tc]] * base_t[tc] for tc in (1, 2, 3))
                ref_base = np.empty(len(ten), dtype=np.float64)
                cur_base = np.empty(len(ten), dtype=np.float64)
                for tc in (1, 2, 3):
                    val = (base_t[tc] if spec.housing_tenure_split else asec_pool) * inf_fac
                    ref_base[ten == tc] = val
                    cur_base[ten == tc] = base_c[tc]
                if use_cohab and spec.geographic_adjustment in ("acs_rent_index", "none"):
                    t_arr = np.asarray(u["ce_thresh"], dtype=np.float64) * (ref_base / cur_base)
                    if spec.geographic_adjustment == "none":
                        t_arr = np.where(geo > 0, t_arr / geo, t_arr)
                    if spec.equivalence_scale != "three_parameter":
                        spm_eq = np.asarray(u["eq10k"], dtype=np.float64) / 10000.0
                        t_arr = np.where(spm_eq > 0, t_arr * (eq / spm_eq), t_arr)
                    thresh = np.round(t_arr)
                else:
                    thresh = np.round(ref_base * eq * geo_mult)
        elif spec.housing_standard == "hud_fmr":
            if spec.food_standard == "usda_tfp" and "tfp" in u:
                tfp_scale = (float(ppm_target["tfp_4p_monthly"]) / float(ppm_cur["tfp_4p_monthly"])) * inf_fac
                non_h_unit = np.asarray(u["tfp"], dtype=np.float64) * tfp_scale + non_food_non_h4p * inf_fac * eq
            else:
                non_h_unit = non_housing4p * inf_fac * eq
            h_unit = fmr_target * _housing_size_scale(nper) * fmr_geo
            thresh = np.round(non_h_unit + h_unit)
        else:
            tfp_scale = (float(ppm_target["tfp_4p_monthly"]) / float(ppm_cur["tfp_4p_monthly"])) * inf_fac
            food_unit = (
                np.asarray(u["tfp"], dtype=np.float64) * tfp_scale
                if "tfp" in u
                else food4p * inf_fac * eq
            )
            h_4p = np.empty(len(ten), dtype=np.float64)
            for tc in (1, 2, 3):
                h_4p[ten == tc] = h_by_ten[tc]
            thresh = np.round(food_unit + non_food_non_h4p * inf_fac * eq + h_4p * inf_fac * eq * fmr_geo)

    if spec.include_health_insurance_need:
        health_scale = (
            (float(ppm_target["aca_silver_40_monthly"]) / float(ppm_cur["aca_silver_40_monthly"]))
            * inf_fac
            if anc_yr is not None
            else 1.0
        )
        thresh = np.round(thresh + np.asarray(u["hin"], dtype=np.float64) * health_scale)

    thresh = thresh * mult
    poor = res < thresh
    deep_50 = res < 0.5 * thresh
    near_200 = res < 2.0 * thresh
    gap_norm = np.where(
        (thresh > 0.0) & poor,
        np.clip((thresh - np.maximum(res, 0.0)) / np.where(thresh > 0.0, thresh, 1.0), 0.0, 1.0),
        0.0,
    )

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
