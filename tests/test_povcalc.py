"""Comprehensive unit, measure-agnostic spec, decomposition, HIPM, and ASEC tests."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import zipfile
from dataclasses import asdict, fields, replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from stata_subset import run_data_steps

from povcalc import (
    ASEC_RELEASES,
    PRESETS,
    REFERENCE_YEARS,
    PovertyMeasure,
    asec,
    assemble_asec_microdata,
    build_web_unit_bundle,
    compute_marginal_element_effects,
    compute_opm_to_spm_bridge,
    compute_resources,
    compute_shapley_opm_to_spm,
    compute_thresholds,
    compute_trend_divergence,
    engine,
    evaluate_inflation_index_sweep,
    evaluate_measure,
    evaluate_microcosm_measure,
    generate_python_snippet,
    generate_stata_do,
    inflation_factor,
    load_asec_microdata,
    load_ce_components,
    load_fpl_guidelines,
    load_hipm_benchmarks,
    load_inflation_indices,
    load_opm_threshold_matrices,
    load_spm_all_tenure_bases,
    load_spm_base_thresholds,
    lookup_fpl_guidelines,
    lookup_opm_thresholds,
    microcosm,
    reference,
    verify_microdata_identities,
)
from povcalc.asec import (
    PERSON_INCOME_COLUMNS,
    default_asec_zip_path,
    find_zip_member,
)
from povcalc.engine import (
    PE_TAX_OVERLAY_YEARS,
    PE_TRANSFER_OVERLAY_YEARS,
    _unit_context,
)
from povcalc.export import build_web_reference
from povcalc.household import build_household_frame, household_membership
from povcalc.reference import (
    CE_CHOICE_FIELDS,
    DATA_DIR,
    MEDICARE_ELIGIBILITY_AGE,
    alaska_hawaii_factors,
    census_geoadj_housing_shares,
    linear_per_person_scale,
    load_methods,
    load_pe_parameters,
    lookup_state_aca_silver_annual,
    pe_parameter,
    recover_acs_rent_index,
)


def _make_person(
    *,
    ph_seq: int,
    pf_seq: int,
    p_seq: int,
    age: int,
    famrel: int,
    spm_id: int,
    spm_head: int = 0,
    spm_hage: int = 35,
    spm_numper: int = 1,
    spm_numkids: int = 0,
    spm_numadults: int = 1,
    spm_equiv: float = 0.4635,
    spm_geoadj: float = 1.0,
    spm_ten: int = 3,
    pov_univ: int = 1,
    perlis: int = 2,
    cov: int = 1,
    mcare: int = 2,
    phip: int = 0,
    pmed: int = 0,
    potc: int = 0,
    pemcprem: int = 0,
    wcohabit: int = 0,
    wfoster: int = 0,
    wui_lt15: int = 0,
    incomes: dict[str, int] | None = None,
    pearnval: int | None = None,
    pothval: int | None = None,
    ptotval: int | None = None,
    fedtax_ac: int = 0,
    fedtax_bc: int = 0,
    eit_cred: int = 0,
    actc_crd: int = 0,
    statetax_a: int = 0,
    fica: int = 0,
    spm_snap: int = 0,
    spm_house: int = 0,
    spm_work_cc: int = 0,
    spm_moop: int = 0,
    spm_thresh: int = 20000,
) -> dict[str, int | float]:
    inc = {c: 0 for c in PERSON_INCOME_COLUMNS}
    if incomes:
        inc.update(incomes)
    raw_e = inc["WSAL_VAL"] + inc["SEMP_VAL"] + inc["FRSE_VAL"]
    raw_o = sum(
        inc[c]
        for c in PERSON_INCOME_COLUMNS
        if c not in ("WSAL_VAL", "SEMP_VAL", "FRSE_VAL")
    )
    return {
        "PH_SEQ": ph_seq,
        "PF_SEQ": pf_seq,
        "P_SEQ": p_seq,
        "PPPOS": p_seq * 10 + 1,
        "A_AGE": age,
        "FAMREL": famrel,
        "MARSUPWT": 10000,
        "POV_UNIV": pov_univ,
        "PERLIS": perlis,
        "PEARNVAL": raw_e if pearnval is None else pearnval,
        "POTHVAL": raw_o if pothval is None else pothval,
        "PTOTVAL": (raw_e + raw_o) if ptotval is None else ptotval,
        "FEDTAX_AC": fedtax_ac,
        "FEDTAX_BC": fedtax_bc,
        "EIT_CRED": eit_cred,
        "ACTC_CRD": actc_crd,
        "STATETAX_A": statetax_a,
        "FICA": fica,
        "COV": cov,
        "MCARE": mcare,
        "MCAID": 2,
        "PRIV": 1 if cov == 1 else 2,
        "PHIP_VAL": phip,
        "PMED_VAL": pmed,
        "POTC_VAL": potc,
        "PEMCPREM": pemcprem,
        "SPM_ID": spm_id,
        "SPM_HEAD": spm_head,
        "SPM_HAGE": spm_hage,
        "SPM_WCOHABIT": wcohabit,
        "SPM_WFOSTER22": wfoster,
        "SPM_WUI_LT15": wui_lt15,
        "SPM_NUMPER": spm_numper,
        "SPM_NUMKIDS": spm_numkids,
        "SPM_NUMADULTS": spm_numadults,
        "SPM_EQUIVSCALE": spm_equiv,
        "SPM_GEOADJ": spm_geoadj,
        "SPM_TENMORTSTATUS": spm_ten,
        "SPM_SNAPSUB": spm_snap,
        "SPM_CAPHOUSESUB": spm_house,
        "SPM_SCHLUNCH": 0,
        "SPM_ENGVAL": 0,
        "SPM_WICVAL": 0,
        "SPM_BBSUBVAL": 0,
        "SPM_WKXPNS": spm_work_cc,
        "SPM_CHILDCAREXPNS": 0,
        "SPM_CAPWKCCXPNS": spm_work_cc,
        "SPM_MEDXPNS": spm_moop,
        "SPM_CHILDSUPPD": 0,
        "SPM_POVTHRESHOLD": spm_thresh,
        "SPM_EITC": 0,
        "SPM_ACTC": 0,
        "SPM_EIP": 0,
        "CDC_CRD": 0,
        **inc,
    }


def _add_spm_aggregates(persons: pd.DataFrame) -> None:
    """Fill each SPM unit's Census totals from its members, in place."""
    for _, grp in persons.groupby("SPM_ID"):
        idx = grp.index
        totval = int(grp["PTOTVAL"].sum())
        fedtax = int(grp["FEDTAX_AC"].sum())
        fedtax_bc = int(grp["FEDTAX_BC"].sum())
        sttax = int(grp["STATETAX_A"].sum())
        fica = int(grp["FICA"].sum())
        inkind = int(
            grp["SPM_SNAPSUB"].iloc[0] + grp["SPM_CAPHOUSESUB"].iloc[0]
        )
        exp = int(grp["SPM_CAPWKCCXPNS"].iloc[0] + grp["SPM_MEDXPNS"].iloc[0])
        res = totval + inkind - fedtax - sttax - fica - exp
        thresh = int(grp["SPM_POVTHRESHOLD"].iloc[0])
        persons.loc[idx, "SPM_TOTVAL"] = totval
        persons.loc[idx, "SPM_FEDTAX"] = fedtax
        persons.loc[idx, "SPM_FEDTAXBC"] = fedtax_bc
        persons.loc[idx, "SPM_STTAX"] = sttax
        persons.loc[idx, "SPM_FICA"] = fica
        persons.loc[idx, "SPM_RESOURCES"] = res
        persons.loc[idx, "SPM_POOR"] = int(res < thresh)
        persons.loc[idx, "SPM_EITC"] = int(grp["EIT_CRED"].sum())
        persons.loc[idx, "SPM_ACTC"] = int(grp["ACTC_CRD"].sum())


def _synthetic_asec(reference_year: int = 2025) -> pd.DataFrame:
    df = assemble_asec_microdata(
        *_synthetic_tables(reference_year), reference_year
    )
    return _with_corrections(df)


def _with_corrections(df):
    return df.assign(
        corrected_spm_threshold=df.SPM_POVTHRESHOLD,
        corrected_housing_subsidy=df.SPM_CAPHOUSESUB,
        corrected_other_resources=0,
    )


