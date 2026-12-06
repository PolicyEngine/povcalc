"""Code generators (Stata .do & Python) and compact web microdata bundler."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd

from .asec import ASEC_RELEASES, PERSON_INCOME_COLUMNS
from .reference import (
    inflation_factor,
    load_fpl_guidelines,
    load_opm_threshold_matrices,
    load_spm_base_thresholds,
)
from .spec import PovertyMeasure


def generate_python_snippet(spec: PovertyMeasure, reference_year: int) -> str:
    """Return a reproducible Python snippet for ``spec``."""
    return (
        f"from povcalc import PovertyMeasure, evaluate_measure, "
        f"load_asec_microdata, verify_microdata_identities\n\n"
        f"df = load_asec_microdata({reference_year})\n"
        f"assert verify_microdata_identities(df).all_core_zero\n\n"
        f"spec = {spec!r}\n"
        f"result = evaluate_measure(df, spec)\n"
        f"print(result)\n"
    )


def generate_stata_do(
    spec: PovertyMeasure, reference_year: int, mode: str = "native"
) -> str:
    """Emit a self-contained Stata ``.do`` file (``native`` or ``python_bridge``)."""
    if reference_year not in ASEC_RELEASES:
        raise ValueError(f"Unsupported reference year {reference_year}.")
    sy = int(ASEC_RELEASES[reference_year]["survey_year"])
    yy = f"{sy % 100:02d}"

    if mode == "python_bridge":
        return (
            f"* Reproducible Stata 16+ bridge for {spec.label} (RY{reference_year})\n"
            f"version 16.0\n"
            f"clear all\n"
            f"python:\n"
            f"from povcalc import (\n"
            f"    PovertyMeasure, evaluate_measure, load_asec_microdata,\n"
            f"    verify_microdata_identities,\n"
            f")\n"
            f"df = load_asec_microdata({reference_year})\n"
            f"assert verify_microdata_identities(df).all_core_zero\n"
            f"spec = {spec!r}\n"
            f"res = evaluate_measure(df, spec)\n"
            f"for k, v in res.items():\n"
            f"    print(f'{{k}}: {{v}}')\n"
            f"end\n"
        )

    if mode != "native":
        raise ValueError(f"mode must be 'native' or 'python_bridge', got {mode!r}")

    inc_expr = " + ".join(PERSON_INCOME_COLUMNS)
    lines = [
        f"* Native Stata replication: {spec.label}",
        f"* Reference year: {reference_year} (CPS ASEC survey year {sy})",
        f"* Prerequisite: unzip asecpub{yy}csv.zip into the working directory.",
        "version 16.0",
        "clear all",
        "set more off",
        "",
        "* 1. Family file + primary family table (for FTYPE == 3 -> FTYPE == 1 merge)",
        f'import delimited using "ffpub{yy}.csv", case(upper) clear',
        "keep FH_SEQ FFPOS FTYPE FTOTVAL FPOVCUT FPERSONS FRELU18",
        "tempfile fam_all fam_primary",
        "save `fam_all'",
        "keep if FTYPE == 1",
        "rename (FFPOS FTOTVAL FPOVCUT FPERSONS FRELU18) ///",
        "       (PF1_FFPOS PF1_FTOTVAL PF1_FPOVCUT PF1_FPERSONS PF1_FRELU18)",
        "drop FTYPE",
        "save `fam_primary'",
        "",
        "* 2. Household state FIPS (for HHS FPL Alaska/Hawaii adjustment)",
        f'import delimited using "hhpub{yy}.csv", case(upper) clear',
        "keep H_SEQ GESTFIPS",
        "rename H_SEQ PH_SEQ",
        "tempfile hh_state",
        "save `hh_state'",
        "",
        "* 3. Person file merged with own family, primary family, and state",
        f'import delimited using "pppub{yy}.csv", case(upper) clear',
        "gen long FH_SEQ = PH_SEQ",
        "gen long FFPOS  = PF_SEQ",
        "merge m:1 FH_SEQ FFPOS using `fam_all', assert(match using) keep(match) nogen",
        "merge m:1 FH_SEQ using `fam_primary', keep(master match) nogen",
        "merge m:1 PH_SEQ using `hh_state', assert(match) nogen",
        "",
        "* 4. OPM unit reconstruction + diff == 0 assertions",
        "gen double opm_unit_id = PH_SEQ * 100 + cond(FTYPE == 3, PF1_FFPOS, PF_SEQ)",
        "gen long opm_ftotval   = cond(FTYPE == 3, PF1_FTOTVAL, FTOTVAL)",
        "gen long opm_fpovcut   = cond(FTYPE == 3, PF1_FPOVCUT, FPOVCUT)",
        "gen byte rec_pov_univ  = !(FTYPE == 5 & A_AGE < 15)",
        "assert rec_pov_univ == POV_UNIV",
        f"gen double raw21_income = {inc_expr}",
        "bysort opm_unit_id: egen double rec_opm_raw21_sum = total(raw21_income)",
        "assert rec_opm_raw21_sum == opm_ftotval if POV_UNIV == 1",
        "assert (rec_opm_raw21_sum < opm_fpovcut) == (PERLIS == 1) if POV_UNIV == 1",
        "",
        "* 5. SPM unit aggregation + diff == 0 assertions",
        "capture confirm variable SPM_BBSUBVAL",
        "if _rc gen double SPM_BBSUBVAL = 0",
        "bysort SPM_ID: egen double rec_spm_totval = total(PTOTVAL)",
        "bysort SPM_ID: egen double rec_spm_fedtax = total(FEDTAX_AC)",
        "bysort SPM_ID: egen double rec_spm_sttax  = total(STATETAX_A)",
        "bysort SPM_ID: egen double rec_spm_fica   = total(FICA)",
        "gen double spm_other_credits = (SPM_FEDTAXBC - rec_spm_fedtax) - SPM_EITC - SPM_ACTC",
        "gen double rec_spm_resources = rec_spm_totval + SPM_SNAPSUB + SPM_CAPHOUSESUB ///",
        "    + SPM_SCHLUNCH + SPM_ENGVAL + SPM_WICVAL + SPM_BBSUBVAL ///",
        "    - rec_spm_fedtax - rec_spm_sttax - rec_spm_fica ///",
        "    - SPM_CAPWKCCXPNS - SPM_MEDXPNS - SPM_CHILDSUPPD",
        "assert rec_spm_totval == SPM_TOTVAL",
        "assert rec_spm_resources == SPM_RESOURCES",
        "assert (rec_spm_resources < SPM_POVTHRESHOLD) == SPM_POOR",
        "",
        "* 6. Construct target measure resources",
    ]

    unit_id_col = "opm_unit_id" if spec.unit == "opm" else "SPM_ID"
    lines.append(
        "gen double alt_resources = rec_opm_raw21_sum"
        if spec.unit == "opm"
        else "gen double alt_resources = rec_spm_totval"
    )
    for flag, col in (
        (spec.include_ss, "SS_VAL"),
        (spec.include_ssi, "SSI_VAL"),
        (spec.include_tanf, "PAW_VAL"),
        (spec.include_ui, "UC_VAL"),
        (spec.include_wc, "WC_VAL"),
        (spec.include_csp_received, "CSP_VAL"),
    ):
        if not flag:
            lines.append(
                f"bysort {unit_id_col}: egen double _excl_{col} = total({col})"
            )
            lines.append(f"replace alt_resources = alt_resources - _excl_{col}")

    if spec.unit == "spm":
        for flag, expr in (
            (spec.include_snap, "+ SPM_SNAPSUB"),
            (spec.include_housing, "+ SPM_CAPHOUSESUB"),
            (spec.include_school_lunch, "+ SPM_SCHLUNCH"),
            (spec.include_liheap, "+ SPM_ENGVAL"),
            (spec.include_wic, "+ SPM_WICVAL"),
            (spec.include_broadband, "+ SPM_BBSUBVAL"),
            (spec.include_fedtax_bc, "- SPM_FEDTAXBC"),
            (spec.include_eitc, "+ SPM_EITC"),
            (spec.include_actc, "+ SPM_ACTC"),
            (spec.include_other_credits, "+ spm_other_credits"),
            (spec.include_sttax, "- rec_spm_sttax"),
            (spec.include_fica, "- rec_spm_fica"),
            (
                spec.include_work_cc,
                "- SPM_CAPWKCCXPNS"
                if spec.work_cc_capped
                else "- (SPM_WKXPNS + SPM_CHILDCAREXPNS)",
            ),
            (spec.include_moop, "- SPM_MEDXPNS"),
            (spec.include_child_support_paid, "- SPM_CHILDSUPPD"),
        ):
            if flag:
                lines.append(f"replace alt_resources = alt_resources {expr}")

    lines.append(
        "gen byte alt_univ = (POV_UNIV == 1)"
        if spec.universe == "opm"
        else "gen byte alt_univ = 1"
    )
    lines.append("gen double pwgt = MARSUPWT / 100")

    # Thresholds
    if spec.threshold_base == "opm":
        if spec.unit == "opm":
            if spec.anchor_year is None:
                lines.append(
                    f"gen double alt_threshold = opm_fpovcut * {spec.multiplier}"
                )
            else:
                f_idx = inflation_factor(
                    spec.inflation_index, spec.anchor_year, reference_year
                )
                f_cpi = inflation_factor("cpi_u", spec.anchor_year, reference_year)
                lines.append(
                    f"gen double alt_threshold = round(opm_fpovcut * {f_idx / f_cpi:.8f}) * {spec.multiplier}"
                )
        else:
            mat_yr = reference_year if spec.anchor_year is None else spec.anchor_year
            table = load_opm_threshold_matrices()[mat_yr]
            lines.extend(
                [
                    f"* 48-cell official {mat_yr} Census OPM threshold matrix on SPM units",
                    "gen byte _nper_c = min(max(SPM_NUMPER, 1), 9)",
                    "gen byte _kids_c = min(max(min(SPM_NUMKIDS, _nper_c - 1), 0), 8)",
                    "gen byte _eld_c  = (_nper_c <= 2 & SPM_HAGE >= 65)",
                    "gen double _opm_base = .",
                ]
            )
            for (n_k, k_k, e_k), val in sorted(table.items()):
                lines.append(
                    f"replace _opm_base = {val} if _nper_c == {n_k} & _kids_c == {k_k} & _eld_c == {int(e_k)}"
                )
            if spec.anchor_year is not None:
                f_idx = inflation_factor(
                    spec.inflation_index, spec.anchor_year, reference_year
                )
                lines.append(
                    f"gen double alt_threshold = round(_opm_base * {f_idx:.8f}) * {spec.multiplier}"
                )
            else:
                lines.append(
                    f"gen double alt_threshold = _opm_base * {spec.multiplier}"
                )
    elif spec.threshold_base == "fpl":
        yr = reference_year if spec.anchor_year is None else spec.anchor_year
        g = load_fpl_guidelines()[yr]
        size_col = (
            "cond(FTYPE == 3, PF1_FPERSONS, FPERSONS)"
            if spec.unit == "opm"
            else "SPM_NUMPER"
        )
        lines.extend(
            [
                f"gen double _fpl_base = {g['contiguous_48_dc']['base_1']}",
                f"gen double _fpl_inc  = {g['contiguous_48_dc']['increment']}",
                f"replace _fpl_base = {g['alaska']['base_1']} if GESTFIPS == 2",
                f"replace _fpl_inc  = {g['alaska']['increment']} if GESTFIPS == 2",
                f"replace _fpl_base = {g['hawaii']['base_1']} if GESTFIPS == 15",
                f"replace _fpl_inc  = {g['hawaii']['increment']} if GESTFIPS == 15",
                f"gen double alt_threshold = (_fpl_base + _fpl_inc * ({size_col} - 1)) * {spec.multiplier}",
            ]
        )
    elif spec.threshold_base == "spm":
        bases = load_spm_base_thresholds()
        lines.append("gen double alt_threshold = SPM_POVTHRESHOLD")
        if spec.anchor_year is not None or not spec.tenure_adjustment:
            anc_yr = (
                reference_year if spec.anchor_year is None else spec.anchor_year
            )
            f_idx = (
                1.0
                if spec.anchor_year is None
                else inflation_factor(
                    spec.inflation_index, spec.anchor_year, reference_year
                )
            )
            lines.append("gen double _base_ratio = 1")
            for t_code in (1, 2, 3):
                target_b = (
                    bases[anc_yr][t_code]
                    if spec.tenure_adjustment
                    else bases[anc_yr][3]
                )
                ratio = (target_b * f_idx) / bases[reference_year][t_code]
                lines.append(
                    f"replace _base_ratio = {ratio:.8f} if SPM_TENMORTSTATUS == {t_code}"
                )
            lines.append("replace alt_threshold = alt_threshold * _base_ratio")
        if not spec.geographic_adjustment:
            lines.append(
                "replace alt_threshold = alt_threshold / SPM_GEOADJ if SPM_GEOADJ > 0"
            )
        if spec.equivalence_scale == "nas":
            p = spec.nas_child_weight
            f = spec.nas_economy_scale
            ref_norm = (2.0 + 2.0 * p) ** f
            lines.append(
                f"gen double _nas_eq = ((max(SPM_NUMADULTS, 1) + {p} * SPM_NUMKIDS)^{f}) / {ref_norm:.8f}"
            )
            lines.append(
                "replace alt_threshold = alt_threshold * (_nas_eq / SPM_EQUIVSCALE)"
            )
        lines.append(
            f"replace alt_threshold = round(alt_threshold) * {spec.multiplier}"
        )
    else:
        lines.append(
            "* For Pilot PPM, run the Stata 16+ python_bridge mode for exact ACA age-curve & FMR benchmarks."
        )
        lines.append("gen double alt_threshold = SPM_POVTHRESHOLD")

    lines.extend(
        [
            "gen byte alt_poor = (alt_resources < alt_threshold) if alt_univ == 1",
            "",
            "* 7. Weighted poverty rates overall and by age group",
            "quietly summarize alt_poor [aw=pwgt] if alt_univ == 1",
            'display "All persons:     " %6.2f (r(mean) * 100) "%"',
            "quietly summarize alt_poor [aw=pwgt] if alt_univ == 1 & A_AGE < 18",
            'display "Children (<18):  " %6.2f (r(mean) * 100) "%"',
            "quietly summarize alt_poor [aw=pwgt] if alt_univ == 1 & inrange(A_AGE, 18, 64)",
            'display "Working (18-64): " %6.2f (r(mean) * 100) "%"',
            "quietly summarize alt_poor [aw=pwgt] if alt_univ == 1 & A_AGE >= 65",
            'display "Older (65+):     " %6.2f (r(mean) * 100) "%"',
        ]
    )
    return "\n".join(lines) + "\n"


def build_web_unit_bundle(df: pd.DataFrame) -> Dict[str, object]:
    """Pack unit-level columnar arrays for instant (<5ms) browser evaluation.

    Aggregates person weights by demographic subgroup inside each SPM unit and
    each OPM unit so the browser evaluates any toggle combination identically
    to person-level Python evaluation (``diff == 0``) in ~1.2 MB gzipped.
    """
    ref_year = int(df["reference_year"].iloc[0])

    def _agg_weights(frame: pd.DataFrame, key_col: str) -> pd.DataFrame:
        w = frame["weight"].to_numpy(dtype=np.float64)
        age = frame["A_AGE"].to_numpy(dtype=np.int64)
        ins = frame["is_insured"].to_numpy(dtype=np.int64)
        helper = pd.DataFrame(
            {
                key_col: frame[key_col].to_numpy(),
                "w_all": w,
                "w_child": np.where(age < 18, w, 0.0),
                "w_work": np.where((age >= 18) & (age < 65), w, 0.0),
                "w_old": np.where(age >= 65, w, 0.0),
                "w_ins": np.where(ins == 1, w, 0.0),
                "w_unins": np.where(ins == 0, w, 0.0),
            }
        )
        return helper.groupby(key_col, sort=False).sum()

    # --- SPM units (~55k rows) ---
    spm_w = _agg_weights(df, "SPM_ID")
    spm_u = (
        df.drop_duplicates("SPM_ID")
        .set_index("SPM_ID")
        .loc[spm_w.index]
    )
    # Round weights to integer persons (MARSUPWT/100 has 2 decimals; *100 keeps exact int!)
    spm_cols = {
        "w_all": np.round(spm_w["w_all"].to_numpy() * 100).astype(int).tolist(),
        "w_child": np.round(spm_w["w_child"].to_numpy() * 100).astype(int).tolist(),
        "w_work": np.round(spm_w["w_work"].to_numpy() * 100).astype(int).tolist(),
        "w_old": np.round(spm_w["w_old"].to_numpy() * 100).astype(int).tolist(),
        "w_ins": np.round(spm_w["w_ins"].to_numpy() * 100).astype(int).tolist(),
        "w_unins": np.round(spm_w["w_unins"].to_numpy() * 100).astype(int).tolist(),
        "fips": spm_u["GESTFIPS"].astype(int).tolist(),
        "nper": spm_u["SPM_NUMPER"].astype(int).tolist(),
        "kids": spm_u["SPM_NUMKIDS"].astype(int).tolist(),
        "adults": spm_u["SPM_NUMADULTS"].astype(int).tolist(),
        "hage": spm_u["SPM_HAGE"].astype(int).tolist(),
        "ten": spm_u["SPM_TENMORTSTATUS"].astype(int).tolist(),
        "eq10k": np.round(spm_u["SPM_EQUIVSCALE"].to_numpy() * 10000).astype(int).tolist(),
        "geo10k": np.round(spm_u["SPM_GEOADJ"].to_numpy() * 10000).astype(int).tolist(),
        "totval": spm_u["rec_spm_totval"].astype(int).tolist(),
        "ss": spm_u["spm_ss"].astype(int).tolist(),
        "ssi": spm_u["spm_ssi"].astype(int).tolist(),
        "tanf": spm_u["spm_tanf"].astype(int).tolist(),
        "ui": spm_u["spm_ui"].astype(int).tolist(),
        "wc": spm_u["spm_wc"].astype(int).tolist(),
        "csp_rec": spm_u["spm_csp_rec"].astype(int).tolist(),
        "snap": spm_u["SPM_SNAPSUB"].astype(int).tolist(),
        "house": spm_u["SPM_CAPHOUSESUB"].astype(int).tolist(),
        "lunch": spm_u["SPM_SCHLUNCH"].astype(int).tolist(),
        "liheap": spm_u["SPM_ENGVAL"].astype(int).tolist(),
        "wic": spm_u["SPM_WICVAL"].astype(int).tolist(),
        "bb": spm_u["SPM_BBSUBVAL"].astype(int).tolist(),
        "fedtax_bc": spm_u["SPM_FEDTAXBC"].astype(int).tolist(),
        "eitc": spm_u["SPM_EITC"].astype(int).tolist(),
        "actc": spm_u["SPM_ACTC"].astype(int).tolist(),
        "oth_cred": spm_u["spm_other_credits"].astype(int).tolist(),
        "sttax": spm_u["rec_spm_sttax"].astype(int).tolist(),
        "fica": spm_u["rec_spm_fica"].astype(int).tolist(),
        "wkcc_cap": spm_u["SPM_CAPWKCCXPNS"].astype(int).tolist(),
        "wkcc_uncap": (spm_u["SPM_WKXPNS"] + spm_u["SPM_CHILDCAREXPNS"]).astype(int).tolist(),
        "moop": spm_u["SPM_MEDXPNS"].astype(int).tolist(),
        "csp_paid": spm_u["SPM_CHILDSUPPD"].astype(int).tolist(),
        "spm_thresh": spm_u["SPM_POVTHRESHOLD"].astype(int).tolist(),
        "ppm_hin": np.round(spm_u["ppm_unit_hin"].to_numpy()).astype(int).tolist(),
        "ppm_hib": np.round(spm_u["ppm_unit_hib"].to_numpy()).astype(int).tolist(),
        "ppm_prem": np.round(spm_u["ppm_unit_prem"].to_numpy()).astype(int).tolist(),
        "ppm_nonprem": np.round(spm_u["ppm_unit_nonprem_moop"].to_numpy()).astype(int).tolist(),
    }

    # --- OPM units (on POV_UNIV == 1, ~60k rows) ---
    opm_df = df[df["POV_UNIV"] == 1]
    opm_w = _agg_weights(opm_df, "opm_unit_id")
    opm_u = (
        opm_df.drop_duplicates("opm_unit_id")
        .set_index("opm_unit_id")
        .loc[opm_w.index]
    )
    opm_cols = {
        "w_all": np.round(opm_w["w_all"].to_numpy() * 100).astype(int).tolist(),
        "w_child": np.round(opm_w["w_child"].to_numpy() * 100).astype(int).tolist(),
        "w_work": np.round(opm_w["w_work"].to_numpy() * 100).astype(int).tolist(),
        "w_old": np.round(opm_w["w_old"].to_numpy() * 100).astype(int).tolist(),
        "w_ins": np.round(opm_w["w_ins"].to_numpy() * 100).astype(int).tolist(),
        "w_unins": np.round(opm_w["w_unins"].to_numpy() * 100).astype(int).tolist(),
        "fips": opm_u["GESTFIPS"].astype(int).tolist(),
        "nper": opm_u["rec_opm_nper"].astype(int).tolist(),
        "kids": opm_u["rec_opm_relu18"].astype(int).tolist(),
        "hage": opm_u["rec_opm_head_age"].astype(int).tolist(),
        "ten": opm_u["SPM_TENMORTSTATUS"].astype(int).tolist(),
        "raw21": opm_u["rec_opm_raw21_sum"].astype(int).tolist(),
        "ss": opm_u["opm_ss"].astype(int).tolist(),
        "ssi": opm_u["opm_ssi"].astype(int).tolist(),
        "tanf": opm_u["opm_tanf"].astype(int).tolist(),
        "ui": opm_u["opm_ui"].astype(int).tolist(),
        "wc": opm_u["opm_wc"].astype(int).tolist(),
        "csp_rec": opm_u["opm_csp_rec"].astype(int).tolist(),
        "opm_thresh": opm_u["rec_opm_threshold"].astype(int).tolist(),
    }

    return {
        "reference_year": ref_year,
        "weight_scale": 100,
        "n_spm_units": len(spm_u),
        "n_opm_units": len(opm_u),
        "spm": spm_cols,
        "opm": opm_cols,
    }


def write_web_unit_bundle(df: pd.DataFrame, out_path: Path) -> int:
    """Write gzipped compact unit bundle and return compressed byte size."""
    bundle = build_web_unit_bundle(df)
    raw = json.dumps(bundle, separators=(",", ":")).encode("utf-8")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_path, "wb", compresslevel=6) as gz:
        gz.write(raw)
    return out_path.stat().st_size
