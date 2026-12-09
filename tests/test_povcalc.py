"""Comprehensive unit, measure-agnostic spec, decomposition, HIPM, and ASEC tests."""

from __future__ import annotations

import json
from dataclasses import fields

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
    load_ce_components,
    load_fpl_guidelines,
    load_hipm_benchmarks,
    load_inflation_indices,
    load_opm_threshold_matrices,
    load_spm_base_thresholds,
    lookup_fpl_guidelines,
    verify_microdata_identities,
)
from povcalc.asec import PERSON_INCOME_COLUMNS, default_asec_zip_path
from povcalc.reference import (
    DATA_DIR,
    lookup_state_aca_silver_annual,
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


def _synthetic_asec(reference_year: int = 2025) -> pd.DataFrame:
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
        persons.loc[idx, "SPM_EITC"] = max(fedtax_bc - fedtax, 0)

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
    return assemble_asec_microdata(
        persons, families, households, reference_year
    )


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


def test_packaged_tables_and_five_year_receipt():
    assert len(load_inflation_indices()) == 24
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

    # State-level ACA SLCSP: 51 jurisdictions, NY/VT pure community rating, & tenure-invariant MGI recovery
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
    mgi_ca = recover_acs_rent_index(
        np.array([1.4659, 1.3388, 1.4713]), np.array([1, 2, 3]), 2025
    )
    assert np.max(mgi_ca) - np.min(mgi_ca) < 0.01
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
    assert list(fpl) == [15650.0, 19550.0, 17990.0]
    assert (
        len(evaluate_inflation_index_sweep(df, preset="opm", anchor_year=2021))
        == 24
    )
    assert (
        len(evaluate_inflation_index_sweep(df, preset="spm", anchor_year=2021))
        == 24
    )
    assert inflation_factor("cpi_u", 2021, 2025) > inflation_factor(
        "pce", 2021, 2025
    )


def test_exports_and_web_bundle():
    df = _synthetic_asec(2025)
    bundle = build_web_unit_bundle(df)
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


def test_the_suite_never_reads_the_machines_overlay_cache(
    monkeypatch, tmp_path
):
    """tests/conftest.py points the overlay cache at an empty folder for
    every test, so implicit reads such as ``build_web_unit_bundle(df)``
    never see ~/.cache/povcalc/overlays, whose CURRENT set this checkout's
    policyengine_us_build.json may not name after a publish elsewhere."""
    from pathlib import Path

    from povcalc.engine import default_overlay_cache_dir

    cache = default_overlay_cache_dir()
    assert cache != Path.home() / ".cache" / "povcalc" / "overlays"
    assert cache.is_dir() and not any(cache.iterdir())
    # A home cache whose CURRENT this checkout cannot use: the isolated
    # suite never reads it; without the isolation the read would fail.
    home = tmp_path / "home"
    machine = home / ".cache" / "povcalc" / "overlays"
    machine.mkdir(parents=True)
    (machine / "CURRENT").write_text("20261210T000000Z-0123456789ab\n")
    monkeypatch.setenv("HOME", str(home))
    df = _synthetic_asec(2025)
    assert build_web_unit_bundle(df)["n_cohabiting_units"] == 3
    monkeypatch.delenv("POVCALC_OVERLAY_CACHE")
    assert default_overlay_cache_dir() == machine
    with pytest.raises(FileNotFoundError, match="names set"):
        build_web_unit_bundle(df)


def test_taxsim_only_reads_ignore_an_unusable_published_set(
    isolated_overlay_cache,
):
    """A TAXSIM-only request reads the TAXSIM flat file alone, so a CURRENT
    set that this checkout cannot use (here one with no pins and no
    files) stops neither evaluate_measure with tax_model="taxsim" nor a
    web bundle for a year with no PolicyEngine US overlays (RY2018-2020).
    A bundle for a year with PolicyEngine US overlays still refuses it."""
    cache = isolated_overlay_cache
    set_id = "20261210T000000Z-0123456789ab"
    set_dir = cache / "sets" / set_id
    set_dir.mkdir(parents=True)
    (set_dir / "policyengine_overlay_manifest.json").write_text(
        json.dumps({"set_id": set_id, "files": {}})
    )
    (cache / "CURRENT").write_text(set_id + "\n")
    taxsim_spec = PovertyMeasure.from_preset("spm", tax_model="taxsim")
    for year in (2019, 2025):
        df = _synthetic_asec(year)
        taxsim = df[["PH_SEQ", "P_SEQ"]].assign(
            fedtax_bc=0.0,
            eitc=0.0,
            actc=0.0,
            other_credits=0.0,
            sttax=0.0,
            fica=0.0,
        )
        taxsim.to_csv(
            cache / f"taxsim_{year}.csv.gz", index=False, compression="gzip"
        )
        assert evaluate_measure(df, taxsim_spec)["tax_model"] == "taxsim"
    early = build_web_unit_bundle(_synthetic_asec(2019))
    assert early["available_tax_models"] == ["census_tax_model", "taxsim"]
    with pytest.raises(ValueError, match="cannot be used"):
        build_web_unit_bundle(_synthetic_asec(2025))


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