def _synthetic_tables(
    reference_year: int = 2025,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Person, family and household tables shaped like the public-use CSVs."""
    mat = load_opm_threshold_matrices()[reference_year]
    rows = [
        _make_person(
            ph_seq=1,
            pf_seq=1,
            p_seq=1,
            age=40,
            famrel=1,
            spm_id=1001,
            spm_head=1,
            spm_hage=40,
            spm_numper=3,
            spm_numkids=1,
            spm_numadults=2,
            spm_equiv=0.88,
            spm_geoadj=1.15,
            spm_ten=3,
            perlis=1,
            cov=2,
            incomes={"WSAL_VAL": 22000},
            fedtax_ac=-3000,
            fedtax_bc=500,
            eit_cred=3500,
            statetax_a=200,
            fica=1683,
            spm_snap=3600,
            spm_work_cc=1200,
            spm_moop=1500,
            pmed=1500,
            spm_thresh=36000,
        ),
        _make_person(
            ph_seq=1,
            pf_seq=2,
            p_seq=2,
            age=20,
            famrel=3,
            spm_id=1001,
            spm_hage=40,
            spm_numper=3,
            spm_numkids=1,
            spm_numadults=2,
            spm_equiv=0.88,
            spm_geoadj=1.15,
            spm_ten=3,
            perlis=1,
            cov=1,
            incomes={"WSAL_VAL": 500, "SEMP_VAL": -500},
            pearnval=1,
            pothval=0,
            ptotval=1,
            spm_snap=3600,
            spm_work_cc=1200,
            spm_moop=1500,
            spm_thresh=36000,
        ),
        _make_person(
            ph_seq=1,
            pf_seq=2,
            p_seq=3,
            age=5,
            famrel=6,
            spm_id=1001,
            spm_hage=40,
            spm_numper=3,
            spm_numkids=1,
            spm_numadults=2,
            spm_equiv=0.88,
            spm_geoadj=1.15,
            spm_ten=3,
            perlis=1,
            cov=1,
            spm_snap=3600,
            spm_work_cc=1200,
            spm_moop=1500,
            spm_thresh=36000,
        ),
        _make_person(
            ph_seq=2,
            pf_seq=1,
            p_seq=1,
            age=70,
            famrel=0,
            spm_id=2001,
            spm_head=1,
            spm_hage=70,
            spm_numper=2,
            spm_numkids=1,
            spm_numadults=1,
            spm_equiv=0.6535,
            spm_geoadj=1.05,
            spm_ten=2,
            perlis=2,
            cov=1,
            mcare=1,
            wui_lt15=1,
            phip=2000,
            pmed=2000,
            incomes={"SS_VAL": 17000},
            spm_moop=4000,
            spm_thresh=23000,
        ),
        _make_person(
            ph_seq=2,
            pf_seq=2,
            p_seq=2,
            age=10,
            famrel=0,
            spm_id=2001,
            spm_hage=70,
            spm_numper=2,
            spm_numkids=1,
            spm_numadults=1,
            spm_equiv=0.6535,
            spm_geoadj=1.05,
            spm_ten=2,
            pov_univ=0,
            perlis=0,
            cov=1,
            wui_lt15=1,
            spm_moop=4000,
            spm_thresh=23000,
        ),
        _make_person(
            ph_seq=3,
            pf_seq=1,
            p_seq=1,
            age=35,
            famrel=0,
            spm_id=3001,
            spm_head=1,
            spm_hage=35,
            spm_numper=1,
            spm_numkids=0,
            spm_numadults=1,
            spm_equiv=0.4635,
            spm_geoadj=1.10,
            spm_ten=1,
            perlis=2,
            cov=1,
            phip=2400,
            pmed=500,
            incomes={"WSAL_VAL": 80000},
            fedtax_ac=10000,
            fedtax_bc=10000,
            statetax_a=4000,
            fica=6120,
            spm_work_cc=2000,
            spm_moop=2900,
            spm_thresh=22000,
        ),
    ]
    persons = pd.DataFrame(rows)
    _add_spm_aggregates(persons)

    families = pd.DataFrame(
        [
            {
                "FH_SEQ": 1,
                "FFPOS": 1,
                "FTYPE": 1,
                "FTOTVAL": 22000,
                "FPOVCUT": mat[(3, 1, False)],
                "FPERSONS": 3,
                "FRELU18": 1,
                "FAMLIS": 1,
            },
            {
                "FH_SEQ": 1,
                "FFPOS": 2,
                "FTYPE": 3,
                "FTOTVAL": 0,
                "FPOVCUT": mat[(2, 1, False)],
                "FPERSONS": 2,
                "FRELU18": 1,
                "FAMLIS": 1,
            },
            {
                "FH_SEQ": 2,
                "FFPOS": 1,
                "FTYPE": 2,
                "FTOTVAL": 17000,
                "FPOVCUT": mat[(1, 0, True)],
                "FPERSONS": 1,
                "FRELU18": 0,
                "FAMLIS": 2,
            },
            {
                "FH_SEQ": 2,
                "FFPOS": 2,
                "FTYPE": 5,
                "FTOTVAL": 0,
                "FPOVCUT": 0,
                "FPERSONS": 1,
                "FRELU18": 0,
                "FAMLIS": 0,
            },
            {
                "FH_SEQ": 3,
                "FFPOS": 1,
                "FTYPE": 2,
                "FTOTVAL": 80000,
                "FPOVCUT": mat[(1, 0, False)],
                "FPERSONS": 1,
                "FRELU18": 0,
                "FAMLIS": 2,
            },
        ]
    )
    households = pd.DataFrame(
        [
            {"H_SEQ": 1, "GESTFIPS": 6},
            {"H_SEQ": 2, "GESTFIPS": 2},
            {"H_SEQ": 3, "GESTFIPS": 15},
        ]
    )
    return persons, families, households


def test_spec_schema_is_measure_agnostic_and_excludes_relative_poverty():
    banned_tokens = ("spm", "opm", "fpl", "ppm", "relative", "median")
    for f in fields(PovertyMeasure):
        fname = f.name.lower()
        for tok in banned_tokens:
            assert tok not in fname, (
                f"Field {f.name!r} should not name {tok!r}"
            )
        if isinstance(f.default, str):
            for tok in banned_tokens:
                assert tok not in f.default.lower(), (
                    f"Default {f.default!r} on {f.name!r} should not name {tok!r}"
                )
    for name, spec in PRESETS.items():
        assert "relative" not in name.lower()
        assert "median" not in spec.label.lower()


@pytest.mark.parametrize("year", REFERENCE_YEARS)
def test_one_threshold_is_blss_all_tenure_amount(year):
    amount = load_spm_all_tenure_bases()[year]
    bases = load_spm_base_thresholds()[year]
    assert min(bases.values()) <= amount <= max(bases.values())
    assert build_web_reference()["spm_all_tenure_bases"][str(year)] == amount
    df = _synthetic_asec(year)
    df["SPM_NUMPER"], df["SPM_NUMKIDS"], df["SPM_NUMADULTS"] = 4, 2, 2
    df["SPM_GEOADJ"] = df["SPM_EQUIVSCALE"] = 1.0
    df["SPM_TENMORTSTATUS"] = np.resize([1, 2, 3], len(df))
    df["SPM_POVTHRESHOLD"] = df["SPM_TENMORTSTATUS"].map(bases)
    thresholds, _ = compute_thresholds(df, PRESETS["spm_no_tenure"])
    assert (thresholds == amount).all()
    for cash, rate in [(amount - 1, 100), (amount, 0)]:
        df["rec_spm_totval"] += cash - df["SPM_RESOURCES"]
        df["SPM_RESOURCES"] = cash
        bridge = compute_opm_to_spm_bridge(df)
        assert bridge["steps"][7]["all_pct"] == rate


def test_web_reference_exports_census_geoadj_housing_shares():
    source = DATA_DIR / "census_geoadj_housing_shares.json"
    expected = json.loads(source.read_text(encoding="utf-8"))["years"]
    exported = build_web_reference()["ce_components"]["years"]
    components = load_ce_components()["years"]
    assert set(expected) == set(exported) == {str(y) for y in REFERENCE_YEARS}
    for year, row in exported.items():
        shares = row["census_geoadj_housing_shares"]
        assert "census_geoadj_housing_shares" not in components[year]
        assert shares == expected[year]
        assert shares.keys() == row["housing_share_of_threshold"].keys()
        if year in ("2018", "2025"):
            assert shares == {
                k: round(v, 3)
                for k, v in row["housing_share_of_threshold"].items()
            }
        assert all(round(v, 3) == v for v in shares.values())


def test_dc_rent_index_uses_census_shares():
    # D.C. in 2019, in tenure code order.
    geo = np.array([1.3111, 1.2575, 1.3073])
    recovered = recover_acs_rent_index(geo, np.array([1, 2, 3]), 2019)
    assert recovered.round(3).tolist() == [1.623, 1.623, 1.623]


def test_packaged_tables_and_five_year_receipt():
    assert len(load_inflation_indices()) == 25
    assert set(load_opm_threshold_matrices()) == set(REFERENCE_YEARS)
    assert set(load_fpl_guidelines()) == set(REFERENCE_YEARS)
    assert set(load_spm_base_thresholds()) == set(REFERENCE_YEARS)
    assert set(load_hipm_benchmarks()["years"]) == {
        str(y) for y in REFERENCE_YEARS
    }
    assert set(load_ce_components()["years"]) == {
        str(y) for y in REFERENCE_YEARS
    }

    receipt = json.loads((DATA_DIR / "receipt_2021_2025.json").read_text())
    assert receipt["all_years_core_zero"] is True
    assert receipt["total_person_rows_verified"] == 1221587
    for yr in REFERENCE_YEARS:
        y = str(yr)
        assert receipt["microdata_audits"][y]["all_core_zero"] is True
        assert receipt["opm_to_spm_bridges"][y]["opm_official_diff_count"] == 0
        assert receipt["opm_to_spm_bridges"][y]["spm_official_diff_count"] == 0
        sh = receipt["shapley_opm_to_spm"][y]
        assert sum(c["all_pp"] for c in sh["components"]) == pytest.approx(
            sh["total_gap_pp"]["all"], abs=1e-2
        )
        # Race/ethnicity (5-group 100% partition) & depth breakdowns populated across all years
        for m in ("opm", "spm", "hipm"):
            res = receipt["presets"][y][m]
            for rk in (
                "white_pct",
                "black_pct",
                "hispanic_pct",
                "asian_pct",
                "other_race_pct",
            ):
                assert 1.0 < res[rk] < 40.0
            assert (
                0.5 < res["deep_50_pct"] < res["all_pct"] < res["near_200_pct"]
            )
            assert res["fgt1_pct"] > 0.5
        # Statutory HIPM shows sharply higher uninsured poverty and tracks Census 2022-2024 closely
        hipm_res = receipt["presets"][y]["hipm"]
        assert hipm_res["uninsured_pct"] > hipm_res["insured_pct"] + 15.0

    for key in ("2019_to_2025", "2021_to_2025", "2022_to_2025"):
        td = receipt["trend_divergence"][key]
        assert sum(d["all_pp"] for d in td["drivers"]) == pytest.approx(
            td["divergence_pp"]["all"], abs=1e-2
        )

    # State-level ACA SLCSP: 51 jurisdictions and NY/VT pure community rating.
    hipm_cfg = load_hipm_benchmarks()
    assert len(hipm_cfg["state_aca_silver_40_monthly"]["2025"]) == 51
    ny_25_60 = lookup_state_aca_silver_annual(
        np.array([36, 36]), np.array([25, 60]), 2025
    )
    assert ny_25_60[0] == pytest.approx(ny_25_60[1], abs=1e-6)
    vt_10_60 = lookup_state_aca_silver_annual(
        np.array([50, 50]), np.array([10, 60]), 2025
    )
    assert vt_10_60[0] == pytest.approx(vt_10_60[1], abs=1e-6)
    ca_25_60 = lookup_state_aca_silver_annual(
        np.array([6, 6]), np.array([25, 60]), 2025
    )
    assert ca_25_60[1] > ca_25_60[0] * 2.5
    # California in 2025 agrees across tenures up to rounding.
    mgi_ca = recover_acs_rent_index(
        np.array([1.4659, 1.3388, 1.4713]), np.array([1, 2, 3]), 2025
    )
    assert np.ptp(mgi_ca) < 0.0005
    # 3-year state table covers all 51 jurisdictions
    assert len(receipt["state_3yr_2023_2025"]) == 51


def test_atomic_unit_pooling_and_orthogonal_resources():
    df = _synthetic_asec(2025)
    audit = verify_microdata_identities(df)
    assert audit.all_core_zero is True

    # Test every preset (including HIPM)
    for spec in PRESETS.values():
        res = evaluate_measure(df, spec)
        assert 0.0 <= res["all_pct"] <= 100.0

    # Taxes, MOOP, and health insurance now work on related-family units!
    related_after_tax = PovertyMeasure.from_preset(
        "opm",
        include_federal_income_tax=True,
        include_eitc=True,
        deduct_medical_oop=True,
    )
    assert 0.0 <= evaluate_measure(df, related_after_tax)["all_pct"] <= 100.0

    # Partial atomic pooling: pool unrelated kids <15 ONLY (without cohabitors/foster)
    partial_pool = PovertyMeasure.from_preset(
        "opm",
        pool_unrelated_children_under_15=True,
        exclude_unrelated_children_under_15=False,
    )
    assert 0.0 <= evaluate_measure(df, partial_pool)["all_pct"] <= 100.0

    # Un-pooled related subfamilies (FTYPE 3 / A_FAMTYP 3 evaluated separately)
    split_subfam = PovertyMeasure.from_preset(
        "opm", pool_related_subfamilies=False
    )
    assert 0.0 <= evaluate_measure(df, split_subfam)["all_pct"] <= 100.0

    # Modular CE component swaps & reported-only transfers
    for custom in (
        PovertyMeasure.from_preset("spm", ce_include_inkind=False),
        PovertyMeasure.from_preset("spm", ce_include_internet=False),
        PovertyMeasure.from_preset(
            "spm", ce_reference_share=0.83, other_needs_multiplier=1.15
        ),
        PovertyMeasure.from_preset(
            "spm", transfer_source="reported_dollars_only"
        ),
    ):
        assert 0.0 <= evaluate_measure(df, custom)["all_pct"] <= 100.0

    # External tax & transfer model overlays (TAXSIM / PolicyEngine / reported taxes)
    taxsim_spec = PovertyMeasure.from_preset("spm", tax_model="taxsim")
    with pytest.raises(ValueError, match="taxsim"):
        evaluate_measure(df, taxsim_spec, overlays={})
    pe_tax_df = pd.DataFrame(
        {
            "PH_SEQ": df["PH_SEQ"],
            "P_SEQ": df["P_SEQ"],
            "fedtax_bc": df["FEDTAX_BC"] * 0.9,
            "eitc": df["EIT_CRED"] * 1.1,
            "actc": df["ACTC_CRD"],
            "other_credits": 0.0,
            "sttax": df["STATETAX_A"],
            "fica": df["FICA"],
        }
    )
    res_taxsim = evaluate_measure(df, taxsim_spec, overlays={"tax": pe_tax_df})
    assert res_taxsim["tax_model"] == "taxsim"

    pe_tr_spec = PovertyMeasure.from_preset(
        "spm", transfer_source="policyengine"
    )
    with pytest.raises(ValueError, match="policyengine"):
        evaluate_measure(df, pe_tr_spec, overlays={})
    pe_tr_df = pd.DataFrame(
        {
            "PH_SEQ": df["PH_SEQ"],
            "P_SEQ": df["P_SEQ"],
            "snap": np.where(df["P_SEQ"] == 1, 5000.0, 0.0),
        }
    )
    res_pe_tr = evaluate_measure(
        df, pe_tr_spec, overlays={"transfer": pe_tr_df}
    )
    assert res_pe_tr["transfer_source"] == "policyengine"

    # Decompositions
    bridge = compute_opm_to_spm_bridge(df)
    assert bridge["opm_official_diff_count"] == 0
    assert bridge["spm_official_diff_count"] == 0
    sh = compute_shapley_opm_to_spm(df)
    assert sum(c["all_pp"] for c in sh["components"]) == pytest.approx(
        sh["total_gap_pp"]["all"], abs=1e-3
    )
    assert compute_trend_divergence(sh, sh)["divergence_pp"]["all"] == 0.0
    assert len(compute_marginal_element_effects(df)) == 19

    # AK/HI guidelines + inflation sweeps
    fpl = lookup_fpl_guidelines(
        np.array([1, 1, 1]), np.array([6, 2, 15]), 2025
    )
    pe_values = load_pe_parameters()["values"]
    assert list(fpl) == [
        pe_values[f"gov.hhs.fpg.first_person.{area}"]["2025"]
        for area in ("CONTIGUOUS_US", "AK", "HI")
    ]
    snap = PRESETS["fpl_130pct_snap"]
    assert (
        snap.threshold_multiplier
        == pe_values["gov.usda.snap.income.limit.gross"]["2025"]
    )
    assert snap.equivalence_scale == "hhs_guideline"
    snap_ce = PovertyMeasure.from_preset(
        "fpl_130pct_snap", threshold_structure="component_basket"
    )
    assert snap_ce.equivalence_scale == "linear_per_person"
    assert (
        len(evaluate_inflation_index_sweep(df, preset="opm", anchor_year=2021))
        == 25
    )
    assert (
        len(evaluate_inflation_index_sweep(df, preset="spm", anchor_year=2021))
        == 25
    )
    assert inflation_factor("cpi_u", 2021, 2025) > inflation_factor(
        "pce", 2021, 2025
    )


def test_pe_parameter_reads_the_table_and_rejects_missing_entries():
    # This lives here, not in test_pe_parameters.py, because the PE
    # parameters workflow runs that file without povcalc installed.
    path = DATA_DIR / "pe_parameters.json"
    values = json.loads(path.read_text(encoding="utf-8"))["values"]
    for year, age in values[MEDICARE_ELIGIBILITY_AGE].items():
        assert pe_parameter(MEDICARE_ELIGIBILITY_AGE, int(year)) == age
    with pytest.raises(ValueError, match="no value for 2017"):
        pe_parameter(MEDICARE_ELIGIBILITY_AGE, 2017)
    with pytest.raises(ValueError, match="no value for 2026"):
        pe_parameter(MEDICARE_ELIGIBILITY_AGE, 2026)
    with pytest.raises(ValueError, match="no PolicyEngine US parameter"):
        pe_parameter("gov.hhs.medicare.eligibility.max_age", 2025)


def test_asec_medicare_age_comes_from_pe_parameters(monkeypatch):
    calls = []
    read_parameter = asec.pe_parameter

    def lowered_age(path, year):
        calls.append((path, year))
        if path == MEDICARE_ELIGIBILITY_AGE:
            return 40
        return read_parameter(path, year)

    baseline = _synthetic_asec(2025)
    monkeypatch.setattr(asec, "pe_parameter", lowered_age)
    lowered = _synthetic_asec(2025)

    assert calls == [(MEDICARE_ELIGIBILITY_AGE, 2025)]
    medicare = float(
        load_hipm_benchmarks()["years"]["2025"]["medicare_benchmark_annual"]
    )
    age = lowered["A_AGE"].to_numpy()
    # The uninsured 40-year-old reports no Medicare, so only age moves them.
    assert baseline["hipm_person_hin"].to_numpy()[age == 40][0] != medicare
    assert lowered["hipm_person_hin"].to_numpy()[age == 40][0] == medicare
    younger = age < 40
    assert np.array_equal(
        baseline["hipm_person_hin"].to_numpy()[younger],
        lowered["hipm_person_hin"].to_numpy()[younger],
    )


def _threshold_frame(
    reference_year: int, *, fips, nper, kids, adults
) -> tuple[pd.DataFrame, dict]:
    """Return the columns compute_thresholds reads and a unit context.

    Every unit rents, has a neutral rent index and a Betson scale of 1.0,
    which is the true Betson value for 2 adults and 2 children and for 3
    adults.
    """
    n = len(fips)
    df = pd.DataFrame(
        {
            "reference_year": [reference_year] * n,
            "GESTFIPS": list(fips),
            "SPM_GEOADJ": [1.0] * n,
            "SPM_TENMORTSTATUS": [3] * n,
            "SPM_POVTHRESHOLD": [0.0] * n,
            "SPM_EQUIVSCALE": [1.0] * n,
        }
    )
    ctx = {
        "nper": np.asarray(nper, dtype=np.int64),
        "kids": np.asarray(kids, dtype=np.int64),
        "adults": np.asarray(adults, dtype=np.int64),
        "hage": np.full(n, 40, dtype=np.int64),
        "three_param_eq": np.ones(n),
    }
    return df, ctx


_MICROCOSM_ZERO_COLUMNS = (
    "ss",
    "ssi",
    "tanf",
    "ui",
    "wc",
    "csp_rec",
    "snap",
    "house",
    "lunch",
    "liheap",
    "wic",
    "bb",
    "fedtax_bc",
    "eitc",
    "actc",
    "oth_cred",
    "sttax",
    "fica",
    "wkcc_cap",
    "wkcc_uncap",
    "csp_paid",
    "hib",
    "prem",
    "nonprem",
    "moop",
    "hin",
    "orsh_thresh",
    "ce_thresh",
    "w_child",
    "w_old",
    "w_unins",
)


def _microcosm_bundle(
    reference_year: int, *, fips, nper, kids, adults, cash
) -> dict:
    """Return a Microcosm bundle of renters differing only in these columns."""
    n = len(cash)
    units = {
        "fips": list(fips),
        "nper": list(nper),
        "kids": list(kids),
        "adults": list(adults),
        "cash": [float(c) for c in cash],
        "hage": [40] * n,
        "ten": [3] * n,
        "geo10k": [10000] * n,
        "eq10k": [10000] * n,
        "w_all": [1.0] * n,
        "w_work": [1.0] * n,
        "w_ins": [1.0] * n,
        **{column: [0.0] * n for column in _MICROCOSM_ZERO_COLUMNS},
    }
    return {
        "reference_year": reference_year,
        "related": units,
        "cohabiting": units,
    }


def test_anchored_alaska_threshold_uses_anchor_year_ratio():
    # The review's case: a four-person Alaska family with two children under
    # a 2021-anchored OPM threshold, evaluated in 2025.
    ratios = load_pe_parameters()["derived"]["ak_hi_ratio_4p"]
    spec = PovertyMeasure.from_preset(
        "opm", anchor_year=2021, geographic_adjustment="alaska_hawaii"
    )
    df, ctx = _threshold_frame(2025, fips=[2], nper=[4], kids=[2], adults=[2])
    anchored = lookup_opm_thresholds(
        ctx["nper"], ctx["kids"], ctx["hage"], 2021
    ) * inflation_factor(spec.inflation_index, 2021, 2025)

    # Round the uprated base, then the AK/HI product, half up each time.
    uprated = np.floor(anchored[0] + 0.5)
    cps_2021 = np.floor(uprated * ratios["2021"]["AK"] + 0.5)
    cps_2025 = np.floor(uprated * ratios["2025"]["AK"] + 0.5)
    assert (cps_2021, cps_2025) == (40816, 40813)
    thresholds, _ = compute_thresholds(df, spec, ctx=ctx)
    assert thresholds[0] == cps_2021

    # Probe both sides of CPS's double-rounded, anchor-year threshold.
    bundle = _microcosm_bundle(
        2025,
        fips=[2, 2],
        nper=[4, 4],
        kids=[2, 2],
        adults=[2, 2],
        cash=[cps_2021 - 1, cps_2021],
    )
    result = evaluate_microcosm_measure(2025, spec, bundle=bundle)
    assert result["all_pct"] == pytest.approx(50.0)


@pytest.fixture
def anchored_threshold_reference(monkeypatch):
    guidelines = {
        "contiguous_48_dc": {"base_1": 10002, "increment": 4000},
        "alaska": {"base_1": 12002, "increment": 5000},
        "hawaii": {"base_1": 11002, "increment": 4500},
    }
    cells = {
        (1, 0, False): 10003,
        (2, 0, False): 10001,
        (3, 0, False): 10003,
    }
    ratios = {
        "2021": {"AK": 1.25, "HI": 1.125},
        "2025": {"AK": 1.1, "HI": 1.2},
    }
    parameters = {"derived": {"ak_hi_ratio_4p": ratios}}
    for module in (reference, engine, microcosm):
        monkeypatch.setattr(
            module,
            "load_fpl_guidelines",
            lambda: dict.fromkeys((2021, 2025), guidelines),
        )
    monkeypatch.setattr(
        reference, "load_opm_threshold_matrices", lambda: {2021: cells}
    )
    monkeypatch.setattr(reference, "load_pe_parameters", lambda: parameters)
    ref_data = build_web_reference()
    ref_data["fpl_guidelines"] = dict.fromkeys(("2021", "2025"), guidelines)
    ref_data["opm_thresholds"]["2021"] = {
        f"{size}|{kids}|{int(elderly)}": value
        for (size, kids, elderly), value in cells.items()
    }
    ref_data["pe_parameters"] = parameters
    return ref_data


@pytest.mark.parametrize(
    ("preset", "geo", "anchor", "factor", "rent10k", "base"),
    [
        pytest.param(
            "fpl_100pct",
            "alaska_hawaii",
            2021,
            1.125,
            12500,
            [13502, 17440, 20252],
            id="hhs-regional",
        ),
        pytest.param(
            "fpl_100pct",
            "acs_rent_index",
            2021,
            1.125,
            12500,
            [11252, 15752, 25315],
            id="hhs-acs",
        ),
        pytest.param(
            "fpl_100pct",
            "none",
            2021,
            1.125,
            12500,
            [11252, 15752, 20252],
            id="hhs-contiguous",
        ),
        pytest.param(
            "fpl_100pct",
            "alaska_hawaii",
            2021,
            1.25,
            12500,
            [15003, 19378, 22503],
            id="hhs-halves",
        ),
        pytest.param(
            "fpl_100pct",
            "acs_rent_index",
            2025,
            1.125,
            12500,
            [10002, 14002, 22502.5],
            id="hhs-same-year",
        ),
        pytest.param(
            "fpl_100pct",
            "acs_rent_index",
            None,
            1.125,
            12500,
            [10002, 14002, 22502.5],
            id="hhs-unanchored",
        ),
        pytest.param(
            "opm",
            "alaska_hawaii",
            2021,
            1.125,
            12500,
            [14066, 12657, 11253],
            id="opm-regional",
        ),
        pytest.param(
            "opm",
            "acs_rent_index",
            2021,
            1.125,
            12500,
            [11253, 11251, 14066],
            id="opm-acs",
        ),
        pytest.param(
            "opm",
            "acs_rent_index",
            2021,
            1.5,
            5000,
            [15005, 15002, 7503],
            id="opm-halves",
        ),
    ],
)
def test_anchored_threshold_engine_parity(
    monkeypatch,
    anchored_threshold_reference,
    preset,
    geo,
    anchor,
    factor,
    rent10k,
    base,
):
    ref_data = anchored_threshold_reference
    indices = {"cpi_u": {"values": {"2021": 1, "2025": factor}}}
    monkeypatch.setattr(reference, "load_inflation_indices", lambda: indices)
    ref_data["inflation_indices"] = indices
    spec = PovertyMeasure.from_preset(
        preset,
        anchor_year=anchor,
        geographic_adjustment=geo,
        threshold_multiplier=1.125,
    )
    # Two incomes per unit test both sides of the strict poverty boundary.
    thresholds = np.repeat(np.array(base) * spec.threshold_multiplier, 2)
    cash = thresholds - np.tile([0.125, 0], 3)
    fips, nper = [2, 2, 15, 15, 6, 6], [1, 1, 2, 2, 3, 3]
    kids = [0] * 6
    df, ctx = _threshold_frame(
        2025, fips=fips, nper=nper, kids=kids, adults=nper
    )
    rent = [10000] * 4 + [rent10k] * 2
    df["SPM_GEOADJ"] = np.array(rent) / 10000
    cps, _ = compute_thresholds(df, spec, ctx=ctx)
    np.testing.assert_array_equal(cps, thresholds)
    poor = [True, False] * 3
    assert (cash < cps).tolist() == poor

    bundle = _microcosm_bundle(
        2025, fips=fips, nper=nper, kids=kids, adults=nper, cash=cash.tolist()
    )
    units = bundle["related"]
    units["geo10k"] = rent
    node = shutil.which("node")
    if node is not None:
        result = subprocess.run(
            [
                node,
                "--input-type=module",
                "-e",
                """
import { readFileSync } from "node:fs";
import { evaluateBundle } from "./web/src/engine/povEngine.js";
const { bundle, refData, spec } = JSON.parse(readFileSync(0, "utf8"));
const result = evaluateBundle(bundle, refData, spec, { includeUnitResults: true });
console.log(JSON.stringify(result.unit_results));
""",
            ],
            input=json.dumps(
                {"bundle": bundle, "refData": ref_data, "spec": asdict(spec)}
            ),
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=True,
        )
        browser = json.loads(result.stdout)
        assert [unit["threshold"] for unit in browser] == cps.tolist()
        assert [unit["poor"] for unit in browser] == poor

    # Microcosm reports aggregates, so check each pair separately.
    microcosm_rates = []
    for index in (0, 2, 4):
        pair = {
            key: values[index : index + 2] for key, values in units.items()
        }
        result = evaluate_microcosm_measure(
            2025, spec, bundle={"reference_year": 2025, "related": pair}
        )
        microcosm_rates.append(result["all_pct"])
    assert microcosm_rates == [50.0, 50.0, 50.0]
    if node is None:
        pytest.skip("Node is needed to check browser parity")


def test_native_stata_hhs_inflates_the_anchor_guideline():
    spec = PovertyMeasure.from_preset("fpl_138pct_medicaid", anchor_year=2021)
    native = generate_stata_do(spec, 2025)
    factor = inflation_factor(spec.inflation_index, 2021, 2025)
    uprate = f"replace _hhs_guideline = round(_hhs_guideline * {factor!r})"
    multiply = "gen double alt_threshold = _hhs_guideline * 1.38"
    assert uprate in native
    assert native.index(uprate) < native.index(multiply)
    anchors = load_fpl_guidelines()[2021]["contiguous_48_dc"]
    assert f"gen double _hhs_base = {anchors['base_1']}" in native
    for anchor in (None, 2025):
        same_year = generate_stata_do(replace(spec, anchor_year=anchor), 2025)
        assert "round(_hhs_guideline" not in same_year
        assert multiply in same_year


@pytest.mark.parametrize("geo", ["none", "alaska_hawaii", "acs_rent_index"])
def test_native_stata_hhs_uses_selected_geography(geo):
    spec = PovertyMeasure.from_preset(
        "fpl_100pct", anchor_year=2021, geographic_adjustment=geo
    )
    native = generate_stata_do(spec, 2025)
    for fips in (2, 15):
        assert (f"if GESTFIPS == {fips}\n" in native) == (
            geo == "alaska_hawaii"
        )
    rent = "replace _hhs_guideline = _hhs_guideline * SPM_GEOADJ"
    assert (rent in native) == (geo == "acs_rent_index")
    if geo == "acs_rent_index":
        assert "case(upper) asdouble clear" in native
        assert native.index(rent) < native.index("round(_hhs_guideline")
    assert "alt_resources < alt_threshold" in native


@pytest.mark.parametrize(
    ("preset", "anchor_year", "ratio_year"),
    [
        ("opm", 2021, 2021),
        ("opm", None, 2025),
        # The default BLS CE basket takes the non-harmonized branch.
        ("spm", 2019, 2019),
        ("spm", None, 2025),
        # Harmonized CE baskets take the custom basket branch.
        ("spm_consistent_2026", 2021, 2021),
        ("spm_consistent_2026", None, 2025),
    ],
)
def test_every_threshold_branch_reads_the_base_year_ratio(
    monkeypatch, preset, anchor_year, ratio_year
):
    years = []
    for module in (engine, microcosm):

        def recording(fips, year, real=module.alaska_hawaii_factors):
            years.append(year)
            return real(fips, year)

        monkeypatch.setattr(module, "alaska_hawaii_factors", recording)
    spec = PovertyMeasure.from_preset(
        preset, anchor_year=anchor_year, geographic_adjustment="alaska_hawaii"
    )
    fips, nper, kids, adults = [2, 15, 6], [4] * 3, [2] * 3, [2] * 3
    df, ctx = _threshold_frame(
        2025, fips=fips, nper=nper, kids=kids, adults=adults
    )
    compute_thresholds(df, spec, ctx=ctx)
    bundle = _microcosm_bundle(
        2025, fips=fips, nper=nper, kids=kids, adults=adults, cash=[0.0] * 3
    )
    evaluate_microcosm_measure(2025, spec, bundle=bundle)
    # One lookup per engine, both from the threshold's base year.
    assert years == [ratio_year, ratio_year]


def test_alaska_hawaii_factors_reject_a_year_outside_the_table():
    with pytest.raises(ValueError, match="AK/HI guideline ratio for 2017"):
        alaska_hawaii_factors(np.array([2]), 2017)


def test_hhs_guideline_scale_outside_hhs_structure_is_linear():
    hhs = PRESETS["fpl_100pct"]
    assert hhs.effective_equivalence_scale == "hhs_guideline"
    spec = replace(hhs, threshold_structure="component_basket")
    assert spec.equivalence_scale == "hhs_guideline"
    assert spec.effective_equivalence_scale == "linear_per_person"
    linear = replace(spec, equivalence_scale="linear_per_person")
    betson = replace(spec, equivalence_scale="three_parameter")

    # Three adults in California: linear gives about 0.83, Betson 1.0.
    df, ctx = _threshold_frame(2025, fips=[6], nper=[3], kids=[0], adults=[3])
    hhs_t, _ = compute_thresholds(df, spec, ctx=ctx)
    linear_t, _ = compute_thresholds(df, linear, ctx=ctx)
    betson_t, _ = compute_thresholds(df, betson, ctx=ctx)
    expected = linear_per_person_scale(np.array([3.0]))[0]
    assert expected < 0.9
    assert hhs_t[0] == linear_t[0]
    assert hhs_t[0] / betson_t[0] == pytest.approx(expected, abs=1e-4)

    # Microcosm: a ladder of incomes across both thresholds.
    cash = np.arange(0.0, 80001.0, 1000.0)
    n = len(cash)
    bundle = _microcosm_bundle(
        2025,
        fips=[6] * n,
        nper=[3] * n,
        kids=[0] * n,
        adults=[3] * n,
        cash=cash,
    )
    rates = [
        evaluate_microcosm_measure(2025, s, bundle=bundle)["all_pct"]
        for s in (spec, linear, betson)
    ]
    assert rates[0] == rates[1]
    assert rates[1] < rates[2]

    # from_preset applies the browser's rule to every non-HHS structure.
    for structure in ("component_basket", "orshansky_food_multiplier"):
        custom = PovertyMeasure.from_preset(
            "fpl_100pct", threshold_structure=structure
        )
        assert custom.equivalence_scale == "linear_per_person"
    kept = PovertyMeasure.from_preset("fpl_100pct", threshold_multiplier=2.0)
    assert kept.equivalence_scale == "hhs_guideline"


def test_exports_and_web_bundle():
    df = _synthetic_asec(2025)
    bundle = build_web_unit_bundle(df, overlays={})
    assert bundle["n_cohabiting_units"] == 3
    assert bundle["n_related_units"] == 3
    for preset_name in (
        "opm",
        "opm_plus",
        "spm",
        "spm_no_geoadj",
        "hipm",
        "fpl_200pct",
    ):
        spec = PRESETS[preset_name]
        native = generate_stata_do(spec, 2025, mode="native")
        bridge = generate_stata_do(spec, 2025, mode="python_bridge")
        py = generate_python_snippet(spec, 2025)
        if preset_name == "spm_no_geoadj":
            assert native.endswith("exit 198\n")
        else:
            assert (
                "assert rec_rel_raw21_sum == rel_ftotval if POV_UNIV == 1"
                in native
            )
        assert "from povcalc import" in bridge
        assert "evaluate_measure" in py
    # Native Stata must fail loud (emit WARNING) on HIPM/TAXSIM instead of silently dropping
    assert "WARNING:" in generate_stata_do(
        PRESETS["hipm"], 2025, mode="native"
    )
    assert "SPM_FEDTAX" in generate_stata_do(
        PRESETS["spm"], 2019, mode="native"
    )


def _varied_tables(
    reference_year: int = 2025,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """The synthetic tables plus households that reach every branch of the
    native do-files, with household-reported SNAP and LIHEAP dollars.

    - Household 2's $5 of SNAP splits into $2.50 for each one-person related
      family; half up gives $3, half to even $2. Its $7 of LIHEAP gives $3.50,
      $4 either way.
    - Household 4 holds two roommates, one SPM unit and one family each, so
      its $5 of SNAP and $1 of LIHEAP split into halves on both branches.
    - Household 5's SPM units and families hold 1 and 2 of its 3 people, so
      $10 of SNAP splits into $3.33 and $6.67.
    - Household 6 splits 7 + 3, where $45 x (7/10) is 31.499...: the engine's
      order of operations rounds it to $31 and 45 x 7 / 10 to $32. Its 3-person
      unit has a head of 66, whom the elderly cutoffs skip.
    - Household 7 is one SPM unit of three families: a householder, a
      cohabiting partner of 66 with Social Security and taxes, and an
      unrelated child of 12 outside the poverty universe with survivor
      benefits. The householder has an ACTC and the partner an EITC and
      another credit, so summing any credit by SPM unit changes a family.
    - Household 8 is a 10-person family, past the 9-person cutoff cell.
    - The person table lacks SPM_BBSUBVAL, as pppub19-21 and pppub26 do, so
      the do-file's guard creates it.
    - Several SPM thresholds are odd, so rounding after a multiplier differs
      from rounding before it.
    """
    mat = load_opm_threshold_matrices()[reference_year]
    persons, families, households = _synthetic_tables(reference_year)
    households["HFDVAL"] = households["H_SEQ"].map({1: 10, 2: 5}).fillna(0)
    households["HENGVAL"] = households["H_SEQ"].map({2: 7}).fillna(0)
    rows, fams, hhs = [], [], []

    def household(ph_seq, fam_specs, units, *, snap=0, liheap=0, state=6):
        """fam_specs: (FTYPE, members); a member is a dict with age, famrel,
        unit and optional incomes and taxes. units: SPM unit -> threshold."""
        p_seq = 0
        members = [m for _, ms in fam_specs for m in ms]
        for pf_seq, (ftype, fam_members) in enumerate(fam_specs, start=1):
            raw = sum(sum(m.get("incomes", {}).values()) for m in fam_members)
            size = len(fam_members)
            kids = sum(m["age"] < 18 for m in fam_members)
            head_age = fam_members[0]["age"]
            in_universe = not (ftype == 5 and head_age < 15)
            cell = (
                min(size, 9),
                min(kids, min(size, 9) - 1, 8),
                size <= 2 and head_age >= 65,
            )
            # Census writes -1 for secondary individuals under 15.
            cutoff = mat[cell] if in_universe else -1
            fams.append(
                {
                    "FH_SEQ": ph_seq,
                    "FFPOS": pf_seq,
                    "FTYPE": ftype,
                    "FTOTVAL": raw,
                    "FPOVCUT": cutoff,
                    "FPERSONS": size,
                    "FRELU18": kids,
                    "FAMLIS": (1 if raw < cutoff else 2) if in_universe else 0,
                }
            )
            for m in fam_members:
                p_seq += 1
                unit = [x for x in members if x["unit"] == m["unit"]]
                unit_kids = sum(x["age"] < 18 for x in unit)
                unit_moop = sum(
                    x.get("pmed", 0) + x.get("pemcprem", 0) for x in unit
                )
                # Census sets the SPM unit's flags on every member.
                cohabit = any(x.get("cohabit") for x in unit)
                unrelated_child = any(x.get("unrelated_child") for x in unit)
                head = next(x for x in unit if x.get("spm_head"))
                rows.append(
                    _make_person(
                        ph_seq=ph_seq,
                        pf_seq=pf_seq,
                        p_seq=p_seq,
                        age=m["age"],
                        famrel=m["famrel"],
                        spm_id=m["unit"],
                        spm_head=int(bool(m.get("spm_head"))),
                        spm_hage=head["age"],
                        spm_numper=len(unit),
                        spm_numkids=unit_kids,
                        spm_numadults=len(unit) - unit_kids,
                        pov_univ=int(in_universe or m["age"] >= 15),
                        perlis=(
                            (1 if raw < cutoff else 2) if in_universe else 0
                        ),
                        mcare=1 if m["age"] >= 65 else 2,
                        wcohabit=int(cohabit),
                        wui_lt15=int(unrelated_child),
                        incomes=m.get("incomes"),
                        fedtax_ac=m.get("fedtax", 0),
                        fedtax_bc=m.get("fedtax_bc", m.get("fedtax", 0)),
                        statetax_a=m.get("statetax", 0),
                        fica=m.get("fica", 0),
                        eit_cred=m.get("eitc", 0),
                        actc_crd=m.get("actc", 0),
                        spm_snap=600 * len(unit) if snap else 0,
                        pmed=m.get("pmed", 0),
                        pemcprem=m.get("pemcprem", 0),
                        spm_moop=unit_moop,
                        spm_thresh=units[m["unit"]],
                    )
                )
        hhs.append(
            {
                "H_SEQ": ph_seq,
                "GESTFIPS": state,
                "HFDVAL": snap,
                "HENGVAL": liheap,
            }
        )

    def kid(age, unit, famrel=3):
        return {"age": age, "famrel": famrel, "unit": unit}

    household(
        4,
        [
            (
                2,
                [
                    {
                        "age": 30,
                        "famrel": 0,
                        "unit": 4001,
                        "spm_head": True,
                        "incomes": {"WSAL_VAL": 30000},
                        "fedtax": 1500,
                        "fica": 2295,
                    }
                ],
            ),
            (
                5,
                [
                    {
                        "age": 28,
                        "famrel": 0,
                        "unit": 4002,
                        "spm_head": True,
                        "incomes": {"WSAL_VAL": 9000},
                        "fica": 689,
                    }
                ],
            ),
        ],
        {4001: 21001, 4002: 20999},
        snap=5,
        liheap=1,
    )
    household(
        5,
        [
            (
                2,
                [
                    {
                        "age": 50,
                        "famrel": 0,
                        "unit": 5001,
                        "spm_head": True,
                        "incomes": {"WSAL_VAL": 40000},
                        "fedtax": 3000,
                        "statetax": 900,
                        "fica": 3060,
                    }
                ],
            ),
            (
                4,
                [
                    {
                        "age": 30,
                        "famrel": 1,
                        "unit": 5002,
                        "spm_head": True,
                        "incomes": {"WSAL_VAL": 12000},
                        "fedtax": -2000,
                        "fedtax_bc": 0,
                        "eitc": 2000,
                        "fica": 918,
                    },
                    kid(4, 5002),
                ],
            ),
        ],
        {5001: 22000, 5002: 25001},
        snap=10,
        liheap=5,
    )
    household(
        6,
        [
            (
                1,
                [
                    {
                        "age": 41,
                        "famrel": 1,
                        "unit": 6001,
                        "spm_head": True,
                        "incomes": {"WSAL_VAL": 52000},
                        "fedtax": 1200,
                        "fica": 3978,
                    },
                    {
                        "age": 39,
                        "famrel": 2,
                        "unit": 6001,
                        "incomes": {"WSAL_VAL": 18000},
                        "fica": 1377,
                    },
                    *[kid(a, 6001) for a in (16, 13, 11, 8, 3)],
                ],
            ),
            (
                4,
                [
                    {
                        "age": 66,
                        "famrel": 1,
                        "unit": 6002,
                        "spm_head": True,
                        "incomes": {"SS_VAL": 21000},
                        "pemcprem": 2220,
                        "pmed": 650,
                    },
                    kid(9, 6002),
                    kid(6, 6002),
                ],
            ),
        ],
        {6001: 48001, 6002: 30001},
        snap=45,
        liheap=3,
        state=36,
    )
    household(
        7,
        [
            (
                2,
                [
                    {
                        "age": 45,
                        "famrel": 0,
                        "unit": 7001,
                        "spm_head": True,
                        "incomes": {"WSAL_VAL": 25000},
                        "fedtax": 1000,
                        "fedtax_bc": 1400,
                        "actc": 400,
                        "statetax": 300,
                        "fica": 1913,
                    }
                ],
            ),
            (
                5,
                [
                    {
                        "age": 66,
                        "famrel": 0,
                        "unit": 7001,
                        "cohabit": True,
                        "incomes": {"SS_VAL": 15000, "WSAL_VAL": 10000},
                        "fedtax": 500,
                        "fedtax_bc": 800,
                        "eitc": 200,
                        "fica": 765,
                        "pemcprem": 2220,
                        "pmed": 1400,
                    }
                ],
            ),
            (
                5,
                [
                    {
                        "age": 12,
                        "famrel": 0,
                        "unit": 7001,
                        "unrelated_child": True,
                        "incomes": {"SS_VAL": 3000},
                    }
                ],
            ),
        ],
        {7001: 33001},
        snap=6,
        liheap=2,
    )
    household(
        8,
        [
            (
                1,
                [
                    {
                        "age": 44,
                        "famrel": 1,
                        "unit": 8001,
                        "spm_head": True,
                        "incomes": {"WSAL_VAL": 61000},
                        "fedtax": -1500,
                        "fedtax_bc": 2500,
                        "eitc": 2500,
                        "actc": 1500,
                        "statetax": 1100,
                        "fica": 4667,
                    },
                    {"age": 42, "famrel": 2, "unit": 8001},
                    *[kid(a, 8001) for a in (17, 15, 14, 12, 10, 7, 5, 1)],
                ],
            ),
        ],
        {8001: 61001},
        snap=1200,
        liheap=400,
        state=48,
    )
    extra = pd.DataFrame(rows)
    _add_spm_aggregates(extra)
    persons = pd.concat([persons, extra], ignore_index=True).drop(
        columns="SPM_BBSUBVAL"
    )
    families = pd.concat([families, pd.DataFrame(fams)], ignore_index=True)
    households = pd.concat([households, pd.DataFrame(hhs)], ignore_index=True)
    return persons, families, households


def _do_file_frames(reference_year: int = 2025):
    """(label, frame, person CSV columns) for the do-file tests."""
    out = []
    for label, tables in (
        ("synthetic", _synthetic_tables(reference_year)),
        ("varied", _varied_tables(reference_year)),
    ):
        frame = assemble_asec_microdata(*tables, reference_year)
        out.append((label, _with_corrections(frame), set(tables[0].columns)))
    return out


def _assert_do_file_reproduces_engine(native, spec, df, person_columns, label):
    """Run the do-file's data steps on ``df`` and compare with the engine."""
    built = run_data_steps(native, df, person_columns)
    universe = (
        (df["POV_UNIV"] == 1).to_numpy()
        if spec.exclude_unrelated_children_under_15
        else np.ones(len(df), dtype=bool)
    )
    resources = compute_resources(df, spec)
    thresholds, _ = compute_thresholds(df, spec)
    np.testing.assert_array_equal(
        built["alt_univ"].to_numpy() == 1, universe, err_msg=label
    )
    np.testing.assert_array_equal(
        built["alt_resources"].to_numpy()[universe],
        resources[universe],
        err_msg=label,
    )
    np.testing.assert_array_equal(
        built["alt_threshold"].to_numpy()[universe],
        thresholds[universe],
        err_msg=label,
    )
    np.testing.assert_array_equal(
        built["alt_poor"].to_numpy()[universe],
        (resources < thresholds)[universe],
        err_msg=label,
    )
    np.testing.assert_array_equal(
        built["pwgt"].to_numpy(),
        df["MARSUPWT"].to_numpy() / 100,
        err_msg=label,
    )


_NATIVE_WARNING_PRESETS = {
    "opm_pce_from_2021": "anchored Orshansky thresholds for related families",
    "opm_ccpi_from_2021": "anchored Orshansky thresholds for related families",
    "spm_anchored_2019_cpi_u": "recomputed SPM thresholds",
    "spm_anchored_2019_pce": "recomputed SPM thresholds",
    "spm_anchored_2021_cpi_u": "recomputed SPM thresholds",
    "spm_anchored_2021_c_cpi_u": "recomputed SPM thresholds",
    "spm_anchored_2021_pce": "recomputed SPM thresholds",
    "spm_no_geoadj": "recomputed SPM thresholds",
    "spm_no_tenure": "recomputed SPM thresholds",
    "spm_nas_scale": "recomputed SPM thresholds",
    "spm_consistent_2026": "custom BLS CE component shares/toggles",
    "spm_ce_cash_only": "custom BLS CE component shares/toggles",
    "spm_ce_no_internet": "custom BLS CE component shares/toggles",
    "hipm": "health-inclusive accounting",
}
_RENT_INDEX_PRESETS = {
    "spm_consistent_2026",
    "spm_ce_cash_only",
    "spm_ce_no_internet",
}
_HOUSING_CAP_PRESETS = _RENT_INDEX_PRESETS | {
    "spm_no_geoadj",
    "spm_no_tenure",
    "spm_nas_scale",
}


@pytest.mark.parametrize("year", REFERENCE_YEARS)
def test_native_stata_presets_reproduce_engine_or_warn(year):
    frames = _do_file_frames(year)
    for preset, spec in PRESETS.items():
        native = generate_stata_do(spec, year, mode="native")
        recovers_rent = preset in _RENT_INDEX_PRESETS
        adjusts_subsidy = preset in _HOUSING_CAP_PRESETS
        assert ("recovering the ACS rent index" in native) == recovers_rent
        assert ("housing subsidy cap" in native) == adjusts_subsidy
        needs_bridge = recovers_rent or adjusts_subsidy
        assert native.endswith("exit 198\n") == needs_bridge
        if needs_bridge:
            assert "* WARNING:" in native and "mode='python_bridge'" in native
            assert "import delimited" not in native
            assert "alt_poor" not in native
        # An anchored preset in its own base year is the published measure.
        if preset in _NATIVE_WARNING_PRESETS and spec.anchor_year != year:
            assert "* WARNING:" in native, preset
            assert f"*   - {_NATIVE_WARNING_PRESETS[preset]}" in native
            continue
        assert "* WARNING:" not in native, preset
        for label, frame, person_columns in frames:
            _assert_do_file_reproduces_engine(
                native, spec, frame, person_columns, f"{year} {preset} {label}"
            )


def test_varied_frame_reaches_the_rounding_cases():
    df = _do_file_frames(2025)[1][1]

    def shares(ph_seq, column):
        return sorted(set(df.loc[df["PH_SEQ"] == ph_seq, column]))

    # Halves round to even on both branches: $5 / 2 -> $2 and $1 / 2 -> $0.
    for prefix in ("spm", "opm"):
        assert shares(4, f"{prefix}_reported_snap") == [2]
        assert shares(4, f"{prefix}_reported_liheap") == [0]
        # Thirds round to the nearer dollar: $10 -> $3 and $7.
        assert shares(5, f"{prefix}_reported_snap") == [3, 7]
        # $45 x (7/10) is just under $31.50.
        assert shares(6, f"{prefix}_reported_snap") == [14, 31]
    assert shares(2, "opm_reported_snap") == [2]


@pytest.mark.parametrize(
    "preset", ["opm", "fpl_100pct", "spm_reported_transfers", "spm"]
)
def test_native_stata_reported_dollars_round_like_the_engine(preset):
    spec = PovertyMeasure.from_preset(
        preset,
        transfer_source="reported_dollars_only",
        include_snap=True,
        include_liheap=True,
    )
    native = generate_stata_do(spec, 2025, mode="native")
    assert "* WARNING:" not in native
    for label, frame, person_columns in _do_file_frames(2025):
        _assert_do_file_reproduces_engine(
            native, spec, frame, person_columns, f"{preset} {label}"
        )


_SETTING_OPTIONS = {
    "tax_model": ("census_tax_model", "taxsim", "policyengine"),
    "transfer_source": (
        "reported_receipt",
        "reported_dollars_only",
        "policyengine",
    ),
    "threshold_structure": (
        "component_basket",
        "orshansky_food_multiplier",
        "administrative_guideline",
    ),
    "geographic_adjustment": ("acs_rent_index", "none", "alaska_hawaii"),
    "equivalence_scale": (
        "three_parameter",
        "nas_two_parameter",
        "linear_per_person",
        "orshansky_48cell",
        "hhs_guideline",
    ),
    "inflation_index": ("cpi_u", "c_cpi_u", "pce"),
    "nas_child_weight": (0.5,),
    "nas_economy_scale": (0.6,),
    "threshold_multiplier": (0.5, 2.0),
    "anchor_year": (None, 2025, 2021),
}


def _single_setting_changes(spec):
    for field in fields(spec):
        if field.name in {
            "name",
            "label",
            "pool_household",
        } or field.name in dict(CE_CHOICE_FIELDS):
            continue
        value = getattr(spec, field.name)
        options = (
            (not value,)
            if isinstance(value, bool)
            else _SETTING_OPTIONS.get(field.name, ())
        )
        for option in options:
            if option != value:
                try:
                    yield (
                        field.name,
                        option,
                        replace(spec, **{field.name: option}),
                    )
                except ValueError:
                    continue


def test_native_stata_reproduces_engine_or_warns_for_single_changes():
    """Every preset with one setting changed. The export refuses exactly the
    specs the engine refuses for want of cohabiting-unit columns, and a
    do-file without a warning builds the engine's universe, resources,
    thresholds and poverty flags. Do-files that warn are not compared: some
    need an overlay the frame lacks."""
    checked = 0
    for year in (2021, 2025):
        frames = _do_file_frames(year)
        for preset, base in PRESETS.items():
            for field, option, spec in _single_setting_changes(base):
                label = f"{year} {preset} {field}={option!r}"
                try:
                    native = generate_stata_do(spec, year, mode="native")
                except ValueError as refusal:
                    assert "full cohabiting unit" in str(refusal), label
                    with pytest.raises(ValueError, match="cohabiting"):
                        compute_resources(frames[0][1], spec)
                    continue
                if "* WARNING:" in native:
                    continue
                for frame_label, frame, person_columns in frames:
                    _assert_do_file_reproduces_engine(
                        native,
                        spec,
                        frame,
                        person_columns,
                        f"{label} {frame_label}",
                    )
                    checked += 1
    # Hundreds of warning-free do-files, so the sweep is not vacuous.
    assert checked > 1000


def test_native_stata_merges_keep_households_without_people():
    """hhpub and ffpub list households and families with no person records
    (26,288 households in hhpub19), so a merge that asserts every record
    matches would stop the do-file in Stata."""
    for year in REFERENCE_YEARS:
        for spec in PRESETS.values():
            native = generate_stata_do(spec, year, mode="native")
            if native.endswith("exit 198\n"):
                assert "import delimited" not in native
                continue
            merges = [
                ln for ln in native.splitlines() if ln.startswith("merge ")
            ]
            assert len(merges) == 3
            for line in merges:
                kept = re.search(r"keep\(([^)]*)\)", line)
                asserted = re.search(r"assert\(([^)]*)\)", line)
                assert kept is not None and "using" not in kept.group(1), line
                if asserted is not None:
                    assert "using" in asserted.group(1).split(), line


@pytest.mark.skipif(
    not default_asec_zip_path(2025).exists(),
    reason="ASEC 2026 zip not cached locally",
)
def test_native_stata_reproduces_engine_on_real_asec_if_cached():
    """The warning-free do-files of every preset with at most one setting
    changed reproduce the engine on the real RY2025 file."""
    zp = default_asec_zip_path(2025)
    df = load_asec_microdata(2025, zip_path=zp)
    with zipfile.ZipFile(zp) as archive:
        with archive.open(find_zip_member(archive, "pppub26.csv")) as handle:
            person_columns = set(pd.read_csv(handle, nrows=0).columns)
    checked = 0
    for preset, base in PRESETS.items():
        specs = [(preset, base)] + [
            (f"{preset} {field}={option!r}", spec)
            for field, option, spec in _single_setting_changes(base)
        ]
        for label, spec in specs:
            try:
                native = generate_stata_do(spec, 2025, mode="native")
            except ValueError:
                continue
            if "* WARNING:" not in native:
                _assert_do_file_reproduces_engine(
                    native, spec, df, person_columns, label
                )
                checked += 1
    assert checked > 400


_BROWSER_NATIVE_SNIPPETS = """
import { readFileSync } from "node:fs";
import {
  defaultSpecForPreset,
  generateStataSnippetFromSpec,
} from "./web/src/engine/povEngine.js";
import { VARIANT_PRESETS } from "./web/src/lib/variantPresets.js";
const ref = JSON.parse(readFileSync("web/public/data/reference.json", "utf8"));
const OPTIONS = [
  ["tax_model", "taxsim"],
  ["tax_model", "policyengine"],
  ["transfer_source", "reported_dollars_only"],
  ["transfer_source", "policyengine"],
  ["inflation_index", "pce"],
  ["inflation_index", "c_cpi_u"],
  ["equivalence_scale", "three_parameter"],
  ["equivalence_scale", "nas_two_parameter"],
  ["equivalence_scale", "linear_per_person"],
  ["equivalence_scale", "orshansky_48cell"],
  ["threshold_structure", "component_basket"],
  ["threshold_structure", "orshansky_food_multiplier"],
  ["threshold_structure", "administrative_guideline"],
  ["geographic_adjustment", "none"],
  ["geographic_adjustment", "acs_rent_index"],
  ["geographic_adjustment", "alaska_hawaii"],
  ["threshold_multiplier", 0.5],
  ["anchor_year", 2025],
  ["anchor_year", 2021],
  ["nas_child_weight", 0.5],
  ["nas_economy_scale", 0.6],
  ["ce_reference_share", 0.83],
  ["other_needs_multiplier", 1.25],
];
// Settings the page's template ignores together.
const ABSORBED = {
  transfer_source: "reported_dollars_only",
  include_housing_subsidies: true,
  include_school_lunch: true,
  include_wic: true,
  include_broadband_subsidies: true,
  tax_model: "taxsim",
  anchor_year: 2025,
  inflation_index: "pce",
  nas_child_weight: 0.5,
};
const specs = [];
for (const preset of ["spm", "opm", "fpl", "hipm"]) {
  const base = defaultSpecForPreset(preset, ref);
  const changed = [[preset, base], [`${preset} absorbed`, { ...base, ...ABSORBED }]];
  for (const [field, value] of Object.entries(base)) {
    if (typeof value === "boolean") {
      changed.push([`${preset} ${field}=${!value}`, { ...base, [field]: !value }]);
    }
  }
  for (const [field, value] of OPTIONS) {
    changed.push([`${preset} ${field}=${value}`, { ...base, [field]: value }]);
  }
  for (const [name, spec] of changed) {
    specs.push([name, spec, null], [`${name} (${preset} active)`, spec, preset]);
  }
}
for (const [name, variant] of Object.entries(VARIANT_PRESETS)) {
  specs.push([name, variant.apply(ref), null]);
}
const out = [];
for (const [name, spec, active] of specs) {
  try {
    out.push({ name, snippet: generateStataSnippetFromSpec(spec, active, 2025, ref) });
  } catch {
    // The export check refuses it; the page offers no code.
  }
}
console.log(JSON.stringify(out));
"""


def test_browser_native_stata_closing_commands_run():
    """Each closing command the page prints runs and writes povcalc's
    do-file, and a page snippet without a warning gets a do-file without
    one."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    result = subprocess.run(
        [node, "--input-type=module", "-e", _BROWSER_NATIVE_SNIPPETS],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=True,
    )
    snippets = json.loads(result.stdout)
    assert len(snippets) > 300
    assert sum("WARNING" not in item["snippet"] for item in snippets) > 50
    prefix = "*   python -c '"
    for item in snippets:
        line = item["snippet"].splitlines()[-1]
        assert line.startswith(prefix) and line.endswith("'"), item["name"]
        command = line[len(prefix) : -1].replace("'\\''", "'")
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            exec(command, {})
        do_file = printed.getvalue()
        if "exit 198" in item["snippet"]:
            assert do_file.startswith("* Reproducible Stata 16+ bridge")
            assert "evaluate_measure(df, spec)" in do_file
            continue
        assert do_file.startswith("* Native Stata replication"), item["name"]
        if "WARNING" not in item["snippet"]:
            assert "* WARNING:" not in do_file, item["name"]


@pytest.mark.parametrize(
    ("preset", "overrides", "reported_dollars_helps"),
    [
        ("opm", {"include_snap": True}, True),
        ("opm", {"include_housing_subsidies": True}, True),
        ("opm", {"deduct_work_and_childcare": True}, False),
        ("opm", {"deduct_child_support_paid": True}, False),
        ("spm", {"pool_related_subfamilies": False}, False),
        (
            "opm",
            {"pool_cohabiting_partners": True, "include_snap": True},
            True,
        ),
    ],
)
def test_native_stata_refuses_specs_the_engine_refuses(
    preset, overrides, reported_dollars_helps
):
    spec = PovertyMeasure.from_preset(preset, **overrides)
    with pytest.raises(ValueError):
        compute_resources(_synthetic_asec(2025), spec)
    with pytest.raises(
        ValueError, match="only for the full cohabiting unit"
    ) as e:
        generate_stata_do(spec, 2025, mode="native")
    assert "pool related subfamilies" in str(e.value)
    assert ("reported_dollars_only" in str(e.value)) == reported_dollars_helps


def test_native_stata_cohabiting_orshansky_keeps_full_inflation_precision():
    spec = replace(PRESETS["opm_plus"], inflation_index="cpi_telephone")
    native = generate_stata_do(spec, 2025, mode="native")
    factor = float(re.search(r"round\(_orsh_base \* ([\d.]+)\)", native)[1])
    matrix = load_opm_threshold_matrices()[2021]
    sizes, children, elderly = zip(*matrix)
    df, ctx = _threshold_frame(
        2025,
        fips=[6] * len(matrix),
        nper=sizes,
        kids=children,
        adults=np.subtract(sizes, children),
    )
    ctx["hage"] = np.where(elderly, 65, 40)
    expected, _ = compute_thresholds(df, spec, ctx=ctx)
    actual = np.floor(np.array(list(matrix.values())) * factor + 0.5)
    np.testing.assert_array_equal(actual, expected)


@pytest.mark.parametrize(
    ("preset", "overrides", "reason"),
    [
        ("opm", {"pool_related_subfamilies": False}, "split-family units"),
        (
            "opm",
            {"pool_unrelated_children_under_15": True},
            "partial pooling",
        ),
        (
            "spm",
            {
                "pool_cohabiting_partners": False,
                "pool_foster_children": False,
                "pool_unrelated_children_under_15": False,
                "transfer_source": "reported_dollars_only",
                "deduct_work_and_childcare": False,
                "deduct_child_support_paid": False,
            },
            "component basket thresholds for related families",
        ),
        (
            "spm",
            {"equivalence_scale": "linear_per_person"},
            "linear_per_person",
        ),
        ("opm", {"geographic_adjustment": "acs_rent_index"}, "acs_rent_index"),
        (
            "opm_plus",
            {"geographic_adjustment": "acs_rent_index"},
            "acs_rent_index on Orshansky thresholds",
        ),
        ("spm", {"tax_model": "taxsim"}, "tax_model='taxsim'"),
        (
            "opm",
            {"exclude_unrelated_children_under_15": False},
            "outside the official poverty universe",
        ),
        ("opm", {"anchor_year": 2021}, "anchored Orshansky thresholds"),
    ],
)
def test_native_stata_warns_for_unsupported_units_and_thresholds(
    preset, overrides, reason
):
    spec = PovertyMeasure.from_preset(preset, **overrides)
    native = generate_stata_do(spec, 2025, mode="native")
    assert "* WARNING:" in native, reason
    assert f"*   - {reason}" in native
    assert "mode='python_bridge'" in native


_TAX_FLAGS = (
    "include_federal_income_tax",
    "include_eitc",
    "include_refundable_ctc",
    "include_other_refundable_credits",
    "include_state_income_tax",
    "include_payroll_tax",
)


@pytest.mark.parametrize("preset", ["spm", "opm"])
@pytest.mark.parametrize("tax_model", ["taxsim", "policyengine"])
@pytest.mark.parametrize("flag", (None, *_TAX_FLAGS))
def test_native_stata_warns_about_the_tax_model_only_with_a_tax(
    preset, tax_model, flag
):
    """The engine reads the tax model only when the spec includes a tax or
    credit (any of the six flags, as the page's usesAnyTax checks)."""
    spec = PovertyMeasure.from_preset(
        preset,
        tax_model=tax_model,
        **{name: name == flag for name in _TAX_FLAGS},
    )
    assert spec.uses_any_tax == (flag is not None)
    native = generate_stata_do(spec, 2025, mode="native")
    assert (f"tax_model='{tax_model}'" in native) == (flag is not None)


def _synthetic_households() -> pd.DataFrame:
    year = 2025
    matrix = load_opm_threshold_matrices()[year]
    rows = []
    families = []

    def add_unit(
        household, family, age, perrp, earnings, *, child=False, **kw
    ):
        size = 1 + int(child)
        keys = {
            "ph_seq": household,
            "pf_seq": family,
            "spm_id": household * 1000 + family,
            "spm_hage": age,
            "spm_numper": size,
            "spm_numkids": int(child),
            "spm_equiv": 0.6993 if child else 0.4635,
        }
        repeated = {k: v for k, v in kw.items() if k.startswith("spm_")}
        rows.append(
            _make_person(
                p_seq=1,
                age=age,
                famrel=int(child),
                spm_head=1,
                incomes={"WSAL_VAL": earnings},
                **keys,
                **kw,
            )
            | {"PERRP": perrp, "A_EXPRRP": {40: 1, 41: 2}.get(perrp, 14)}
        )
        if child:
            rows.append(
                _make_person(p_seq=2, age=8, famrel=3, **keys, **repeated)
                | {"PERRP": 48, "A_EXPRRP": 5}
            )
        families.append(
            {
                "FH_SEQ": household,
                "FFPOS": family,
                "FTYPE": 1 if child else (2 if perrp == 41 else 5),
                "FTOTVAL": earnings,
                "FPOVCUT": matrix[size, int(child), size == 1 and age >= 65],
                "FPERSONS": size,
                "FRELU18": int(child),
                "FAMLIS": 2,
            }
        )

    # The second roommate has the higher SPM ID and acts as the householder.
    add_unit(1, 1, 22, 55, 10000, spm_snap=1000, spm_work_cc=500, spm_moop=100)
    add_unit(
        1,
        2,
        54,
        41,
        11000,
        spm_ten=1,
        spm_geoadj=1.1234,
        spm_snap=400,
        spm_work_cc=100,
        fedtax_ac=200,
        fedtax_bc=200,
    )
    add_unit(
        2,
        1,
        34,
        40,
        22000,
        child=True,
        spm_ten=2,
        spm_geoadj=0.9500,
        spm_snap=2500,
        spm_house=1800,
        spm_work_cc=900,
        spm_moop=300,
        statetax_a=200,
    )
    add_unit(
        2,
        2,
        18,
        56,
        40000,
        spm_geoadj=1.0010,
        spm_work_cc=700,
        fedtax_ac=2000,
        fedtax_bc=2000,
        fica=1000,
        cov=2,
    )
    add_unit(3, 1, 19, 55, 4000)
    add_unit(3, 2, 20, 55, 26000)
    add_unit(4, 1, 48, 41, 19999, spm_geoadj=1.0154)
    add_unit(5, 1, 68, 41, 95000, spm_ten=2, mcare=1, phip=1500)

    persons = pd.DataFrame(rows)
    persons["P_SEQ"] = persons.groupby("PH_SEQ").cumcount() + 1
    persons["PPPOS"] = persons["P_SEQ"] * 10 + 1
    persons["MARSUPWT"] += persons["PH_SEQ"] * 111 + persons["P_SEQ"] * 17
    by_unit = persons.groupby("SPM_ID")
    for spm, person in (
        ("SPM_TOTVAL", "PTOTVAL"),
        ("SPM_FEDTAX", "FEDTAX_AC"),
        ("SPM_FEDTAXBC", "FEDTAX_BC"),
        ("SPM_STTAX", "STATETAX_A"),
        ("SPM_FICA", "FICA"),
    ):
        persons[spm] = by_unit[person].transform("sum")
    persons["SPM_RESOURCES"] = (
        persons["SPM_TOTVAL"]
        + persons["SPM_SNAPSUB"]
        + persons["SPM_CAPHOUSESUB"]
        - persons["SPM_FEDTAX"]
        - persons["SPM_STTAX"]
        - persons["SPM_FICA"]
        - persons["SPM_CAPWKCCXPNS"]
        - persons["SPM_MEDXPNS"]
    )
    persons["SPM_POOR"] = persons["SPM_RESOURCES"].lt(
        persons["SPM_POVTHRESHOLD"]
    )
    households = pd.DataFrame(
        {
            "H_SEQ": [1, 2, 3, 4, 5],
            "HRHTYPE": [6, 3, 10, 7, 6],
            "GESTFIPS": [6, 2, 6, 15, 36],
            "HFDVAL": [700, 3600, 0, 250, 0],
            "HENGVAL": [50, 300, 0, 0, 0],
        }
    )
    df = assemble_asec_microdata(
        persons, pd.DataFrame(families), households, year
    )
    return _with_corrections(df)


def _household_overlays(df):
    keys = df[["PH_SEQ", "P_SEQ"]]
    amount = keys["PH_SEQ"] * 10 + keys["P_SEQ"]
    tax = keys.assign(
        fedtax_bc=amount * 17 + 0.125,
        eitc=amount * 3,
        actc=amount * 2,
        other_credits=amount,
        sttax=amount * 2,
        fica=amount * 4,
    )
    pe_tax = tax.assign(sttax=amount * 7, fica=amount * 11)
    pe_transfer = keys.assign(
        ssi=amount * 2,
        tanf=amount,
        snap=amount * 5 + 0.375,
        housing=amount * 4,
        school_lunch=amount * 3,
        liheap=amount * 2,
        wic=amount,
        broadband=amount,
    )
    return {
        "taxsim": tax.iloc[::-1],
        "policyengine_tax": pe_tax.iloc[::-1],
        "policyengine_transfer": pe_transfer.iloc[::-1],
    }


def _household_cases():
    spm = PRESETS["spm"]
    return {
        "SPM": spm,
        "HIPM": PRESETS["hipm"],
        "Orshansky": replace(
            spm, threshold_structure="orshansky_food_multiplier"
        ),
        "FPL": replace(
            spm,
            threshold_structure="administrative_guideline",
            geographic_adjustment="alaska_hawaii",
        ),
        "2021-anchored SPM": replace(spm, anchor_year=2021),
        "SPM without geography": replace(spm, geographic_adjustment="none"),
        # Whole households always rebuild the corrected threshold, so compare a
        # basket for which SPM units rebuild it too.
        "Corrected basket": replace(
            PRESETS["spm_consistent_2026"], other_needs_multiplier=1.15
        ),
        "NAS equivalence scale": PRESETS["spm_nas_scale"],
        "Zero threshold multiplier": replace(spm, threshold_multiplier=0),
        "Zero NAS child weight": replace(
            spm,
            equivalence_scale="nas_two_parameter",
            geographic_adjustment="alaska_hawaii",
            nas_child_weight=0,
        ),
        "Zero NAS economy scale": replace(
            spm,
            equivalence_scale="nas_two_parameter",
            geographic_adjustment="alaska_hawaii",
            nas_economy_scale=0,
        ),
        "TAXSIM": replace(spm, tax_model="taxsim"),
        "PolicyEngine tax and transfers": replace(
            spm, tax_model="policyengine", transfer_source="policyengine"
        ),
        "Reported transfer dollars": replace(
            spm, transfer_source="reported_dollars_only"
        ),
    }


@pytest.mark.parametrize("case", _household_cases())
def test_households_preserve_unpooled_units(case):
    df = _synthetic_households()
    overlays = _household_overlays(df)
    spm = _household_cases()[case]
    pooled = replace(spm, pool_household=True)
    unpooled = df["PH_SEQ"].ge(3).to_numpy()
    r_spm = compute_resources(df, spm, overlays=overlays)[unpooled]
    t_spm = compute_thresholds(df, spm)[0][unpooled]
    r_pool = compute_resources(df, pooled, overlays=overlays)[unpooled]
    t_pool = compute_thresholds(df, pooled)[0][unpooled]
    np.testing.assert_array_equal(r_pool, r_spm)
    np.testing.assert_array_equal(t_pool, t_spm)
    np.testing.assert_array_equal(r_pool < t_pool, r_spm < t_spm)


def test_households_pool_resources_and_use_reference_attributes():
    df = _synthetic_households()
    spec = replace(PRESETS["spm"], pool_household=True)
    resources = compute_resources(df, spec)
    thresholds, _ = compute_thresholds(df, spec)
    base = load_spm_base_thresholds()[2025]
    roommates_threshold = round(base[1] * (1.41 / 3**0.7) * 1.1234)
    family_threshold = round(base[2] * ((2 + 0.5) / 3) ** 0.7 * 0.95)
    # Roommates: (10000 + 1000 - 500 - 100) + (11000 + 400 - 100 - 200).
    # The family and roomer's combined payment exceeds the household
    # allowance, removing all $1,800 in housing assistance.
    # (22000 + 2500 - 900 - 300 - 200) + (40000 - 700 - 2000 - 1000).
    assert resources.tolist() == [
        21500,
        21500,
        59400,
        59400,
        59400,
        4000,
        26000,
        19999,
        95000,
    ]
    assert (
        thresholds.tolist()
        == [roommates_threshold] * 2 + [family_threshold] * 3 + [20000] * 4
    )
    assert (resources < thresholds).tolist() == [
        True,
        True,
        False,
        False,
        False,
        True,
        False,
        True,
        False,
    ]
    pooled = build_household_frame(df)
    assert pooled.loc[pooled["PH_SEQ"].eq(1), "SPM_HAGE"].tolist() == [54, 54]
    assert (
        pooled.loc[pooled["PH_SEQ"].eq(2), "spm_reported_snap"].tolist()
        == [3600] * 3
    )
    assert (
        pooled.loc[pooled["PH_SEQ"].eq(2), "spm_reported_liheap"].tolist()
        == [300] * 3
    )
    assert evaluate_measure(df, spec) == evaluate_measure(pooled, spec)


@pytest.mark.parametrize("quarters_code", [9, 10])
def test_household_membership_and_fallbacks(quarters_code):
    df = _synthetic_households()
    df.loc[df["PH_SEQ"].eq(3), "HRHTYPE"] = quarters_code
    unit_id, is_ref, fallback_count = household_membership(df)
    assert unit_id.tolist() == [
        1002,
        1002,
        2001,
        2001,
        2001,
        3001,
        3002,
        4001,
        5001,
    ]
    assert is_ref.tolist() == [
        False,
        True,
        True,
        True,
        False,
        True,
        True,
        True,
        True,
    ]
    assert fallback_count == 0
    df.loc[df["SPM_ID"].eq(1001), "PERRP"] = 41
    df.loc[df["PH_SEQ"].eq(2), "PERRP"] = 56
    unit_id, is_ref, fallback_count = household_membership(df)
    assert unit_id[:2].tolist() == [1001, 1001]
    assert is_ref[:2].tolist() == [True, False]
    assert unit_id[2:5].tolist() == [2001, 2001, 2001]
    assert is_ref[2:5].tolist() == [True, True, False]
    assert fallback_count == 2


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("pool_related_subfamilies", False),
        ("pool_cohabiting_partners", False),
        ("pool_foster_children", False),
        ("pool_unrelated_children_under_15", False),
        ("exclude_unrelated_children_under_15", True),
    ],
)
def test_household_rejects_conflicting_pool_flags(field, value):
    with pytest.raises(ValueError, match=field):
        replace(PRESETS["spm"], pool_household=True, **{field: value})


