"""Comprehensive unit, decomposition, Pilot PPM, and real-ASEC tests for povcalc."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from povcalc import (
    ASEC_RELEASES,
    PRESETS,
    REFERENCE_YEARS,
    PovertyMeasure,
    assemble_asec_microdata,
    build_web_unit_bundle,
    compute_marginal_element_effects,
    compute_opm_to_spm_bridge,
    compute_shapley_opm_to_spm,
    compute_trend_divergence,
    evaluate_inflation_index_sweep,
    evaluate_measure,
    generate_python_snippet,
    generate_stata_do,
    inflation_factor,
    load_asec_microdata,
    load_fpl_guidelines,
    load_inflation_indices,
    load_opm_threshold_matrices,
    load_ppm_benchmarks,
    load_spm_base_thresholds,
    lookup_fpl_guidelines,
    verify_microdata_identities,
)
from povcalc.asec import PERSON_INCOME_COLUMNS, default_asec_zip_path
from povcalc.reference import DATA_DIR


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
    incomes: dict[str, int] | None = None,
    pearnval: int | None = None,
    pothval: int | None = None,
    ptotval: int | None = None,
    fedtax_ac: int = 0,
    fedtax_bc: int = 0,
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
        "STATETAX_A": statetax_a,
        "FICA": fica,
        "COV": cov,
        "MCARE": mcare,
        "MCAID": 2,
        "PRIV": 1 if cov == 1 else 2,
        "PHIP_VAL": phip,
        "PMED_VAL": pmed,
        "POTC_VAL": potc,
        "SPM_ID": spm_id,
        "SPM_HEAD": spm_head,
        "SPM_HAGE": spm_hage,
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


def _synthetic_asec(reference_year: int = 2025) -> pd.DataFrame:
    mat = load_opm_threshold_matrices()[reference_year]
    rows = [
        # HH 1 (CA): primary + related subfamily (FTYPE=3) w/ $1 break-even sentinel, renter, uninsured adult
        _make_person(
            ph_seq=1, pf_seq=1, p_seq=1, age=40, famrel=1, spm_id=1001,
            spm_head=1, spm_hage=40, spm_numper=3, spm_numkids=1, spm_numadults=2,
            spm_equiv=0.88, spm_geoadj=1.15, spm_ten=3, perlis=1, cov=2,
            incomes={"WSAL_VAL": 22000}, fedtax_ac=-3000, fedtax_bc=500,
            statetax_a=200, fica=1683, spm_snap=3600, spm_work_cc=1200,
            spm_moop=1500, spm_thresh=36000,
        ),
        _make_person(
            ph_seq=1, pf_seq=2, p_seq=2, age=20, famrel=3, spm_id=1001,
            spm_hage=40, spm_numper=3, spm_numkids=1, spm_numadults=2,
            spm_equiv=0.88, spm_geoadj=1.15, spm_ten=3, perlis=1, cov=1,
            incomes={"WSAL_VAL": 500, "SEMP_VAL": -500},
            pearnval=1, pothval=0, ptotval=1, spm_snap=3600, spm_work_cc=1200,
            spm_moop=1500, spm_thresh=36000,
        ),
        _make_person(
            ph_seq=1, pf_seq=2, p_seq=3, age=5, famrel=6, spm_id=1001,
            spm_hage=40, spm_numper=3, spm_numkids=1, spm_numadults=2,
            spm_equiv=0.88, spm_geoadj=1.15, spm_ten=3, perlis=1, cov=1,
            spm_snap=3600, spm_work_cc=1200, spm_moop=1500, spm_thresh=36000,
        ),
        # HH 2 (AK): elderly owner without mortgage (Medicare) + unrelated foster kid < 15 (POV_UNIV=0)
        _make_person(
            ph_seq=2, pf_seq=1, p_seq=1, age=70, famrel=0, spm_id=2001,
            spm_head=1, spm_hage=70, spm_numper=2, spm_numkids=1, spm_numadults=1,
            spm_equiv=0.6535, spm_geoadj=1.05, spm_ten=2, perlis=2, cov=1, mcare=1,
            phip=2000, pmed=2000, incomes={"SS_VAL": 17000}, spm_moop=4000, spm_thresh=23000,
        ),
        _make_person(
            ph_seq=2, pf_seq=2, p_seq=2, age=10, famrel=0, spm_id=2001,
            spm_hage=70, spm_numper=2, spm_numkids=1, spm_numadults=1,
            spm_equiv=0.6535, spm_geoadj=1.05, spm_ten=2, pov_univ=0, perlis=0,
            cov=1, spm_moop=4000, spm_thresh=23000,
        ),
        # HH 3 (HI): high-income single adult, mortgaged homeowner
        _make_person(
            ph_seq=3, pf_seq=1, p_seq=1, age=35, famrel=0, spm_id=3001,
            spm_head=1, spm_hage=35, spm_numper=1, spm_numkids=0, spm_numadults=1,
            spm_equiv=0.4635, spm_geoadj=1.10, spm_ten=1, perlis=2, cov=1,
            phip=2400, pmed=500, incomes={"WSAL_VAL": 80000},
            fedtax_ac=10000, fedtax_bc=10000, statetax_a=4000, fica=6120,
            spm_work_cc=2000, spm_moop=2900, spm_thresh=22000,
        ),
    ]
    persons = pd.DataFrame(rows)
    for _, grp in persons.groupby("SPM_ID"):
        idx = grp.index
        totval = int(grp["PTOTVAL"].sum())
        fedtax = int(grp["FEDTAX_AC"].sum())
        fedtax_bc = int(grp["FEDTAX_BC"].sum())
        sttax = int(grp["STATETAX_A"].sum())
        fica = int(grp["FICA"].sum())
        inkind = int(grp["SPM_SNAPSUB"].iloc[0] + grp["SPM_CAPHOUSESUB"].iloc[0])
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
        persons.loc[idx, "SPM_EITC"] = max(fedtax_bc - fedtax, 0)

    families = pd.DataFrame(
        [
            {"FH_SEQ": 1, "FFPOS": 1, "FTYPE": 1, "FTOTVAL": 22000, "FPOVCUT": mat[(3, 1, False)], "FPERSONS": 3, "FRELU18": 1, "FAMLIS": 1},
            {"FH_SEQ": 1, "FFPOS": 2, "FTYPE": 3, "FTOTVAL": 0, "FPOVCUT": mat[(2, 1, False)], "FPERSONS": 2, "FRELU18": 1, "FAMLIS": 1},
            {"FH_SEQ": 2, "FFPOS": 1, "FTYPE": 2, "FTOTVAL": 17000, "FPOVCUT": mat[(1, 0, True)], "FPERSONS": 1, "FRELU18": 0, "FAMLIS": 2},
            {"FH_SEQ": 2, "FFPOS": 2, "FTYPE": 5, "FTOTVAL": 0, "FPOVCUT": 0, "FPERSONS": 1, "FRELU18": 0, "FAMLIS": 0},
            {"FH_SEQ": 3, "FFPOS": 1, "FTYPE": 2, "FTOTVAL": 80000, "FPOVCUT": mat[(1, 0, False)], "FPERSONS": 1, "FRELU18": 0, "FAMLIS": 2},
        ]
    )
    households = pd.DataFrame(
        [{"H_SEQ": 1, "GESTFIPS": 6}, {"H_SEQ": 2, "GESTFIPS": 2}, {"H_SEQ": 3, "GESTFIPS": 15}]
    )
    return assemble_asec_microdata(persons, families, households, reference_year)


def test_no_relative_poverty_anywhere_in_presets():
    for name in PRESETS:
        assert "relative" not in name.lower()
        assert "median" not in PRESETS[name].label.lower()


def test_packaged_tables_and_five_year_receipt():
    assert len(load_inflation_indices()) == 24
    assert set(load_opm_threshold_matrices()) == set(REFERENCE_YEARS)
    assert set(load_fpl_guidelines()) == set(REFERENCE_YEARS)
    assert set(load_spm_base_thresholds()) == set(REFERENCE_YEARS)
    assert set(load_ppm_benchmarks()["years"]) == {str(y) for y in REFERENCE_YEARS}

    receipt = json.loads((DATA_DIR / "receipt_2021_2025.json").read_text())
    assert receipt["all_years_core_zero"] is True
    assert receipt["total_person_rows_verified"] == 719984
    for yr in REFERENCE_YEARS:
        y = str(yr)
        assert receipt["microdata_audits"][y]["all_core_zero"] is True
        assert receipt["opm_to_spm_bridges"][y]["opm_official_diff_count"] == 0
        assert receipt["opm_to_spm_bridges"][y]["spm_official_diff_count"] == 0
        assert len(receipt["opm_to_spm_bridges"][y]["steps"]) == 10
        sh = receipt["shapley_opm_to_spm"][y]
        assert sum(c["all_pp"] for c in sh["components"]) == pytest.approx(
            sh["total_gap_pp"]["all"], abs=1e-2
        )
        # Pilot PPM qualitative signatures hold in every year
        ppm = receipt["presets"][y]["ppm_pilot"]
        assert ppm["uninsured_pct"] > ppm["insured_pct"] + 15.0
        assert ppm["renter_pct"] > ppm["owner_without_mortgage_pct"] + 10.0

    # Trend divergence Shapley sum identity
    td = receipt["trend_divergence"]["2021_to_2025"]
    assert sum(d["all_pp"] for d in td["drivers"]) == pytest.approx(
        td["divergence_pp"]["all"], abs=1e-2
    )


def test_synthetic_audit_decompositions_and_toggles():
    df = _synthetic_asec(2025)
    audit = verify_microdata_identities(df)
    assert audit.all_core_zero is True
    assert audit.person_pearnval_breakeven_count == 1
    assert audit.person_ptotval_breakeven_count == 1
    assert audit.opm_ftotval_vs_raw21_mismatches == 0

    bridge = compute_opm_to_spm_bridge(df)
    assert bridge["opm_official_diff_count"] == 0
    assert bridge["spm_official_diff_count"] == 0
    assert len(bridge["steps"]) == 10

    sh = compute_shapley_opm_to_spm(df)
    assert sum(c["all_pp"] for c in sh["components"]) == pytest.approx(
        sh["total_gap_pp"]["all"], abs=1e-3
    )

    td = compute_trend_divergence(sh, sh)
    assert td["divergence_pp"]["all"] == 0.0

    marginals = compute_marginal_element_effects(df)
    assert len(marginals) == 19

    # Test every preset + from_base overrides
    for spec in PRESETS.values():
        res = evaluate_measure(df, spec)
        assert 0.0 <= res["all_pct"] <= 100.0

    no_ss = PovertyMeasure.from_base("opm", include_ss=False)
    assert evaluate_measure(df, no_ss)["all_pct"] >= evaluate_measure(df, PRESETS["opm"])["all_pct"]

    nga = PovertyMeasure.from_base("spm", geographic_adjustment=False)
    assert 0.0 <= evaluate_measure(df, nga)["all_pct"] <= 100.0

    # AK/HI FPL check
    fpl = lookup_fpl_guidelines(np.array([1, 1, 1]), np.array([6, 2, 15]), 2025)
    assert list(fpl) == [15650.0, 19550.0, 17990.0]

    # Inflation sweep
    assert len(evaluate_inflation_index_sweep(df, base="opm", anchor_year=2021)) == 24
    assert len(evaluate_inflation_index_sweep(df, base="spm", anchor_year=2021)) == 24
    assert inflation_factor("cpi_u", 2021, 2025) > inflation_factor("pce", 2021, 2025)


def test_exports_and_web_bundle():
    df = _synthetic_asec(2025)
    bundle = build_web_unit_bundle(df)
    assert bundle["n_spm_units"] == 3
    assert bundle["n_opm_units"] == 3
    for preset_name in ("opm", "opm_plus", "spm", "spm_no_geoadj", "spm_anchored_2021_pce", "fpl_200pct", "ppm_pilot"):
        spec = PRESETS[preset_name]
        native = generate_stata_do(spec, 2025, mode="native")
        bridge = generate_stata_do(spec, 2025, mode="python_bridge")
        py = generate_python_snippet(spec, 2025)
        assert "assert rec_opm_raw21_sum == opm_ftotval if POV_UNIV == 1" in native
        assert "from povcalc import" in bridge
        assert "evaluate_measure" in py


def test_real_asec_2025_if_cached():
    zp = default_asec_zip_path(2025)
    if not zp.exists():
        pytest.skip("ASEC 2026 zip not cached locally")
    df = load_asec_microdata(2025, zip_path=zp)
    assert verify_microdata_identities(df).all_core_zero is True
    assert ASEC_RELEASES[2025]["survey_year"] == 2026
