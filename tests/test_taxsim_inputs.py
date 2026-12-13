import hashlib
import json
from datetime import UTC, datetime
from zipfile import ZipFile

import pandas as pd
import pytest

from scripts import build_taxsim_overlays as ts

TAXABLE = """pwages swages psemp ssemp dividends intrec ltcg pensions
gssi pui sui otherprop nonprop""".split()


def people():
    columns = [*ts.TAXSIM_PERSON_COLS, "CAP_VAL", "INT_VAL", "GESTFIPS"]
    p = pd.DataFrame(0, index=range(8), columns=columns)
    p["PH_SEQ"] = p["TAX_ID"] = [2, 2, 2, 1, 1, 3, 3, 4]
    p["P_SEQ"] = [1, 2, 3, 1, 2, 1, 2, 1]
    p["DEP_STAT"] = [0, 0, 1, 0, 0, 0, 1, 0]
    p["FILESTAT"] = [1, 1, 0, 1, 1, 4, 0, 4]
    return p


@pytest.mark.parametrize(
    "column,field",
    [
        ("WSAL_VAL", "pwages"),
        ("SEMP_VAL", "psemp"),
        ("FRSE_VAL", "psemp"),
        ("DIV_VAL", "dividends"),
        ("TRDINT_VAL", "intrec"),
        ("INT_VAL", None),
        ("CAP_VAL", "ltcg"),
        *[(f"{x}_VAL", "pensions") for x in ("PNSN", "ANN", "DBTN")],
        ("SS_VAL", "gssi"),
        ("UC_VAL", "pui"),
        ("RNT_VAL", "otherprop"),
        ("OI_VAL", "nonprop"),
        ("DSAB_VAL", "nonprop"),
        *[(f"{x}_VAL", "transfers") for x in "ED FIN SRVS VET WC".split()],
    ],
)
def test_income_reaches_only_its_field(column, field):
    p = people()
    expected = ts.build_taxsim_inputs(p, 2025)
    p[column] = [11, 7, 500, 15, 9, 4, 700, 2]
    if field:
        spouse = {"pwages": "swages", "psemp": "ssemp", "pui": "sui"}
        expected.loc[[0, 3, 5, 7], field] = [11, 15, 4, 2]
        expected.loc[[0, 3], spouse.get(field, field)] += [7, 9]
    pd.testing.assert_frame_equal(ts.build_taxsim_inputs(p, 2025), expected)


def test_workers_compensation_and_negative_rent():
    p = people()
    expected = ts.build_taxsim_inputs(p, 2025)
    cols = ["DSAB_VAL", "DIS_SC1", "DIS_VAL1", "DIS_SC2", "DIS_VAL2"]
    p.loc[0, cols] = [40, 1, 10, 2, 30]
    p.loc[1, cols] = [80, 2, 20, 1, 60]
    p.loc[2, cols] = [90, 1, 90, 0, 0]
    p.loc[0, ["RNT_VAL", "WC_VAL", "OI_VAL"]] = [-20, 3, 5]
    p.loc[3, ["OI_VAL", "DSAB_VAL", "ED_VAL"]] = -1
    expected.loc[0, ["otherprop", "nonprop", "transfers"]] = [-20, 55, 73]
    pd.testing.assert_frame_equal(ts.build_taxsim_inputs(p, 2025), expected)


def dependent_ages(p):
    out = ts.build_taxsim_inputs(p, 2025)
    ages = out[[f"age{i}" for i in range(1, 11)]].to_numpy().tolist()
    return out.depx.tolist(), [[a for a in row if a] for row in ages]


def test_dependents_go_in_by_age():
    p = people()
    p["TAX_ID"], p["DEP_STAT"] = [1] + [2] * 7, [0, 0] + [1] * 6
    p["A_AGE"] = [40, 40, 23, 0, 17, 20, 24, 5]
    p["A_HSCOL"], p["A_FTPT"] = 2, 1
    assert dependent_ages(p) == ([0, 6], [[], [1, 5, 17, 18, 18, 24]])
    for column in ("A_HSCOL", "A_FTPT"):  # high school, part time
        other = p.assign(**{column: 3 - p[column]})
        assert dependent_ages(other)[1][1] == [1, 5, 17, 20, 23, 24]


def test_a_large_family_sends_its_ten_youngest():
    p = pd.concat([people().iloc[[0]]] * 13, ignore_index=True)
    p["P_SEQ"], p["DEP_STAT"] = range(1, 14), [0] + [1] * 12
    p["A_AGE"] = [50, *range(12, 0, -1)]
    assert dependent_ages(p) == ([12], [list(range(1, 11))])