def test_household_rejects_frames_that_cannot_be_converted():
    spec = replace(PRESETS["spm"], pool_household=True)
    df = _synthetic_households()
    incomplete = df.drop(columns="PERRP")
    for evaluate in (evaluate_measure, compute_resources, compute_thresholds):
        with pytest.raises(ValueError, match="PERRP"):
            evaluate(incomplete, spec)
    with pytest.raises(ValueError, match="PERRP"):
        evaluate_inflation_index_sweep(incomplete, preset=spec)
    bad_nper = df.assign(SPM_NUMPER=df["SPM_NUMPER"] + 1)
    with pytest.raises(ValueError, match="SPM_NUMPER"):
        build_household_frame(bad_nper)
    shared_id = df.assign(SPM_ID=df["SPM_ID"].replace(4001, 3001))
    with pytest.raises(ValueError, match="SPM_ID.*PH_SEQ"):
        build_household_frame(shared_id)
    with pytest.raises(ValueError, match="reference year"):
        build_household_frame(df.assign(reference_year=2025 - df["PH_SEQ"]))


def test_household_entry_points():
    df = _synthetic_households()
    spec = replace(PRESETS["spm"], pool_household=True)
    assert spec.is_household_unit and spec.uses_spm_unit_columns
    assert not spec.is_full_cohabiting_unit and not spec.is_related_family_unit
    for evaluate in (
        compute_opm_to_spm_bridge,
        compute_shapley_opm_to_spm,
        compute_marginal_element_effects,
    ):
        with pytest.raises(ValueError, match="household units"):
            evaluate(df, spec=spec)
    with pytest.raises(ValueError, match="not built for Microcosm US yet"):
        evaluate_microcosm_measure(2025, spec, bundle={})
    for mode in ("native", "python_bridge"):
        with pytest.raises(ValueError, match="Stata export.*household units"):
            generate_stata_do(spec, 2025, mode=mode)
    assert "pool_household=True" in generate_python_snippet(spec, 2025)

    sweep = evaluate_inflation_index_sweep(
        df, preset=spec, index_names=["cpi_u"]
    )
    expected = evaluate_measure(df, replace(spec, anchor_year=2021))
    assert sweep[0]["all_pct"] == expected["all_pct"]


