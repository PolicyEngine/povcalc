"""Code generators (Stata .do & Python) and compact web microdata bundler."""

from __future__ import annotations

import gzip
import json
from copy import deepcopy
from dataclasses import fields
from pathlib import Path
from typing import Dict, Mapping, Optional

import numpy as np
import pandas as pd

from .asec import (
    ASEC_RELEASES,
    CORRECTED_COLUMNS,
    CORRECTED_SPM_EXTRACTS,
    FAMILY_NUMBER_LIMIT,
    HOUSEHOLD_NUMBER_LIMIT,
    PERSON_INCOME_COLUMNS,
)
from .engine import (
    TAX_OVERLAY_COLUMNS,
    TRANSFER_OVERLAY_COLUMNS,
    _adjusts_housing_subsidy,
    _align_and_sum_overlay,
    _custom_unit_head_inputs,
    _is_default_bls_ce_basket,
    _validate_transfer_overlay,
    check_spec,
    load_cached_overlays,
)
from .household import HOUSEHOLD_MEMBERSHIP_COLUMNS, household_membership
from .reference import (
    CE_CHOICE_FIELDS,
    REFERENCE_YEARS,
    census_geoadj_housing_shares,
    inflation_factor,
    load_ce_components,
    load_fpl_guidelines,
    load_hipm_benchmarks,
    load_inflation_indices,
    load_methods,
    load_opm_threshold_matrices,
    load_pe_parameters,
    load_spm_all_tenure_bases,
    load_spm_base_thresholds,
    lookup_opm_thresholds,
)
from .spec import PovertyMeasure


def build_web_reference() -> dict:
    """Assemble the reference tables used by the browser engine."""
    opm_mats = {
        str(yr): {f"{n}|{k}|{int(e)}": v for (n, k, e), v in mat.items()}
        for yr, mat in load_opm_threshold_matrices().items()
    }
    # Export the shares behind SPM_GEOADJ alongside the basket shares.
    components = deepcopy(load_ce_components())
    for year, row in components["years"].items():
        row["census_geoadj_housing_shares"] = dict(
            census_geoadj_housing_shares(int(year))
        )
    return {
        "reference_years": list(REFERENCE_YEARS),
        "inflation_indices": load_inflation_indices(),
        "opm_thresholds": opm_mats,
        "fpl_guidelines": {
            str(yr): v for yr, v in load_fpl_guidelines().items()
        },
        "spm_all_tenure_bases": {
            str(yr): base for yr, base in load_spm_all_tenure_bases().items()
        },
        "spm_base_thresholds": {
            str(yr): {str(k): v for k, v in d.items()}
            for yr, d in load_spm_base_thresholds().items()
        },
        "hipm_benchmarks": {
            "years": {
                year: {"aca_silver_40_monthly": data["aca_silver_40_monthly"]}
                for year, data in load_hipm_benchmarks()["years"].items()
            }
        },
        "ce_components": components,
        "pe_parameters": load_pe_parameters(),
        "methods": load_methods(),
    }


def _spec_literal(spec: PovertyMeasure) -> str:
    """``repr(spec)`` without CE choice fields left at BLS's choices.

    Code for BLS's choices then runs on a povcalc without CE choices too.
    """
    ce_fields = {name for name, _ in CE_CHOICE_FIELDS}
    parts = []
    for field in fields(spec):
        # Retired constructor fields have repr=False.
        if not field.repr:
            continue
        value = getattr(spec, field.name)
        if field.name in ce_fields and value == field.default:
            continue
        if isinstance(value, np.generic):
            value = value.item()
        parts.append(f"{field.name}={value!r}")
    return f"{type(spec).__name__}({', '.join(parts)})"


def generate_python_snippet(spec: PovertyMeasure, reference_year: int) -> str:
    """Return a reproducible Python snippet for ``spec``.

    Raises ``ValueError`` for specs the engine refuses.
    """
    check_spec(spec, reference_year)
    return (
        f"from povcalc import PovertyMeasure, evaluate_measure, "
        f"load_asec_microdata, verify_microdata_identities\n\n"
        f"df = load_asec_microdata({reference_year})\n"
        f"assert verify_microdata_identities(df).all_core_zero\n\n"
        f"spec = {_spec_literal(spec)}\n"
        f"result = evaluate_measure(df, spec)\n"
        f"print(result)\n"
    )


def _reported_share_lines(var: str, value: str, nper: str) -> list[str]:
    """Allocate a household's reported dollars to a unit as the engine does.

    Default missing household amounts to zero, as the loader does.
    The engine computes ``np.round(value * (nper / hh_nper))``, which rounds
    halves to even; Stata's ``round()`` rounds them up.
    """
    return [
        f"gen double {var}_x = cond({value} >= ., 0, {value}) * ({nper} / _hh_nper)",
        f"gen double {var} = cond({var}_x - floor({var}_x) == 0.5, "
        f"2 * round({var}_x / 2), round({var}_x))",
    ]


