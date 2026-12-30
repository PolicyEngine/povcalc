import hashlib
import json
from datetime import UTC, datetime
from zipfile import ZipFile

import pandas as pd
import pytest

from scripts import build_taxsim_overlays as ts

FIELDS = """pwages swages psemp ssemp dividends intrec ltcg pensions
gssi pui sui otherprop nonprop""".split()


def people():
    """Two couples, one with a child; a parent and child; a single person."""
    columns = [*ts.TAXSIM_PERSON_COLS, *ts.OPTIONAL_COLS, "GESTFIPS"]
    columns += ["INT_VAL", "ED_VAL", "FIN_VAL", "VET_VAL", "WC_VAL"]
    p = pd.DataFrame(0, index=range(8), columns=columns)
    p["PH_SEQ"] = p["TAX_ID"] = [2, 2, 2, 1, 1, 3, 3, 4]
    p["P_SEQ"] = [1, 2, 3, 1, 2, 1, 2, 1]
    p["DEP_STAT"] = [0, 0, 1, 0, 0, 0, 1, 0]
    return p


def sent(p, year=2025):
    """Return TAXSIM's rows by filer, with the columns a test may change."""
    out = ts.build_taxsim_inputs(p, year)
    assert out.taxsimid.tolist() == list(range(1, len(out) + 1))
    return out.drop(columns="taxsimid")


SOURCES = {
    "PEN": {"pensions": [1, 2, 3, 4, 5, 6, 8], "gssi": [7]},
    "DST": {"pensions": [1, 2, 4, 5, 6, 7], None: [3]},
    "SUR": {
        "pensions": [1, 2, 3, 4, 9, 10],
        "otherprop": [8],
        "gssi": [5],
        None: [6, 7],
    },
    "DIS": {
        "pwages": [2, 3, 5],
        "pensions": [4, 9, 10],
        "gssi": [6],
        None: [1, 7, 8],
    },
}


@pytest.mark.parametrize(
    "columns,field",
    [
        ("WSAL_VAL", "pwages"),
        ("SEMP_VAL", "psemp"),
        ("FRSE_VAL", "psemp"),
        ("UC_VAL", "pui"),
        ("DIV_VAL", "dividends"),
        ("TRDINT_VAL", "intrec"),
        ("CAP_VAL", "ltcg"),
        ("ANN_VAL", "pensions"),
        ("SS_VAL", "gssi"),
        ("RNT_VAL", "otherprop"),
        *[
            (f"{x}_VAL", None)
            for x in ("INT", "ED", "FIN", "VET", "WC", "SSI")
        ],
        *[
            (
                ("OI_VAL", "OI_OFF", code),
                {7: "otherprop", 8: "otherprop", 12: "pwages"}.get(
                    code, "pensions" if code == 20 else None
                ),
            )
            for code in range(1, 21)
        ],
        *[
            ((f"{kind}_VAL{i}", f"{kind}_SC{i}", code), field)
            for kind, fields in SOURCES.items()
            for field, codes in fields.items()
            for code in codes
            for i in (1, 2)
        ],
    ],
)
def test_each_source_reaches_only_its_field(columns, field):
    p = people()
    expected = sent(p)
    if isinstance(columns, tuple):
        columns, source, code = columns
        p[source] = code
    p[columns] = [11, 7, 0, 15, 9, 4, 0, 2]
    if columns.startswith("SUR_VAL"):
        p["SRVS_VAL"] = p[columns]
    if field:
        spouse = {"pwages": "swages", "psemp": "ssemp", "pui": "sui"}
        expected.loc[[0, 3, 5, 7], field] = [11, 15, 4, 2]
        expected.loc[[0, 3], spouse.get(field, field)] += [7, 9]
    pd.testing.assert_frame_equal(sent(p), expected)


def test_unlisted_survivor_income():
    p = people()
    cols = ["SUR_SC1", "SUR_VAL1", "SUR_SC2", "SUR_VAL2", "SRVS_VAL"]
    p.loc[[0, 1, 2, 3, 5, 7], cols] = [
        [5, 1100, 8, 200, 1600],  # railroad and estate
        [6, 100, 0, 0, 150],  # spouse's untaxed source
        [0, 0, 0, 0, 400],  # dependent's own return
        [1, 1100, 1, 200, 1600],
        [1, 1100, 8, 200, 1300],
        [1, 1100, 8, 200, 1200],
    ]
    out = sent(p)
    assert out.loc[[0, 2, 3, 5, 7], "pensions"].tolist() == [
        350,
        400,
        1600,
        1100,
        1100,
    ]
    assert (out.loc[0, "gssi"], out.loc[0, "otherprop"]) == (1100, 200)