@pytest.mark.parametrize("evaluate", [compute_resources, compute_thresholds])
def test_unit_context_must_match_spec(evaluate):
    df = _synthetic_households()
    spm_fpl = replace(
        PRESETS["spm"],
        threshold_structure="administrative_guideline",
    )
    household_fpl = replace(spm_fpl, pool_household=True)
    for context_spec, evaluation_spec in (
        (household_fpl, spm_fpl),
        (spm_fpl, household_fpl),
        (PRESETS["opm"], spm_fpl),
        (spm_fpl, PRESETS["opm"]),
    ):
        ctx = _unit_context(df, context_spec)
        with pytest.raises(ValueError, match="context mode.*does not match"):
            evaluate(df, evaluation_spec, ctx=ctx)
    # A hand-built context without a mode never stands in for households.
    ctx = _unit_context(df, spm_fpl)
    del ctx["mode"]
    evaluate(df, spm_fpl, ctx=ctx)
    with pytest.raises(ValueError, match="context mode.*does not match"):
        evaluate(df, household_fpl, ctx=ctx)


def test_household_entry_points_accept_matching_context():
    df = _synthetic_households()
    spec = replace(
        PRESETS["spm"],
        pool_household=True,
        threshold_structure="administrative_guideline",
    )
    ctx = _unit_context(df, spec)
    for frame in (df, build_household_frame(df)):
        np.testing.assert_array_equal(
            compute_resources(frame, spec, ctx=ctx),
            compute_resources(df, spec),
        )
        np.testing.assert_array_equal(
            compute_thresholds(frame, spec, ctx=ctx)[0],
            compute_thresholds(df, spec)[0],
        )


