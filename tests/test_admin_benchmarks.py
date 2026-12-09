"""Table 7's administrative benchmarks come from pinned sources, not typed numbers."""

import importlib.util
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BENCH = REPO / "povcalc" / "data" / "admin_benchmarks_2024.json"
WEB_BENCH = REPO / "web" / "public" / "data" / "admin_benchmarks_2024.json"
SUMMARY = REPO / "web" / "public" / "data" / "summary.json"
TABLE = REPO / "paper" / "_generated" / "table7.md"
PAPER = REPO / "paper" / "us-poverty-measurement.qmd"
APP = REPO / "web" / "src" / "App.jsx"


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_admin_benchmarks",
        REPO / "scripts" / "build_admin_benchmarks.py",
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _bench():
    return json.loads(BENCH.read_text())


def test_web_copy_matches_canonical():
    assert WEB_BENCH.read_bytes() == BENCH.read_bytes()


def test_every_benchmark_carries_provenance():
    bench = _bench()
    assert bench["generated_by"] == "scripts/build_admin_benchmarks.py"
    rows = bench["rows"]
    keys = [k for k, _ in _builder().TABLE_ROWS]
    assert set(rows) == set(keys)
    assert rows["housing"] is None
    for key, row in rows.items():
        if row is None:
            continue
        assert row["value_dollars"] > 0, key
        assert row["value_billions"] == round(row["value_dollars"] / 1e9, 1), (
            key
        )
        assert row["period"] in {"FY2024", "CY2024"}, key
        assert row["concept"] and row["publisher"] and row["table"], key
        assert re.fullmatch(r"[0-9a-f]{64}", row["source"]["sha256"]), key
        assert row["source"]["via"], key


def test_chronicle_rows_name_the_pinned_commit():
    bench = _bench()
    for key in ("snap", "ssi", "tanf"):
        src = bench["rows"][key]["source"]
        assert src["via"] == "PolicyEngine Chronicle"
        assert src["chronicle_commit"] == bench["chronicle_commit"]


def test_paper_table_is_generated_from_the_json():
    builder = _builder()
    expected = builder.render_table(_bench(), json.loads(SUMMARY.read_text()))
    assert TABLE.read_text() == expected
    assert "{{< include _generated/table7.md >}}" in PAPER.read_text()


def test_paper_prose_uses_the_generated_figures():
    rows = _bench()["rows"]
    text = PAPER.read_text()
    for key in ("snap", "wic", "ssi", "school_lunch", "social_security"):
        figure = f"\\${rows[key]['value_billions']:,.1f}B"
        assert figure in text, (key, figure)
    assert "~\\$" not in text


def test_paper_tables_carry_labels_not_typed_numbers():
    text = PAPER.read_text()
    assert not re.search(r"^: Table \d+:", text, re.M)
    assert len(re.findall(r"\{#tbl-[a-z-]+\}", text)) == 6


def test_app_reads_benchmarks_instead_of_literals():
    app = APP.read_text()
    assert "data/admin_benchmarks_2024.json" in app
    assert not re.search(r'\["SNAP", "snap", \d', app)
    assert "FY2024 Admin Benchmark" not in app