def test_childcare_costs_count_once():
    """Two tax units share one SPM unit's costs by their young children."""
    p = people()
    p["SPM_ID"], p["SPM_CHILDCAREXPNS"] = [7] * 5 + [8] * 3, 900
    p["A_AGE"], p["DEP_STAT"] = [40, 5, 3, 40, 9, 40, 15, 40], 0
    p.loc[[1, 2, 4, 6], "DEP_STAT"] = 1
    p["FILESTAT"] = 4
    out = ts.build_taxsim_inputs(p, 2025)
    assert out.childcare.to_dict() == {3: 300, 0: 600, 5: 0, 7: 0}


def test_refundable_credits_by_year(monkeypatch):
    """The childcare credit counts as a refundable credit only in 2021, and
    tax before credits less the credits equals net tax."""
    net, eitc, actc, childcare = [300, -900, 0, 50], 100, 200, 500
    monkeypatch.setattr(ts, "_load_tax_inputs", lambda year: people())
    monkeypatch.setattr(
        ts,
        "_run_taxsim",
        lambda frame, binary: pd.DataFrame({"fiitax": net}).assign(
            siitax=0, tfica=0, v25=eitc, actc=actc, v24=childcare
        ),
    )
    for year, credit in ((2020, [0, 600, 0, 0]), (2021, [500, 600, 500, 500])):
        out = ts.build_taxsim_year(year).iloc[[3, 0, 5, 7]]
        assert out.other_credits.tolist() == credit
        credits = out[["eitc", "actc", "other_credits"]].sum(axis=1)
        assert (out.fedtax_bc - credits).tolist() == net
        assert (out.fedtax_bc >= 0).all()


def test_results_must_match_the_people_sent(tmp_path):
    program = tmp_path / "taxsim"
    frame = pd.DataFrame({"taxsimid": [1, 2, 3], "year": 2025})
    for order, ok in (("cat", True), ("sort -r", False), ("head -3", False)):
        program.write_text(f"#!/bin/sh\n{order}\n")
        program.chmod(0o755)
        if ok:
            assert ts._run_taxsim(frame, program).equals(frame)
        else:
            with pytest.raises(RuntimeError, match="out of order"):
                ts._run_taxsim(frame, program)


@pytest.mark.parametrize("field", [*TAXABLE, "transfers"])
def test_guard_rejects_wrong_agi(monkeypatch, field):
    def broken(frame, binary):
        sign = 1 if field == "transfers" else -1
        return {"v10": frame[TAXABLE].sum(axis=1) + sign * frame[field]}

    monkeypatch.setattr(ts, "_run_taxsim", broken)
    with pytest.raises(RuntimeError, match=f"2025.*{field}"):
        ts._check_taxsim(2025, ts.DEFAULT_TAXSIM_BIN)


def test_build_record_and_stable_hashes(tmp_path, monkeypatch):
    archive = tmp_path / "people.zip"
    with ZipFile(archive, "w") as z:
        z.writestr("pppub26.csv", people().to_csv(index=False))
        z.writestr("hhpub26.csv", "H_SEQ,GESTFIPS\n1,5\n2,5\n3,5\n4,5\n")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    meta = {"zip_name": archive.name, "sha256": digest}
    monkeypatch.setitem(ts.ASEC_RELEASES, 2025, dict(meta, survey_year=2026))
    monkeypatch.setenv("POVCALC_CPS_CACHE", str(tmp_path))
    monkeypatch.setattr(ts, "DEFAULT_TAXSIM_BIN", tmp_path / "build/taxsim")
    dirty = ""
    batches = []

    def git(repo, command, *args):
        if command == "status":
            assert args[-1] == "src/"
            return dirty
        return "abc" if repo == tmp_path else "def"

    def run(frame, binary):
        batches.append(len(frame))
        agi = frame[TAXABLE].sum(axis=1)
        return pd.DataFrame({"v10": agi, "fiitax": frame.taxsimid}).assign(
            siitax=0, tfica=0, v25=0, actc=0
        )

    monkeypatch.setattr(ts, "_git", git)
    monkeypatch.setattr(ts, "_run_taxsim", run)
    out = tmp_path / "out"
    args = ["--out", str(out), "--years", "2025"]
    ts.main(args)
    assert batches == [14, 14, 4]
    overlay = out / "taxsim_2025.csv.gz"
    assert pd.read_csv(overlay).fedtax_bc.tolist() == [2, 0, 0, 1, 0, 3, 0, 4]
    data = overlay.read_bytes()
    assert data[4:8] == bytes(4)
    build = json.loads((out / "taxsim_build.json").read_text())
    assert datetime.fromisoformat(build.pop("built_at")).tzinfo == UTC
    assert build == {
        "generated_by": "scripts/build_taxsim_overlays.py",
        "taxsim_repo": "PolicyEngine/taxsim",
        "taxsim_commit": "abc",
        "povcalc_commit": "def",
        "inputs": {"2025": meta},
        "overlays": {overlay.name: hashlib.sha256(data).hexdigest()},
    }
    ts.main(args)
    assert overlay.read_bytes() == data
    dirty = " M src/taxsim.for"
    with pytest.raises(RuntimeError, match="Uncommitted"):
        ts.main(args)