def test_household_bundle_membership():
    bundle = build_web_unit_bundle(_synthetic_households(), overlays={})
    cohab = bundle["cohabiting"]
    assert cohab["hh"] == [0, 0, 1, 1, 2, 3, 4, 5]
    assert cohab["hh_ref"] == [0, 1, 1, 0, 1, 1, 1, 1]
    assert "hh" not in bundle["related"]
    assert "hh" not in bundle["split_related"]


def _write_household_fixture(path):
    df = _synthetic_households()
    overlays = _household_overlays(df)
    bundle = build_web_unit_bundle(df, overlays=overlays)
    pooled = build_household_frame(df)
    first = ~pooled["SPM_ID"].duplicated().to_numpy()
    cases = []
    for name, base in _household_cases().items():
        spec = replace(base, pool_household=True)
        resources = compute_resources(pooled, spec, overlays=overlays)[first]
        thresholds = compute_thresholds(pooled, spec)[0][first]
        cases.append(
            {
                "name": name,
                "spec": asdict(spec),
                "expected": [
                    {
                        "resources": float(r),
                        "threshold": float(t),
                        "poor": bool(r < t),
                    }
                    for r, t in zip(resources, thresholds)
                ],
            }
        )

    data = {"bundle": bundle, "refData": _household_ref_data(), "cases": cases}
    path.write_text(
        json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8"
    )


