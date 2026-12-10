"""Offline tests of the participation diagnostics and disclosures (D6, D9).

Synthetic CPS persons and overlays only; nothing here imports PolicyEngine
or reads real CPS ASEC files.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import povcalc.pe_diagnostics as diag
import povcalc.pe_inputs as pe_inputs
from povcalc.engine import CachedOverlays
from povcalc.pe_diagnostics import (
    DISCLOSURES,
    align_by_key,
    overlay_billions,
    participation_diagnostics,
    spm_unit_rows,
    sum_chunks,
)
from povcalc.pe_inputs import household_chunk

REPO = Path(__file__).resolve().parent.parent
OVERLAYS = REPO / "scripts" / "build_policyengine_overlays.py"
ARTIFACTS = REPO / "scripts" / "build_all_artifacts.py"
B = 1e9


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def art():
    return load(ARTIFACTS, "artifacts_diagnostics")


@pytest.fixture(scope="module")
def mod():
    return load(OVERLAYS, "overlays_diagnostics")


def persons() -> pd.DataFrame:
    """Four SPM units in three households.

    Unit 101 has three members and its PolicyEngine US SNAP on the second;
    units 201 and 202 share household 2; unit 301's head is its second row.
    Person weights (MARSUPWT / 100) differ within every unit.
    """
    rows = [
        # PH_SEQ, P_SEQ, SPM_ID, SPM_HEAD, weight
        (1, 1, 101, 1, 1_000),
        (1, 2, 101, 0, 2_000),
        (1, 3, 101, 0, 3_000),
        (2, 1, 201, 1, 500),
        (2, 2, 201, 0, 700),
        (2, 3, 202, 1, 800),
        (3, 1, 301, 0, 400),
        (3, 2, 301, 1, 450),
    ]
    pp = pd.DataFrame(
        rows, columns=["PH_SEQ", "P_SEQ", "SPM_ID", "SPM_HEAD", "w"]
    )
    pp["MARSUPWT"] = pp.pop("w") * 100
    unit = pp["SPM_ID"]
    # Census repeats SPM unit values on every member.
    pp["SPM_SNAPSUB"] = unit.map({101: 1_200, 201: 600}).fillna(0)
    pp["SPM_WICVAL"] = unit.map({201: 700}).fillna(0)
    pp["SPM_SCHLUNCH"] = unit.map({101: 800}).fillna(0)
    pp["SSI_VAL"] = [9_000, 0, 0, 0, 5_000, 0, 0, 0]
    # TANF; other assistance only (left out); both (counts as TANF).
    pp["PAW_VAL"] = [0, 0, 0, 3_000, 1_000, 0, 0, 2_000]
    pp["PAW_TYP"] = [0, 0, 0, 1, 2, 0, 0, 3]
    return pp


def transfer_overlay() -> pd.DataFrame:
    ov = persons()[["PH_SEQ", "P_SEQ"]].copy()
    ov["snap"] = [0, 900, 0, 0, 0, 300, 0, 0]
    ov["pe_tanf_only"] = [1_800, 0, 0, 2_500, 0, 0, 0, 0]
    ov["ssi"] = [8_000, 0, 0, 0, 0, 0, 4_000, 0]
    ov["wic"] = [0, 0, 0, 0, 400, 200, 0, 0]
    ov["school_lunch"] = [650, 0, 0, 0, 0, 0, 0, 0]
    return ov


# --- the cross-tab ------------------------------------------------------------


def test_participation_cross_tab_on_synthetic_units():
    out = participation_diagnostics(persons(), transfer_overlay())
    assert out["spm_units"] == 4
    assert out["spm_units_without_one_head"] == 0
    # Unit weights are the heads' weights: 1,000, 500, 800 and 450.
    assert out["weighted_spm_units"] == 2_750
    assert out["weighted_persons"] == 8_850

    snap = out["programs"]["snap"]
    assert snap["level"] == "spm_unit"
    # 101 both, 201 CPS only, 202 PolicyEngine US only, 301 neither.
    assert snap["weighted"] == {
        "cps_positive": 1_500,
        "pe_positive": 1_800,
        "both": 1_000,
        "cps_only": 500,
        "pe_only": 800,
        "neither": 450,
    }
    assert snap["unweighted"] == {
        "cps_positive": 2,
        "pe_positive": 2,
        "both": 1,
        "cps_only": 1,
        "pe_only": 1,
        "neither": 1,
    }
    # Each unit's CPS value counts once, with the unit weight, and
    # PolicyEngine US's amount on member 2 also takes unit 101's weight.
    assert snap["dollars_billions"] == pytest.approx(
        {
            "cps": (1_200 * 1_000 + 600 * 500) / B,
            "pe": (900 * 1_000 + 300 * 800) / B,
            "cps_both": 1_200 * 1_000 / B,
            "cps_only": 600 * 500 / B,
            "pe_both": 900 * 1_000 / B,
            "pe_only": 300 * 800 / B,
        }
    )
    assert snap["units_whose_members_differ_on_cps_value"] == 0

    # TANF: PAW_TYP 1 or 3 against pe_tanf_only; PAW_TYP 2 is left out.
    tanf = out["programs"]["tanf"]
    assert tanf["weighted"]["both"] == 500  # unit 201
    assert tanf["weighted"]["cps_only"] == 450  # unit 301 (PAW_TYP 3)
    assert tanf["weighted"]["pe_only"] == 1_000  # unit 101
    assert tanf["weighted"]["neither"] == 800
    assert tanf["dollars_billions"]["cps"] == pytest.approx(
        (3_000 * 500 + 2_000 * 450) / B
    )
    assert tanf["dollars_billions"]["pe"] == pytest.approx(
        (1_800 * 1_000 + 2_500 * 500) / B
    )

    # SSI is by person, with each person's own weight.
    ssi = out["programs"]["ssi"]
    assert ssi["level"] == "person"
    assert ssi["weighted"]["both"] == 1_000
    assert ssi["weighted"]["cps_only"] == 700
    assert ssi["weighted"]["pe_only"] == 400
    assert ssi["weighted"]["neither"] == 8_850 - 2_100
    assert ssi["dollars_billions"]["cps"] == pytest.approx(
        (9_000 * 1_000 + 5_000 * 700) / B
    )

    # WIC is by unit: CPS reports its dollars only for the unit. Counts
    # take the unit weight, but PolicyEngine US's WIC is a person amount,
    # so its dollars weight (2, 2) with its own 700, not its head's 500.
    wic = out["programs"]["wic"]
    assert wic["weighted"]["both"] == 500
    assert wic["weighted"]["pe_only"] == 800
    assert wic["dollar_levels"] == {"cps": "spm_unit", "pe": "person"}
    assert wic["dollars_billions"]["pe"] == pytest.approx(
        (400 * 700 + 200 * 800) / B
    )
    assert wic["dollars_billions"]["pe_both"] == pytest.approx(400 * 700 / B)
    assert wic["dollars_billions"]["pe_only"] == pytest.approx(200 * 800 / B)
    assert wic["dollars_billions"]["cps"] == pytest.approx(700 * 500 / B)
    lunch = out["programs"]["school_lunch"]
    assert lunch["unweighted"]["both"] == 1
    assert lunch["unweighted"]["neither"] == 3
    json.dumps(out)


def test_participation_joins_by_key_not_row_order():
    pp, ov = persons(), transfer_overlay()
    want = participation_diagnostics(pp, ov)
    rng = np.random.default_rng(0)
    for _ in range(3):
        shuffled_ov = ov.iloc[rng.permutation(len(ov))]
        shuffled_pp = pp.iloc[rng.permutation(len(pp))]
        assert participation_diagnostics(pp, shuffled_ov) == want
        assert participation_diagnostics(shuffled_pp, shuffled_ov) == want
    # Extra overlay rows (persons outside pp) are ignored.
    extra = pd.concat(
        [ov, pd.DataFrame([{"PH_SEQ": 9, "P_SEQ": 1, "snap": 5.0}])]
    ).fillna(0)
    assert participation_diagnostics(pp, extra) == want


def test_align_by_key_fails_on_missing_duplicate_or_bad_rows():
    pp, ov = persons(), transfer_overlay()
    out = align_by_key(pp, ov.iloc[::-1], ["snap"])
    np.testing.assert_array_equal(out["snap"], ov["snap"])
    with pytest.raises(ValueError, match="no row for 1 of 8 persons"):
        align_by_key(pp, ov.iloc[1:], ["snap"])
    with pytest.raises(ValueError):
        align_by_key(pp, pd.concat([ov, ov.iloc[:1]]), ["snap"])
    bad = ov.copy()
    bad.loc[2, "snap"] = np.nan
    with pytest.raises(ValueError, match="non-finite"):
        align_by_key(pp, bad, ["snap"])
    with pytest.raises(ValueError, match="lacks columns"):
        align_by_key(pp, ov.drop(columns=["wic"]), ["wic"])


def test_participation_dollars_match_program_totals_for_person_amounts(mod):
    """D6: person amounts take each person's weight, even when they sit on
    a member who is not the unit's head; counts stay by unit."""
    pp, ov = persons(), transfer_overlay()
    # Move unit 201's TANF report from its head (weight 500) to the
    # second member (weight 700).
    pp["PAW_VAL"] = [0, 0, 0, 0, 3_000, 0, 0, 2_000]
    pp["PAW_TYP"] = [0, 0, 0, 0, 1, 0, 0, 3]
    out = participation_diagnostics(pp, ov)
    tanf = out["programs"]["tanf"]
    assert tanf["dollar_levels"] == {"cps": "person", "pe": "spm_unit"}
    assert tanf["weighted"]["both"] == 500  # unit 201, unit weight
    assert tanf["dollars_billions"]["cps"] == pytest.approx(
        (3_000 * 700 + 2_000 * 450) / B
    )
    assert tanf["dollars_billions"]["cps_both"] == pytest.approx(
        3_000 * 700 / B
    )
    assert tanf["dollars_billions"]["cps_only"] == pytest.approx(
        2_000 * 450 / B
    )
    # PolicyEngine US's TANF is a unit amount: the unit weight.
    assert tanf["dollars_billions"]["pe"] == pytest.approx(
        (1_800 * 1_000 + 2_500 * 500) / B
    )

    # The same run's program totals agree with the participation dollars.
    for col in mod.TRANSFER_COLUMNS:
        if col not in ov:
            ov[col] = 0.0
    checks = mod.transfer_checks(pp, ov)
    assert checks["participation"] == out
    assert checks["cps_tanf_replaced_weighted_billions"] == pytest.approx(
        tanf["dollars_billions"]["cps"]
    )
    assert checks["wic_weighted_billions"] == pytest.approx(
        out["programs"]["wic"]["dollars_billions"]["pe"]
    )
    assert checks["pe_tanf_only_weighted_billions"] == pytest.approx(
        tanf["dollars_billions"]["pe"]
    )
    assert checks["snap_weighted_billions"] == pytest.approx(
        out["programs"]["snap"]["dollars_billions"]["pe"]
    )
    assert checks["ssi_weighted_billions"] == pytest.approx(
        out["programs"]["ssi"]["dollars_billions"]["pe"]
    )