def test_employer_disability_pay_is_earned_until_62():
    p = people()
    p["DIS_SC1"], p["DIS_VAL1"], p["A_AGE"] = 2, 50, [62, 61] + [61] * 6
    out = sent(p).loc[0]
    assert (out.pensions, out.swages, out.nonprop) == (50, 50, 0)
    payroll = ts.build_taxsim_inputs(p, 2021, payroll=True).loc[0]
    assert (payroll.pensions, payroll.swages, payroll.nonprop) == (50, 0, 50)


@pytest.mark.parametrize("year, credit", [(2021, 3618), (2025, 4080)])
def test_disability_credit_and_payroll(monkeypatch, year, credit):
    p = people().iloc[[5, 6]].reset_index(drop=True)
    p["A_AGE"] = [40, 8]
    p.loc[0, ["DIS_SC1", "DIS_VAL1"]] = [2, 12000]
    income = ts.build_taxsim_inputs(p, year).loc[0]
    payroll = ts.build_taxsim_inputs(p, year, payroll=True).loc[0]
    assert (income.pwages, income.nonprop, payroll.pwages) == (12000, 0, 0)
    if not ts.DEFAULT_TAXSIM_BIN.exists():
        pytest.skip("TAXSIM not cached")
    monkeypatch.setattr(ts, "_load_tax_inputs", lambda y: p)
    tax = ts.build_taxsim_year(year)
    assert tax.eitc.sum() == credit
    assert tax.fica.sum() == 0


def test_dependent_strike_pay():
    p = people()
    p.loc[2, ["OI_OFF", "OI_VAL"]] = [12, 700]
    assert ts.build_taxsim_inputs(p, 2024).loc[2, "pwages"] == 700
    assert ts.build_taxsim_inputs(p, 2024, payroll=True).loc[2, "pwages"] == 0


@pytest.mark.parametrize(
    "reasons,kept",
    [((7, 0), False), ((0, 7), False), ((7, 1), True), ((1, 0), True)],
)
def test_benefits_paid_for_children_are_not_the_parents(reasons, kept):
    p = people()
    p.loc[5, ["SS_VAL", "RESNSS1", "RESNSS2"]] = [900, *reasons]
    assert sent(p).gssi[5] == 900 * kept


def test_dependents_with_income_file_their_own_returns():
    p = people()
    before = sent(p)
    p["A_AGE"] = 17
    p.loc[2, ["WSAL_VAL", "TRDINT_VAL"]] = [300, 70]
    p.loc[6, "SS_VAL"] = 40
    p["GESTFIPS"] = 6
    out = sent(p)
    assert out.index.tolist() == [*before.index, 2, 6]
    assert (out.loc[before.index, FIELDS] == 0).all(axis=None)
    assert (out.state[before.index] == 5).all()
    blank = {**dict.fromkeys(out, 0), "year": 2025, "mstat": 8, "idtl": 2}
    blank["page"] = 17
    assert out.loc[2].to_dict() == {**blank, "pwages": 300, "intrec": 70}
    assert out.loc[6].to_dict() == {**blank, "gssi": 40}


def test_only_units_with_a_nondependent_get_a_return():
    p = people()
    p["TAX_ID"] = [2, 2, 2, 1, 1, 3, 9, 4]
    out = sent(p)
    assert out.mstat.to_dict() == {3: 2, 0: 2, 5: 1, 7: 1}
    assert out.depx.to_dict() == {3: 0, 0: 1, 5: 0, 7: 0}
    with pytest.raises(ValueError, match="more than two"):
        sent(p.assign(TAX_ID=[1, 1, 1, 2, 2, 3, 3, 4], DEP_STAT=0))


def dependent_ages(p):
    out = sent(p)
    ages = out[[f"age{i}" for i in range(1, 11)]].to_numpy().tolist()
    return out.depx.tolist(), [[a for a in row if a] for row in ages]


