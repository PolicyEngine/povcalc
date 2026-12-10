"""BLS's posted FCSUti index comes from the committed BLS table, not by hand."""

import hashlib
import importlib.util
import json
import re
from pathlib import Path

import pytest

from povcalc import REFERENCE_YEARS, inflation_factor, load_inflation_indices

REPO = Path(__file__).resolve().parents[1]
INDICES = REPO / "povcalc" / "data" / "inflation_indices.json"


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_bls_fcsuti_index",
        REPO / "scripts" / "build_bls_fcsuti_index.py",
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_snapshot_matches_its_pin():
    builder = _builder()
    data = builder.SNAPSHOT.read_bytes()
    assert hashlib.sha256(data).hexdigest() == builder.SNAPSHOT_SHA256


def test_committed_file_matches_a_rebuild():
    builder = _builder()
    committed = INDICES.read_text(encoding="utf-8")
    fresh = builder.render(builder.read_snapshot(), json.loads(committed))
    assert fresh == committed


def test_entry_is_the_posted_fcsuti_column():
    builder = _builder()
    base_year, columns = builder.parse_table(builder.read_snapshot())
    assert base_year == 2013
    entry = load_inflation_indices()[builder.KEY]
    assert entry["values"] == columns["FCSUti"]
    assert entry["values"] != columns["CPI-U"]
    assert entry["retrieved"] == builder.RETRIEVED
    assert builder.URL in entry["source"]
    assert "BLS" in entry["label"]
    raw = json.loads(INDICES.read_text(encoding="utf-8"))
    assert raw["count"] == len(raw["indices"])


def test_entry_covers_every_reference_year_and_anchor():
    for year in REFERENCE_YEARS:
        assert inflation_factor("bls_fcsuti", 2019, year) > 0
        assert inflation_factor("bls_fcsuti", 2021, year) > 0


def test_composite_stays_beside_the_bls_series():
    indices = load_inflation_indices()
    assert "fcsuti_cpi" in indices
    assert indices["fcsuti_cpi"]["label"] != indices["bls_fcsuti"]["label"]


@pytest.mark.parametrize(
    "old, new",
    [
        (b"(2013=100)", b"(2013)"),
        (b"<p>Annual Average</p>", b"<p>Year</p>"),
        (b">146.712<", b">146.7x<"),
        # The caption's year span must match the rows.
        (b"2002&ndash;2025", b"2002&ndash;2026"),
        # A scale break or a dropped digit.
        (b">146.712<", b">1.467<"),
        # A year cell with a marker is not skipped.
        (b"<p>2025</p>", b"<p>2025*</p>"),
    ],
)
def test_parser_rejects_a_changed_table(old, new):
    builder = _builder()
    table = builder.read_snapshot()
    assert table.count(old) == 1
    with pytest.raises(SystemExit):
        builder.parse_table(table.replace(old, new))


def test_parser_rejects_a_duplicated_year_row():
    builder = _builder()
    table = builder.read_snapshot()
    row = re.search(
        rb"<tr[^>]*>\s*<th[^>]*>\s*<p>2024</p>.*?</tr>", table, re.S
    )
    assert row is not None
    with pytest.raises(SystemExit, match="duplicate year row"):
        builder.parse_table(table.replace(row.group(0), row.group(0) * 2))


def test_parser_rejects_an_empty_table():
    builder = _builder()
    with pytest.raises(SystemExit, match="no rows"):
        builder.parse_table(
            b"<table><caption>FCSUti: 2002&ndash;2025 (2013=100)</caption>"
            b"</table>"
        )


def _cpi_u_case(builder):
    base_year, columns = builder.parse_table(builder.read_snapshot())
    cpi_u = dict(load_inflation_indices()["cpi_u"]["values"])
    return base_year, dict(columns["CPI-U"]), cpi_u


def test_cpi_u_note_follows_the_numbers():
    builder = _builder()
    base_year, posted, cpi_u = _cpi_u_case(builder)
    note = builder.cpi_u_comparison(base_year, posted, cpi_u)
    assert "but its 2025 value (138.289)" in note
    # BLS states its 2025 averaging on the thresholds page; only the size
    # of its effect on FCSUti is inferred.
    assert f"thresholds page ({builder.METHOD_URL}" in note
    assert "geometric interpolation between September and November" in note
    assert "BLS publishes no 11-month FCSUti; if interpolating" in note
    assert "not a BLS statement" not in note
    # The paper cites the same page for the method.
    bib = (REPO / "paper" / "references.bib").read_text(encoding="utf-8")
    entry = bib.split("@misc{bls2026spm2025,", 1)[1].split("\n}", 1)[0]
    assert f"url          = {{{builder.METHOD_URL}}}" in entry
    # A last year that matches gets no "but" clause.
    posted["2025"] = cpi_u["2025"] / cpi_u[str(base_year)] * 100
    note = builder.cpi_u_comparison(base_year, posted, cpi_u)
    assert note.endswith("for 2005-2025.")
    assert "but" not in note


@pytest.mark.parametrize(
    "year, shift",
    [
        # An earlier year departs from cpi_u.
        ("2010", 0.5),
        # A last year below cpi_u, which the recorded 2025 fill cannot
        # explain.
        ("2025", -0.2),
    ],
)
def test_cpi_u_note_rejects_an_unexplained_gap(year, shift):
    builder = _builder()
    base_year, posted, cpi_u = _cpi_u_case(builder)
    if year == "2025":
        posted[year] = cpi_u[year] / cpi_u[str(base_year)] * 100 + shift
    else:
        posted[year] += shift
    with pytest.raises(SystemExit):
        builder.cpi_u_comparison(base_year, posted, cpi_u)


def test_reading_a_changed_snapshot_fails(tmp_path):
    builder = _builder()
    copy = tmp_path / "table.html"
    copy.write_bytes(builder.read_snapshot() + b" ")
    with pytest.raises(SystemExit):
        builder.read_snapshot(copy)


def test_explorer_reference_carries_every_index():
    ref = json.loads(
        (REPO / "web" / "public" / "data" / "reference.json").read_text()
    )
    assert ref["inflation_indices"] == load_inflation_indices()


SWEEP_FILES = [
    REPO / "web" / "public" / "data" / "summary.json",
    REPO / "povcalc" / "data" / "receipt_2021_2025.json",
]


@pytest.mark.xfail(
    raises=AssertionError,
    strict=True,
    reason=(
        "the next full scripts/build_all_artifacts.py run, on a base that "
        "includes bls_fcsuti, adds its sweep rows; remove this mark then"
    ),
)
@pytest.mark.parametrize("path", SWEEP_FILES, ids=lambda p: p.name)
@pytest.mark.parametrize(
    "key", ["inflation_sweeps_from_2019", "inflation_sweeps_from_2021"]
)
def test_shipped_sweeps_cover_every_packaged_index(path, key):
    expected = set(load_inflation_indices())
    sweeps = json.loads(path.read_text(encoding="utf-8"))[key]
    bad = {
        f"{measure}/{year}": sorted(
            expected ^ {r["inflation_index"] for r in rows}
        )
        for measure, by_year in sweeps.items()
        for year, rows in by_year.items()
        if {r["inflation_index"] for r in rows} != expected
    }
    assert not bad, bad