def _household_ref_data():
    years = (2021, 2025)
    cpi = load_inflation_indices()["cpi_u"]
    hipm = load_hipm_benchmarks()["years"]
    return {
        "spm_all_tenure_bases": {
            y: load_spm_all_tenure_bases()[y] for y in years
        },
        "spm_base_thresholds": {
            y: load_spm_base_thresholds()[y] for y in years
        },
        "opm_thresholds": {
            y: {
                f"{n}|{k}|{int(e)}": value
                for (n, k, e), value in load_opm_threshold_matrices()[
                    y
                ].items()
            }
            for y in years
        },
        "fpl_guidelines": {y: load_fpl_guidelines()[y] for y in years},
        "ce_components": {
            "census_housing_cap": load_ce_components()["census_housing_cap"],
            "microcosm_geoadj_housing_share": load_ce_components()[
                "microcosm_geoadj_housing_share"
            ],
            "years": {
                y: {
                    **load_ce_components()["years"][str(y)],
                    "census_geoadj_housing_shares": census_geoadj_housing_shares(
                        y
                    ),
                }
                for y in years
            },
        },
        "hipm_benchmarks": {
            "years": {
                y: {
                    "aca_silver_40_monthly": hipm[str(y)][
                        "aca_silver_40_monthly"
                    ]
                }
                for y in years
            }
        },
        "inflation_indices": {
            "cpi_u": {"values": {y: cpi["values"][str(y)] for y in years}}
        },
        "pe_parameters": load_pe_parameters(),
        "methods": load_methods(),
    }


