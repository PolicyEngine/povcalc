"""Tests for historical 2009-2017 CPS ASEC + Census SPM ingestion and auditing."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pandas as pd
import pytest

from povcalc.historical import (
    HISTORICAL_RELEASES,
    HISTORICAL_SPM_BASE_THRESHOLDS,
    HISTORICAL_YEARS,
    build_historical_taxsim_inputs,
    parse_asec_data_dictionary,
    parse_fixed_width_asec,
    reconstruct_legacy_tax_units,
    verify_historical_identities,
)

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "povcalc" / "data"


def test_asec2010_layout_packaged_and_complete():
    layout = parse_asec_data_dictionary(DATA / "asec2010_layout.json")
    assert set(layout) == {"H", "F", "P"}
    for col in ("H_SEQ", "GESTFIPS"):
        assert col in layout["H"]
    for col in (
        "PH_SEQ",
        "PPPOS",
        "A_LINENO",
        "A_SPOUSE",
        "A_AGE",
        "A_FAMTYP",
        "PERLIS",
        "MARSUPWT",
        "WSAL_VAL",
        "DEP_STAT",
        "FILESTAT",
    ):
        assert col in layout["P"], col


def test_parse_hyphenated_and_underscored_dd_and_fixed_width(tmp_path):
    dd = tmp_path / "sample.dd.txt"
    dd.write_text(
        "\n".join(
            [
                "D HRECORD 1 1 (1:1)",
                "D H-SEQ 5 2 (00001:99999)",
                "D GESTFIPS 2 7 (01:56)",
                "D FRECORD 1 1 (2:2)",
                "D FH-SEQ 5 2 (00001:99999)",
                "D PRECORD 1 1 (3:3)",
                "D PH-SEQ 5 2 (00001:99999)",
                "D PPPOS 2 7 (41:79)",
                "D A-AGE 2 9 (00:85)",
                "D WSAL_VAL 6 11 (0:999999)",
            ]
        ),
        encoding="latin-1",
    )
    layout = parse_asec_data_dictionary(dd)
    assert layout["H"]["H_SEQ"] == (1, 6)
    assert layout["H"]["GESTFIPS"] == (6, 8)
    assert layout["P"]["PH_SEQ"] == (1, 6)
    assert layout["P"]["WSAL_VAL"] == (10, 16)

    dat = tmp_path / "sample.dat.gz"
    lines = [
        b"10000106        \n",
        b"200001          \n",
        b"3000014135045000\n",
        b"3000014208000000\n",
    ]
    with gzip.open(dat, "wb") as fh:
        fh.writelines(lines)
    pp, hh = parse_fixed_width_asec(
        dat,
        layout,
        person_fields=("PH_SEQ", "PPPOS", "A_AGE", "WSAL_VAL"),
        household_fields=("H_SEQ", "GESTFIPS"),
    )
    assert hh.to_dict("records") == [{"H_SEQ": 1, "GESTFIPS": 6}]
    assert pp.to_dict("records") == [
        {"PH_SEQ": 1, "PPPOS": 41, "A_AGE": 35, "WSAL_VAL": 45000},
        {"PH_SEQ": 1, "PPPOS": 42, "A_AGE": 8, "WSAL_VAL": 0},
    ]


def test_reconstruct_legacy_tax_units_handles_joint_transitive_and_orphan():
    df = pd.DataFrame(
        [
            # HH 1: joint couple (lines 1 & 2) + direct dep (line 3) + 2-hop dep (line 4 -> 3 -> 1)
            dict(PH_SEQ=1, A_LINENO=1, A_SPOUSE=2, FILESTAT=1, DEP_STAT=0),
            dict(PH_SEQ=1, A_LINENO=2, A_SPOUSE=1, FILESTAT=1, DEP_STAT=0),
            dict(PH_SEQ=1, A_LINENO=3, A_SPOUSE=0, FILESTAT=6, DEP_STAT=1),
            dict(PH_SEQ=1, A_LINENO=4, A_SPOUSE=0, FILESTAT=6, DEP_STAT=3),
            # HH 2: self-pointing dependent (dependent of outside household)
            dict(PH_SEQ=2, A_LINENO=1, A_SPOUSE=0, FILESTAT=6, DEP_STAT=1),
            # HH 3: married filer whose spouse is claimed as a dependent by line 1
            dict(PH_SEQ=3, A_LINENO=1, A_SPOUSE=0, FILESTAT=4, DEP_STAT=0),
            dict(PH_SEQ=3, A_LINENO=2, A_SPOUSE=3, FILESTAT=6, DEP_STAT=1),
            dict(PH_SEQ=3, A_LINENO=3, A_SPOUSE=2, FILESTAT=1, DEP_STAT=0),
        ]
    )
    tax_id = reconstruct_legacy_tax_units(df)
    assert tax_id.tolist() == [101, 101, 101, 101, 201, 301, 301, 303]


def test_verify_historical_identities_2009_ferp_and_mwp():
    base = HISTORICAL_SPM_BASE_THRESHOLDS[2009][3]
    df = pd.DataFrame(
        [
            dict(
                reference_year=2009,
                SPM_TOTVAL=20000.0,
                SPM_FEDTAX=-1400.0,
                SPM_FEDTAXBC=500.0,
                SPM_EITC=1000.0,
                SPM_ACTC=500.0,
                SPM_MWP=400.0,
                FERP_VAL=250.0,
                SPM_STTAX=100.0,
                SPM_FICA=1500.0,
                SPM_CAPWKCCXPNS=800.0,
                SPM_MEDXPNS=600.0,
                SPM_CHILDSUPPD=0.0,
                SPM_SNAPSUB=2400.0,
                SPM_WICVAL=0.0,
                SPM_SCHLUNCH=400.0,
                SPM_CAPHOUSESUB=0.0,
                SPM_ENGVAL=200.0,
                # 20000 - (-1400) - 100 - 1500 - 800 - 600 + 2400 + 400 + 200 + 250 = 21650
                SPM_RESOURCES=21650.0,
                SPM_TENMORTSTATUS=3,
                SPM_EQUIVSCALE=1.0,
                SPM_GEOADJ=1.0,
                SPM_POVTHRESHOLD=base,
                SPM_POOR=1,
                FTOTVAL=20000.0,
                FPOVCUT=21954.0,
                OPM_PLUS_POOR=1,
            )
        ]
    )
    audit = verify_historical_identities(df)
    assert audit.all_core_zero
    assert audit.spm_resources_max_diff == 0.0
    assert audit.spm_fedtax_max_diff == 0.0

    broken = df.copy()
    broken["SPM_RESOURCES"] += 1.0
    bad = verify_historical_identities(broken)
    assert not bad.all_core_zero
    assert bad.spm_resources_mismatches == 1


def test_build_historical_taxsim_inputs_legacy_source_codes():
    df = pd.DataFrame(
        [
            dict(
                PH_SEQ=1,
                P_SEQ=1,
                A_LINENO=1,
                PEPAR1=3,
                PEPAR2=-1,
                TAX_ID=101,
                SPM_ID=101,
                DEP_STAT=0,
                GESTFIPS=6,
                A_AGE=50,
                A_HSCOL=0,
                A_FTPT=0,
                WSAL_VAL=30000,
                SEMP_VAL=2000,
                FRSE_VAL=-500,
                UC_VAL=1000,
                DIV_VAL=400,
                INT_VAL=300,
                RNT_VAL=500,
                SS_VAL=6000,
                RESNSS1=7,  # child's SS -> excluded from parent's gssi
                RESNSS2=0,
                RET_SC1=6,  # railroad -> gssi
                RET_VAL1=1200,
                RET_SC2=1,  # company pension -> pensions
                RET_VAL2=3000,
                SUR_SC1=8,  # estates/trusts -> otherprop
                SUR_VAL1=700,
                SUR_SC2=0,
                SUR_VAL2=0,
                DIS_SC1=2,  # employer disability < 62 -> nonprop
                DIS_VAL1=800,
                DIS_SC2=0,
                DIS_VAL2=0,
                OI_OFF=12,  # strike pay -> nonprop
                OI_VAL=900,
                SPM_CHILDCAREXPNS=1500,
            ),
            dict(
                PH_SEQ=1,
                P_SEQ=2,
                A_LINENO=2,
                PEPAR1=1,
                PEPAR2=-1,
                TAX_ID=101,
                SPM_ID=101,
                DEP_STAT=1,
                GESTFIPS=6,
                A_AGE=8,
                A_HSCOL=0,
                A_FTPT=0,
                WSAL_VAL=0,
                SEMP_VAL=0,
                FRSE_VAL=0,
                UC_VAL=0,
                DIV_VAL=0,
                INT_VAL=0,
                RNT_VAL=0,
                SS_VAL=0,
                RESNSS1=0,
                RESNSS2=0,
                RET_SC1=0,
                RET_VAL1=0,
                RET_SC2=0,
                RET_VAL2=0,
                SUR_SC1=0,
                SUR_VAL1=0,
                SUR_SC2=0,
                SUR_VAL2=0,
                DIS_SC1=0,
                DIS_VAL1=0,
                DIS_SC2=0,
                DIS_VAL2=0,
                OI_OFF=0,
                OI_VAL=0,
                SPM_CHILDCAREXPNS=1500,
            ),
            dict(
                PH_SEQ=1,
                P_SEQ=3,
                A_LINENO=3,
                PEPAR1=-1,
                PEPAR2=-1,
                TAX_ID=101,
                SPM_ID=101,
                DEP_STAT=1,
                GESTFIPS=6,
                A_AGE=74,  # dependent parent -> keeps age 74, not clamped to 18
                A_HSCOL=0,
                A_FTPT=0,
                WSAL_VAL=0,
                SEMP_VAL=0,
                FRSE_VAL=0,
                UC_VAL=0,
                DIV_VAL=0,
                INT_VAL=0,
                RNT_VAL=0,
                SS_VAL=0,
                RESNSS1=0,
                RESNSS2=0,
                RET_SC1=0,
                RET_VAL1=0,
                RET_SC2=0,
                RET_VAL2=0,
                SUR_SC1=0,
                SUR_VAL1=0,
                SUR_SC2=0,
                SUR_VAL2=0,
                DIS_SC1=0,
                DIS_VAL1=0,
                DIS_SC2=0,
                DIS_VAL2=0,
                OI_OFF=0,
                OI_VAL=0,
                SPM_CHILDCAREXPNS=1500,
            ),
        ]
    )
    out = build_historical_taxsim_inputs(df, 2015)
    assert len(out) == 1
    row = out.iloc[0]
    assert row["year"] == 2015
    assert row["state"] == 5  # CA SOI code
    assert row["mstat"] == 1
    assert row["depx"] == 2
    assert row["age1"] == 8
    assert row["age2"] == 74
    assert row["pwages"] == 30000
    assert row["psemp"] == 1500
    assert row["pui"] == 1000
    assert row["pensions"] == 3000
    assert row["gssi"] == 1200  # railroad only; child SS excluded
    assert row["otherprop"] == 1200  # RNT_VAL 500 + SUR 8 700
    assert row["nonprop"] == 1700  # DIS 2 (< 62) 800 + OI 12 900
    assert row["childcare"] == pytest.approx(1500.0)


def test_historical_receipt_2009_2017_valid_and_zero_diff():
    receipt_path = DATA / "historical_receipt_2009_2017.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["generated_by"] == "scripts/build_historical_2009_2017.py"
    assert receipt["reference_years"] == list(HISTORICAL_YEARS)
    assert receipt["all_years_core_zero"] is True
    assert receipt["total_person_rows_verified"] == 1_708_741
    for year in HISTORICAL_YEARS:
        key = str(year)
        assert receipt["microdata_audits"][key]["all_core_zero"] is True
        assert receipt["inputs"][key] == HISTORICAL_RELEASES[year]
        yr_series = receipt["series"][key]
        for series_key in (
            "opm",
            "opm_plus",
            "spm",
            "spm_taxsim",
            "spm_anchored_2019_cpi_u",
        ):
            assert 0.0 < yr_series[series_key]["all_pct"] < 30.0
        # TAXSIM tracks Census SPM within 0.25 pp across every historical year
        diff = abs(
            yr_series["spm_taxsim"]["all_pct"] - yr_series["spm"]["all_pct"]
        )
        assert diff < 0.25, (year, diff)
