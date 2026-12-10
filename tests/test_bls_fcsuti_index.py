"""BLS's posted FCSUti CPI-U comes from the committed BLS table, not by hand."""

import hashlib
import importlib.util
import json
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
    ],
)
def test_parser_rejects_a_changed_table(old, new):
    builder = _builder()
    table = builder.read_snapshot()
    assert old in table
    with pytest.raises(SystemExit):
        builder.parse_table(table.replace(old, new))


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