# --- unit weights ------------------------------------------------------------


def test_unit_amounts_count_once_per_unit_with_the_unit_weight():
    pp, ov = persons(), transfer_overlay()
    want = overlay_billions(pp, ov, ["snap"])["snap"]
    assert want == pytest.approx((900 * 1_000 + 300 * 800) / B)
    # Where the unit's amount sits among its members does not matter.
    for spread in ([900, 0, 0], [0, 0, 900], [300, 300, 300]):
        moved = ov.copy()
        moved.loc[:2, "snap"] = spread
        assert overlay_billions(pp, moved, ["snap"])["snap"] == want
    # A person column uses each person's own weight.
    assert overlay_billions(pp, ov, person_columns=["wic"])[
        "wic"
    ] == pytest.approx((400 * 700 + 200 * 800) / B)

    rows, without = spm_unit_rows(pp)
    assert without == 0
    # The head's row, in SPM_ID order (unit 301's head is its second row).
    assert rows.tolist() == [0, 3, 5, 7]
    # No head, or two heads: the first member by (PH_SEQ, P_SEQ).
    no_head = pp.assign(SPM_HEAD=0)
    rows, without = spm_unit_rows(no_head.iloc[::-1])
    assert without == 4
    picked = no_head.iloc[::-1].iloc[rows]
    assert picked[["PH_SEQ", "P_SEQ"]].values.tolist() == [
        [1, 1],
        [2, 1],
        [2, 3],
        [3, 1],
    ]
    two = pp.copy()
    two.loc[7, "SPM_HEAD"] = 0
    two.loc[6, "SPM_HEAD"] = 1
    two.loc[2, "SPM_HEAD"] = 1
    rows, without = spm_unit_rows(two)
    assert without == 1
    assert rows.tolist() == [0, 3, 5, 6]