def test_households_rebuild_censuss_corrected_threshold():
    """Census has no corrected threshold for a pooled household, so whole
    households use BLS's tables even when they hold one SPM unit."""
    df = _synthetic_households()
    spec = PRESETS["spm_consistent_2026"]
    pooled = replace(spec, pool_household=True)
    single = df["PH_SEQ"].ge(3).to_numpy()
    unit = compute_thresholds(df, spec)[0][single]
    np.testing.assert_array_equal(unit, df["SPM_POVTHRESHOLD"][single])
    household = compute_thresholds(df, pooled)[0][single]
    assert (household != unit).any()
    # A multiplier just off BLS's makes SPM units rebuild theirs too.
    rebuilt = replace(spec, other_needs_multiplier=1.2 + 1e-8)
    np.testing.assert_array_equal(
        household, compute_thresholds(df, rebuilt)[0][single]
    )


def test_household_browser_fixture_is_current(tmp_path):
    fresh = tmp_path / "household_bundle.json"
    _write_household_fixture(fresh)
    committed = Path(__file__).with_name("fixtures") / fresh.name
    assert fresh.read_bytes() == committed.read_bytes()


def test_browser_poverty_at_whole_dollar_boundaries():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to run the browser engine")
    df = _synthetic_households()
    ref_data = _household_ref_data()
    fpl = ref_data["fpl_guidelines"][2025]["contiguous_48_dc"]
    one = fpl["base_1"]
    two = one + fpl["increment"]
    # In one-person units these incomes plus the SNAP overlay land 0.4 and
    # 0.6 dollars either side of the FPL, and on an exact half in each
    # direction. The first household pools two SPM units with $0.60 each.
    df["raw21_income"] = [one - 1, two - one, two - 1, 0, one - 1] + [one] * 4
    for unit, cash in (
        ("SPM_ID", "rec_spm_totval"),
        ("opm_unit_id", "rec_opm_raw21_sum"),
    ):
        df[cash] = df.groupby(unit)["raw21_income"].transform("sum")

    # The two members of the second household's first SPM unit each
    # receive $0.30, so rounding either person separately loses a dollar.
    cents = np.array([0.6, 0.6, 0.3, 0.3, 0.4, 0.4, 0.6, 0.5, -0.5])
    for field, value in (
        ("hin", 2.5),
        ("hib", 10 + cents),
        ("prem", 4.5),
        ("nonprem_moop", 3.5),
    ):
        person = f"hipm_person_{field}"
        df[person] = value
        df[f"hipm_unit_{field}"] = df.groupby("SPM_ID")[person].transform(
            "sum"
        )
        df[f"opm_unit_{field}"] = df.groupby("opm_unit_id")[person].transform(
            "sum"
        )

    keys = df[["PH_SEQ", "P_SEQ"]]
    tax = keys.assign(fedtax_bc=-cents)
    overlays = {
        "taxsim": tax,
        "policyengine_tax": tax,
        "policyengine_transfer": keys.assign(snap=cents, ssi=0, tanf=0),
    }
    bundle = build_web_unit_bundle(df, overlays=overlays)
    # Pin the writer's half-even rule and the sum of two $0.30 payments.
    assert bundle["cohabiting"]["pe_snap"] == [1, 1, 1, 0, 0, 1, 0, 0]
    assert bundle["cohabiting"]["ts_fedtax_bc"] == [-1, -1, -1, 0, 0, -1, 0, 0]
    related = replace(PRESETS["fpl_100pct"], geographic_adjustment="none")
    cohabiting = replace(
        related,
        pool_cohabiting_partners=True,
        pool_foster_children=True,
        pool_unrelated_children_under_15=True,
        exclude_unrelated_children_under_15=False,
    )
    modes = {
        "related": related,
        "split related": replace(related, pool_related_subfamilies=False),
        "cohabiting": cohabiting,
        "household": replace(cohabiting, pool_household=True),
    }
    adjustments = {
        "HIPM": dict(
            include_health_insurance_benefit=True,
            include_health_insurance_need=True,
        ),
        "TAXSIM": dict(tax_model="taxsim", include_federal_income_tax=True),
        "PolicyEngine tax": dict(
            tax_model="policyengine", include_federal_income_tax=True
        ),
        "PolicyEngine transfers": dict(
            transfer_source="policyengine", include_snap=True
        ),
    }
    specs = {
        f"{mode}, {model}": replace(spec, **flags)
        for mode, spec in modes.items()
        for model, flags in adjustments.items()
    }
    browser = subprocess.run(
        [
            node,
            "--input-type=module",
            "-e",
            """
            import { readFileSync } from 'node:fs';
            import { evaluateBundle } from './web/src/engine/povEngine.js';
            const { bundle, refData, specs } = JSON.parse(readFileSync(0));
            const results = Object.fromEntries(Object.entries(specs).map(
                ([name, spec]) => [name, evaluateBundle(
                    bundle, refData, spec, { includeUnitResults: true },
                )],
            ));
            console.log(JSON.stringify(results));
            """,
        ],
        cwd=REPO,
        input=json.dumps(
            {
                "bundle": bundle,
                "refData": ref_data,
                "specs": {name: asdict(spec) for name, spec in specs.items()},
            }
        ),
        capture_output=True,
        text=True,
        check=True,
    )
    results = json.loads(browser.stdout)
    status_differences = []
    amount_differences = []
    rate_differences = []
    for name, spec in specs.items():
        units = _unit_context(df, spec)["unit_id"]
        first = ~units.duplicated().to_numpy()
        resources = compute_resources(df, spec, overlays=overlays)[first]
        thresholds = compute_thresholds(df, spec)[0][first]
        result = results[name]
        assert result["tax_model_available"]
        assert result["transfer_source_available"]
        actual = result["unit_results"]
        assert len(actual) == len(resources), name
        differences = np.count_nonzero(
            (resources < thresholds) != [unit["poor"] for unit in actual]
        )
        if differences:
            status_differences.append(f"{name}: {differences} units")
        if any(
            not np.array_equal(values, [unit[field] for unit in actual])
            for field, values in (
                ("resources", resources),
                ("threshold", thresholds),
            )
        ):
            amount_differences.append(name)
        expected_rate = evaluate_measure(df, spec, overlays=overlays)[
            "all_pct"
        ]
        if result["all_pct"] != pytest.approx(expected_rate, abs=0.0001):
            rate_differences.append(name)

    assert not status_differences, "\n".join(status_differences)
    assert not amount_differences, amount_differences
    assert not rate_differences, rate_differences


def test_policyengine_transfer_rejects_unbundled_columns():
    df = _synthetic_households()
    spec = replace(PRESETS["opm"], transfer_source="policyengine")
    transfer = df[["PH_SEQ", "P_SEQ"]].assign(ss=10, ui=0, wc=20, csp_rec=30)
    with pytest.raises(ValueError) as error:
        compute_resources(df, spec, overlays={"transfer": transfer})
    for column in ("ss", "ui", "wc", "csp_rec"):
        assert re.search(rf"\b{column}\b", str(error.value))