def test_dependents_go_in_by_age():
    p = people()
    p["TAX_ID"], p["DEP_STAT"] = [1] + [2] * 7, [0, 0] + [1] * 6
    p["A_AGE"] = [40, 40, 23, 0, 17, 19, 24, 5]
    assert dependent_ages(p) == ([0, 6], [[], [1, 5, 17, 19, 23, 24]])
    p["A_HSCOL"], p["A_FTPT"] = 2, 1
    assert dependent_ages(p)[1][1] == [1, 5, 17, 18, 18, 24]
    p["RSNNOTW"] = 1
    assert dependent_ages(p)[1][1] == [1, 5, 17, 18, 18, 18]
    p["A_FTPT"] = 2  # part-time student
    assert dependent_ages(p)[1][1] == [1, 5, 17, 18, 19, 23]


def test_disability_evidence_for_adult_dependents():
    p = people().iloc[:7].copy()
    p["PH_SEQ"] = p["TAX_ID"] = 1
    p["P_SEQ"] = range(1, 8)
    p["DEP_STAT"] = [0] + [1] * 6
    p["A_AGE"] = [60, 30, 30, 30, 30, 67, 21]
    p.loc[1, ["SSI_VAL", "RESNSSI1"]] = [500, 1]
    p.loc[2, ["SS_VAL", "RESNSS2"]] = [500, 2]
    p.loc[3, "RSNNOTW"] = 1
    p.loc[4, "WSAL_VAL"] = 20000
    p.loc[5, ["SSI_VAL", "RESNSSI1", "RSNNOTW"]] = [500, 5, 2]
    p.loc[6, ["A_HSCOL", "A_FTPT"]] = [2, 1]
    out = ts.build_taxsim_inputs(p, 2024).loc[0]
    assert out.depx == 6
    assert [out[f"age{i}"] for i in range(1, 7)] == [18, 18, 18, 18, 30, 67]
    with pytest.raises(ValueError, match="RSNNOTW"):
        ts.build_taxsim_inputs(p.drop(columns="RSNNOTW"), 2024)


def test_a_large_family_sends_its_ten_youngest():
    p = pd.concat([people().iloc[[0]]] * 13, ignore_index=True)
    p["P_SEQ"], p["DEP_STAT"] = range(1, 14), [0] + [1] * 12
    p["A_AGE"] = [50, *range(12, 0, -1)]
    assert dependent_ages(p) == ([12], [list(range(1, 11))])


def test_college_students_filing_for_themselves_in_2021():
    p = people()
    p["A_AGE"] = [23, 20, 5, 19, 24, 23, 5, 0]
    p["A_HSCOL"], p["A_FTPT"] = 2, 1
    # Person 5 studies part time in one case and is in high school in another.
    for level, load in ((2, 2), (1, 1)):
        p.loc[5, ["A_HSCOL", "A_FTPT"]] = level, load
        out = sent(p, 2020)
        assert out.page.to_dict() == {3: 19, 0: 23, 5: 23, 7: 1}
        assert out.sage.to_dict() == {3: 24, 0: 20, 5: 0, 7: 0}
        out = sent(p, 2021)
        assert out.page.to_dict() == {3: 18, 0: 18, 5: 23, 7: 1}
        assert out.sage.to_dict() == {3: 24, 0: 18, 5: 0, 7: 0}


def test_childcare_costs_count_once():
    """Two tax units share one SPM unit's costs by their children under 13."""
    p = people()
    p["SPM_ID"] = [7] * 5 + [8] * 3
    p["SPM_CHILDCAREXPNS"] = [901] * 5 + [600] * 3
    p["A_AGE"] = [40, 12, 9, 40, 5, 40, 13, 40]
    p["DEP_STAT"] = [0, 1, 1, 0, 1, 0, 1, 0]
    expected = {3: 901 / 3, 0: 901 * 2 / 3, 5: 0, 7: 0}
    assert sent(p).childcare.to_dict() == pytest.approx(expected)


def run_year(monkeypatch, year, p, **results):
    """Build a year's overlay from made-up TAXSIM results, one per return."""
    defaults = dict.fromkeys(
        "fiitax siitax tfica v24 v25 actc cares".split(), 0
    )
    monkeypatch.setattr(ts, "_load_tax_inputs", lambda year: p)
    monkeypatch.setattr(
        ts,
        "_run_taxsim",
        lambda frame, binary: pd.DataFrame(
            {**defaults, **results}, index=range(len(frame))
        ),
    )
    return ts.build_taxsim_year(year)