# --- chunks ------------------------------------------------------------------


def test_chunk_diagnostics_add_up_to_the_year():
    pp, ov = persons(), transfer_overlay()
    whole = participation_diagnostics(pp, ov)
    ph = pp["PH_SEQ"].to_numpy()
    parts = []
    for i in range(2):
        mask = household_chunk(ph, i, 2)
        parts.append(participation_diagnostics(pp[mask], ov[mask]))
    summed = sum_chunks(parts, "participation")

    def flat(d, prefix=""):
        out = {}
        for k, v in d.items():
            if isinstance(v, dict):
                out.update(flat(v, f"{prefix}{k}."))
            else:
                out[f"{prefix}{k}"] = v
        return out

    a, b = flat(summed), flat(whole)
    assert a.keys() == b.keys()
    for k in a:
        if isinstance(b[k], str):
            assert a[k] == b[k]
        else:
            assert a[k] == pytest.approx(b[k]), k
    assert sum_chunks([None, None], "participation") is None
    with pytest.raises(ValueError, match="1 of 2 chunks"):
        sum_chunks([parts[0], None], "participation")
    other = json.loads(json.dumps(parts[1]))
    other["join"] = "by row"
    with pytest.raises(ValueError, match="disagree"):
        sum_chunks([parts[0], other], "participation")