def generate_stata_do(
    spec: PovertyMeasure, reference_year: int, mode: str = "native"
) -> str:
    """Emit a self-contained Stata ``.do`` file (``native`` or ``python_bridge``)."""
    if spec.is_household_unit:
        raise ValueError("Stata export does not support household units.")
    if mode not in ("native", "python_bridge"):
        raise ValueError(
            f"mode must be 'native' or 'python_bridge', got {mode!r}"
        )

    use_cohab = spec.is_full_cohabiting_unit
    if (
        mode == "native"
        and not use_cohab
        and spec.requires_cohabiting_unit_columns
    ):
        # The engine refuses these specs: Census publishes in-kind values and
        # work, childcare and child support expenses only per SPM unit.
        remedies = ["pool related subfamilies and all three cohabiting groups"]
        if not (
            spec.deduct_work_and_childcare or spec.deduct_child_support_paid
        ):
            remedies.append("use transfer_source='reported_dollars_only'")
        raise ValueError(
            "Census in-kind values and work, childcare and child support "
            "expenses exist only for the full cohabiting unit, so povcalc "
            f"cannot compute or export this spec; {' or '.join(remedies)}."
        )
    check_spec(spec, reference_year)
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
            f"spec = {_spec_literal(spec)}\n"
            f"res = evaluate_measure(df, spec)\n"
            f"for k, v in res.items():\n"
            f"    print(f'{{k}}: {{v}}')\n"
            f"end\n"
        )

    sy = int(ASEC_RELEASES[reference_year]["survey_year"])
    yy = f"{sy % 100:02d}"
    inc_expr = " + ".join(PERSON_INCOME_COLUMNS)
    # Preserve SPM_GEOADJ precision before rounding an uprated guideline.
    person_import_options = "case(upper) clear"
    if (
        spec.threshold_structure == "administrative_guideline"
        and spec.geographic_adjustment == "acs_rent_index"
    ):
        person_import_options = "case(upper) asdouble clear"
    unsupported: list[str] = []
    if not spec.pool_related_subfamilies:
        unsupported.append(
            "split-family units (native Stata uses pooled-family cutoffs "
            "or demographics for thresholds)"
        )
    elif not use_cohab and not spec.is_related_family_unit:
        unsupported.append(
            "partial pooling (native Stata uses the related family)"
        )
    if spec.uses_any_tax and spec.tax_model != "census_tax_model":
        unsupported.append(
            f"tax_model='{spec.tax_model}' (native Stata uses Census Tax Model)"
        )
    if spec.transfer_source == "policyengine":
        unsupported.append(
            "transfer_source='policyengine' (native Stata uses CPS ASEC reported transfers)"
        )
    if (
        spec.include_health_insurance_benefit
        or spec.include_health_insurance_need
    ):
        unsupported.append(
            "health-inclusive accounting (povcalc's public-use HIPM approximation: ACA SLCSP + CMS Medicare benchmarks)"
        )
    adjusts_subsidy = _adjusts_housing_subsidy(spec, reference_year)
    recovers_rent = False
    if spec.threshold_structure == "component_basket":
        if spec.harmonize_ce_methodology or not _is_default_bls_ce_basket(
            spec
        ):
            unsupported.append("custom BLS CE component shares/toggles")
            recovers_rent = spec.geographic_adjustment == "acs_rent_index"
        if spec.uses_ce_choices:
            unsupported.append(
                f"CE threshold choices {spec.ce_choice_key} "
                "(spm-calculator CE choice ratios)"
            )
        if not use_cohab:
            unsupported.append(
                "component basket thresholds for related families "
                "(native Stata starts from the cohabiting-unit cutoff)"
            )
        elif spec.effective_equivalence_scale == "linear_per_person":
            unsupported.append(
                "linear_per_person equivalence scale "
                "(native Stata uses the published SPM scale)"
            )
        elif spec.threshold_multiplier != 0 and (
            spec.anchor_year not in (None, reference_year)
            or not spec.housing_tenure_split
            or spec.geographic_adjustment == "none"
            or spec.equivalence_scale == "nas_two_parameter"
        ):
            unsupported.append(
                "recomputed SPM thresholds "
                "(native Stata coefficients and dollar rounding can differ)"
            )
    elif spec.threshold_structure == "orshansky_food_multiplier":
        if spec.geographic_adjustment == "acs_rent_index":
            unsupported.append("acs_rent_index on Orshansky thresholds")
        if not use_cohab and spec.anchor_year not in (None, reference_year):
            unsupported.append(
                "anchored Orshansky thresholds for related families "
                "(native Stata starts from the current-year Census cutoff)"
            )
        if not use_cohab and not spec.exclude_unrelated_children_under_15:
            unsupported.append(
                "outside the official poverty universe, related-family "
                "Orshansky cutoffs may be unavailable in the Census file"
            )
    if (
        spec.geographic_adjustment == "alaska_hawaii"
        and spec.threshold_structure != "administrative_guideline"
    ):
        unsupported.append(
            "alaska_hawaii geographic adjustment on non-FPL threshold"
        )

    if adjusts_subsidy:
        unsupported.append("recomputing the housing subsidy cap")
    if recovers_rent:
        unsupported.append("recovering the ACS rent index for a custom basket")
    lines = [
        f"* Native Stata replication: {spec.label}",
        f"* Reference year: {reference_year} (CPS ASEC survey year {sy})",
    ]
    if unsupported:
        lines.extend(
            [
                "*",
                "* WARNING: This specification includes options that cannot be replicated",
                "* faithfully by this native Stata export:",
                *[f"*   - {u}" for u in unsupported],
                "* Use generate_stata_do(spec, year, mode='python_bridge') or Python povcalc",
                "* for exact replication of these options.",
            ]
        )
    if adjusts_subsidy or recovers_rent:
        lines.extend(
            [
                'display as error "Use the Stata Python bridge for this housing adjustment."',
                "exit 198",
            ]
        )
        return "\n".join(lines) + "\n"
    lines.extend(
        [
            f"* Prerequisite: unzip asecpub{yy}csv.zip into the working directory.",
            *(
                [
                    "*   This zip stores its CSVs in cpspb/asec/prod/data/2019/; "
                    "move them up."
                ]
                if yy == "19"
                else []
            ),
            "* IPUMS-CPS crosswalk: MARSUPWT/100 -> ASECWT, SPM_ID -> SPMFAMUNIT,",
            "*   SPM_POVTHRESHOLD -> SPMTHRESH, SPM_RESOURCES -> SPMTOTRES, PERLIS==1 -> OFFPOV==1.",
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
            "* 2. Household state FIPS and reported SNAP/LIHEAP",
            f'import delimited using "hhpub{yy}.csv", case(upper) clear',
            "keep H_SEQ GESTFIPS HFDVAL HENGVAL",
            "rename H_SEQ PH_SEQ",
            "tempfile hh_state",
            "save `hh_state'",
            "",
            "* 3. Person file merged with own family, primary family, and state",
            f'import delimited using "pppub{yy}.csv", {person_import_options}',
            "gen long FH_SEQ = PH_SEQ",
            "gen long FFPOS  = PF_SEQ",
            "merge m:1 FH_SEQ FFPOS using `fam_all', assert(match using) keep(match) nogen",
            "merge m:1 FH_SEQ using `fam_primary', keep(master match) nogen",
            # hhpub also lists households with no person records.
            "merge m:1 PH_SEQ using `hh_state', assert(match using) keep(match) nogen",
            "",
            "* 4. Related-family reconstruction + diff == 0 assertions",
            f"assert PH_SEQ >= 0 & PH_SEQ < {HOUSEHOLD_NUMBER_LIMIT} & PH_SEQ == floor(PH_SEQ)",
            f"assert PF_SEQ >= 0 & PF_SEQ < {FAMILY_NUMBER_LIMIT} & PF_SEQ == floor(PF_SEQ)",
            f"gen double rel_unit_id = PH_SEQ * {FAMILY_NUMBER_LIMIT} + cond(FTYPE == 3, PF1_FFPOS, PF_SEQ)",
            "gen long rel_ftotval   = cond(FTYPE == 3, PF1_FTOTVAL, FTOTVAL)",
            "gen long rel_fpovcut   = cond(FTYPE == 3, PF1_FPOVCUT, FPOVCUT)",
            "gen byte rec_pov_univ  = !(FTYPE == 5 & A_AGE < 15)",
            "assert rec_pov_univ == POV_UNIV",
            f"gen double raw21_income = {inc_expr}",
            "bysort rel_unit_id: egen double rec_rel_raw21_sum = total(raw21_income)",
            "assert rec_rel_raw21_sum == rel_ftotval if POV_UNIV == 1",
            "assert (rec_rel_raw21_sum < rel_fpovcut) == (rel_ftotval < rel_fpovcut) if POV_UNIV == 1",
            "",
            "* 5. Cohabiting-unit aggregation + diff == 0 assertions (2019-2025 safe)",
            "capture confirm variable SPM_BBSUBVAL",
            "if _rc gen double SPM_BBSUBVAL = 0",
            "bysort SPM_ID: egen double rec_cohab_totval = total(PTOTVAL)",
            "gen double cohab_other_credits = (SPM_FEDTAXBC - SPM_FEDTAX) - SPM_EITC - SPM_ACTC",
            "gen double rec_cohab_resources = rec_cohab_totval + SPM_SNAPSUB + SPM_CAPHOUSESUB ///",
            "    + SPM_SCHLUNCH + SPM_ENGVAL + SPM_WICVAL + SPM_BBSUBVAL ///",
            "    - SPM_FEDTAX - SPM_STTAX - SPM_FICA ///",
            "    - SPM_CAPWKCCXPNS - SPM_MEDXPNS - SPM_CHILDSUPPD",
            "assert rec_cohab_totval == SPM_TOTVAL",
            "assert rec_cohab_resources == SPM_RESOURCES",
            "assert (rec_cohab_resources < SPM_POVTHRESHOLD) == SPM_POOR",
            "",
            "* 6. Construct target measure resources",
        ]
    )

    if use_cohab:
        unit_col = "SPM_ID"
        lines.append("gen double alt_resources = rec_cohab_totval")
    elif not spec.pool_related_subfamilies:
        unit_col = "split_unit_id"
        lines.extend(
            [
                "capture confirm variable A_FAMTYP",
                "if _rc gen byte A_FAMTYP = -1",
                "capture confirm variable A_FAMNUM",
                "if _rc gen long A_FAMNUM = PF_SEQ",
                f"assert A_FAMNUM >= 0 & A_FAMNUM < {FAMILY_NUMBER_LIMIT} & A_FAMNUM == floor(A_FAMNUM) if A_FAMTYP == 3",
                f"gen double split_unit_id = 2 * (PH_SEQ * {FAMILY_NUMBER_LIMIT} + cond(A_FAMTYP == 3, A_FAMNUM, PF_SEQ)) + (A_FAMTYP == 3)",
                "bysort split_unit_id: egen double alt_resources = total(raw21_income)",
            ]
        )
    else:
        unit_col = "rel_unit_id"
        lines.append("gen double alt_resources = rec_rel_raw21_sum")

    for flag, col in (
        (spec.include_social_security, "SS_VAL"),
        (spec.include_ssi, "SSI_VAL"),
        (spec.include_tanf, "PAW_VAL"),
        (spec.include_unemployment_insurance, "UC_VAL"),
        (spec.include_workers_comp, "WC_VAL"),
        (spec.include_child_support_received, "CSP_VAL"),
    ):
        if not flag:
            lines.append(
                f"bysort {unit_col}: egen double _excl_{col} = total({col})"
            )
            lines.append(
                f"replace alt_resources = alt_resources - _excl_{col}"
            )

    if use_cohab:
        if spec.transfer_source == "reported_dollars_only":
            lines.extend(
                [
                    "* Reported-only transfers: survey-reported HFDVAL/HENGVAL allocated by unit share",
                    "bysort PH_SEQ: gen long _hh_nper = _N",
                    *_reported_share_lines(
                        "_rep_snap", "HFDVAL", "SPM_NUMPER"
                    ),
                    *_reported_share_lines(
                        "_rep_liheap", "HENGVAL", "SPM_NUMPER"
                    ),
                ]
            )
            inkind_pairs = (
                (spec.include_snap, "+ _rep_snap"),
                (spec.include_liheap, "+ _rep_liheap"),
            )
        else:
            inkind_pairs = (
                (spec.include_snap, "+ SPM_SNAPSUB"),
                (spec.include_housing_subsidies, "+ SPM_CAPHOUSESUB"),
                (spec.include_school_lunch, "+ SPM_SCHLUNCH"),
                (spec.include_liheap, "+ SPM_ENGVAL"),
                (spec.include_wic, "+ SPM_WICVAL"),
                (spec.include_broadband_subsidies, "+ SPM_BBSUBVAL"),
            )
        for flag, expr in (
            *inkind_pairs,
            (spec.include_federal_income_tax, "- SPM_FEDTAXBC"),
            (spec.include_eitc, "+ SPM_EITC"),
            (spec.include_refundable_ctc, "+ SPM_ACTC"),
            (spec.include_other_refundable_credits, "+ cohab_other_credits"),
            (spec.include_state_income_tax, "- SPM_STTAX"),
            (spec.include_payroll_tax, "- SPM_FICA"),
            (
                spec.deduct_work_and_childcare,
                "- SPM_CAPWKCCXPNS"
                if spec.cap_work_and_childcare
                else "- (SPM_WKXPNS + SPM_CHILDCAREXPNS)",
            ),
            (spec.deduct_medical_oop, "- SPM_MEDXPNS"),
            (spec.deduct_child_support_paid, "- SPM_CHILDSUPPD"),
        ):
            if flag:
                lines.append(f"replace alt_resources = alt_resources {expr}")
    else:
        # Support taxes, refundable credits, and MOOP on related/split family units
        if any(
            [
                spec.include_federal_income_tax,
                spec.include_eitc,
                spec.include_refundable_ctc,
                spec.include_other_refundable_credits,
                spec.include_state_income_tax,
                spec.include_payroll_tax,
            ]
        ):
            lines.extend(
                [
                    f"bysort {unit_col}: egen double _u_fed_bc = total(FEDTAX_BC)",
                    f"bysort {unit_col}: egen double _u_fed_ac = total(FEDTAX_AC)",
                    f"bysort {unit_col}: egen double _u_eitc   = total(EIT_CRED)",
                    f"bysort {unit_col}: egen double _u_actc   = total(ACTC_CRD)",
                    "gen double _u_oth_cred = (_u_fed_bc - _u_fed_ac) - _u_eitc - _u_actc",
                    f"bysort {unit_col}: egen double _u_sttax  = total(STATETAX_A)",
                    f"bysort {unit_col}: egen double _u_fica   = total(FICA)",
                ]
            )
            for flag, expr in (
                (spec.include_federal_income_tax, "- _u_fed_bc"),
                (spec.include_eitc, "+ _u_eitc"),
                (spec.include_refundable_ctc, "+ _u_actc"),
                (spec.include_other_refundable_credits, "+ _u_oth_cred"),
                (spec.include_state_income_tax, "- _u_sttax"),
                (spec.include_payroll_tax, "- _u_fica"),
            ):
                if flag:
                    lines.append(
                        f"replace alt_resources = alt_resources {expr}"
                    )
        if spec.deduct_medical_oop:
            lines.extend(
                [
                    "capture confirm variable PEMCPREM",
                    "if _rc gen double PEMCPREM = 0",
                    f"bysort {unit_col}: egen double _u_moop = total(PHIP_VAL + PEMCPREM + PMED_VAL + POTC_VAL)",
                    "replace alt_resources = alt_resources - _u_moop",
                ]
            )
        if spec.transfer_source == "reported_dollars_only" and (
            spec.include_snap or spec.include_liheap
        ):
            lines.extend(
                [
                    "bysort PH_SEQ: gen long _hh_nper = _N",
                    f"bysort {unit_col}: gen long _u_nper_tr = _N",
                    *_reported_share_lines(
                        "_rep_snap", "HFDVAL", "_u_nper_tr"
                    ),
                    *_reported_share_lines(
                        "_rep_liheap", "HENGVAL", "_u_nper_tr"
                    ),
                ]
            )
            if spec.include_snap:
                lines.append(
                    "replace alt_resources = alt_resources + _rep_snap"
                )
            if spec.include_liheap:
                lines.append(
                    "replace alt_resources = alt_resources + _rep_liheap"
                )

    lines.append(
        "gen byte alt_univ = (POV_UNIV == 1)"
        if spec.exclude_unrelated_children_under_15
        else "gen byte alt_univ = 1"
    )
    lines.append("gen double pwgt = MARSUPWT / 100")

    mult = spec.threshold_multiplier
    if spec.threshold_structure == "orshansky_food_multiplier":
        if not use_cohab:
            if spec.anchor_year is None or (
                spec.anchor_year == 2021 and spec.inflation_index == "cpi_u"
            ):
                lines.append(
                    f"gen double alt_threshold = rel_fpovcut * {mult}"
                )
            else:
                f_idx = inflation_factor(
                    spec.inflation_index, spec.anchor_year, reference_year
                )
                f_cpi = inflation_factor(
                    "cpi_u", spec.anchor_year, reference_year
                )
                lines.append(
                    f"gen double alt_threshold = round(rel_fpovcut * {f_idx / f_cpi:.8f}) * {mult}"
                )
        else:
            mat_yr = (
                reference_year
                if spec.anchor_year is None
                else spec.anchor_year
            )
            table = load_opm_threshold_matrices()[mat_yr]
            lines.extend(
                [
                    "gen byte _nper_c = min(max(SPM_NUMPER, 1), 9)",
                    "gen byte _kids_c = min(max(min(SPM_NUMKIDS, _nper_c - 1), 0), 8)",
                    "gen byte _eld_c  = (_nper_c <= 2 & SPM_HAGE >= 65)",
                    "gen double _orsh_base = .",
                ]
            )
            for (n_k, k_k, e_k), val in sorted(table.items()):
                lines.append(
                    f"replace _orsh_base = {val} if _nper_c == {n_k} & _kids_c == {k_k} & _eld_c == {int(e_k)}"
                )
            if spec.anchor_year is not None:
                f_idx = inflation_factor(
                    spec.inflation_index, spec.anchor_year, reference_year
                )
                lines.append(
                    f"gen double alt_threshold = round(_orsh_base * {f_idx!r}) * {mult}"
                )
            else:
                lines.append(f"gen double alt_threshold = _orsh_base * {mult}")
    elif spec.threshold_structure == "administrative_guideline":
        yr = reference_year if spec.anchor_year is None else spec.anchor_year
        g = load_fpl_guidelines()[yr]
        size_col = (
            "SPM_NUMPER"
            if use_cohab
            else "cond(FTYPE == 3, PF1_FPERSONS, FPERSONS)"
        )
        lines.extend(
            [
                f"gen double _hhs_base = {g['contiguous_48_dc']['base_1']}",
                f"gen double _hhs_inc  = {g['contiguous_48_dc']['increment']}",
            ]
        )
        if spec.geographic_adjustment == "alaska_hawaii":
            for fips, region in ((2, "alaska"), (15, "hawaii")):
                lines.extend(
                    [
                        f"replace _hhs_base = {g[region]['base_1']} if GESTFIPS == {fips}",
                        f"replace _hhs_inc  = {g[region]['increment']} if GESTFIPS == {fips}",
                    ]
                )
        lines.append(
            f"gen double _hhs_guideline = _hhs_base + _hhs_inc * max({size_col} - 1, 0)"
        )
        if spec.geographic_adjustment == "acs_rent_index":
            lines.append(
                "replace _hhs_guideline = _hhs_guideline * SPM_GEOADJ"
            )
        if yr != reference_year:
            factor = inflation_factor(spec.inflation_index, yr, reference_year)
            lines.append(
                f"replace _hhs_guideline = round(_hhs_guideline * {factor!r})"
            )
        lines.append(f"gen double alt_threshold = _hhs_guideline * {mult}")
    elif (
        spec.threshold_structure == "component_basket"
        and not spec.include_health_insurance_need
    ):
        bases = load_spm_base_thresholds()
        lines.append("gen double alt_threshold = SPM_POVTHRESHOLD")
        if spec.anchor_year is not None or not spec.housing_tenure_split:
            anc_yr = (
                reference_year
                if spec.anchor_year is None
                else spec.anchor_year
            )
            f_idx = (
                1.0
                if spec.anchor_year is None
                else inflation_factor(
                    spec.inflation_index, spec.anchor_year, reference_year
                )
            )
            asec_pooled = load_spm_all_tenure_bases()[anc_yr]
            lines.append("gen double _base_ratio = 1")
            for t_code in (1, 2, 3):
                target_b = (
                    bases[anc_yr][t_code]
                    if spec.housing_tenure_split
                    else asec_pooled
                )
                ratio = (target_b * f_idx) / bases[reference_year][t_code]
                lines.append(
                    f"replace _base_ratio = {ratio:.8f} if SPM_TENMORTSTATUS == {t_code}"
                )
            lines.append("replace alt_threshold = alt_threshold * _base_ratio")
        if spec.geographic_adjustment == "none":
            lines.append(
                "replace alt_threshold = alt_threshold / SPM_GEOADJ if SPM_GEOADJ > 0"
            )
        if spec.equivalence_scale == "nas_two_parameter":
            p = spec.nas_child_weight
            f = spec.nas_economy_scale
            ref_norm = (2.0 + 2.0 * p) ** f
            lines.append(
                f"gen double _nas_eq = ((max(SPM_NUMADULTS, 1) + {p} * SPM_NUMKIDS)^{f}) / {ref_norm:.8f}"
            )
            lines.append(
                "replace alt_threshold = alt_threshold * (_nas_eq / SPM_EQUIVSCALE)"
            )
        lines.append(f"replace alt_threshold = round(alt_threshold) * {mult}")
    else:
        lines.append(
            "* For policy-standards or health-inclusive measures, use python_bridge mode for exact ACA age-curve & FMR benchmarks."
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


def build_web_unit_bundle(
    df: pd.DataFrame,
    overlays: Optional[Mapping[str, pd.DataFrame]] = None,
) -> Dict[str, object]:
    """Pack unit-level columnar arrays (incl. TAXSIM & PolicyEngine overlays)."""
    if df.attrs.get("povcalc_unit") == "household":
        raise ValueError(
            "Web export requires the original CPS ASEC SPM units."
        )
    ref_year = int(df["reference_year"].iloc[0])
    ov = load_cached_overlays(ref_year) if overlays is None else overlays
    if "policyengine_transfer" in ov:
        _validate_transfer_overlay(ov["policyengine_transfer"])

    def _agg_weights(frame: pd.DataFrame, key_col: str) -> pd.DataFrame:
        w = frame["weight"].to_numpy(dtype=np.float64)
        age = frame["A_AGE"].to_numpy(dtype=np.int64)
        ins = frame["is_insured"].to_numpy(dtype=np.int64)
        cov = frame["COV"].to_numpy(dtype=np.int64)
        wh = (
            frame["is_white_nh"].to_numpy(dtype=np.int64)
            if "is_white_nh" in frame.columns
            else np.zeros(len(frame), dtype=np.int64)
        )
        bl = (
            frame["is_black_nh"].to_numpy(dtype=np.int64)
            if "is_black_nh" in frame.columns
            else np.zeros(len(frame), dtype=np.int64)
        )
        hi = (
            frame["is_hispanic"].to_numpy(dtype=np.int64)
            if "is_hispanic" in frame.columns
            else np.zeros(len(frame), dtype=np.int64)
        )
        as_ = (
            frame["is_asian_nh"].to_numpy(dtype=np.int64)
            if "is_asian_nh" in frame.columns
            else np.zeros(len(frame), dtype=np.int64)
        )
        oth = (
            frame["is_other_nh"].to_numpy(dtype=np.int64)
            if "is_other_nh" in frame.columns
            else np.zeros(len(frame), dtype=np.int64)
        )
        met = (
            frame["is_metro"].to_numpy(dtype=np.int64)
            if "is_metro" in frame.columns
            else np.zeros(len(frame), dtype=np.int64)
        )
        nonmet = (
            frame["is_nonmetro"].to_numpy(dtype=np.int64)
            if "is_nonmetro" in frame.columns
            else np.zeros(len(frame), dtype=np.int64)
        )
        helper = pd.DataFrame(
            {
                key_col: frame[key_col].to_numpy(),
                "w_all": w,
                "w_child": np.where(age < 18, w, 0.0),
                "w_work": np.where((age >= 18) & (age < 65), w, 0.0),
                "w_old": np.where(age >= 65, w, 0.0),
                "w_ins": np.where(ins == 1, w, 0.0),
                "w_unins": np.where(ins == 0, w, 0.0),
                # Infants born after the year, whom w_unins includes.
                "w_cov0": np.where(cov == 0, w, 0.0),
                "w_white": np.where(wh == 1, w, 0.0),
                "w_black": np.where(bl == 1, w, 0.0),
                "w_hisp": np.where(hi == 1, w, 0.0),
                "w_asian": np.where(as_ == 1, w, 0.0),
                "w_other": np.where(oth == 1, w, 0.0),
                "w_metro": np.where(met == 1, w, 0.0),
                "w_nonmetro": np.where(nonmet == 1, w, 0.0),
            }
        )
        return helper.groupby(key_col, sort=False).sum()

    # --- Full cohabiting units (~55k rows) ---
    cohab_w = _agg_weights(df, "SPM_ID")
    cohab_u = (
        df.drop_duplicates("SPM_ID").set_index("SPM_ID").loc[cohab_w.index]
    )
    cohab_cols = {
        "w_all": np.round(cohab_w["w_all"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_child": np.round(cohab_w["w_child"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_work": np.round(cohab_w["w_work"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_old": np.round(cohab_w["w_old"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_ins": np.round(cohab_w["w_ins"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_unins": np.round(cohab_w["w_unins"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_cov0": np.round(cohab_w["w_cov0"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_white": np.round(cohab_w["w_white"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_black": np.round(cohab_w["w_black"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_hisp": np.round(cohab_w["w_hisp"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_asian": np.round(cohab_w["w_asian"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_other": np.round(cohab_w["w_other"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_metro": np.round(cohab_w["w_metro"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_nonmetro": np.round(cohab_w["w_nonmetro"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "fips": cohab_u["GESTFIPS"].astype(int).tolist(),
        "nper": cohab_u["SPM_NUMPER"].astype(int).tolist(),
        "kids": cohab_u["SPM_NUMKIDS"].astype(int).tolist(),
        "adults": cohab_u["SPM_NUMADULTS"].astype(int).tolist(),
        "hage": cohab_u["SPM_HAGE"].astype(int).tolist(),
        "ten": cohab_u["SPM_TENMORTSTATUS"].astype(int).tolist(),
        "eq10k": np.round(cohab_u["SPM_EQUIVSCALE"].to_numpy() * 10000)
        .astype(int)
        .tolist(),
        "geo10k": np.round(cohab_u["SPM_GEOADJ"].to_numpy() * 10000)
        .astype(int)
        .tolist(),
        "cash": cohab_u["rec_spm_totval"].astype(int).tolist(),
        "ss": cohab_u["spm_ss"].astype(int).tolist(),
        "ssi": cohab_u["spm_ssi"].astype(int).tolist(),
        "tanf": cohab_u["spm_tanf"].astype(int).tolist(),
        "ui": cohab_u["spm_ui"].astype(int).tolist(),
        "wc": cohab_u["spm_wc"].astype(int).tolist(),
        "csp_rec": cohab_u["spm_csp_rec"].astype(int).tolist(),
        "snap": cohab_u["SPM_SNAPSUB"].astype(int).tolist(),
        "rep_snap": cohab_u["spm_reported_snap"].astype(int).tolist(),
        "house": cohab_u["SPM_CAPHOUSESUB"].astype(int).tolist(),
        "lunch": cohab_u["SPM_SCHLUNCH"].astype(int).tolist(),
        "liheap": cohab_u["SPM_ENGVAL"].astype(int).tolist(),
        "rep_liheap": cohab_u["spm_reported_liheap"].astype(int).tolist(),
        "wic": cohab_u["SPM_WICVAL"].astype(int).tolist(),
        "bb": cohab_u["SPM_BBSUBVAL"].astype(int).tolist(),
        "fedtax_bc": cohab_u["SPM_FEDTAXBC"].astype(int).tolist(),
        "eitc": cohab_u["SPM_EITC"].astype(int).tolist(),
        "actc": cohab_u["SPM_ACTC"].astype(int).tolist(),
        "oth_cred": cohab_u["spm_other_credits"].astype(int).tolist(),
        "sttax": cohab_u["rec_spm_sttax"].astype(int).tolist(),
        "fica": cohab_u["rec_spm_fica"].astype(int).tolist(),
        "wkcc_cap": cohab_u["SPM_CAPWKCCXPNS"].astype(int).tolist(),
        "wkcc_uncap": (cohab_u["SPM_WKXPNS"] + cohab_u["SPM_CHILDCAREXPNS"])
        .astype(int)
        .tolist(),
        "moop": cohab_u["SPM_MEDXPNS"].astype(int).tolist(),
        "csp_paid": cohab_u["SPM_CHILDSUPPD"].astype(int).tolist(),
        "ce_thresh": cohab_u["SPM_POVTHRESHOLD"].astype(int).tolist(),
        "hin": np.round(cohab_u["hipm_unit_hin"].to_numpy())
        .astype(int)
        .tolist(),
        "hib": np.round(cohab_u["hipm_unit_hib"].to_numpy())
        .astype(int)
        .tolist(),
        "prem": np.round(cohab_u["hipm_unit_prem"].to_numpy())
        .astype(int)
        .tolist(),
        "nonprem": np.round(cohab_u["hipm_unit_nonprem_moop"].to_numpy())
        .astype(int)
        .tolist(),
    }

    if ref_year in CORRECTED_SPM_EXTRACTS:
        for field, key in CORRECTED_COLUMNS.items():
            if field in cohab_u:
                values = cohab_u[field].to_numpy()
                cohab_cols[key] = (
                    values.astype(int) if (values % 1 == 0).all() else values
                ).tolist()

    if set(HOUSEHOLD_MEMBERSHIP_COLUMNS).issubset(df.columns):
        unit_ids, is_reference, _ = household_membership(df)
        membership = (
            pd.DataFrame(
                {
                    "SPM_ID": df["SPM_ID"],
                    "hh": unit_ids,
                    "hh_ref": is_reference,
                }
            )
            .drop_duplicates("SPM_ID")
            .set_index("SPM_ID")
            .loc[cohab_w.index]
        )
        cohab_cols["hh"] = pd.factorize(membership["hh"])[0].tolist()
        cohab_cols["hh_ref"] = membership["hh_ref"].astype(int).tolist()

    # --- Related-family units (on POV_UNIV == 1, ~60k rows) ---
    rel_rows = df["POV_UNIV"].eq(1).to_numpy(dtype=bool, na_value=False)
    rel_df = df[rel_rows]
    rel_w = _agg_weights(rel_df, "opm_unit_id")
    rel_u = (
        rel_df.drop_duplicates("opm_unit_id")
        .set_index("opm_unit_id")
        .loc[rel_w.index]
    )
    rel_nper = rel_u["rec_opm_nper"].to_numpy(dtype=int)
    # Equivalence scales count every child. The Orshansky lookups cap the
    # count themselves, here and in the browser.
    rel_kids = rel_u["rec_opm_relu18_raw"].to_numpy(dtype=int)
    rel_adults = np.maximum(rel_nper - rel_kids, 1)
    rel_cols = {
        "spm_index": cohab_u.index.get_indexer(rel_u["SPM_ID"]).tolist(),
        "w_all": np.round(rel_w["w_all"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_child": np.round(rel_w["w_child"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_work": np.round(rel_w["w_work"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_old": np.round(rel_w["w_old"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_ins": np.round(rel_w["w_ins"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_unins": np.round(rel_w["w_unins"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_cov0": np.round(rel_w["w_cov0"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_white": np.round(rel_w["w_white"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_black": np.round(rel_w["w_black"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_hisp": np.round(rel_w["w_hisp"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_asian": np.round(rel_w["w_asian"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_other": np.round(rel_w["w_other"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_metro": np.round(rel_w["w_metro"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_nonmetro": np.round(rel_w["w_nonmetro"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "fips": rel_u["GESTFIPS"].astype(int).tolist(),
        "nper": rel_nper.tolist(),
        "kids": rel_kids.tolist(),
        "adults": rel_adults.tolist(),
        "hage": rel_u["rec_opm_head_age"].astype(int).tolist(),
        "ten": rel_u["SPM_TENMORTSTATUS"].astype(int).tolist(),
        "geo10k": np.round(rel_u["SPM_GEOADJ"].to_numpy() * 10000)
        .astype(int)
        .tolist(),
        "cash": rel_u["rec_opm_raw21_sum"].astype(int).tolist(),
        "ss": rel_u["opm_ss"].astype(int).tolist(),
        "ssi": rel_u["opm_ssi"].astype(int).tolist(),
        "tanf": rel_u["opm_tanf"].astype(int).tolist(),
        "ui": rel_u["opm_ui"].astype(int).tolist(),
        "wc": rel_u["opm_wc"].astype(int).tolist(),
        "csp_rec": rel_u["opm_csp_rec"].astype(int).tolist(),
        "rep_snap": rel_u["opm_reported_snap"].astype(int).tolist(),
        "rep_liheap": rel_u["opm_reported_liheap"].astype(int).tolist(),
        "fedtax_bc": rel_u["opm_fedtax_bc"].astype(int).tolist(),
        "eitc": rel_u["opm_eitc"].astype(int).tolist(),
        "actc": rel_u["opm_actc"].astype(int).tolist(),
        "oth_cred": rel_u["opm_other_credits"].astype(int).tolist(),
        "sttax": rel_u["opm_sttax"].astype(int).tolist(),
        "fica": rel_u["opm_fica"].astype(int).tolist(),
        "moop": np.round(rel_u["opm_moop"].to_numpy()).astype(int).tolist(),
        "hin": np.round(rel_u["opm_unit_hin"].to_numpy()).astype(int).tolist(),
        "hib": np.round(rel_u["opm_unit_hib"].to_numpy()).astype(int).tolist(),
        "prem": np.round(rel_u["opm_unit_prem"].to_numpy())
        .astype(int)
        .tolist(),
        "nonprem": np.round(rel_u["opm_unit_nonprem_moop"].to_numpy())
        .astype(int)
        .tolist(),
        "orsh_thresh": rel_u["rec_opm_threshold"].astype(int).tolist(),
    }

    # --- Unpooled family units (related subfamilies split out, on POV_UNIV == 1) ---
    split_w = _agg_weights(rel_df, "split_unit_id")
    sgrp = rel_df.groupby("split_unit_id", sort=False)
    split_ids = rel_df["split_unit_id"]
    split_nper = sgrp["P_SEQ"].count().loc[split_w.index].to_numpy(dtype=int)
    s_kid_flags, s_head_age = _custom_unit_head_inputs(rel_df, split_ids)
    s_is_kid = pd.Series(s_kid_flags, index=rel_df.index)
    s_hage = (
        pd.Series(s_head_age, index=rel_df.index)
        .groupby(split_ids, sort=False)
        .max()
        .loc[split_w.index]
        .to_numpy(dtype=int)
    )
    split_kids = (
        s_is_kid.groupby(split_ids, sort=False)
        .sum()
        .loc[split_w.index]
        .to_numpy(dtype=int)
    )
    split_kids = np.minimum(split_kids, split_nper - 1)
    split_adults = np.maximum(split_nper - split_kids, 1)
    split_u = (
        rel_df.drop_duplicates("split_unit_id")
        .set_index("split_unit_id")
        .loc[split_w.index]
    )
    s_fed_ac = sgrp["FEDTAX_AC"].sum().loc[split_w.index].to_numpy(dtype=int)
    s_fed_bc = sgrp["FEDTAX_BC"].sum().loc[split_w.index].to_numpy(dtype=int)
    s_eitc = sgrp["EIT_CRED"].sum().loc[split_w.index].to_numpy(dtype=int)
    s_actc = sgrp["ACTC_CRD"].sum().loc[split_w.index].to_numpy(dtype=int)
    s_oth_cred = (s_fed_bc - s_fed_ac) - s_eitc - s_actc
    hh_nper_all = df.groupby("PH_SEQ")["P_SEQ"].count()
    s_hh_nper = split_u["PH_SEQ"].map(hh_nper_all).to_numpy(dtype=np.float64)
    s_share = split_nper.astype(np.float64) / np.where(
        s_hh_nper > 0, s_hh_nper, 1.0
    )
    split_orsh = lookup_opm_thresholds(
        split_nper, split_kids, s_hage, ref_year
    ).astype(int)
    split_cols = {
        "spm_index": cohab_u.index.get_indexer(split_u["SPM_ID"]).tolist(),
        "w_all": np.round(split_w["w_all"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_child": np.round(split_w["w_child"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_work": np.round(split_w["w_work"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_old": np.round(split_w["w_old"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_ins": np.round(split_w["w_ins"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_unins": np.round(split_w["w_unins"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_cov0": np.round(split_w["w_cov0"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_white": np.round(split_w["w_white"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_black": np.round(split_w["w_black"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_hisp": np.round(split_w["w_hisp"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_asian": np.round(split_w["w_asian"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_other": np.round(split_w["w_other"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_metro": np.round(split_w["w_metro"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "w_nonmetro": np.round(split_w["w_nonmetro"].to_numpy() * 100)
        .astype(int)
        .tolist(),
        "fips": split_u["GESTFIPS"].astype(int).tolist(),
        "nper": split_nper.tolist(),
        "kids": split_kids.tolist(),
        "adults": split_adults.tolist(),
        "hage": s_hage.tolist(),
        "ten": split_u["SPM_TENMORTSTATUS"].astype(int).tolist(),
        "geo10k": np.round(split_u["SPM_GEOADJ"].to_numpy() * 10000)
        .astype(int)
        .tolist(),
        "cash": sgrp["raw21_income"]
        .sum()
        .loc[split_w.index]
        .astype(int)
        .tolist(),
        "ss": sgrp["SS_VAL"].sum().loc[split_w.index].astype(int).tolist(),
        "ssi": sgrp["SSI_VAL"].sum().loc[split_w.index].astype(int).tolist(),
        "tanf": sgrp["PAW_VAL"].sum().loc[split_w.index].astype(int).tolist(),
        "ui": sgrp["UC_VAL"].sum().loc[split_w.index].astype(int).tolist(),
        "wc": sgrp["WC_VAL"].sum().loc[split_w.index].astype(int).tolist(),
        "csp_rec": sgrp["CSP_VAL"]
        .sum()
        .loc[split_w.index]
        .astype(int)
        .tolist(),
        "rep_snap": np.round(
            split_u["HFDVAL"].to_numpy(dtype=np.float64) * s_share
        )
        .astype(int)
        .tolist(),
        "rep_liheap": np.round(
            split_u["HENGVAL"].to_numpy(dtype=np.float64) * s_share
        )
        .astype(int)
        .tolist(),
        "fedtax_bc": s_fed_bc.tolist(),
        "eitc": s_eitc.tolist(),
        "actc": s_actc.tolist(),
        "oth_cred": s_oth_cred.tolist(),
        "sttax": sgrp["STATETAX_A"]
        .sum()
        .loc[split_w.index]
        .astype(int)
        .tolist(),
        "fica": sgrp["FICA"].sum().loc[split_w.index].astype(int).tolist(),
        "moop": np.round(
            sgrp["person_moop_total"].sum().loc[split_w.index].to_numpy()
        )
        .astype(int)
        .tolist(),
        "hin": sgrp["hipm_person_hin"]
        .sum()
        .loc[split_w.index]
        .round()
        .astype(int)
        .tolist(),
        "hib": sgrp["hipm_person_hib"]
        .sum()
        .loc[split_w.index]
        .round()
        .astype(int)
        .tolist(),
        "prem": np.round(
            sgrp["hipm_person_prem"].sum().loc[split_w.index].to_numpy()
        )
        .astype(int)
        .tolist(),
        "nonprem": np.round(
            sgrp["hipm_person_nonprem_moop"]
            .sum()
            .loc[split_w.index]
            .to_numpy()
        )
        .astype(int)
        .tolist(),
        "orsh_thresh": split_orsh.tolist(),
    }

    def _pack_overlay_cols(
        frame: pd.DataFrame,
        key_col: str,
        unit_index: pd.Index,
        target: Dict[str, object],
        unit_overlays: Mapping[str, pd.DataFrame],
    ) -> None:
        uid = frame[key_col]
        first_mask = ~uid.duplicated(keep="first")
        first_uid = uid[first_mask]
        pos_map = pd.Series(
            np.flatnonzero(first_mask), index=first_uid.to_numpy()
        )
        take_pos = pos_map.loc[unit_index].to_numpy(dtype=np.int64)

        tax_short = ("fedtax_bc", "eitc", "actc", "oth_cred", "sttax", "fica")
        for ov_key, prefix in (("taxsim", "ts_"), ("policyengine_tax", "pe_")):
            if ov_key in unit_overlays:
                summed = _align_and_sum_overlay(
                    frame, unit_overlays[ov_key], uid, TAX_OVERLAY_COLUMNS
                )
                for col, short in zip(TAX_OVERLAY_COLUMNS, tax_short):
                    arr = summed.get(col)
                    if arr is not None:
                        target[f"{prefix}{short}"] = (
                            arr[take_pos].astype(int).tolist()
                        )

        if "policyengine_transfer" in unit_overlays:
            tr_short = (
                "ssi",
                "tanf",
                "snap",
                "house",
                "lunch",
                "liheap",
                "wic",
                "bb",
            )
            summed = _align_and_sum_overlay(
                frame,
                unit_overlays["policyengine_transfer"],
                uid,
                TRANSFER_OVERLAY_COLUMNS,
            )
            for col, short in zip(TRANSFER_OVERLAY_COLUMNS, tr_short):
                arr = summed.get(col)
                if arr is not None:
                    target[f"pe_{short}"] = arr[take_pos].astype(int).tolist()

    _pack_overlay_cols(df, "SPM_ID", cohab_w.index, cohab_cols, ov)
    # Keyed overlays can join directly to either frame. Positional overlays
    # need the same row filter as the official poverty universe.
    rel_ov = {
        key: (
            overlay
            if {"PH_SEQ", "P_SEQ"}.issubset(overlay.columns)
            else overlay.iloc[rel_rows]
        )
        for key, overlay in ov.items()
        if key in ("taxsim", "policyengine_tax", "policyengine_transfer")
    }
    _pack_overlay_cols(rel_df, "opm_unit_id", rel_w.index, rel_cols, rel_ov)
    _pack_overlay_cols(
        rel_df, "split_unit_id", split_w.index, split_cols, rel_ov
    )

    avail_tax = ["census_tax_model"]
    if "taxsim" in ov:
        avail_tax.append("taxsim")
    if "policyengine_tax" in ov:
        avail_tax.append("policyengine")
    avail_transfer = ["reported_receipt", "reported_dollars_only"]
    if "policyengine_transfer" in ov:
        avail_transfer.append("policyengine")

    return {
        "reference_year": ref_year,
        "weight_scale": 100,
        "available_tax_models": avail_tax,
        "available_transfer_sources": avail_transfer,
        "n_cohabiting_units": len(cohab_u),
        "n_related_units": len(rel_u),
        "n_split_related_units": len(split_u),
        "cohabiting": cohab_cols,
        "related": rel_cols,
        "split_related": split_cols,
    }


def write_web_unit_bundle(
    df: pd.DataFrame,
    out_path: Path,
    overlays: Optional[Mapping[str, pd.DataFrame]] = None,
) -> int:
    """Write gzipped compact unit bundle and return compressed byte size."""
    bundle = build_web_unit_bundle(df, overlays=overlays)
    raw = json.dumps(bundle, separators=(",", ":")).encode("utf-8")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_path, "wb", compresslevel=6) as gz:
        gz.write(raw)
    return out_path.stat().st_size