def test_real_asec_2025_if_cached():
    zp = default_asec_zip_path(2025)
    if not zp.exists():
        pytest.skip("ASEC 2026 zip not cached locally")
    df = load_asec_microdata(2025, zip_path=zp)
    assert verify_microdata_identities(df).all_core_zero is True
    assert ASEC_RELEASES[2025]["survey_year"] == 2026
    # Unpooling related subfamilies meaningfully increases poverty (~+0.87 pp)
    r_opm = evaluate_measure(df, PRESETS["opm"])
    r_unpooled = evaluate_measure(
        df, PovertyMeasure.from_preset("opm", pool_related_subfamilies=False)
    )
    assert r_unpooled["all_pct"] > r_opm["all_pct"] + 0.5
    # Survey-reported transfers only increases SPM vs Census-imputed transfers
    r_spm = evaluate_measure(df, PRESETS["spm"])
    r_rep = evaluate_measure(df, PRESETS["spm_reported_transfers"])
    assert r_rep["all_pct"] > r_spm["all_pct"] + 0.5


REPO = Path(__file__).resolve().parents[1]
PAPER = REPO / "paper" / "us-poverty-measurement.qmd"
TABLE4_ROWS = {
    "CPI-U (Official OPM benchmark)": "cpi_u",
    "Chained CPI-U (C-CPI-U)": "c_cpi_u",
    "BEA PCE Price Index": "pce",
    "Core PCE (ex. food & energy)": "pce_core",
    "GDP Implicit Price Deflator": "gdp_deflator",
    "CPI-W (Social Security COLA)": "cpi_w",
    "CPI Shelter (sub-index)": "cpi_shelter",
    "CPI Food at Home (sub-index)": "cpi_food_home",
    "CPI Medical Care (sub-index)": "cpi_medical",
    "FCSUti composite CPI (approximation; spm-calculator fixed weights)": (
        "fcsuti_cpi"
    ),
    "BLS FCSUti price index (published research series)": "bls_fcsuti",
}
# (sweep, measure) behind each of Table 4's four columns, in order.
TABLE4_COLUMNS = (
    ("inflation_sweeps_from_2019", "opm"),
    ("inflation_sweeps_from_2019", "spm_anchored"),
    ("inflation_sweeps_from_2021", "opm"),
    ("inflation_sweeps_from_2021", "spm_anchored"),
)


def _table4():
    """Table 4's cells by index key, as typed in the paper."""
    qmd = PAPER.read_text(encoding="utf-8")
    start = qmd.index("| Inflation Index |")
    block = qmd[start : qmd.index("{#tbl-sensitivity}", start)]
    rows = {}
    for line in block.splitlines()[2:]:
        if not line.startswith("|"):
            break
        label, *cells = (
            cell.strip().strip("*")
            for cell in line.strip().strip("|").split("|")
        )
        rows[TABLE4_ROWS[label]] = [cell.removesuffix("%") for cell in cells]
    return rows


def test_table4_lists_every_mapped_row():
    assert list(_table4()) == list(TABLE4_ROWS.values())


@pytest.mark.parametrize("key", list(TABLE4_ROWS.values()))
def test_table4_matches_the_receipt(key):
    receipt = json.loads(
        (DATA_DIR / "receipt_2021_2025.json").read_text(encoding="utf-8")
    )
    expected = []
    for sweep, measure in TABLE4_COLUMNS:
        rows = {
            r["inflation_index"]: r for r in receipt[sweep][measure]["2025"]
        }
        expected.append(f"{rows[key]['all_pct']:.2f}")
    assert _table4()[key] == expected


def _bls_table():
    """BLS's posted CPI-U and FCSUti columns, parsed from the snapshot."""
    spec = importlib.util.spec_from_file_location(
        "build_bls_fcsuti_index",
        REPO / "scripts" / "build_bls_fcsuti_index.py",
    )
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    return builder.parse_table(builder.read_snapshot())


def test_fcsuti_prose_repeats_table4_and_the_index_growth():
    table = _table4()
    text = " ".join(PAPER.read_text(encoding="utf-8").split())
    base_year, columns = _bls_table()
    posted = columns["CPI-U"]
    cpi_u = load_inflation_indices()["cpi_u"]["values"]

    def growth(key, base):
        return f"{(inflation_factor(key, base, 2025) - 1) * 100:.1f}%"

    def posted_growth(base):
        return f"{(posted['2025'] / posted[str(base)] - 1) * 100:.1f}%"

    assert (
        f"composite: {growth('bls_fcsuti', 2019)} from 2019 to 2025 against "
        f"{growth('fcsuti_cpi', 2019)}, and {growth('bls_fcsuti', 2021)} from "
        f"2021 against {growth('fcsuti_cpi', 2021)} (CPI-U: "
        f"{growth('cpi_u', 2019)} and {growth('cpi_u', 2021)} on the "
        f"11-month basis; {posted_growth(2019)} and {posted_growth(2021)} in "
        "BLS's own CPI-U column)."
    ) in text
    bls, comp = table["bls_fcsuti"], table["fcsuti_cpi"]
    assert (
        f"2025 anchored SPM at {bls[1]}% from a 2019 base and {bls[3]}% from "
        f"a 2021 base, against {comp[1]}% and {comp[3]}% under the composite."
    ) in text

    # The 2025 CPI-U gap between the two averages and the share
    # of the BLS series' lead over the composite it would explain if
    # interpolating October moves FCSUti as much as CPI-U.
    rebased = cpi_u["2025"] / cpi_u[str(base_year)] * 100
    # BLS CPI-U, U.S. city average, all items, January–December 2025.
    # https://www.bls.gov/regions/mid-atlantic/data/consumerpriceindexhistorical_us_table.htm
    monthly = [
        317.671,
        319.082,
        319.799,
        320.795,
        321.465,
        322.561,
        323.048,
        323.976,
        324.800,
        (324.800 * 324.122) ** 0.5,
        324.122,
        324.054,
    ]
    annual_base = 232.957  # Published annual base, rounded to three decimals.
    assert f"published 2013 annual average of {annual_base:.3f}" in text
    assert round(sum(monthly) / 12 / annual_base * 100, 3) == posted["2025"]
    ratio = posted["2025"] / rebased
    assert (
        "The table's 2025 CPI-U "
        f"({posted['2025']:.3f}, {base_year}=100) sits "
        f"{(ratio - 1) * 100:.2f}% above the official 11-month average "
        f"({rebased:.3f})"
    ) in text
    assert "The table gives no 11-month FCSUti value." in text
    assert "If interpolating October moves FCSUti" in text
    shares = []
    for base in (2019, 2021):
        bls_factor = inflation_factor("bls_fcsuti", base, 2025)
        lead = bls_factor - inflation_factor("fcsuti_cpi", base, 2025)
        shares.append(
            (
                f"{(bls_factor - bls_factor / ratio) * 100:.2f}",
                f"{lead * 100:.2f}",
            )
        )
    (part19, lead19), (part21, lead21) = shares
    assert (
        f"about {part19} of the {lead19} percentage points by which BLS's "
        f"2019\u20132025 FCSUti price growth exceeds the composite's (and "
        f"{part21} of {lead21} from 2021)"
    ) in text


def test_fcsuti_rates_reproduce_from_cached_asec(monkeypatch):
    """Table 4's BLS row and the 11-month what-if, from the engine."""
    zp = default_asec_zip_path(2025)
    if not zp.exists():
        pytest.skip("ASEC 2026 zip not cached locally")
    df = load_asec_microdata(2025, zip_path=zp)
    _, columns = _bls_table()
    indices = load_inflation_indices()
    cpi_u = indices["cpi_u"]["values"]
    ratio = columns["CPI-U"]["2025"] / (cpi_u["2025"] / cpi_u["2013"] * 100)
    eleven = dict(indices["bls_fcsuti"])
    eleven["values"] = {
        **eleven["values"],
        "2025": eleven["values"]["2025"] / ratio,
    }
    patched = {**indices, "bls_fcsuti_11mo": eleven}
    # The sweep reads the indices in engine; thresholds read them through
    # reference.inflation_factor.
    monkeypatch.setattr(engine, "load_inflation_indices", lambda: patched)
    monkeypatch.setattr(
        "povcalc.reference.load_inflation_indices", lambda: patched
    )

    rates = {}
    for base in (2019, 2021):
        for preset in ("opm", "spm"):
            for row in evaluate_inflation_index_sweep(
                df,
                preset=preset,
                anchor_year=base,
                index_names=["bls_fcsuti", "bls_fcsuti_11mo"],
            ):
                rates[(row["inflation_index"], preset, base)] = row["all_pct"]
    cells = [
        f"{rates[('bls_fcsuti', preset, base)]:.2f}"
        for base, preset in (
            (2019, "opm"),
            (2019, "spm"),
            (2021, "opm"),
            (2021, "spm"),
        )
    ]
    assert _table4()["bls_fcsuti"] == cells
    text = " ".join(PAPER.read_text(encoding="utf-8").split())
    assert (
        "On the 11-month basis, 2025 anchored SPM would be about "
        f"{rates[('bls_fcsuti_11mo', 'spm', 2019)]:.2f}% from a 2019 base "
        f"and {rates[('bls_fcsuti_11mo', 'spm', 2021)]:.2f}% from a 2021 "
        "base."
    ) in text


@pytest.mark.parametrize(
    ("name", "years"),
    [
        ("PE_TAX_OVERLAY_YEARS", PE_TAX_OVERLAY_YEARS),
        ("PE_TRANSFER_OVERLAY_YEARS", PE_TRANSFER_OVERLAY_YEARS),
    ],
)
def test_browser_export_gates_overlay_years_like_python(name, years):
    """The browser refuses an export for years load_cached_overlays skips."""
    engine_js = REPO / "web" / "src" / "engine" / "povEngine.js"
    source = engine_js.read_text(encoding="utf-8")
    match = re.search(rf"export const {name} = \[([^\]]*)\];", source)
    assert match is not None, name
    assert tuple(int(y) for y in match.group(1).split(",")) == years


def test_retired_basket_fields_preserve_exported_constructors():
    from povcalc.export import _spec_literal

    # Python and Stata bridge literals exported by 6da3c92.
    assert (
        PovertyMeasure(
            name="opm",
            label="Official Poverty Measure (OPM)",
            pool_related_subfamilies=True,
            pool_cohabiting_partners=False,
            pool_foster_children=False,
            pool_unrelated_children_under_15=False,
            pool_household=False,
            exclude_unrelated_children_under_15=True,
            include_social_security=True,
            include_ssi=True,
            include_tanf=True,
            include_unemployment_insurance=True,
            include_workers_comp=True,
            include_child_support_received=True,
            include_snap=False,
            include_housing_subsidies=False,
            include_school_lunch=False,
            include_liheap=False,
            include_wic=False,
            include_broadband_subsidies=False,
            include_federal_income_tax=False,
            include_eitc=False,
            include_refundable_ctc=False,
            include_other_refundable_credits=False,
            include_state_income_tax=False,
            include_payroll_tax=False,
            deduct_work_and_childcare=False,
            cap_work_and_childcare=True,
            deduct_medical_oop=False,
            deduct_child_support_paid=False,
            include_health_insurance_benefit=False,
            tax_model="census_tax_model",
            transfer_source="reported_receipt",
            threshold_structure="orshansky_food_multiplier",
            ce_include_clothing=True,
            ce_include_telephone=True,
            ce_include_internet=True,
            ce_include_inkind=True,
            ce_reference_share=0.82,
            harmonize_ce_methodology=False,
            other_needs_multiplier=1.2,
            include_health_insurance_need=False,
            geographic_adjustment="none",
            housing_tenure_split=False,
            equivalence_scale="orshansky_48cell",
            nas_child_weight=0.7,
            nas_economy_scale=0.7,
            anchor_year=None,
            inflation_index="cpi_u",
            threshold_multiplier=1.0,
        )
        == PRESETS["opm"]
    )
    assert (
        PovertyMeasure(
            name="spm",
            label="Supplemental Poverty Measure (SPM)",
            pool_related_subfamilies=True,
            pool_cohabiting_partners=True,
            pool_foster_children=True,
            pool_unrelated_children_under_15=True,
            pool_household=False,
            exclude_unrelated_children_under_15=False,
            include_social_security=True,
            include_ssi=True,
            include_tanf=True,
            include_unemployment_insurance=True,
            include_workers_comp=True,
            include_child_support_received=True,
            include_snap=True,
            include_housing_subsidies=True,
            include_school_lunch=True,
            include_liheap=True,
            include_wic=True,
            include_broadband_subsidies=True,
            include_federal_income_tax=True,
            include_eitc=True,
            include_refundable_ctc=True,
            include_other_refundable_credits=True,
            include_state_income_tax=True,
            include_payroll_tax=True,
            deduct_work_and_childcare=True,
            cap_work_and_childcare=True,
            deduct_medical_oop=True,
            deduct_child_support_paid=True,
            include_health_insurance_benefit=False,
            tax_model="census_tax_model",
            transfer_source="reported_receipt",
            threshold_structure="component_basket",
            ce_include_clothing=True,
            ce_include_telephone=True,
            ce_include_internet=True,
            ce_include_inkind=True,
            ce_reference_share=0.82,
            harmonize_ce_methodology=False,
            other_needs_multiplier=1.2,
            include_health_insurance_need=False,
            geographic_adjustment="acs_rent_index",
            housing_tenure_split=True,
            equivalence_scale="three_parameter",
            nas_child_weight=0.7,
            nas_economy_scale=0.7,
            anchor_year=None,
            inflation_index="cpi_u",
            threshold_multiplier=1.0,
        )
        == PRESETS["spm"]
    )
    positional = (
        "spm",
        "Supplemental Poverty Measure (SPM)",
        True,
        True,
        True,
        True,
        False,
        False,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        False,
        "census_tax_model",
        "reported_receipt",
        "component_basket",
        True,
        True,
        True,
        True,
    )
    # The original positional prefix leaves the later fields at their defaults.
    assert PovertyMeasure(*positional) == replace(
        PRESETS["spm"],
        geographic_adjustment="none",
        housing_tenure_split=False,
        equivalence_scale="orshansky_48cell",
    )
    for name in ("ce_include_clothing", "ce_include_telephone"):
        for preset in ("spm", "opm"):
            assert name not in _spec_literal(PRESETS[preset])
        with pytest.raises(
            ValueError, match="changes which consumer units BLS's band covers"
        ):
            replace(PRESETS["spm"], **{name: False})