# --- disclosures (D9) ----------------------------------------------------------


def test_disclosures_cover_the_d9_list():
    assert set(DISCLOSURES) == {
        "ssi_federal_only",
        "snap_shelter_utilities_only",
        "school_meals_scope",
        "tanf_paw_typ_3",
        "general_assistance",
        "wic_children",
        "designated_roth",
        "retirement_source_totals",
    }
    assert "state supplement" in DISCLOSURES["ssi_federal_only"]
    # PolicyEngine US 11cdb89204b: with no housing or utility inputs, the
    # SNAP utility allowance is the standard one in always-SUA states only,
    # and from August 2025 only with an elderly or disabled member.
    shelter = DISCLOSURES["snap_shelter_utilities_only"]
    assert "rent" in shelter and "utility" in shelter
    assert "deductions.utility.always_standard" in shelter
    assert "heat_and_eat_requires_elderly_disabled" in shelter
    assert "July 4, 2025" in shelter
    assert "zero" in shelter
    assert "counts only the utility allowance" not in shelter
    # D15: the disclosure says what the transfer runs do, not that SNAP
    # can count a grant twice.
    ga = DISCLOSURES["general_assistance"]
    assert "PAW_TYP 2" in ga and "general_assistance" in ga
    assert "sources.unearned_spm_unit" in ga
    assert "to 0 as an input" in ga and "both take-up modes" in ga
    assert "reads 0 in every month" in ga
    assert "tanf" in ga and "snap_reported_unit_cash_assistance" in ga
    # Both modes' runs carry this text, and only reported mode sets TANF
    # receipt: the kept-tanf reason says what each mode does.
    tanf_reason = diag.SNAP_KEPT_TANF_REASON
    assert f"except tanf ({tanf_reason})" in ga
    assert "reported TANF receipt in reported mode" in tanf_reason
    assert "default full take-up in full mode" in tanf_reason
    assert "receipt sets" not in ga
    assert "counts reported other assistance once" in ga
    assert "New York Safety Net Assistance" in ga
    assert "tax runs" in ga
    assert "twice" not in ga and "lower" not in ga
    retirement = DISCLOSURES["retirement_source_totals"]
    assert "DBTN_VAL" in retirement and "DST_VAL1 + DST_VAL2" in retirement
    assert "general_assistance" in DISCLOSURES["tanf_paw_typ_3"]
    assert (
        "gov.usda.school_meals.amount.sbp"
        in (DISCLOSURES["school_meals_scope"])
    )
    assert "PAW_TYP 3" in DISCLOSURES["tanf_paw_typ_3"]
    assert "adult women" in DISCLOSURES["wic_children"]
    assert "designated Roth" in DISCLOSURES["designated_roth"]
    for text in (OVERLAYS.read_text(), diag.__doc__):
        doc = text.split('"""')[1] if text.startswith('"""') else text
        doc = " ".join(doc.split())
        for phrase in (
            "SSI is federal only",
            "no rent or utility amounts",
            "elderly or disabled member",
            "lunch only",
            "PAW_TYP 3",
            "PAW_TYP 2",
            "WIC",
            "designated Roth 401(k)",
            "SNAP counts reported other assistance once",
            "DBTN_VAL",
        ):
            assert phrase in doc, phrase
        assert "counts only the utility allowance" not in doc
        assert "twice" not in doc
    inputs_doc = " ".join(pe_inputs.__doc__.split())
    assert "SNAP counts reported other assistance once" in inputs_doc
    assert "to 0 as an input" in inputs_doc
    assert "DST_VAL1 + DST_VAL2 exactly" in inputs_doc
    assert "twice" not in inputs_doc


