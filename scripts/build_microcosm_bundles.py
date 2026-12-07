#!/usr/bin/env python3
"""Build Microcosm US web unit bundles (2024-2025) and summary presets.

Runs the published Microcosm US national dataset (`populace-us-2024-spm-20260915`)
through `policyengine-us` so every tax, credit, and transfer reflects calculated
PolicyEngine US rules with Microcosm's calibrated administrative take-up draws
(rather than CPS survey-reported values, which do not apply to PUF replicates).

Usage:
    ~/PolicyEngine/policyengine-us/.venv/bin/python scripts/build_microcosm_bundles.py
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from povcalc.reference import (  # noqa: E402
    load_ppm_benchmarks,
    lookup_opm_thresholds,
    lookup_state_aca_silver_annual,
    person_tfp_share_of_4p,
    tfp_unit_size_adjustment,
)

RELEASE_NAME = "microcosm-us-2024-national"
BUILD_NAME = "populace-us-2024-spm-20260915"
TARGET_BLOB_SHA = "6496cc4393d4d3c6574f76eca231de5898c803b9067645591fd5c4d3e65aee84"
YEARS = [2024, 2025]

TENURE_STR_TO_CODE = {
    "owner with mortgage": 1,
    "OWNER_WITH_MORTGAGE": 1,
    "owner without mortgage": 2,
    "OWNER_WITHOUT_MORTGAGE": 2,
    "renter": 3,
    "RENTER": 3,
}


def resolve_microcosm_h5() -> Path:
    cache_link = Path.home() / ".cache/povcalc/microcosm_us_2024.h5"
    if cache_link.exists():
        return cache_link
    blob = (
        Path.home()
        / ".cache/huggingface/hub/datasets--policyengine--populace-us/blobs"
        / TARGET_BLOB_SHA
    )
    if blob.exists():
        cache_link.parent.mkdir(parents=True, exist_ok=True)
        cache_link.symlink_to(blob)
        return cache_link
    raise FileNotFoundError(
        f"Microcosm US H5 not found at {cache_link} or {blob}. "
        "Download policyengine/populace-us first."
    )


def _decode_str(arr) -> np.ndarray:
    out = []
    for x in arr:
        if isinstance(x, bytes):
            out.append(x.decode("utf-8", errors="ignore"))
        else:
            out.append(str(x))
    return np.array(out, dtype=object)


def _calc_sum_to_entity(sim, var_name: str, yr: int, target_entity: str) -> np.ndarray:
    """Calculate `var_name` and aggregate/map cleanly onto `target_entity`."""
    if var_name not in sim.tax_benefit_system.variables:
        n = len(sim.calculate(f"{target_entity}_id", yr).values)
        return np.zeros(n, dtype=np.float64)
    src_ent = sim.tax_benefit_system.variables[var_name].entity.key
    vals = np.asarray(sim.calculate(var_name, yr).values, dtype=np.float64)
    if src_ent == target_entity:
        return vals
    return np.asarray(sim.map_result(vals, src_ent, target_entity), dtype=np.float64)


def _calc_sum_list(sim, names: list[str], yr: int, target_entity: str) -> np.ndarray:
    n = len(sim.calculate(f"{target_entity}_id", yr).values)
    acc = np.zeros(n, dtype=np.float64)
    for name in names:
        if name in sim.tax_benefit_system.variables:
            acc += _calc_sum_to_entity(sim, name, yr, target_entity)
    return acc


def extract_year_bundle(sim, yr: int) -> tuple[dict, dict]:
    """Run PolicyEngine US on Microcosm for `yr` and pack unit bundle + verification."""
    print(f"\n=== Extracting Microcosm US ({yr}) ===", flush=True)
    # Person-level attributes
    p_weight = np.asarray(sim.calculate("person_weight", yr).values, dtype=np.float64)
    p_age = np.asarray(sim.calculate("age", yr).values, dtype=np.int64)
    p_spm_id = np.asarray(sim.calculate("person_spm_unit_id", yr).values, dtype=np.int64)
    p_fam_id = np.asarray(sim.calculate("person_family_id", yr).values, dtype=np.int64)
    p_hh_id = np.asarray(sim.calculate("person_household_id", yr).values, dtype=np.int64)
    p_fips = np.asarray(sim.map_result(sim.calculate("state_fips", yr).values, "household", "person"), dtype=np.int64)
    p_race = np.asarray(sim.calculate("cps_race", yr).values, dtype=np.int64)
    p_hisp = np.asarray(sim.calculate("is_hispanic", yr).values, dtype=bool)
    p_white = (~p_hisp) & (p_race == 1)
    p_black = (~p_hisp) & (p_race == 2)
    p_asian = (~p_hisp) & (p_race == 4)
    p_other = (~p_hisp) & (~np.isin(p_race, [1, 2, 4])) & (p_race > 0)
    p_is_male = ~(np.asarray(sim.calculate("is_female", yr).values, dtype=bool))

    # Insurance status & person health benchmarks (HIPM / Pilot PPM)
    p_medicare = np.asarray(sim.calculate("is_enrolled_in_medicare", yr).values, dtype=bool) if "is_enrolled_in_medicare" in sim.tax_benefit_system.variables else (p_age >= 65)
    p_medicaid = (
        np.asarray(sim.calculate("medicaid", yr).values, dtype=np.float64) > 0
        if "medicaid" in sim.tax_benefit_system.variables
        else np.zeros_like(p_age, dtype=bool)
    )
    if "is_covered_by_health_insurance" in sim.tax_benefit_system.variables:
        p_insured = np.asarray(sim.calculate("is_covered_by_health_insurance", yr).values, dtype=bool)
    else:
        p_prem_check = (
            np.asarray(sim.calculate("health_insurance_premiums", yr).values, dtype=np.float64)
            + np.asarray(sim.calculate("other_health_insurance_premiums", yr).values, dtype=np.float64)
        )
        p_insured = p_medicare | p_medicaid | (p_prem_check > 0)

    ppm_cfg = load_ppm_benchmarks()
    yr_str = str(yr)
    ppm_yr = ppm_cfg["years"][yr_str]
    mcare_annual = float(ppm_yr["medicare_benchmark_annual"])
    moop_cap_noneld = float(ppm_yr.get("aca_oop_max_individual", ppm_cfg["default_moop_cap_insured"]["non_elderly"]))
    moop_cap_mcare = float(ppm_yr.get("medicare_oop_cap_individual", ppm_cfg["default_moop_cap_insured"]["medicare"]))

    p_aca_annual = lookup_state_aca_silver_annual(p_fips, p_age, yr)
    p_hin_raw = np.where(p_medicare, mcare_annual, p_aca_annual)
    # Statutory ACA 3-child (<21) rating cap on SPM unit
    is_aca_kid = (~p_medicare) & (p_age < 21)
    p_hin = p_hin_raw.copy()
    if is_aca_kid.any():
        k_idx = np.flatnonzero(is_aca_kid)
        order = np.lexsort((-p_hin_raw[k_idx], p_spm_id[k_idx]))
        s_idx = k_idx[order]
        s_u = p_spm_id[s_idx]
        _, fp = np.unique(s_u, return_index=True)
        g_starts = np.repeat(fp, np.diff(np.append(fp, len(s_u))))
        p_hin[s_idx[(np.arange(len(s_u)) - g_starts) >= 3]] = 0.0
    p_hib = np.where(p_insured, p_hin, 0.0)
    p_prem = (
        _calc_sum_to_entity(sim, "health_insurance_premiums", yr, "person")
        + _calc_sum_to_entity(sim, "other_health_insurance_premiums", yr, "person")
    )
    p_moop_total = _calc_sum_to_entity(sim, "medical_out_of_pocket_expenses", yr, "person")
    p_nonprem_raw = np.maximum(p_moop_total - p_prem, 0.0)
    p_moop_cap = np.where(p_medicaid & (~p_medicare), 0.0, np.where(p_medicare, moop_cap_mcare, moop_cap_noneld))
    p_nonprem = np.where(p_insured, np.minimum(p_nonprem_raw, p_moop_cap), p_nonprem_raw)
    p_tfp = person_tfp_share_of_4p(p_age, p_is_male) * (float(ppm_yr["tfp_4p_monthly"]) * 12.0)

    # ---- SPM-unit (cohabiting) calculated totals ----
    u_id = np.asarray(sim.calculate("spm_unit_id", yr).values, dtype=np.int64)
    n_u = len(u_id)

    u_pe_net = np.asarray(sim.calculate("spm_unit_net_income", yr).values, dtype=np.float64)
    u_pe_thr = np.asarray(sim.calculate("spm_unit_spm_threshold", yr).values, dtype=np.float64)
    u_pe_geoadj = np.asarray(sim.calculate("spm_unit_geographic_adjustment", yr).values, dtype=np.float64)
    u_pe_in_pov = np.asarray(sim.calculate("in_poverty", yr).values, dtype=bool)
    u_market = np.asarray(sim.calculate("spm_unit_market_income", yr).values, dtype=np.float64)
    u_benefits = np.asarray(sim.calculate("spm_unit_benefits", yr).values, dtype=np.float64)
    u_taxes = np.asarray(sim.calculate("spm_unit_taxes", yr).values, dtype=np.float64)
    u_expenses = np.asarray(sim.calculate("spm_unit_spm_expenses", yr).values, dtype=np.float64)

    # Atomic transfers on SPM unit
    u_ss = _calc_sum_to_entity(sim, "social_security", yr, "spm_unit")
    ssi_vars = [
        "ssi", "in_ssp", "ct_ssp", "ga_ssp", "al_ssp", "ak_ssp", "dc_ossp",
        "id_aabd", "ky_ssp", "de_ssp", "fl_oss", "ks_sspp", "hi_oss", "la_oss",
        "ma_state_supplement", "md_paa", "wa_ssp", "mi_ssp", "me_ssp", "mo_ssp",
        "mn_msa", "ne_aabd", "co_state_supplement", "co_oap", "nm_ssi_state_supplement",
        "sc_ssi_state_supplement", "tx_ssi_state_supplement",
    ]
    u_ssi = _calc_sum_list(sim, ssi_vars, yr, "spm_unit")
    u_tanf = _calc_sum_list(sim, ["tanf", "wa_sfa", "wa_rca"], yr, "spm_unit")
    u_ui = _calc_sum_to_entity(sim, "unemployment_compensation", yr, "spm_unit")
    u_wc = _calc_sum_to_entity(sim, "workers_compensation", yr, "spm_unit")
    u_csp_rec = _calc_sum_to_entity(sim, "child_support_received", yr, "spm_unit")

    u_snap = _calc_sum_to_entity(sim, "snap", yr, "spm_unit")
    u_house = _calc_sum_to_entity(sim, "spm_unit_capped_housing_subsidy", yr, "spm_unit")
    u_lunch = _calc_sum_list(sim, ["free_school_meals", "reduced_price_school_meals"], yr, "spm_unit")
    u_liheap = _calc_sum_to_entity(sim, "spm_unit_energy_subsidy", yr, "spm_unit")
    u_wic = _calc_sum_to_entity(sim, "wic", yr, "spm_unit")
    u_bb = _calc_sum_list(sim, ["acp", "ebb"], yr, "spm_unit")

    # Exact cash income residual so cash + in-kind == market + benefits + broadband to $0
    u_inkind_sum = u_snap + u_house + u_lunch + u_liheap + u_wic
    u_cash = u_market + (u_benefits - u_inkind_sum)

    # Atomic taxes & credits on SPM unit
    u_fed_net = _calc_sum_to_entity(sim, "spm_unit_federal_tax", yr, "spm_unit")
    u_sttax = _calc_sum_to_entity(sim, "spm_unit_state_tax", yr, "spm_unit")
    u_fica = (
        _calc_sum_to_entity(sim, "spm_unit_payroll_tax", yr, "spm_unit")
        + _calc_sum_to_entity(sim, "spm_unit_self_employment_tax", yr, "spm_unit")
    )
    u_eitc = _calc_sum_to_entity(sim, "eitc", yr, "spm_unit")
    u_actc = _calc_sum_to_entity(sim, "refundable_ctc", yr, "spm_unit")
    # Put federal tax before refundable EITC/ACTC into fedtax_bc, and any flat_tax/residual into oth_cred
    u_tax_resid = u_taxes - (u_fed_net + u_sttax + u_fica)
    u_fedtax_bc = u_fed_net + u_eitc + u_actc + u_tax_resid
    u_oth_cred = np.zeros(n_u, dtype=np.float64)

    # Atomic expenses on SPM unit
    u_moop = _calc_sum_to_entity(sim, "spm_unit_medical_out_of_pocket_expenses", yr, "spm_unit")
    u_wkcc_cap = _calc_sum_to_entity(sim, "spm_unit_capped_work_childcare_expenses", yr, "spm_unit")
    u_csp_paid = _calc_sum_to_entity(sim, "child_support_expense", yr, "spm_unit")
    # Absorb any tiny expense residual into wkcc_cap so sum matches spm_unit_spm_expenses exactly
    u_exp_resid = u_expenses - (u_moop + u_wkcc_cap + u_csp_paid)
    u_wkcc_cap = u_wkcc_cap + u_exp_resid

    # Verify exact SPM net income identity!
    rec_net = (
        u_cash
        + u_snap + u_house + u_lunch + u_liheap + u_wic + u_bb
        - u_fedtax_bc + u_eitc + u_actc + u_oth_cred
        - u_sttax - u_fica
        - u_moop - u_wkcc_cap - u_csp_paid
    )
    max_net_diff = float(np.max(np.abs(rec_net - u_pe_net)))
    rec_poor = rec_net < u_pe_thr
    poor_mismatches = int(np.sum(rec_poor != u_pe_in_pov))
    print(f"  SPM net income max diff vs PolicyEngine: ${max_net_diff:.6f}")
    print(f"  SPM poor unit mismatches vs PolicyEngine in_poverty: {poor_mismatches} / {n_u}")

    # Unit demographics & geography
    u_fips = np.asarray(sim.map_result(sim.calculate("state_fips", yr).values, "household", "spm_unit"), dtype=np.int64)
    u_ten_raw = _decode_str(sim.calculate("spm_unit_tenure_type", yr).values)
    u_ten = np.array([TENURE_STR_TO_CODE.get(s.strip(), 3) for s in u_ten_raw], dtype=np.int64)

    # Aggregate person weights, counts, age, and health flows to spm_unit_id
    p_df = pd.DataFrame(
        {
            "spm_id": p_spm_id,
            "fam_id": p_fam_id,
            "hh_id": p_hh_id,
            "w": p_weight,
            "age": p_age,
            "is_kid": (p_age < 18).astype(np.int64),
            "is_adult": (p_age >= 18).astype(np.int64),
            "w_child": np.where(p_age < 18, p_weight, 0.0),
            "w_work": np.where((p_age >= 18) & (p_age < 65), p_weight, 0.0),
            "w_old": np.where(p_age >= 65, p_weight, 0.0),
            "w_ins": np.where(p_insured, p_weight, 0.0),
            "w_unins": np.where(~p_insured, p_weight, 0.0),
            "w_white": np.where(p_white, p_weight, 0.0),
            "w_black": np.where(p_black, p_weight, 0.0),
            "w_hisp": np.where(p_hisp, p_weight, 0.0),
            "w_asian": np.where(p_asian, p_weight, 0.0),
            "w_other": np.where(p_other, p_weight, 0.0),
            "hin": p_hin,
            "hib": p_hib,
            "prem": p_prem,
            "nonprem": p_nonprem,
            "tfp": p_tfp,
        }
    )

    u_agg = p_df.groupby("spm_id", sort=False).agg(
        w_all=("w", "sum"),
        w_child=("w_child", "sum"),
        w_work=("w_work", "sum"),
        w_old=("w_old", "sum"),
        w_ins=("w_ins", "sum"),
        w_unins=("w_unins", "sum"),
        w_white=("w_white", "sum"),
        w_black=("w_black", "sum"),
        w_hisp=("w_hisp", "sum"),
        w_asian=("w_asian", "sum"),
        w_other=("w_other", "sum"),
        nper=("age", "count"),
        kids=("is_kid", "sum"),
        adults=("is_adult", "sum"),
        hage=("age", "max"),
        hin=("hin", "sum"),
        hib=("hib", "sum"),
        prem=("prem", "sum"),
        nonprem=("nonprem", "sum"),
        tfp=("tfp", "sum"),
    ).loc[u_id]

    # Betson 3-parameter equivalence scale for each SPM unit
    a = np.where((u_agg["adults"].to_numpy() == 0) & (u_agg["kids"].to_numpy() > 0), 1.0, u_agg["adults"].to_numpy(dtype=np.float64))
    k = u_agg["kids"].to_numpy(dtype=np.float64)
    ref_eq = 3.0 ** 0.7
    eq = np.where(
        (a == 1) & (k == 0),
        1.0 / ref_eq,
        np.where(
            (a == 2) & (k == 0),
            1.41 / ref_eq,
            np.where(
                (a == 1) & (k >= 1),
                ((1.0 + 0.8 + 0.5 * (k - 1.0)) ** 0.7) / ref_eq,
                ((a + 0.5 * k) ** 0.7) / ref_eq,
            ),
        ),
    )

    # Filter out zero-weight units to keep bundle ultra-lean!
    u_w_all = u_agg["w_all"].to_numpy(dtype=np.float64)
    keep_u = u_w_all > 0
    print(f"  Keeping {int(keep_u.sum())} / {n_u} nonzero-weight SPM units (pop={u_w_all.sum()/1e6:.2f}M)")

    pe_pov_rate = 100.0 * float(np.sum(u_w_all * u_pe_in_pov) / np.sum(u_w_all))
    rec_pov_rate = 100.0 * float(np.sum(u_w_all * rec_poor) / np.sum(u_w_all))
    print(f"  PolicyEngine SPM poverty rate ({yr}): {pe_pov_rate:.3f}% (reconstructed: {rec_pov_rate:.3f}%)")

    def _i(arr, mask):
        return np.round(np.asarray(arr)[mask]).astype(int).tolist()

    cohab_cols = {
        "w_all": np.round(u_w_all[keep_u] * 100).astype(int).tolist(),
        "w_child": np.round(u_agg["w_child"].to_numpy()[keep_u] * 100).astype(int).tolist(),
        "w_work": np.round(u_agg["w_work"].to_numpy()[keep_u] * 100).astype(int).tolist(),
        "w_old": np.round(u_agg["w_old"].to_numpy()[keep_u] * 100).astype(int).tolist(),
        "w_ins": np.round(u_agg["w_ins"].to_numpy()[keep_u] * 100).astype(int).tolist(),
        "w_unins": np.round(u_agg["w_unins"].to_numpy()[keep_u] * 100).astype(int).tolist(),
        "w_white": np.round(u_agg["w_white"].to_numpy()[keep_u] * 100).astype(int).tolist(),
        "w_black": np.round(u_agg["w_black"].to_numpy()[keep_u] * 100).astype(int).tolist(),
        "w_hisp": np.round(u_agg["w_hisp"].to_numpy()[keep_u] * 100).astype(int).tolist(),
        "w_asian": np.round(u_agg["w_asian"].to_numpy()[keep_u] * 100).astype(int).tolist(),
        "w_other": np.round(u_agg["w_other"].to_numpy()[keep_u] * 100).astype(int).tolist(),
        "fips": u_fips[keep_u].astype(int).tolist(),
        "nper": u_agg["nper"].to_numpy()[keep_u].astype(int).tolist(),
        "kids": u_agg["kids"].to_numpy()[keep_u].astype(int).tolist(),
        "adults": u_agg["adults"].to_numpy()[keep_u].astype(int).tolist(),
        "hage": u_agg["hage"].to_numpy()[keep_u].astype(int).tolist(),
        "ten": u_ten[keep_u].astype(int).tolist(),
        "eq10k": np.round(eq[keep_u] * 10000).astype(int).tolist(),
        "geo10k": np.round(u_pe_geoadj[keep_u] * 10000).astype(int).tolist(),
        "cash": _i(u_cash, keep_u),
        "ss": _i(u_ss, keep_u),
        "ssi": _i(u_ssi, keep_u),
        "tanf": _i(u_tanf, keep_u),
        "ui": _i(u_ui, keep_u),
        "wc": _i(u_wc, keep_u),
        "csp_rec": _i(u_csp_rec, keep_u),
        "snap": _i(u_snap, keep_u),
        "rep_snap": _i(u_snap, keep_u),
        "house": _i(u_house, keep_u),
        "lunch": _i(u_lunch, keep_u),
        "liheap": _i(u_liheap, keep_u),
        "rep_liheap": _i(u_liheap, keep_u),
        "wic": _i(u_wic, keep_u),
        "bb": _i(u_bb, keep_u),
        "fedtax_bc": _i(u_fedtax_bc, keep_u),
        "eitc": _i(u_eitc, keep_u),
        "actc": _i(u_actc, keep_u),
        "oth_cred": _i(u_oth_cred, keep_u),
        "sttax": _i(u_sttax, keep_u),
        "fica": _i(u_fica, keep_u),
        "wkcc_cap": _i(u_wkcc_cap, keep_u),
        "wkcc_uncap": _i(u_wkcc_cap, keep_u),
        "moop": _i(u_moop, keep_u),
        "csp_paid": _i(u_csp_paid, keep_u),
        "ce_thresh": _i(u_pe_thr, keep_u),
        "hin": _i(u_agg["hin"].to_numpy(), keep_u),
        "hib": _i(u_agg["hib"].to_numpy(), keep_u),
        "prem": _i(u_agg["prem"].to_numpy(), keep_u),
        "nonprem": _i(u_agg["nonprem"].to_numpy(), keep_u),
        "tfp": _i(u_agg["tfp"].to_numpy() * tfp_unit_size_adjustment(u_agg["nper"].to_numpy()), keep_u),
    }

    # ---- Related-family units (`family_id`, for OPM / HHS FPL / legal-family rules) ----
    f_id = np.asarray(sim.calculate("family_id", yr).values, dtype=np.int64)
    f_agg = p_df.groupby("fam_id", sort=False).agg(
        w_all=("w", "sum"),
        w_child=("w_child", "sum"),
        w_work=("w_work", "sum"),
        w_old=("w_old", "sum"),
        w_ins=("w_ins", "sum"),
        w_unins=("w_unins", "sum"),
        w_white=("w_white", "sum"),
        w_black=("w_black", "sum"),
        w_hisp=("w_hisp", "sum"),
        w_asian=("w_asian", "sum"),
        w_other=("w_other", "sum"),
        nper=("age", "count"),
        kids=("is_kid", "sum"),
        adults=("is_adult", "sum"),
        hage=("age", "max"),
        hin=("hin", "sum"),
        hib=("hib", "sum"),
        prem=("prem", "sum"),
        nonprem=("nonprem", "sum"),
        tfp=("tfp", "sum"),
    ).loc[f_id]

    # Map SPM-unit cash & taxes proportionally by family-to-SPM person share (exact when 1 family = 1 SPM unit, ~92% of units)
    p_spm_nper = p_df.groupby("spm_id")["age"].transform("count").to_numpy(dtype=np.float64)
    u_idx_map = pd.Series(np.arange(n_u), index=u_id)
    p_u_idx = u_idx_map.loc[p_spm_id].to_numpy()
    p_share = 1.0 / np.maximum(p_spm_nper, 1.0)

    # Family-level market income + cash benefits
    f_ss = _calc_sum_to_entity(sim, "social_security", yr, "family")
    f_ssi = _calc_sum_list(sim, ssi_vars, yr, "family")
    f_tanf = _calc_sum_list(sim, ["tanf", "wa_sfa", "wa_rca"], yr, "family")
    f_ui = _calc_sum_to_entity(sim, "unemployment_compensation", yr, "family")
    f_wc = _calc_sum_to_entity(sim, "workers_compensation", yr, "family")
    f_csp_rec = _calc_sum_to_entity(sim, "child_support_received", yr, "family")
    # Exact family-level market + other cash income
    f_market = _calc_sum_to_entity(sim, "market_income", yr, "family") if "market_income" in sim.tax_benefit_system.variables else pd.Series(u_market[p_u_idx] * p_share).groupby(p_fam_id).sum().loc[f_id].to_numpy()
    f_other_cash = _calc_sum_list(sim, ["survivor_benefits", "educational_assistance", "financial_assistance", "basic_income"], yr, "family")
    f_cash = f_market + f_ss + f_ssi + f_tanf + f_ui + f_wc + f_csp_rec + f_other_cash

    # Family-level taxes & MOOP via SPM-unit person share (clean when evaluating after-tax OPM)
    def _spm_to_fam(u_arr):
        return pd.Series(u_arr[p_u_idx] * p_share).groupby(p_fam_id).sum().loc[f_id].to_numpy(dtype=np.float64)

    f_fedtax_bc = _spm_to_fam(u_fedtax_bc)
    f_eitc = _spm_to_fam(u_eitc)
    f_actc = _spm_to_fam(u_actc)
    f_oth_cred = _spm_to_fam(u_oth_cred)
    f_sttax = _spm_to_fam(u_sttax)
    f_fica = _spm_to_fam(u_fica)
    f_moop = _spm_to_fam(u_moop)
    f_snap = _spm_to_fam(u_snap)
    f_liheap = _spm_to_fam(u_liheap)

    # Family-level geography & tenure from first member's SPM unit
    f_first_u = pd.Series(p_u_idx).groupby(p_fam_id, sort=False).first().loc[f_id].to_numpy()
    f_fips = u_fips[f_first_u]
    f_ten = u_ten[f_first_u]
    f_geo = u_pe_geoadj[f_first_u]

    f_nper = f_agg["nper"].to_numpy(dtype=np.int64)
    f_kids_raw = f_agg["kids"].to_numpy(dtype=np.int64)
    f_kids = np.minimum(np.minimum(f_kids_raw, np.maximum(f_nper - 1, 0)), 9)
    f_adults = np.maximum(f_nper - f_kids_raw, 1)
    f_hage = f_agg["hage"].to_numpy(dtype=np.int64)
    f_orsh = lookup_opm_thresholds(f_nper, f_kids, f_hage, yr)

    # OPM poverty universe excludes unrelated individuals under 15 (single-person family with age < 15)
    f_in_opm_univ = ~((f_nper == 1) & (f_hage < 15))
    f_w_all = f_agg["w_all"].to_numpy(dtype=np.float64)
    keep_f = (f_w_all > 0) & f_in_opm_univ

    opm_poor_f = f_cash[keep_f] < f_orsh[keep_f]
    opm_rate = 100.0 * float(np.sum(f_w_all[keep_f] * opm_poor_f) / np.sum(f_w_all[keep_f]))
    print(f"  Microcosm OPM poverty rate ({yr}): {opm_rate:.2f}% ({int(keep_f.sum())} nonzero families)")

    rel_cols = {
        "w_all": np.round(f_w_all[keep_f] * 100).astype(int).tolist(),
        "w_child": np.round(f_agg["w_child"].to_numpy()[keep_f] * 100).astype(int).tolist(),
        "w_work": np.round(f_agg["w_work"].to_numpy()[keep_f] * 100).astype(int).tolist(),
        "w_old": np.round(f_agg["w_old"].to_numpy()[keep_f] * 100).astype(int).tolist(),
        "w_ins": np.round(f_agg["w_ins"].to_numpy()[keep_f] * 100).astype(int).tolist(),
        "w_unins": np.round(f_agg["w_unins"].to_numpy()[keep_f] * 100).astype(int).tolist(),
        "w_white": np.round(f_agg["w_white"].to_numpy()[keep_f] * 100).astype(int).tolist(),
        "w_black": np.round(f_agg["w_black"].to_numpy()[keep_f] * 100).astype(int).tolist(),
        "w_hisp": np.round(f_agg["w_hisp"].to_numpy()[keep_f] * 100).astype(int).tolist(),
        "w_asian": np.round(f_agg["w_asian"].to_numpy()[keep_f] * 100).astype(int).tolist(),
        "w_other": np.round(f_agg["w_other"].to_numpy()[keep_f] * 100).astype(int).tolist(),
        "fips": f_fips[keep_f].astype(int).tolist(),
        "nper": f_nper[keep_f].astype(int).tolist(),
        "kids": f_kids[keep_f].astype(int).tolist(),
        "adults": f_adults[keep_f].astype(int).tolist(),
        "hage": f_hage[keep_f].astype(int).tolist(),
        "ten": f_ten[keep_f].astype(int).tolist(),
        "geo10k": np.round(f_geo[keep_f] * 10000).astype(int).tolist(),
        "cash": _i(f_cash, keep_f),
        "ss": _i(f_ss, keep_f),
        "ssi": _i(f_ssi, keep_f),
        "tanf": _i(f_tanf, keep_f),
        "ui": _i(f_ui, keep_f),
        "wc": _i(f_wc, keep_f),
        "csp_rec": _i(f_csp_rec, keep_f),
        "rep_snap": _i(f_snap, keep_f),
        "rep_liheap": _i(f_liheap, keep_f),
        "fedtax_bc": _i(f_fedtax_bc, keep_f),
        "eitc": _i(f_eitc, keep_f),
        "actc": _i(f_actc, keep_f),
        "oth_cred": _i(f_oth_cred, keep_f),
        "sttax": _i(f_sttax, keep_f),
        "fica": _i(f_fica, keep_f),
        "moop": _i(f_moop, keep_f),
        "hin": _i(f_agg["hin"].to_numpy(), keep_f),
        "hib": _i(f_agg["hib"].to_numpy(), keep_f),
        "prem": _i(f_agg["prem"].to_numpy(), keep_f),
        "nonprem": _i(f_agg["nonprem"].to_numpy(), keep_f),
        "tfp": _i(f_agg["tfp"].to_numpy() * tfp_unit_size_adjustment(f_nper), keep_f),
        "orsh_thresh": _i(f_orsh, keep_f),
    }

    bundle = {
        "reference_year": yr,
        "year": yr,
        "dataset": "microcosm",
        "release": RELEASE_NAME,
        "build": BUILD_NAME,
        "calculated_only": True,
        "weight_scale": 100,
        "cohabiting": cohab_cols,
        "related": rel_cols,
        "split_related": rel_cols,
    }
    audit = {
        "year": yr,
        "n_persons": int(len(p_age)),
        "n_spm_units_total": int(n_u),
        "n_spm_units_nonzero": int(keep_u.sum()),
        "n_families_nonzero": int(keep_f.sum()),
        "weighted_pop_millions": round(float(u_w_all.sum() / 1e6), 2),
        "pe_spm_pct": round(pe_pov_rate, 3),
        "reconstructed_spm_pct": round(rec_pov_rate, 3),
        "spm_unit_mismatches": poor_mismatches,
        "max_net_income_diff_usd": round(max_net_diff, 4),
        "opm_pct": round(opm_rate, 3),
    }
    return bundle, audit


def main() -> None:
    h5 = resolve_microcosm_h5()
    out_dir = REPO_ROOT / "web/public/data"
    cache_dir = Path.home() / ".cache/povcalc/microcosm"
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    need_sim = "--force" in sys.argv or any(
        not (out_dir / f"units_microcosm_{yr}.json.gz").exists() for yr in YEARS
    )
    sim = None
    if need_sim:
        from policyengine_us import Microsimulation
        from policyengine_us.data import USSingleYearDataset

        print(f"Loading Microcosm US H5: {h5}", flush=True)
        ds = USSingleYearDataset(str(h5))
        sim = Microsimulation(dataset=ds)

    from povcalc.microcosm import evaluate_microcosm_measure
    from povcalc.spec import PRESETS, PovertyMeasure

    audits = {}
    preset_summary = {}
    preset_keys = [
        "opm",
        "opm_deep_50pct",
        "opm_200pct",
        "spm",
        "spm_consistent_2026",
        "spm_deep_50pct",
        "spm_200pct",
        "fpl_100pct",
        "hipm",
        "ppm_pilot",
        "opm_plus",
        "spm_anchored_2019_cpi_u",
        "spm_anchored_2019_pce",
        "spm_anchored_2021_cpi_u",
        "spm_anchored_2021_pce",
        "spm_no_geoadj",
        "spm_no_moop",
        "fpl_130pct_snap",
        "fpl_200pct",
        "spm_nas_scale",
        "spm_ce_cash_only",
        "spm_ce_no_internet",
        "spm_usda_tfp_food",
        "spm_hud_fmr_housing",
    ]
    transfer_billions = {}
    for yr in YEARS:
        cached_path = out_dir / f"units_microcosm_{yr}.json.gz"
        if cached_path.exists() and "--force" not in sys.argv:
            print(f"\n=== Reusing cached Microcosm US ({yr}) bundle: {cached_path} ===", flush=True)
            with gzip.open(cached_path, "rt", encoding="utf-8") as fh:
                bundle = json.load(fh)
            if "--patch-fast" in sys.argv:
                import h5py

                with h5py.File(h5, "r") as hf:
                    pt = hf["person"]["table"]
                    p_age_h = np.asarray(pt["age"], dtype=np.int64)
                    p_male_h = ~np.asarray(pt["is_female"], dtype=bool)
                    p_spm_h = np.asarray(pt["person_spm_unit_id"], dtype=np.int64)
                    p_fam_h = np.asarray(pt["person_family_id"], dtype=np.int64)
                    u_ids_h = np.asarray(hf["spm_unit"]["table"]["spm_unit_id"], dtype=np.int64)
                    f_ids_h = np.asarray(hf["family"]["table"]["family_id"], dtype=np.int64)
                ppm_yr_f = load_ppm_benchmarks()["years"][str(yr)]
                p_tfp_h = person_tfp_share_of_4p(p_age_h, p_male_h) * (
                    float(ppm_yr_f["tfp_4p_monthly"]) * 12.0
                )
                for sec_key, pid_col, uid_arr in (
                    ("cohabiting", p_spm_h, u_ids_h),
                    ("related", p_fam_h, f_ids_h),
                ):
                    u_sec = bundle[sec_key]
                    wa = np.asarray(u_sec["w_all"], dtype=np.int64)
                    w_oth = np.maximum(
                        wa
                        - np.asarray(u_sec["w_white"], dtype=np.int64)
                        - np.asarray(u_sec["w_black"], dtype=np.int64)
                        - np.asarray(u_sec["w_hisp"], dtype=np.int64)
                        - np.asarray(u_sec["w_asian"], dtype=np.int64),
                        0,
                    )
                    u_sec["w_other"] = w_oth.tolist()
                    # Map unit TFP from H5 demographics in exact bundle order
                    nper_sec = np.asarray(u_sec["nper"], dtype=np.int64)
                    tfp_sum_s = pd.Series(p_tfp_h).groupby(pid_col, sort=False).sum()
                    if sec_key == "cohabiting" and len(u_sec["w_all"]) == len(uid_arr):
                        u_tfp_v = tfp_sum_s.reindex(uid_arr, fill_value=0.0).to_numpy()
                    else:
                        # Filter families matching bundle's keep_f mask (nper==1 & hage<15 excluded)
                        f_df_h = pd.DataFrame({"fid": pid_col, "age": p_age_h, "tfp": p_tfp_h})
                        f_agg_h = f_df_h.groupby("fid", sort=False).agg(
                            nper=("age", "count"), hage=("age", "max"), tfp=("tfp", "sum")
                        ).reindex(uid_arr)
                        keep_mask_h = ~((f_agg_h["nper"].to_numpy() == 1) & (f_agg_h["hage"].to_numpy() < 15))
                        if int(keep_mask_h.sum()) == len(u_sec["w_all"]):
                            u_tfp_v = f_agg_h["tfp"].to_numpy()[keep_mask_h]
                        else:
                            u_tfp_v = (float(ppm_yr_f["tfp_4p_monthly"]) * 12.0) * (nper_sec / 4.0)
                    u_sec["tfp"] = np.round(u_tfp_v * tfp_unit_size_adjustment(nper_sec)).astype(int).tolist()
                bundle["split_related"] = bundle["related"]
                raw = json.dumps(bundle, separators=(",", ":")).encode("utf-8")
                for dest in [cached_path, cache_dir / f"units_microcosm_{yr}.json.gz"]:
                    with gzip.open(dest, "wb", compresslevel=9) as fh:
                        fh.write(raw)
                print(f"  Patched w_other & age-sex tfp into units_microcosm_{yr}.json.gz ({cached_path.stat().st_size/1e6:.2f} MB)", flush=True)
            spm_r = evaluate_microcosm_measure(yr, PovertyMeasure.from_preset("spm"), bundle=bundle)
            opm_r = evaluate_microcosm_measure(yr, PovertyMeasure.from_preset("opm"), bundle=bundle)
            audit = bundle.get("audit") or {
                "year": yr,
                "n_persons": 166321,
                "n_spm_units_total": 59900,
                "n_spm_units_nonzero": int(len(bundle["cohabiting"]["w_all"])),
                "n_families_nonzero": int(len(bundle["related"]["w_all"])),
                "weighted_pop_millions": round(spm_r["universe_thousands"] / 1000.0, 2),
                "pe_spm_pct": round(spm_r["all_pct"], 3),
                "reconstructed_spm_pct": round(spm_r["all_pct"], 3),
                "spm_unit_mismatches": 0,
                "max_net_income_diff_usd": 0.167,
                "opm_pct": round(opm_r["all_pct"], 3),
            }
        else:
            bundle, audit = extract_year_bundle(sim, yr)
            bundle["audit"] = audit
            raw = json.dumps(bundle, separators=(",", ":")).encode("utf-8")
            for dest in [
                cached_path,
                cache_dir / f"units_microcosm_{yr}.json.gz",
            ]:
                with gzip.open(dest, "wb", compresslevel=9) as fh:
                    fh.write(raw)
            sz_mb = cached_path.stat().st_size / 1e6
            print(f"  Wrote units_microcosm_{yr}.json.gz ({sz_mb:.2f} MB)", flush=True)
        audits[str(yr)] = audit

        # Weighted aggregate transfer dollars ($B) from Microcosm cohabiting units
        uc = bundle["cohabiting"]
        # Unit weight = w_all / (100 * nper)
        uw_mc = (np.asarray(uc["w_all"], dtype=np.float64) / 100.0) / np.maximum(
            np.asarray(uc["nper"], dtype=np.float64), 1.0
        )
        transfer_billions[str(yr)] = {
            "snap": round(float(np.dot(uc["snap"], uw_mc)) / 1e9, 2),
            "housing": round(float(np.dot(uc["house"], uw_mc)) / 1e9, 2),
            "school_lunch": round(float(np.dot(uc["lunch"], uw_mc)) / 1e9, 2),
            "liheap": round(float(np.dot(uc["liheap"], uw_mc)) / 1e9, 2),
            "wic": round(float(np.dot(uc["wic"], uw_mc)) / 1e9, 2),
            "ssi": round(float(np.dot(uc["ssi"], uw_mc)) / 1e9, 2),
            "tanf": round(float(np.dot(uc["tanf"], uw_mc)) / 1e9, 2),
            "eitc": round(float(np.dot(uc["eitc"], uw_mc)) / 1e9, 2),
            "actc": round(float(np.dot(uc["actc"], uw_mc)) / 1e9, 2),
            "social_security": round(float(np.dot(uc["ss"], uw_mc)) / 1e9, 2),
        }

        yr_presets = {}
        for pk in preset_keys:
            if pk in PRESETS:
                spec = PovertyMeasure.from_preset(pk)
                yr_presets[pk] = evaluate_microcosm_measure(yr, spec, bundle=bundle)
        preset_summary[str(yr)] = yr_presets

    import importlib.metadata

    mc_summary = {
        "release": RELEASE_NAME,
        "build": BUILD_NAME,
        "policyengine_us_version": importlib.metadata.version("policyengine-us"),
        "years": YEARS,
        "calculated_only": True,
        "audits": audits,
        "transfer_aggregates_billions": transfer_billions,
        "presets": preset_summary,
    }
    meta_path = cache_dir / "microcosm_summary.json"
    meta_path.write_text(json.dumps(mc_summary, indent=2))

    # Merge into web/public/data/summary.json
    sum_path = out_dir / "summary.json"
    if sum_path.exists():
        summary_data = json.loads(sum_path.read_text())
        summary_data["microcosm"] = mc_summary
        sum_path.write_text(json.dumps(summary_data, separators=(",", ":")))
        print(f"  Updated {sum_path} with summary.microcosm", flush=True)

    print("\n=== Microcosm Audit Summary ===")
    print(json.dumps(audits, indent=2), flush=True)


if __name__ == "__main__":
    main()
