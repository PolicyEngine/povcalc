"""Tests for historical 2009-2017 CPS ASEC + Census SPM ingestion and auditing."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from povcalc.historical import (
    HISTORICAL_RELEASES,
    HISTORICAL_SPM_BASE_THRESHOLDS,
    HISTORICAL_YEARS,
    build_historical_taxsim_inputs,
    load_historical_asec_microdata,
    parse_asec_data_dictionary,
    parse_fixed_width_asec,
    reconstruct_legacy_tax_units,
    verify_historical_identities,
)
from povcalc.reference import (
    load_inflation_indices,
    load_spm_base_thresholds,
)
from scripts import build_historical_2009_2017 as build_hist

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "povcalc" / "data"
SERIES = (
    "opm",
    "official_plus_file_flag",
    "spm",
    "spm_taxsim",
    "spm_anchored_2019_cpi_u",
)


def _person_row(**overrides) -> dict:
    row = dict(
        PH_SEQ=1,
        P_SEQ=1,
        A_LINENO=1,
        PELNMOM=-1,
        PELNDAD=-1,
        TAX_ID=101,
        SPM_ID=101,
        DEP_STAT=0,
        GESTFIPS=6,
        A_AGE=40,
        A_HSCOL=0,
        A_FTPT=0,
        RSNNOTW=0,
        RESNSSI1=0,
        RESNSSI2=0,
        WSAL_VAL=0,
        SEMP_VAL=0,
        FRSE_VAL=0,
        UC_VAL=0,
        DIV_VAL=0,
        INT_VAL=0,
        RNT_VAL=0,
        SS_VAL=0,
        ALM_VAL=0,
        RESNSS1=0,
        RESNSS2=0,
        RET_SC1=0,
        RET_VAL1=0,
        RET_SC2=0,
        RET_VAL2=0,
        RTM_VAL=0,
        SRVS_VAL=0,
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
        SPM_CHILDCAREXPNS=0,
    )
    row.update(overrides)
    return row


def test_asec2010_layout_packaged_and_complete():
    layout = parse_asec_data_dictionary(str(DATA / "asec2010_layout.json"))
    assert set(layout) == {"H", "F", "P"}
    for col in ("H_SEQ", "GESTFIPS"):
        assert col in layout["H"]
    for col in (
        "PH_SEQ",
        "PF_SEQ",
        "PPPOS",
        "A_LINENO",
        "A_SPOUSE",
        "PELNMOM",
        "PELNDAD",
        "A_AGE",
        "A_FAMTYP",
        "PERLIS",
        "MARSUPWT",
        "WSAL_VAL",
        "ALM_VAL",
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
        str(dat),
        layout,
        person_fields=("PH_SEQ", "PPPOS", "A_AGE", "WSAL_VAL"),
        household_fields=("H_SEQ", "GESTFIPS"),
    )
    assert hh.to_dict("records") == [{"H_SEQ": 1, "GESTFIPS": 6}]
    assert pp.to_dict("records") == [
        {"PH_SEQ": 1, "PPPOS": 41, "A_AGE": 35, "WSAL_VAL": 45000},
        {"PH_SEQ": 1, "PPPOS": 42, "A_AGE": 8, "WSAL_VAL": 0},
    ]

    with pytest.raises(KeyError, match="missing required fields"):
        parse_fixed_width_asec(
            dat,
            layout,
            person_fields=("PH_SEQ", "MISSING_REQ"),
            household_fields=("H_SEQ",),
        )

    short = tmp_path / "short.dat"
    short.write_bytes(b"10000106\n30000141\n")
    with pytest.raises(ValueError, match="truncated person record"):
        parse_fixed_width_asec(
            short,
            layout,
            person_fields=("PH_SEQ", "PPPOS", "A_AGE", "WSAL_VAL"),
            household_fields=("H_SEQ", "GESTFIPS"),
        )


def test_reconstruct_legacy_tax_units_matches_census_rules_and_validates():
    df = pd.DataFrame(
        [
            # HH 1: joint couple where higher A_LINENO has lower P_SEQ -> anchors on line 5
            dict(
                PH_SEQ=1,
                P_SEQ=1,
                A_LINENO=5,
                A_SPOUSE=2,
                FILESTAT=1,
                DEP_STAT=0,
            ),
            dict(
                PH_SEQ=1,
                P_SEQ=2,
                A_LINENO=2,
                A_SPOUSE=5,
                FILESTAT=1,
                DEP_STAT=0,
            ),
            # Direct dependent of line 2 -> resolves 1-hop to unit 105
            dict(
                PH_SEQ=1,
                P_SEQ=3,
                A_LINENO=3,
                A_SPOUSE=0,
                FILESTAT=6,
                DEP_STAT=2,
            ),
            # 2-hop dependent pointing to line 3 (a dependent) -> stays 1-hop 103
            dict(
                PH_SEQ=1,
                P_SEQ=4,
                A_LINENO=4,
                A_SPOUSE=0,
                FILESTAT=6,
                DEP_STAT=3,
            ),
            # HH 2: cyclic DEP_STAT (1 -> 2, 2 -> 1) -> 1-hop fallback without looping
            dict(
                PH_SEQ=2,
                P_SEQ=1,
                A_LINENO=1,
                A_SPOUSE=0,
                FILESTAT=6,
                DEP_STAT=2,
            ),
            dict(
                PH_SEQ=2,
                P_SEQ=2,
                A_LINENO=2,
                A_SPOUSE=0,
                FILESTAT=6,
                DEP_STAT=1,
            ),
            # HH 3: asymmetric FILESTAT (line 1 MFS=5, line 2 joint=1) -> must stay separate
            dict(
                PH_SEQ=3,
                P_SEQ=1,
                A_LINENO=1,
                A_SPOUSE=2,
                FILESTAT=5,
                DEP_STAT=0,
            ),
            dict(
                PH_SEQ=3,
                P_SEQ=2,
                A_LINENO=2,
                A_SPOUSE=1,
                FILESTAT=1,
                DEP_STAT=0,
            ),
            # HH 4: asymmetric FILESTAT in reverse order -> still separate (order-independent)
            dict(
                PH_SEQ=4,
                P_SEQ=1,
                A_LINENO=1,
                A_SPOUSE=2,
                FILESTAT=1,
                DEP_STAT=0,
            ),
            dict(
                PH_SEQ=4,
                P_SEQ=2,
                A_LINENO=2,
                A_SPOUSE=1,
                FILESTAT=5,
                DEP_STAT=0,
            ),
        ]
    )
    tax_id = reconstruct_legacy_tax_units(df)
    assert tax_id.tolist() == [
        105,
        105,
        105,
        103,
        202,
        201,
        301,
        302,
        401,
        402,
    ]

    # Bounds and duplicate-key guards
    with pytest.raises(ValueError, match="A_LINENO"):
        reconstruct_legacy_tax_units(
            pd.DataFrame(
                [
                    dict(
                        PH_SEQ=1,
                        A_LINENO=100,
                        A_SPOUSE=0,
                        FILESTAT=5,
                        DEP_STAT=0,
                    )
                ]
            )
        )
    with pytest.raises(ValueError, match="Duplicate"):
        reconstruct_legacy_tax_units(
            pd.DataFrame(
                [
                    dict(
                        PH_SEQ=1,
                        A_LINENO=1,
                        A_SPOUSE=0,
                        FILESTAT=5,
                        DEP_STAT=0,
                    ),
                    dict(
                        PH_SEQ=1,
                        A_LINENO=1,
                        A_SPOUSE=0,
                        FILESTAT=5,
                        DEP_STAT=0,
                    ),
                ]
            )
        )


def _verified_unit(year: int = 2009) -> pd.DataFrame:
    """Return a made-up renter unit of two that passes every identity."""
    base = HISTORICAL_SPM_BASE_THRESHOLDS[year][3]
    unit = dict(
        reference_year=year,
        SPM_ID=101,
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
        spm_weight=1050.0,
        opm_weight=1000.0,
        spm_unit_weight=1050.0,
        A_AGE=40,
        POV_UNIV=1,
        PERLIS=1,
        GESTFIPS=6,
        SPM_CHILDCAREXPNS=0.0,
    )
    return pd.DataFrame(
        [{**unit, "PTOTVAL": 12000.0}, {**unit, "PTOTVAL": 8000.0}]
    )


def _mismatches(df: pd.DataFrame) -> dict:
    audit = verify_historical_identities(df)
    found = {
        key: value
        for key, value in audit.to_dict().items()
        if key.endswith("_mismatches") and value
    }
    assert audit.all_core_zero is (not found and not audit.incomplete_rows)
    return found


def test_verify_historical_identities_checks_totval_ferp_and_mwp():
    audit = verify_historical_identities(_verified_unit())
    assert audit.all_core_zero
    assert audit.spm_totval_max_diff == 0.0
    assert audit.spm_resources_max_diff == 0.0
    assert audit.spm_fedtax_max_diff == 0.0


@pytest.mark.parametrize(
    ("column", "value", "failure"),
    [
        ("PTOTVAL", 12005.0, "spm_totval_mismatches"),
        ("SPM_SNAPSUB", 2401.0, "spm_resources_mismatches"),
        ("SPM_POOR", 0, "spm_poor_mismatches"),
        ("SPM_POVTHRESHOLD", 23900.0, "spm_threshold_mismatches"),
        ("SPM_TENMORTSTATUS", 4, "spm_threshold_mismatches"),
        ("SPM_FEDTAXBC", 500.5, "spm_fedtax_mismatches"),
        ("OPM_PLUS_POOR", 0, "opm_plus_mismatches"),
    ],
)
def test_audit_fails_each_broken_identity(column, value, failure):
    df = _verified_unit()
    df[column] = df[column].astype(float)
    df.loc[0, column] = value
    # A unit's income is one sum, so both of its members show a mismatch.
    rows = 2 if column == "PTOTVAL" else 1
    assert _mismatches(df) == {failure: rows}


@pytest.mark.parametrize("missing", [float("nan"), float("inf")])
@pytest.mark.parametrize(
    "column", [c for c in _verified_unit() if c != "reference_year"]
)
def test_audit_fails_on_a_missing_or_infinite_number(column, missing):
    df = _verified_unit()
    df[column] = df[column].astype(float)
    df.loc[0, column] = missing
    audit = verify_historical_identities(df)
    assert not audit.all_core_zero
    assert audit.incomplete_rows == 1


@pytest.mark.parametrize("year", HISTORICAL_YEARS)
def test_audit_allows_a_dollar_of_federal_tax_rounding_in_two_years(year):
    def gap(dollars: float) -> dict:
        df = _verified_unit(year)
        df["SPM_FEDTAXBC"] += dollars
        return _mismatches(df)

    failure = {"spm_fedtax_mismatches": 2}
    assert gap(0.005) == {}
    assert gap(0.99) == ({} if year in (2012, 2013) else failure)
    assert gap(1.01) == failure


def test_build_historical_taxsim_inputs_legacy_sources_ancestors_joint_and_split():
    df = pd.DataFrame(
        [
            # Unit 101: Joint couple (lines 1 & 2) + child (line 3) + dependent
            # parent via PELNMOM (line 4) + working dependent (line 3 has wages)
            _person_row(
                PH_SEQ=1,
                P_SEQ=1,
                A_LINENO=1,
                PELNMOM=4,
                TAX_ID=101,
                SPM_ID=101,
                A_AGE=50,
                WSAL_VAL=30000,
                SEMP_VAL=2000,
                FRSE_VAL=-500,
                UC_VAL=1000,
                DIV_VAL=400,
                INT_VAL=300,
                RNT_VAL=500,
                SS_VAL=6000,
                RESNSS1=7,  # child's SS -> excluded from parent's gssi
                ALM_VAL=1100,  # 2009-2013 alimony -> pensions
                RET_SC1=5,  # US railroad retirement -> gssi
                RET_VAL1=1200,
                RET_SC2=6,  # annuities/paid insurance -> pensions
                RET_VAL2=3000,
                SUR_SC1=8,  # estates/trusts -> otherprop
                SUR_VAL1=700,
                SRVS_VAL=700,
                DIS_SC1=2,  # employer disability < 62 -> wages
                DIS_VAL1=800,
                OI_OFF=12,  # strike pay -> wages
                OI_VAL=900,
                SPM_CHILDCAREXPNS=3000,
            ),
            _person_row(
                PH_SEQ=1,
                P_SEQ=2,
                A_LINENO=2,
                TAX_ID=101,
                SPM_ID=101,
                A_AGE=48,
                WSAL_VAL=15000,
                OI_OFF=20,  # 2014-2017 alimony -> pensions
                OI_VAL=500,
                SPM_CHILDCAREXPNS=3000,
            ),
            _person_row(
                PH_SEQ=1,
                P_SEQ=3,
                A_LINENO=3,
                PELNMOM=1,
                TAX_ID=101,
                SPM_ID=101,
                DEP_STAT=1,
                A_AGE=8,
                WSAL_VAL=400,  # working dependent -> mstat=8 return
                SPM_CHILDCAREXPNS=3000,
            ),
            _person_row(
                PH_SEQ=1,
                P_SEQ=4,
                A_LINENO=4,
                TAX_ID=101,
                SPM_ID=101,
                DEP_STAT=1,
                A_AGE=74,  # dependent parent via PELNMOM -> keeps age 74
                SPM_CHILDCAREXPNS=3000,
            ),
            # Second tax unit (105) in same SPM unit 101 with 2 young kids (< 13)
            # -> childcare splits 1/3 ($1000) to unit 101 and 2/3 ($2000) to unit 105
            _person_row(
                PH_SEQ=1,
                P_SEQ=5,
                A_LINENO=5,
                TAX_ID=105,
                SPM_ID=101,
                A_AGE=28,
                WSAL_VAL=20000,
                SPM_CHILDCAREXPNS=3000,
            ),
            _person_row(
                PH_SEQ=1,
                P_SEQ=6,
                A_LINENO=6,
                TAX_ID=105,
                SPM_ID=101,
                DEP_STAT=5,
                A_AGE=4,
                SPM_CHILDCAREXPNS=3000,
            ),
            _person_row(
                PH_SEQ=1,
                P_SEQ=7,
                A_LINENO=7,
                TAX_ID=105,
                SPM_ID=101,
                DEP_STAT=5,
                A_AGE=6,
                SPM_CHILDCAREXPNS=3000,
            ),
        ]
    )
    out = build_historical_taxsim_inputs(df, 2013)
    assert len(out) == 3  # unit 101, unit 105, and dependent return (row 2)
    u101 = out.loc[0]
    assert u101["year"] == 2013
    assert u101["state"] == 5  # CA SOI code
    assert u101["mstat"] == 2
    assert u101["page"] == 50
    assert u101["sage"] == 48
    assert u101["depx"] == 2
    assert u101["age1"] == 8
    assert u101["age2"] == 74
    assert u101["pwages"] == 31700
    assert u101["swages"] == 15000
    assert u101["psemp"] == 1500
    assert u101["pui"] == 1000
    assert (
        u101["pensions"] == 4600
    )  # RET_SC=6 (3000) + ALM_VAL (1100) + OI 20 (500)
    assert u101["gssi"] == 1200  # RET_SC=5 railroad only; child SS excluded
    assert u101["otherprop"] == 1200  # RNT_VAL 500 + SUR 8 700
    assert u101["nonprop"] == 0
    payroll = build_historical_taxsim_inputs(df, 2013, payroll=True).loc[0]
    assert (payroll.pwages, payroll.nonprop) == (30000, 1700)
    assert u101["childcare"] == pytest.approx(1000.0)

    u105 = out.loc[4]
    assert u105["mstat"] == 1
    assert u105["childcare"] == pytest.approx(2000.0)

    dep_ret = out.loc[2]
    assert dep_ret["mstat"] == 8
    assert dep_ret["state"] == 0
    assert dep_ret["pwages"] == 400


def test_retirement_income_above_its_two_sources_counts_as_a_pension():
    def pensions(**income) -> tuple:
        df = pd.DataFrame([_person_row(WSAL_VAL=1, **income)])
        out = build_historical_taxsim_inputs(df, 2014).loc[0]
        return out["pensions"], out["gssi"]

    company = dict(RET_SC1=1, RET_VAL1=1000)
    railroad = dict(RET_SC1=5, RET_VAL1=1000)
    assert pensions(**company, RTM_VAL=1000) == (1000, 0)
    assert pensions(**company, RTM_VAL=1400) == (1400, 0)
    assert pensions(**railroad, RTM_VAL=1400) == (400, 1000)
    # The total never takes away an amount that a source reports.
    assert pensions(**company, RTM_VAL=900) == (1000, 0)


@pytest.mark.parametrize(
    "first, second, total, expected",
    [
        (1, 1, 1600, (1600, 0, 0)),
        (5, 8, 1600, (300, 1100, 200)),
        (6, 10, 1600, (500, 0, 0)),
        (1, 8, 1300, (1100, 0, 200)),
        (1, 8, 1200, (1100, 0, 200)),
    ],
)
def test_unlisted_survivor_income(first, second, total, expected):
    row = _person_row(
        SUR_SC1=first,
        SUR_VAL1=1100,
        SUR_SC2=second,
        SUR_VAL2=200,
        SRVS_VAL=total,
    )
    out = build_historical_taxsim_inputs(pd.DataFrame([row]), 2014).loc[0]
    assert (out.pensions, out.gssi, out.otherprop) == expected


@pytest.mark.parametrize(
    ("year", "official_weight"),
    # Census's official series moves to 2010 Census population counts in 2010,
    # and the SPM file carries the revised weight (P60-283 Table A-3, note 6).
    [(2009, 1000.0), (2010, 1050.0), (2011, 1000.0)],
)
def test_load_historical_asec_microdata_synthetic(
    tmp_path, monkeypatch, year, official_weight
):
    # Exercise load_historical_asec_microdata end-to-end on a tiny synthetic cache
    dd_path = tmp_path / "syn.dd.txt"
    p_cols = [
        ("PH_SEQ", 5),
        ("PF_SEQ", 2),
        ("PPPOS", 2),
        ("A_LINENO", 2),
        ("A_SPOUSE", 2),
        ("PELNMOM", 2),
        ("PELNDAD", 2),
        ("A_AGE", 2),
        ("A_SEX", 1),
        ("A_FAMTYP", 1),
        ("A_FAMREL", 1),
        ("PERRP", 2),
        ("FAMREL", 2),
        ("PERLIS", 1),
        ("PTOTVAL", 6),
        ("PEARNVAL", 6),
        ("POTHVAL", 6),
        ("WSAL_VAL", 6),
        ("SEMP_VAL", 6),
        ("FRSE_VAL", 6),
        ("UC_VAL", 6),
        ("WC_VAL", 6),
        ("SS_VAL", 6),
        ("SSI_VAL", 6),
        ("PAW_VAL", 6),
        ("VET_VAL", 6),
        ("SRVS_VAL", 6),
        ("DSAB_VAL", 6),
        ("RET_VAL1", 6),
        ("RET_VAL2", 6),
        ("RET_SC1", 1),
        ("RET_SC2", 1),
        ("RTM_VAL", 6),
        ("SUR_SC1", 2),
        ("SUR_SC2", 2),
        ("SUR_VAL1", 6),
        ("SUR_VAL2", 6),
        ("DIS_SC1", 2),
        ("DIS_SC2", 2),
        ("DIS_VAL1", 6),
        ("DIS_VAL2", 6),
        ("INT_VAL", 6),
        ("DIV_VAL", 6),
        ("RNT_VAL", 6),
        ("ED_VAL", 6),
        ("CSP_VAL", 6),
        ("ALM_VAL", 6),
        ("FIN_VAL", 6),
        ("OI_VAL", 6),
        ("OI_OFF", 2),
        ("RSNNOTW", 1),
        ("RESNSSI1", 1),
        ("RESNSSI2", 1),
        ("DEP_STAT", 2),
        ("FILESTAT", 1),
        ("FEDTAX_AC", 6),
        ("FEDTAX_BC", 6),
        ("EIT_CRED", 6),
        ("ACTC_CRD", 6),
        ("STATETAX_AC", 6),
        ("FICA", 6),
        ("MARSUPWT", 8),
        ("PRDTRACE", 2),
        ("PRDTHSP", 1),
    ]
    h_cols = [
        ("H_SEQ", 5),
        ("GESTFIPS", 2),
        ("GTMETSTA", 1),
        ("HFDVAL", 4),
        ("HENGVAL", 4),
    ]
    dd_lines = ["D HRECORD 1 1 (1:1)"]
    pos = 2
    for name, width in h_cols:
        dd_lines.append(f"D {name} {width} {pos} (0:9)")
        pos += width
    dd_lines.append("D PRECORD 1 1 (3:3)")
    pos = 2
    for name, width in p_cols:
        dd_lines.append(f"D {name} {width} {pos} (0:9)")
        pos += width
    dd_path.write_text("\n".join(dd_lines) + "\n", encoding="latin-1")

    h_vals = {
        "H_SEQ": 1,
        "GESTFIPS": 6,
        "GTMETSTA": 1,
        "HFDVAL": 0,
        "HENGVAL": 0,
    }
    p_vals = {name: 0 for name, _ in p_cols}
    p_vals.update(
        {
            "PH_SEQ": 1,
            "PF_SEQ": 1,
            "PPPOS": 41,
            "A_LINENO": 1,
            "A_AGE": 35,
            "A_FAMTYP": 1,
            "PERLIS": 4,
            "PTOTVAL": 40000,
            "WSAL_VAL": 40000,
            "ALM_VAL": 1200,
            "FILESTAT": 5,
            "MARSUPWT": 100000,
            "PELNMOM": -1,
            "PELNDAD": -1,
        }
    )
    h_line = "1" + "".join(f"{h_vals[n]:>{w}d}" for n, w in h_cols)
    p_line = "3" + "".join(f"{p_vals[n]:>{w}d}" for n, w in p_cols)
    asec_path = tmp_path / "syn.dat.gz"
    with gzip.open(asec_path, "wb") as fh:
        fh.write((h_line + "\n" + p_line + "\n").encode("ascii"))

    spm_path = tmp_path / "syn_spm.dta"
    pd.DataFrame(
        [
            dict(
                h_seq=1,
                pppos=41,
                spmu_id=101,
                spmu_poor=0,
                spmu_povthreshold=HISTORICAL_SPM_BASE_THRESHOLDS[year][3],
                spmu_equivscale=1.0,
                spmu_geoadj=1.0,
                spmu_numper=1,
                spmu_numkids=0,
                spmu_numadults=1,
                spmu_tenmortstatus=3,
                spmu_resources=35000.0,
                spmu_totval=40000.0,
                spmu_snapsub=0.0,
                spmu_caphousesub=0.0,
                spmu_schlunch=0.0,
                spmu_engval=0.0,
                spmu_wicval=0.0,
                spmu_fedtax=2000.0,
                spmu_fedtaxbc=2400.0,
                spmu_eitc=0.0,
                spmu_actc=0.0,
                spmu_mwp=400.0,
                spmu_fica=2500.0,
                spmu_sttax=500.0,
                spmu_childsuppd=0.0,
                spmu_capwknchcarexpns=0.0,
                spmu_wkxpns=0.0,
                spmu_childcare=0.0,
                spmu_medoopnmcareb=0.0,
                spmu_hage=35,
                spmu_wcohabit=0,
                spmu_wui_lt15=0,
                famhead=1,
                poor=0,
                ftotval=40000.0,
                fpovcut=11139.0,
                marsupwt=105000.0,
                spmu_weight=105000.0,
            )
        ]
    ).to_stata(spm_path, write_index=False)

    def _sha(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    monkeypatch.setitem(
        HISTORICAL_RELEASES,
        year,
        {
            "survey_year": year + 1,
            "asec_file": asec_path.name,
            "asec_url": "https://example.invalid/syn.dat.gz",
            "asec_sha256": _sha(asec_path),
            "dd_file": dd_path.name,
            "dd_url": "https://example.invalid/syn.dd.txt",
            "dd_sha256": _sha(dd_path),
            "spm_file": spm_path.name,
            "spm_url": "https://example.invalid/syn_spm.dta",
            "spm_sha256": _sha(spm_path),
        },
    )
    df = load_historical_asec_microdata(year, cache_dir=tmp_path)
    assert len(df) == 1
    assert df["POV_UNIV"].iloc[0] == 1
    assert df["ALM_VAL"].iloc[0] == 1200
    assert df["spm_weight"].iloc[0] == pytest.approx(1050.0)
    assert df["opm_weight"].iloc[0] == pytest.approx(official_weight)
    assert verify_historical_identities(df).all_core_zero


def test_build_taxsim_overlay_year_recovers_2009_making_work_pay(monkeypatch):
    df = pd.DataFrame(
        [
            _person_row(
                PH_SEQ=1,
                P_SEQ=1,
                A_LINENO=1,
                TAX_ID=101,
                SPM_ID=101,
                WSAL_VAL=50000,
            ),
            _person_row(
                PH_SEQ=1,
                P_SEQ=2,
                A_LINENO=2,
                TAX_ID=101,
                SPM_ID=101,
                WSAL_VAL=0,
            ),
        ]
    )

    def _fake_run(ts_in: pd.DataFrame, _bin: Path) -> pd.DataFrame:
        return pd.DataFrame(
            [
                dict(
                    taxsimid=1,
                    fiitax=3060.0,
                    siitax=809.06,
                    v22=0.0,
                    v24=0.0,
                    v25=0.0,
                    v27=0.0,
                    v28=3860.0,
                    actc=0.0,
                    tfica=3825.0,
                )
            ]
        )

    monkeypatch.setattr(build_hist, "_run_taxsim", _fake_run)
    ov = build_hist.build_taxsim_overlay_year(df, 2009, Path("/fake/taxsim"))
    assert ov.loc[0, "fedtax_bc"] == pytest.approx(3860.0)
    assert ov.loc[0, "other_credits"] == pytest.approx(800.0)
    assert (
        ov.loc[0, "fedtax_bc"]
        - ov.loc[0, "eitc"]
        - ov.loc[0, "actc"]
        - ov.loc[0, "other_credits"]
    ) == pytest.approx(3060.0)
    assert ov.loc[1, "fedtax_bc"] == 0.0


@pytest.mark.parametrize("missing", [float("nan"), float("inf")])
def test_overlay_stops_when_taxsim_returns_a_missing_number(
    monkeypatch, missing
):
    columns = ["v22", "v24", "v25", "v27", "v28", "actc", "fiitax", "siitax"]
    result = pd.DataFrame([{**dict.fromkeys(columns, 0.0), "tfica": missing}])
    monkeypatch.setattr(build_hist, "_run_taxsim", lambda *_: result)
    df = pd.DataFrame([_person_row(WSAL_VAL=50000)])
    with pytest.raises(ValueError, match="missing or infinite"):
        build_hist.build_taxsim_overlay_year(df, 2014, Path("/fake/taxsim"))


def test_anchored_line_rounds_its_threshold_to_whole_dollars():
    cpi_u = load_inflation_indices()["cpi_u"]["values"]
    rounded_up = {}
    for tenure, base in load_spm_base_thresholds()[2019].items():
        raw = base * cpi_u["2014"] / cpi_u["2019"]
        rounded = round(raw)
        assert raw != rounded
        family = pd.DataFrame(
            dict(
                SPM_TENMORTSTATUS=tenure,
                SPM_EQUIVSCALE=1.0,
                SPM_GEOADJ=1.0,
                # Between the two thresholds, then a dollar either side.
                SPM_RESOURCES=[(raw + rounded) / 2, rounded - 1, rounded + 1],
            )
        )
        poor = build_hist.anchored_spm_poor(family, 2014).tolist()
        rounded_up[tenure] = rounded > raw
        assert poor == [rounded > raw, True, False]
    # The three made-up families cover rounding up and rounding down.
    assert set(rounded_up.values()) == {True, False}


def test_build_writes_every_series_with_its_own_weight(tmp_path, monkeypatch):
    receipt, _, build = _run_build(monkeypatch, tmp_path, [""])
    # A poor pair, and a pair that food benefits lift out of SPM poverty. The
    # last person, an unrelated child, is outside the official universe.
    poor = _verified_unit(2010)
    lifted = poor.assign(
        SPM_ID=102, SPM_SNAPSUB=22400.0, SPM_RESOURCES=41650.0, SPM_POOR=0
    )
    df = pd.concat([poor, lifted], ignore_index=True).assign(
        A_AGE=[70, 40, 10, 10],
        POV_UNIV=[1, 1, 1, 0],
        PERLIS=[1, 4, 4, 1],
        opm_weight=[300.0, 100.0, 100.0, 500.0],
        spm_weight=[100.0, 100.0, 300.0, 300.0],
        OPM_PLUS_POOR=[1, 0, 0, 1],
        FTOTVAL=[20000.0, 30000.0, 30000.0, 20000.0],
    )
    taxes = ["fedtax_bc", "eitc", "actc", "other_credits", "sttax", "fica"]
    overlay = pd.DataFrame(0.0, index=range(4), columns=taxes)
    monkeypatch.setattr(build_hist, "HISTORICAL_YEARS", (2010,))
    monkeypatch.setattr(
        build_hist, "load_historical_asec_microdata", lambda *_, **__: df
    )
    monkeypatch.setattr(
        build_hist, "build_taxsim_overlay_year", lambda *_: overlay
    )
    build()
    series = json.loads(receipt.read_text(encoding="utf-8"))["series"]["2010"]
    assert list(series) == [*SERIES, "tax_aggregates_billions"]
    # The other weight, or everyone in the official universe, would give
    # other rates.
    assert {key: series[key]["all_pct"] for key in SERIES} == {
        "opm": 60.0,
        "official_plus_file_flag": 50.0,
        "spm": 25.0,
        "spm_taxsim": 25.0,
        "spm_anchored_2019_cpi_u": 25.0,
    }


@pytest.mark.parametrize(
    "state_tax, payroll_adjustment, poor_pct",
    [([0, 0], 0.4, 0.0), ([2.01, -0.51], -1, 100.0)],
)
def test_taxsim_line_rounds_each_units_taxes_to_whole_dollars(
    tmp_path, monkeypatch, state_tax, payroll_adjustment, poor_pct
):
    receipt, _, build = _run_build(monkeypatch, tmp_path, [""])
    df = _verified_unit(2014)
    before_tax = df["SPM_RESOURCES"] + df["SPM_FEDTAX"]
    before_tax = (before_tax + df["SPM_STTAX"] + df["SPM_FICA"]).iloc[0]
    # At the poverty line, 40 cents rounds away. A $1.50 state tax rounds
    # to $2 and more than offsets a $1 cut in payroll tax.
    taxes = ["fedtax_bc", "eitc", "actc", "other_credits", "sttax"]
    overlay = pd.DataFrame(0.0, index=range(2), columns=taxes)
    room = before_tax - df["SPM_POVTHRESHOLD"].iloc[0]
    overlay["sttax"] = state_tax
    overlay["fica"] = [room + payroll_adjustment, 0.0]
    monkeypatch.setattr(build_hist, "HISTORICAL_YEARS", (2014,))
    monkeypatch.setattr(
        build_hist, "load_historical_asec_microdata", lambda *_, **__: df
    )
    monkeypatch.setattr(
        build_hist, "build_taxsim_overlay_year", lambda *_: overlay
    )
    build()
    series = json.loads(receipt.read_text(encoding="utf-8"))["series"]["2014"]
    assert series["spm_taxsim"]["all_pct"] == poor_pct


def test_historical_receipt_2009_2017_valid_and_zero_diff():
    receipt_path = DATA / "historical_receipt_2009_2017.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["generated_by"] == "scripts/build_historical_2009_2017.py"
    assert receipt["reference_years"] == list(HISTORICAL_YEARS)
    assert receipt["all_years_core_zero"] is True
    assert receipt["total_person_rows_verified"] == 1_708_741
    assert "povcalc_commit" in receipt["versions"]
    for year in HISTORICAL_YEARS:
        key = str(year)
        audit = receipt["microdata_audits"][key]
        assert audit["all_core_zero"] is True
        assert audit["spm_totval_mismatches"] == 0
        assert receipt["inputs"][key] == HISTORICAL_RELEASES[year]
        yr_series = receipt["series"][key]
        for series_key in SERIES:
            assert 0.0 < yr_series[series_key]["all_pct"] < 30.0
        # TAXSIM tracks Census SPM within 0.25 pp across every historical year
        diff = abs(
            yr_series["spm_taxsim"]["all_pct"] - yr_series["spm"]["all_pct"]
        )
        assert diff < 0.25, (year, diff)


# Census P60-283, "Poverty in the United States: 2023", Table A-3, all races:
# people and people in poverty (thousands), then the poverty rate for everyone
# and for ages under 18, 18 to 64, and 65 and over. 2013 is the row that asked
# the older income questions (note 5), and 2017 the row from the older
# processing system (no note).
TABLE_A3 = {
    2009: (303_800, 43_570, 14.3, 20.7, 12.9, 8.9),
    2010: (306_100, 46_340, 15.1, 22.0, 13.8, 8.9),
    2011: (308_500, 46_250, 15.0, 21.9, 13.7, 8.7),
    2012: (310_600, 46_500, 15.0, 21.8, 13.7, 9.1),
    2013: (313_000, 45_320, 14.5, 19.9, 13.6, 9.5),
    2014: (315_800, 46_660, 14.8, 21.1, 13.5, 10.0),
    2015: (318_500, 43_120, 13.5, 19.7, 12.4, 8.8),
    2016: (319_900, 40_620, 12.7, 18.0, 11.6, 9.3),
    2017: (322_500, 39_700, 12.3, 17.5, 11.2, 9.2),
}


@pytest.mark.parametrize("year", HISTORICAL_YEARS)
def test_official_rates_match_census_table_a3(year):
    receipt = json.loads(
        (DATA / "historical_receipt_2009_2017.json").read_text("utf-8")
    )
    opm = receipt["series"][str(year)]["opm"]
    poor = opm["poor_thousands"]
    # The file has no population count. Its rate, to four decimals, gives one
    # to about a thousand people, and Census prints it to a hundred thousand.
    people = poor / opm["all_pct"] * 100
    ages = ("all_pct", "child_pct", "working_age_pct", "senior_pct")
    assert (
        *(float(f"{count:.4g}") for count in (people, poor)),
        *(round(opm[age], 1) for age in ages),
    ) == TABLE_A3[year]


def _run_build(monkeypatch, tmp_path, statuses, commits=("a" * 40,)):
    """Run main() on no years, with git answering ``statuses`` in turn."""
    binary = tmp_path / "taxsim" / "build" / "taxsim"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"synthetic")
    statuses, commits = list(statuses), list(commits)
    asked = []

    def fake_git(repo: Path, *args: str) -> str:
        if repo != build_hist.REPO:
            return "" if args[0] == "status" else "b" * 40
        asked.append(args)
        answers = statuses if args[0] == "status" else commits
        return answers.pop(0) if len(answers) > 1 else answers[0]

    monkeypatch.setattr(build_hist, "_git", fake_git)
    monkeypatch.setattr(build_hist, "HISTORICAL_YEARS", ())
    receipt = tmp_path / "receipt.json"
    args = ["--receipt-out", str(receipt), "--taxsim-bin", str(binary)]
    return receipt, asked, lambda: build_hist.main(args)


def test_receipt_build_refuses_uncommitted_changes(tmp_path, monkeypatch):
    receipt, asked, build = _run_build(
        monkeypatch, tmp_path, ["M povcalc/historical.py"]
    )
    monkeypatch.setattr(build_hist, "HISTORICAL_YEARS", HISTORICAL_YEARS)
    monkeypatch.setattr(
        build_hist, "load_historical_asec_microdata", pytest.fail
    )
    with pytest.raises(SystemExit, match="Uncommitted changes in povcalc/"):
        build()
    assert not receipt.exists()
    # Untracked files count, and the check covers both source folders.
    assert asked == [
        ("status", "--porcelain", "-u", "--", "povcalc", "scripts")
    ]


@pytest.mark.parametrize(
    ("statuses", "commits", "message"),
    [
        (["", "?? scripts/new.py"], ["a" * 40], "Uncommitted changes"),
        ([""], ["a" * 40, "c" * 40], "commit changed during the build"),
    ],
)
def test_receipt_build_rechecks_the_code_before_writing(
    tmp_path, monkeypatch, statuses, commits, message
):
    receipt, _, build = _run_build(monkeypatch, tmp_path, statuses, commits)
    with pytest.raises(SystemExit, match=message):
        build()
    assert not receipt.exists()


def test_receipt_build_records_the_clean_commit(tmp_path, monkeypatch):
    receipt, _, build = _run_build(monkeypatch, tmp_path, [""])
    build()
    versions = json.loads(receipt.read_text(encoding="utf-8"))["versions"]
    assert versions["povcalc_commit"] == "a" * 40