def test_web_snap_shelter_text_follows_the_overlays():
    """App.jsx and Wizard.jsx take the SNAP shelter clause from
    peOverlay.js, whose published-set clause states the pinned rule that
    the snap_shelter_utilities_only disclosure states."""
    web = REPO / "web" / "src"
    for path in (web / "App.jsx", web / "components" / "Wizard.jsx"):
        src = path.read_text(encoding="utf-8")
        assert "always-SUA" not in src, path
        assert "counts only the utility allowance" not in src, path
        assert "peSnapShelter(peInfo)" in src, path
    lib = (web / "lib" / "peOverlay.js").read_text(encoding="utf-8")
    published = lib[lib.index("const PUBLISHED_SHELTER") :].split(";")[0]
    legacy = lib[lib.index("const LEGACY_SHELTER") :].split(";")[0]
    shelter = DISCLOSURES["snap_shelter_utilities_only"]
    for phrase in (
        "always grant it",
        "July 4, 2025",
        "elderly or disabled member",
    ):
        assert phrase in published and phrase in shelter, phrase
    assert "always grant it" in legacy and "elderly" not in legacy


def test_web_snap_shelter_uses_disclosed_model_month():
    disclosure = DISCLOSURES["snap_shelter_utilities_only"]
    model_month = re.search(
        r"([A-Z][a-z]+ \d{4}) is the first full model month", disclosure
    )
    assert model_month is not None
    path = REPO / "web" / "src" / "lib" / "peOverlay.js"
    published = re.search(
        r'const PUBLISHED_SHELTER =\s*"([^"]+)"',
        path.read_text(encoding="utf-8"),
    )
    assert published is not None
    assert f"from {model_month[1]}, only to units" in published[1]


def test_transfer_checks_record_participation_and_disclosures(mod):
    pp, ov = persons(), transfer_overlay()
    for col in mod.TRANSFER_COLUMNS:
        if col not in ov:
            ov[col] = 0.0
    ov["cps_other_assistance"] = [0, 0, 0, 0, 1_000, 0, 0, 0]
    ov["tanf"] = ov["pe_tanf_only"] + ov["cps_other_assistance"]
    checks = mod.transfer_checks(pp.iloc[::-1], ov)
    assert checks["participation"] == participation_diagnostics(pp, ov)
    assert checks["disclosures"] == DISCLOSURES
    # Unit amounts once per unit with the unit weight; person amounts with
    # each person's weight; tanf adds the two.
    assert checks["snap_weighted_billions"] == pytest.approx(
        (900 * 1_000 + 300 * 800) / B
    )
    assert checks["tanf_weighted_billions"] == pytest.approx(
        (1_800 * 1_000 + 2_500 * 500 + 1_000 * 700) / B
    )
    assert checks["cps_tanf_replaced_weighted_billions"] == pytest.approx(
        (3_000 * 500 + 2_000 * 450) / B
    )


# --- build_all_artifacts: audit and sensitivity -------------------------------


# Audit amounts are scaled so every total shows at two decimals ($B).
SCALE = 1e6