def net(overlay):
    credits = overlay[["eitc", "actc", "other_credits"]].sum(axis=1)
    return (overlay.fedtax_bc - credits).round(2)


def test_refundable_credits_by_year(monkeypatch):
    """The childcare credit counts as a refundable credit only in 2021, and
    tax before credits less the credits equals net tax."""
    taxes = [300, -900, 0, 50]
    for year, credit in (
        (2019, [30, 600, 30, 30]),
        (2021, [530, 600, 530, 530]),
    ):
        everyone = run_year(
            monkeypatch,
            year,
            people(),
            fiitax=taxes,
            siitax=7,
            tfica=9,
            v25=100,
            actc=200,
            cares=30,
            v24=500,
        )
        out = everyone.iloc[[3, 0, 5, 7]]
        assert out.other_credits.tolist() == credit
        constant = out[["eitc", "actc", "sttax", "fica"]].drop_duplicates()
        assert constant.to_numpy().tolist() == [[100, 200, 7, 9]]
        assert net(out).tolist() == taxes
        assert (out.fedtax_bc >= 0).all()
        rest = everyone.drop(out.index).drop(columns=["PH_SEQ", "P_SEQ"])
        assert (rest == 0).all(axis=None)


def test_2020_payments_reach_children_under_17(monkeypatch):
    """Like TAXSIM, the stand-in pays $1,100 a child only up to age 12. It
    also cuts other federal tax by $9 and state tax by $8 for them, which must
    not carry over."""
    p = people()
    p["TAX_ID"], p["DEP_STAT"] = [1, 2, 2, 2, 2, 2, 2, 3], [0, 0, *[1] * 5, 0]
    p["A_AGE"] = [40, 40, 12, 13, 16, 17, 0, 40]

    def run(frame, binary):
        ages = frame.filter(regex=r"^age\d")
        young = ((ages > 0) & (ages <= 12)).sum(axis=1)
        out = {"cares": 1_800 + 1_100 * young}
        out["fiitax"] = 5_000 - 9 * young - out["cares"]
        out["siitax"] = 100 - 8 * young
        return pd.DataFrame(out).assign(v25=0, actc=0, tfica=0, v24=0)

    monkeypatch.setattr(ts, "_load_tax_inputs", lambda year: p)
    monkeypatch.setattr(ts, "_run_taxsim", run)
    for year, children in ((2020, 4), (2021, 2)):
        out = ts.build_taxsim_year(year)
        payment = 1_800 + 1_100 * children
        assert out.other_credits.tolist() == [1800, payment, *[0] * 5, 1800]
        assert net(out)[1] == 5_000 - 9 * 2 - payment
        assert out.sttax[1] == 100 - 8 * 2


def test_state_rebates_use_only_the_state_difference(monkeypatch):
    p = people()
    p.loc[3, "GESTFIPS"] = 41

    def run(frame, binary):
        zero = dict.fromkeys("tfica v24 v25 actc cares".split(), 0)
        off = "opt1" in frame
        if off:
            assert (frame.opt1 == 27).all() and (frame.opt1v == 2).all()
        return pd.DataFrame(
            dict(**zero, fiitax=99 if off else 0, siitax=20 if off else -580),
            index=frame.index,
        )

    monkeypatch.setattr(ts, "_load_tax_inputs", lambda year: p)
    monkeypatch.setattr(ts, "_run_taxsim", run)
    out = ts.build_taxsim_year(2021)
    assert out.loc[0, "state_rebates_paid"] == 600
    assert out.loc[3, "state_rebates_paid"] == 0
    assert out.loc[0, "sttax"] == -580
    assert not out.fedtax_bc.any()


