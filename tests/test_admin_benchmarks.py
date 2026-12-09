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
    agg = json.loads(SUMMARY.read_text())["transfer_aggregates_billions"][
        "2024"
    ]
    cps = agg["cps_reported"]
    text = " ".join(PAPER.read_text().split())

    def money(dollars):
        return f"\\${dollars / 1e9:,.1f}B"

    for key in ("snap", "wic", "ssi", "school_lunch", "social_security"):
        assert money(rows[key]["value_dollars"]) in text, key
    lunch = rows["school_lunch"]
    assert (
        money(lunch["nslp_cash_dollars"] + lunch["commodity_dollars"]) in text
    )
    eitc_total = rows["eitc"]["tax_year_2024_total_dollars"]
    assert f"{money(eitc_total)} in EITC that IRS counts" in text

    def share(key):
        return cps[key] * 1e9 / rows[key]["value_dollars"]

    assert share("snap") < 0.5 and "under half of SNAP" in text
    assert 0.62 <= share("wic") <= 0.71 and "about two-thirds of WIC" in text
    assert f"{round(share('ssi') * 100)}% of SSI payments" in text
    assert (
        f"{round(share('social_security') * 100)}% of Social Security" in text
    )
    eitc_share = round(cps["eitc"] * 1e9 / eitc_total * 100)
    assert f"about {eitc_share}% of the" in text
    assert cps["school_lunch"] * 1e9 > lunch["value_dollars"], (
        "school meals direction"
    )
    assert "~\\$" not in text


def test_explorer_note_is_the_plain_caption():
    builder = _builder()
    bench = _bench()
    assert bench["explorer_note"] == builder.plain(builder.caption(bench))
    assert "[@" not in bench["explorer_note"]


def test_paper_tables_carry_labels_not_typed_numbers():
    text = PAPER.read_text()
    assert not re.search(r"^: Table \d+:", text, re.M)
    assert len(re.findall(r"\{#tbl-[a-z-]+\}", text)) == 6


def test_app_reads_benchmarks_instead_of_literals():
    app = APP.read_text()
    assert "data/admin_benchmarks_2024.json" in app
    assert not re.search(r'\["SNAP", "snap", \d', app)
    assert "FY2024 Admin Benchmark" not in app


COMPONENT = REPO / "web" / "src" / "components" / "AdminBenchmarkTable.jsx"


def test_manifest_lookup_reads_only_the_files_mapping():
    import pytest

    builder = _builder()
    a, b = "a" * 64, "b" * 64
    manifest = f"""
notes: 'an earlier package shipped a.csv; see filename: a.csv below'
other_sha256: {b}
files:
  first:
    filename: b.csv
    sha256: {b}
  second:
    filename: a.csv
    sha256: {a}
    download_url: https://example.org/a.csv
"""
    entry = builder._manifest_entry(manifest, "a.csv")
    assert entry["sha256"] == a
    assert entry["download_url"] == "https://example.org/a.csv"
    with pytest.raises(SystemExit):
        builder._manifest_entry(manifest, "missing.csv")
    conflicting = (
        manifest + f"  third:\n    filename: a.csv\n    sha256: {b}\n"
    )
    with pytest.raises(SystemExit):
        builder._manifest_entry(conflicting, "a.csv")


def test_explorer_table_holds_no_benchmark_numbers():
    code = re.sub(r"//[^\n]*|/\*.*?\*/", "", COMPONENT.read_text(), flags=re.S)
    literals = set(re.findall(r"(?<![\w.$])\d+(?:\.\d+)?", code))
    # Only layout values and the 2024 key into summary.json may appear.
    assert literals <= {"0", "1", "4", "1.1", "2024"}, literals
    app = APP.read_text()
    assert "value_billions" not in app
    assert "AdminBenchmarkTable" in app


def test_explorer_rows_match_the_builder():
    pairs = re.findall(r'\["([^"]+)", "([a-z_]+)"\]', COMPONENT.read_text())
    assert [(k, label) for label, k in pairs] == list(_builder().TABLE_ROWS)


def test_benchmarks_have_no_wall_clock_date():
    assert "generated_on" not in _bench()


def test_internet_toggle_label_matches_the_spec():
    """The toggle removes home internet alone, so its label claims no vintage."""
    from povcalc.spec import PRESETS

    label = PRESETS["spm_ce_no_internet"].label
    assert "Pre-2021" not in label
    for path in (
        SUMMARY,
        REPO / "povcalc" / "data" / "receipt_2021_2025.json",
    ):
        text = path.read_text()
        assert "Pre-2021" not in text, path.name
        labels = set(
            re.findall(
                r'"name":\s*"spm_ce_no_internet",\s*"label":\s*"([^"]*)"', text
            )
        )
        assert labels == {label}, (path.name, labels)