def audit_frame() -> pd.DataFrame:
    df = persons()
    df["SPM_CAPHOUSESUB"] = df["SPM_ID"].map({202: 2_400}).fillna(0)
    df["SPM_ENGVAL"] = 0.0
    df["SPM_EITC"] = df["SPM_ID"].map({101: 3_000}).fillna(0)
    df["SPM_ACTC"] = 0.0
    df["SS_VAL"] = [0, 0, 0, 0, 0, 0, 12_000, 0]
    money = [
        "SPM_SNAPSUB",
        "SPM_WICVAL",
        "SPM_SCHLUNCH",
        "SPM_CAPHOUSESUB",
        "SPM_EITC",
        "SSI_VAL",
        "PAW_VAL",
        "SS_VAL",
    ]
    df[money] = df[money] * SCALE
    return df


def audit_overlays():
    tr = transfer_overlay()
    tr["housing"] = [0, 0, 0, 0, 0, 2_400, 0, 0]
    tr["liheap"] = 0.0
    tr["broadband"] = 0.0
    tr["cps_other_assistance"] = [0, 0, 0, 0, 1_000, 0, 0, 0]
    tr["tanf"] = tr["pe_tanf_only"] + tr["cps_other_assistance"]
    tx = tr[["PH_SEQ", "P_SEQ"]].copy()
    # Tax unit amounts on a member other than the unit's head.
    tx["eitc"] = [0, 2_000, 0, 0, 0, 0, 0, 0]
    tx["actc"] = [0, 0, 0, 0, 0, 0, 1_000, 0]
    return {
        k: v.assign(**{c: v[c] * SCALE for c in v.columns[2:]})
        for k, v in (("policyengine_transfer", tr), ("policyengine_tax", tx))
    }


def billions(dollars: float) -> float:
    return round(dollars * SCALE / B, 2)


def test_program_dollar_audit_joins_by_key_with_unit_weights(art):
    df, ov = audit_frame(), audit_overlays()
    out = art.program_dollar_audit(df, ov)
    cps, pe = out["cps_reported"], out["pe_statutory"]
    assert list(cps) == list(art.AUDIT_PROGRAMS) == list(pe)
    # PolicyEngine US unit and tax unit payments: once per SPM unit with
    # the head's weight, wherever the payment sits in the unit.
    assert pe["snap"] == billions(900 * 1_000 + 300 * 800)
    assert pe["housing"] == billions(2_400 * 800)
    assert pe["school_lunch"] == billions(650 * 1_000)
    assert pe["eitc"] == billions(2_000 * 1_000)
    # Unit 301's ACTC sits on (3, 1), weight 400; its head weighs 450.
    assert pe["actc"] == billions(1_000 * 450)
    # Person payments use each person's weight; tanf adds TANF (unit) and
    # other assistance (person).
    assert pe["wic"] == billions(400 * 700 + 200 * 800)
    assert pe["ssi"] == billions(8_000 * 1_000 + 4_000 * 400)
    assert pe["tanf"] == billions(1_800 * 1_000 + 2_500 * 500 + 1_000 * 700)
    assert pe["social_security"] == cps["social_security"]
    # CPS unit columns count once per unit with the head's weight.
    assert cps["snap"] == billions(1_200 * 1_000 + 600 * 500)
    assert cps["eitc"] == billions(3_000 * 1_000)
    # CPS tanf is every PAW_VAL, by person.
    assert cps["tanf"] == billions(3_000 * 500 + 1_000 * 700 + 2_000 * 450)
    assert out["weights"]["spm_unit"] == diag.SPM_UNIT_WEIGHT_RULE

    # Shuffled overlay or CPS rows give the same audit.
    rng = np.random.default_rng(1)
    shuffled = {k: v.iloc[rng.permutation(len(v))] for k, v in ov.items()}
    assert art.program_dollar_audit(df, shuffled) == out
    assert art.program_dollar_audit(df.iloc[::-1], shuffled) == out

    # Legacy overlays have no tanf split; tanf is then a unit payment.
    legacy = dict(ov)
    legacy["policyengine_transfer"] = ov["policyengine_transfer"].drop(
        columns=["pe_tanf_only", "cps_other_assistance"]
    )
    old = art.program_dollar_audit(df, legacy)
    assert old["pe_statutory"]["tanf"] == billions(
        1_800 * 1_000 + (2_500 + 1_000) * 500
    )
    assert art.program_dollar_audit(df, {})["pe_statutory"] == {}