def test_2022_state_rebates_are_censuss(monkeypatch):
    """Census records a rebate on each person who files, and -1 for none."""
    p = people()
    p.loc[7, "GESTFIPS"] = 41
    p["STTAXREB"] = [0, 500, 60, -1, -1, 0, 0, 600]
    options = []

    def run(frame, binary):
        options.append(frame.filter(regex="^opt").drop_duplicates().to_dict())
        zero = dict.fromkeys("fiitax tfica v24 v25 actc cares".split(), 0)
        return pd.DataFrame({"siitax": [-90, 20, 20, 20], **zero})

    monkeypatch.setattr(ts, "_load_tax_inputs", lambda year: p)
    monkeypatch.setattr(ts, "_run_taxsim", run)
    out = ts.build_taxsim_year(2021)
    assert out.sttax.tolist() == [20, 0, 0, -90, 0, 20, 0, 20]
    out = ts.build_taxsim_year(2022)
    assert out.sttax.tolist() == [20, -500, -60, -90, 0, 20, 0, -580]
    assert out.state_rebates_paid.tolist() == [0, 500, 60, 0, 0, 0, 0, 600]
    assert options == [{}] + [{"opt1": {3: 27}, "opt1v": {3: 2}}] * 2


def test_results_must_match_the_returns_sent(tmp_path):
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


@pytest.mark.parametrize("field", FIELDS)
def test_guard_rejects_an_ignored_field(monkeypatch, field):
    def ignores_field(frame, binary):
        return {"v10": frame[FIELDS].sum(axis=1) - frame[field]}

    monkeypatch.setattr(ts, "_run_taxsim", ignores_field)
    with pytest.raises(RuntimeError, match=f"2025.*{field}"):
        ts._check_taxsim(2025, ts.DEFAULT_TAXSIM_BIN)


def test_guard_rejects_an_id_read_as_income(monkeypatch):
    def reads_id(frame, binary):
        sent = [*FIELDS, "taxsimid"]
        return {"v10": frame[sent].sum(axis=1) - frame["otherprop"]}

    monkeypatch.setattr(ts, "_run_taxsim", reads_id)
    with pytest.raises(RuntimeError, match="otherprop"):
        ts._check_taxsim(2025, ts.DEFAULT_TAXSIM_BIN)


def test_guard_rejects_one_answer_for_every_return(monkeypatch):
    def repeats(frame, binary):
        total = frame[FIELDS].to_numpy().sum()
        return pd.DataFrame({"v10": total}, index=frame.index)

    monkeypatch.setattr(ts, "_run_taxsim", repeats)
    with pytest.raises(RuntimeError, match="pwages"):
        ts._check_taxsim(2025, ts.DEFAULT_TAXSIM_BIN)


def test_build_record_and_stable_hashes(tmp_path, monkeypatch):
    archive = tmp_path / "people.zip"
    survey = people().drop(columns=["GESTFIPS", *ts.OPTIONAL_COLS])
    with ZipFile(archive, "w") as z:
        z.writestr("pppub26.csv", survey.to_csv(index=False))
        z.writestr("hhpub26.csv", "H_SEQ,GESTFIPS\n1,5\n2,5\n3,5\n4,5\n")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    meta = {"zip_name": archive.name, "sha256": digest}
    monkeypatch.setitem(ts.ASEC_RELEASES, 2025, dict(meta, survey_year=2026))
    monkeypatch.setenv("POVCALC_CPS_CACHE", str(tmp_path))
    program = tmp_path / "build/taxsim"
    program.parent.mkdir()
    program.write_bytes(b"program")
    monkeypatch.setattr(ts, "DEFAULT_TAXSIM_BIN", program)
    dirty = ""
    batches = []

    def git(repo, command, *args):
        if command == "status":
            assert args[-1] == "src/"
            return dirty
        return "abc" if repo == tmp_path else "def"

    def run(frame, binary):
        batches.append(len(frame))
        agi = frame[FIELDS].sum(axis=1)
        return pd.DataFrame({"v10": agi, "fiitax": frame.taxsimid}).assign(
            siitax=0, tfica=0, v25=0, actc=0, cares=0
        )

    monkeypatch.setattr(ts, "_git", git)
    monkeypatch.setattr(ts, "_run_taxsim", run)
    out = tmp_path / "out"
    args = ["--out", str(out), "--years", "2025"]
    ts.main(args)
    assert batches == [14, 4, 4]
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
        "taxsim_sha256": hashlib.sha256(b"program").hexdigest(),
        "povcalc_commit": "def",
        "inputs": {"2025": meta},
        "overlays": {overlay.name: hashlib.sha256(data).hexdigest()},
    }
    ts.main(args)
    assert overlay.read_bytes() == data
    dirty = " M src/taxsim.for"
    with pytest.raises(RuntimeError, match="Uncommitted"):
        ts.main(args)
