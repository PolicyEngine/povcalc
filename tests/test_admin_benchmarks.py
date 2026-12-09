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
    """Every figure item 3 prints, and every ratio it states, matches the data."""
    bench_rows = _bench()["rows"]
    agg = json.loads(SUMMARY.read_text())["transfer_aggregates_billions"][
        "2024"
    ]
    cps = agg["cps_reported"]
    text = " ".join(PAPER.read_text().split())

    def money(dollars):
        return f"\\${dollars / 1e9:,.1f}B"

    def cps_money(key):
        return f"\\${cps[key]:,.1f}B"

    for key in ("snap", "wic", "ssi", "social_security"):
        pair = (
            f"({cps_money(key)} vs. {money(bench_rows[key]['value_dollars'])})"
        )
        assert pair in text, (key, pair)

    def share(key):
        return cps[key] * 1e9 / bench_rows[key]["value_dollars"]

    assert share("snap") < 0.5 and "under half of SNAP" in text
    assert 0.62 <= share("wic") <= 0.71 and "about two-thirds of WIC" in text
    assert f"{round(share('ssi') * 100)}% of SSI payments" in text
    assert (
        f"{round(share('social_security') * 100)}% of Social Security" in text
    )

    snap, wic = bench_rows["snap"], bench_rows["wic"]
    snap_terr = snap["territory_dollars"] / snap["value_dollars"] * 100
    wic_terr = wic["territory_dollars"] / wic["value_dollars"] * 100
    assert (
        f"account for {snap_terr:.1f}% of SNAP benefits and {wic_terr:.1f}% of WIC food"
        in text
    )
    assert snap["calendar_2024_dollars"] > snap["value_dollars"]
    assert (
        f"SNAP benefits came to {money(snap['calendar_2024_dollars'])} in "
        f"calendar 2024" in text
    )
    assert f"against {money(snap['value_dollars'])} in fiscal 2024" in text

    lunch = bench_rows["school_lunch"]
    assert cps["school_lunch"] * 1e9 > lunch["value_dollars"]
    assert f"The resulting {cps_money('school_lunch')} exceeds" in text
    assert f"combined ({money(lunch['value_dollars'])})" in text
    nslp_total = lunch["nslp_cash_dollars"] + lunch["nslp_commodity_dollars"]
    assert f"commodity costs, {money(nslp_total)}" in text
    assert (
        f"Summer EBT benefit, \\${lunch['summer_ebt_per_child_dollars']:,.0f} "
        "per child" in text
    )

    eitc = bench_rows["eitc"]
    eitc_total = eitc["tax_year_2024_total_dollars"]
    eitc_share = round(cps["eitc"] * 1e9 / eitc_total * 100)
    assert (
        f"full EITC ({cps_money('eitc')}) comes to about {eitc_share}%" in text
    )
    assert (
        f"{money(eitc_total)} in EITC that IRS counts on tax-year 2024 returns "
        f"processed through {eitc['tax_year_2024_as_of']}" in text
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
WEB_LIB = REPO / "web" / "src" / "lib" / "adminBenchmarks.js"


def _xlsx(rows: list[list]) -> bytes:
    import io

    import openpyxl

    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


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
    assert entry["publisher_url"] == "https://example.org/a.csv"
    with pytest.raises(SystemExit):
        builder._manifest_entry(manifest, "missing.csv")
    conflicting = (
        manifest + f"  third:\n    filename: a.csv\n    sha256: {b}\n"
    )
    with pytest.raises(SystemExit):
        builder._manifest_entry(conflicting, "a.csv")
    # A second entry for the same file may list table pages but must not name
    # a different publisher URL, and some entry must name one.
    listed = manifest + (
        f"  third:\n    filename: a.csv\n    sha256: {a}\n"
        "    source_urls:\n    - https://example.org/table.html\n"
    )
    entry = builder._manifest_entry(listed, "a.csv")
    assert entry["publisher_url"] == "https://example.org/a.csv"
    assert entry["publisher_table_urls"] == ["https://example.org/table.html"]
    other_url = manifest + (
        f"  third:\n    filename: a.csv\n    sha256: {a}\n"
        "    source_url: https://example.org/other.csv\n"
    )
    with pytest.raises(SystemExit):
        builder._manifest_entry(other_url, "a.csv")
    no_url = f"files:\n  only:\n    filename: a.csv\n    sha256: {a}\n"
    with pytest.raises(SystemExit):
        builder._manifest_entry(no_url, "a.csv")


def test_explorer_table_holds_no_benchmark_numbers():
    for path in (COMPONENT, WEB_LIB):
        code = re.sub(r"//[^\n]*|/\*.*?\*/", "", path.read_text(), flags=re.S)
        literals = set(re.findall(r"(?<![\w.$])\d+(?:\.\d+)?", code))
        # Only layout values and the 2024 reference year may appear.
        assert literals <= {"0", "1", "4", "1.1", "2024"}, (
            path.name,
            literals,
        )
    app = APP.read_text()
    assert "value_billions" not in app
    assert "AdminBenchmarkTable" in app


def test_explorer_rows_match_the_builder():
    pairs = re.findall(r'\["([^"]+)", "([a-z_]+)"\]', WEB_LIB.read_text())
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


def test_header_labels_must_match_exactly():
    import pytest

    builder = _builder()
    rows = [
        ["Fiscal Year", "Cash Payments National School Lunch (all programs)"]
    ]
    with pytest.raises(SystemExit):
        builder._header_row(rows, {1: "Cash Payments National School Lunch"})
    twice = [["Fiscal Year", "Cost"], ["Fiscal Year", "Cost"]]
    with pytest.raises(SystemExit):
        builder._header_row(twice, {0: "Fiscal Year", 1: "Cost"})


def test_school_parser_rejects_a_changed_column_or_unit():
    import pytest

    builder = _builder()
    head = [builder.SCHOOL_HEADER.get(i, f"col{i}") for i in range(9)]
    units = [None, "-----Millions of Dollars-----"]
    year = [2024, 16280.1, 5755.2, 4.7, 22039.9, 1554.5, 8.8, 1563.3, 23603.2]
    nslp, sbp = builder.parse_school(_xlsx([head, units, year]))
    assert (round(nslp), round(sbp)) == (16280100000, 5755200000)
    renamed = list(head)
    renamed[7] = "Commodity Costs Total 2] (all programs)"
    with pytest.raises(SystemExit):
        builder.parse_school(_xlsx([renamed, units, year]))
    thousands = [None, "-----Thousands of Dollars-----"]
    with pytest.raises(SystemExit):
        builder.parse_school(_xlsx([head, thousands, year]))
    with pytest.raises(SystemExit):
        builder.parse_school(_xlsx([head, units, year, year]))


def test_ssa_parser_rejects_repeated_or_missing_rows():
    import pytest

    builder = _builder()
    good = (
        "variable,period,value\nssi_payments,2024,1\n"
        "social_security_benefits,2024,2\n"
    )
    assert builder.parse_ssa_csv(good.encode())["ssi_payments"] == 1
    with pytest.raises(SystemExit):
        builder.parse_ssa_csv((good + "ssi_payments,2024,9\n").encode())
    with pytest.raises(SystemExit):
        builder.parse_ssa_csv(b"variable,period,value\nssi_payments,2024,1\n")


def test_wic_state_parser_checks_its_totals():
    import pytest

    builder = _builder()
    head = ["State / Indian Tribe", "FY 2021", "FY 2022", "FY 2023", "FY 2024"]
    rows = [
        head,
        ["Arizona", 0, 0, 0, 30.0],
        ["  Dept. of Health", 0, 0, 0, 20.0],
        ["  Navajo Nation", 0, 0, 0, 10.0],
        ["Guam", 0, 0, 0, 5.0],
        ["TOTAL", 0, 0, 0, 35.0],
    ]
    assert builder.parse_wic_states(_xlsx(rows), ["Guam"]) == (35.0, 5.0)
    bad_state = [
        r if r[0] != "  Navajo Nation" else [r[0], 0, 0, 0, 15.0] for r in rows
    ]
    with pytest.raises(SystemExit):
        builder.parse_wic_states(_xlsx(bad_state), ["Guam"])
    bad_total = rows[:-1] + [["TOTAL", 0, 0, 0, 40.0]]
    with pytest.raises(SystemExit):
        builder.parse_wic_states(_xlsx(bad_total), ["Guam"])
    with pytest.raises(SystemExit):
        builder.parse_wic_states(_xlsx(rows), ["Puerto Rico"])