def published(ov: dict, ry: int = 2024, listed: bool = True):
    name = f"policyengine_transfer_full_takeup_{ry}.csv.gz"
    files = {name: {"sha256": "f" * 64, "takeup": "full take-up X"}}
    return CachedOverlays(
        ov,
        {
            "status": "published",
            "set_id": "set-1",
            "manifest": {
                "files": files if listed else {},
                "participation": {"p": 1},
                "input_diagnostics": {"i": 2},
                "disclosures": {"d": "x"},
            },
        },
    )


def test_no_preset_or_headline_output_reads_the_full_takeup_overlay(
    art, monkeypatch
):
    calls = []

    def fake_evaluate(df, spec, overlays=None):
        calls.append((spec, overlays))
        return {"all_pct": 12.5, "child_pct": 13.5}

    monkeypatch.setattr(art, "evaluate_measure", fake_evaluate)
    frames = {
        k: pd.DataFrame({"tag": [k]})
        for k in (
            "taxsim",
            "policyengine_tax",
            "policyengine_transfer",
            art.FULL_TAKEUP_KEY,
        )
    }
    ov = published(dict(frames))
    mc = art.model_comparisons_for(pd.DataFrame(), ov)
    assert set(mc) == {
        "spm_taxsim",
        "spm_policyengine_tax",
        "spm_policyengine_transfers",
        "spm_policyengine_all",
    }
    full = frames[art.FULL_TAKEUP_KEY]
    for _, overlays in calls:
        assert all(v is not full for v in overlays.values())

    calls.clear()
    sens = art.full_takeup_sensitivity(pd.DataFrame(), ov, 2024)
    assert [o["transfer"] is full for _, o in calls] == [True]
    assert calls[0][0].transfer_source == "policyengine"
    assert sens == {
        "label": art.FULL_TAKEUP_LABEL,
        "overlay": "policyengine_transfer_full_takeup_2024.csv.gz",
        "sha256": "f" * 64,
        "transfer_takeup": "full take-up X",
        "all_pct": 12.5,
        "child_pct": 13.5,
    }
    assert "not a headline" in sens["label"]
    # Only a published manifest that lists the overlay gives one.
    legacy = CachedOverlays(dict(frames), {"status": "legacy"})
    assert art.full_takeup_sensitivity(pd.DataFrame(), legacy, 2024) is None
    unlisted = published(dict(frames), listed=False)
    assert art.full_takeup_sensitivity(pd.DataFrame(), unlisted, 2024) is None
    absent = published({k: v for k, v in frames.items() if "full" not in k})
    assert art.full_takeup_sensitivity(pd.DataFrame(), absent, 2024) is None

    # The diagnostics come from the published manifest.
    assert art.policyengine_diagnostics({2024: ov}) == {
        "set_id": "set-1",
        "participation": {"p": 1},
        "input_diagnostics": {"i": 2},
        "disclosures": {"d": "x"},
    }
    assert art.policyengine_diagnostics({2024: legacy}) is None


def test_the_sensitivity_lives_only_under_sensitivities():
    """build_artifacts files the sensitivity under ``sensitivities`` only;
    no preset, the web bundle, the engine's cached loads or the web app
    read the full take-up overlay."""
    text = ARTIFACTS.read_text(encoding="utf-8")
    body = text[text.index("def build_artifacts(") :]
    assert "FULL_TAKEUP_KEY" not in body
    assert "full_takeup" not in body.replace("full_takeup_sensitivity(", "")
    assert body.count("FULL_TAKEUP_SENSITIVITY") == 1
    assert "sensitivities[str(ry)] = {FULL_TAKEUP_SENSITIVITY" in body
    from povcalc import PRESETS

    # Presets use CPS transfers; none reads a PolicyEngine US overlay.
    for name, spec in PRESETS.items():
        assert spec.transfer_source != "policyengine", name
    engine = (REPO / "povcalc" / "engine.py").read_text(encoding="utf-8")
    resolve = engine[engine.index("def _resolve_tax_vectors(") :]
    resolve = resolve[: resolve.index("def compute_resources(")]
    assert "full_takeup" not in resolve
    export = (REPO / "povcalc" / "export.py").read_text(encoding="utf-8")
    assert "full_takeup" not in export
    web = REPO / "web" / "src"
    for path in [*web.glob("*.jsx"), *web.glob("*/*.js*")]:
        src = path.read_text(encoding="utf-8")
        assert "full_takeup" not in src, path
        assert "sensitivities" not in src, path
