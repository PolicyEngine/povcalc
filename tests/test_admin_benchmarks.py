"""Table 7's administrative benchmarks come from pinned sources, not typed numbers."""

import importlib.util
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BENCH = REPO / "povcalc" / "data" / "admin_benchmarks_2024.json"
WEB_BENCH = REPO / "web" / "public" / "data" / "admin_benchmarks_2024.json"
SUMMARY = REPO / "web" / "public" / "data" / "summary.json"
PE_BUILD = REPO / "povcalc" / "data" / "policyengine_us_build.json"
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
    builder = _builder()
    rows = bench["rows"]
    keys = ("snap", "ssi", "tanf", "wic", "school_lunch", "social_security")
    sources = [rows[k]["source"] for k in keys] + [
        rows["social_security"]["web_page_source"],
        rows["ssi"]["checked_against"],
    ]
    for src in sources:
        assert src["via"] == "PolicyEngine Chronicle"
        assert src["chronicle_commit"] == bench["chronicle_commit"]
        assert src["chronicle_commit"] == builder.CHRONICLE_COMMIT
        name = next(
            n
            for n, s in builder.SOURCES.items()
            if "chronicle_dir" in s
            and f"{s['chronicle_dir']}/{s['file']}" == src["chronicle_path"]
        )
        assert src["sha256"] == builder.SOURCES[name]["pin_sha256"]


def test_paper_cross_model_rates_match_the_summary():
    summary = json.loads(SUMMARY.read_text())
    table = PAPER.read_text().split("| Year | CPS Reported Dollars Only |")[1]
    rows = table.split("\n\n", 1)[0].splitlines()[2:]
    expected = []
    for year in summary["reference_years"]:
        presets = summary["presets"][str(year)]
        models = summary["model_comparisons"][str(year)]
        measures = [
            presets["spm_reported_transfers"],
            presets["spm"],
            models["spm_taxsim"],
            models.get("spm_policyengine_tax"),
            models.get("spm_policyengine_all"),
        ]
        rates = [f"{m['all_pct']:.2f}%" if m else "—" for m in measures]
        expected.append(f"| {year} | " + " | ".join(rates) + " |")
    assert rows == expected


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
        "[@irs2026eitcstats]" in text
    )
    # IRS dates no processing cutoff for this series.
    assert "processed through" not in text

    pe = agg["pe_statutory"]

    def pe_money(key):
        return f"\\${pe[key]:,.1f}B"

    # Every dollar figure and percentage in item 3 is one of these, and each
    # appears: a typed or stale number fails.
    qmd = PAPER.read_text()
    start = qmd.index("3. **CPS ASEC totals for SNAP")
    item3 = " ".join(qmd[start : qmd.index("\n#", start)].split())
    expected_money = {
        money(bench_rows[k]["value_dollars"])
        for k in ("snap", "wic", "ssi", "social_security")
    }
    expected_money |= {
        cps_money(k)
        for k in (
            "snap",
            "wic",
            "ssi",
            "social_security",
            "school_lunch",
            "eitc",
        )
    }
    # The build record says how much of SSI and cash assistance the model
    # calculated. The rest of each total keeps CPS ASEC's dollars. The record
    # weights cash assistance by SPM unit head, while the published totals
    # weight it by person, so its split is approximate. The figures agree at
    # the precision the paper prints. An exact split needs a rebuild that
    # records both parts with the published weights.
    programs = json.loads(PE_BUILD.read_text())["checks"]["2024"]["programs"]

    def calculated(key):
        return f"\\${programs[key]['model_billions']:,.1f}B"

    def kept(key):
        rest = pe[key] - programs[key]["model_billions"]
        reported = cps[key] - programs[key]["cps_billions"]
        assert abs(rest - reported) < 0.02, key
        return f"\\${rest:,.1f}B"

    expected_money |= {
        pe_money("ssi"),
        calculated("ssi"),
        kept("ssi"),
        pe_money("tanf"),
        calculated("tanf"),
        kept("tanf"),
        pe_money("eitc"),
    }
    expected_money |= {
        money(snap["calendar_2024_dollars"]),
        money(lunch["value_dollars"]),
        money(nslp_total),
        money(eitc_total),
        f"\\${lunch['summer_ebt_per_child_dollars']:,.0f}",
        "\\$0",
    }
    found_money = set(re.findall(r"\\\$[\d,]+(?:\.\d+)?B?", item3))
    assert found_money == expected_money, found_money ^ expected_money
    expected_pct = {
        f"{round(share('ssi') * 100)}%",
        f"{round(share('social_security') * 100)}%",
        f"{snap_terr:.1f}%",
        f"{wic_terr:.1f}%",
        f"{eitc_share}%",
    }
    found_pct = set(re.findall(r"\d+(?:\.\d+)?%", item3))
    assert found_pct == expected_pct, found_pct ^ expected_pct
    assert (
        f"SSI total ({pe_money('ssi')}, against {cps_money('ssi')} in CPS "
        f"ASEC) is {calculated('ssi')} the model calculates plus "
        f"{kept('ssi')} kept as reported" in item3
    )
    assert (
        f"cash assistance total ({pe_money('tanf')}) is "
        f"{calculated('tanf')} of calculated TANF plus {kept('tanf')} of "
        "other reported assistance" in item3
    )
    assert (
        "the model assumes everyone eligible claims it, though the credit "
        "can still come to \\$0. The credit it calculates totals "
        f"{pe_money('eitc')}, against {cps_money('eitc')} in the Census Tax "
        "Model" in item3
    )
    words = {v: k for k, v in _builder().NUMBER_WORDS.items()}
    nations = words[lunch["summer_ebt_oklahoma_tribal_nations"]]
    assert f"where {nations} tribal nations participated" in item3
    assert "~\\$" not in text


def _abstract() -> str:
    front = PAPER.read_text().split("\n---\n", 1)[0]
    return " ".join(front.split("\nabstract: |\n", 1)[1].split())


def test_abstract_model_gaps_match_the_summary():
    """The abstract's two gaps are the largest tax gap and the transfer gap."""
    summary = json.loads(SUMMARY.read_text())
    runs = summary["model_comparisons"]
    years = {
        name: [y for y in sorted(runs) if name in runs[y]]
        for name in (
            "spm_taxsim",
            "spm_policyengine_tax",
            "spm_policyengine_transfers",
        )
    }
    assert years == {
        "spm_taxsim": [str(y) for y in range(2018, 2026)],
        "spm_policyengine_tax": [str(y) for y in range(2021, 2026)],
        "spm_policyengine_transfers": ["2024", "2025"],
    }
    tax_gaps, transfer_gaps = [], set()
    for year, models in runs.items():
        rate = {name: run["all_pct"] for name, run in models.items()}
        census = summary["presets"][year]["spm"]["all_pct"]
        taxes = [census, rate["spm_taxsim"]]
        if year in years["spm_policyengine_tax"]:
            taxes.append(rate["spm_policyengine_tax"])
        tax_gaps.append(max(taxes) - min(taxes))
        if year in years["spm_policyengine_transfers"]:
            gap = rate["spm_policyengine_transfers"] - census
            transfer_gaps.add(f"{gap:.1f}")
    (transfer_gap,) = transfer_gaps
    version = summary["versions"]["policyengine_us"]
    abstract = _abstract()
    assert (
        "SPM rates under the Census Tax Model (2018–2025), NBER TAXSIM 35 "
        "(2018–2025), and PolicyEngine US taxes (`policyengine-us` "
        f"{version}; 2021–2025) stay within about {max(tax_gaps):.2f} pp of "
        "each other." in abstract
    )
    assert (
        "Using PolicyEngine US to calculate SNAP, SSI, TANF, WIC, and school "
        "lunch (2024–2025), starting from the benefits families report and "
        "checking who is eligible, raises the rate by about "
        f"{transfer_gap} pp." in abstract
    )


def test_explorer_note_is_the_plain_caption():
    builder = _builder()
    bench = _bench()
    assert bench["explorer_note"] == builder.plain(builder.caption(bench))
    assert "[@" not in bench["explorer_note"]


def test_paper_tables_carry_labels_not_typed_numbers():
    text = PAPER.read_text()
    assert not re.search(r"^: Table \d+:", text, re.M)
    # Six tables, plus the CE choices table that shows only when that
    # option is live.
    assert len(re.findall(r"\{#tbl-[a-z-]+\}", text)) == 7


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
    assert entry["publisher_urls"] == ["https://example.org/table.html"]
    other_url = manifest + (
        f"  third:\n    filename: a.csv\n    sha256: {a}\n"
        "    source_url: https://example.org/other.csv\n"
    )
    with pytest.raises(SystemExit):
        builder._manifest_entry(other_url, "a.csv")
    no_url = f"files:\n  only:\n    filename: a.csv\n    sha256: {a}\n"
    with pytest.raises(SystemExit):
        builder._manifest_entry(no_url, "a.csv")
    # PyYAML keeps the last of two equal keys; the lookup must refuse them.
    duplicate = manifest + (
        f"  second:\n    filename: a.csv\n    sha256: {a}\n"
        "    download_url: https://example.org/a.csv\n"
    )
    with pytest.raises(SystemExit):
        builder._manifest_entry(duplicate, "a.csv")
    scalar = manifest + (
        f"  third:\n    filename: a.csv\n    sha256: {a}\n"
        "    source_urls: https://example.org/table.html\n"
    )
    with pytest.raises(SystemExit):
        builder._manifest_entry(scalar, "a.csv")
    not_a_url = manifest.replace(
        "download_url: https://example.org/a.csv", "download_url: a.csv"
    )
    with pytest.raises(SystemExit):
        builder._manifest_entry(not_a_url, "a.csv")
    # Every supplied URL field is checked, a URL needs a host, and source_urls
    # must be a list even when it is falsy.
    for bad in (
        manifest.replace("https://example.org/a.csv", "https:///a.csv"),
        manifest + f"  third:\n    filename: a.csv\n    sha256: {a}\n"
        "    source_urls: false\n",
        manifest + f"  third:\n    filename: a.csv\n    sha256: {a}\n"
        "    source_urls: null\n",
        manifest + f"  third:\n    filename: a.csv\n    sha256: {a}\n"
        "    download_url: ''\n    source_url: https://example.org/a.csv\n",
        manifest.replace(
            "download_url: https://example.org/a.csv",
            "download_url: https://example.org/a.csv\n    source_url: false",
        ),
    ):
        with pytest.raises(SystemExit):
            builder._manifest_entry(bad, "a.csv")
    for good in ("https://[2001:db8::1]/a.csv", "https://example.org./a.csv"):
        entry = builder._manifest_entry(
            manifest.replace("https://example.org/a.csv", good), "a.csv"
        )
        assert entry["publisher_url"] == good
    with pytest.raises(SystemExit):
        builder._manifest_entry(
            manifest.replace("example.org/a.csv", "example.org:99999/a.csv"),
            "a.csv",
        )


def test_explorer_table_holds_no_benchmark_numbers():
    for path in (COMPONENT, WEB_LIB):
        code = re.sub(r"//[^\n]*|/\*.*?\*/", "", path.read_text(), flags=re.S)
        literals = set(re.findall(r"(?<![\w.$])\d+(?:\.\d+)?", code))
        # Only layout values, the formatter's rounding constants and the 2024
        # reference year may appear.
        assert literals <= {"0", "1", "2", "3", "4", "0.05", "1.1", "2024"}, (
            path.name,
            literals,
        )
    app = APP.read_text()
    assert "value_billions" not in app
    assert "AdminBenchmarkTable" in app


def test_explorer_rows_match_the_builder():
    rows = re.findall(
        r'\["([^"]+)", "([a-z_]+)", (FY|CY|null)\]', WEB_LIB.read_text()
    )
    assert [(k, label) for label, k, _ in rows] == list(_builder().TABLE_ROWS)
    bench = _bench()["rows"]
    for _, key, period in rows:
        want = bench[key]["period"] if bench[key] else None
        assert (None if period == "null" else f"{period}2024") == want, key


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
    nslp, sbp, commodities = builder.parse_school(_xlsx([head, units, year]))
    assert (round(nslp), round(sbp), round(commodities)) == (
        16280100000,
        5755200000,
        1563300000,
    )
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
    dup = rows[:-1] + [["Guam", 0, 0, 0, 5.0], ["TOTAL", 0, 0, 0, 40.0]]
    with pytest.raises(SystemExit):
        builder.parse_wic_states(_xlsx(dup), ["Guam"])
    assert builder.parse_wic_states(
        _xlsx(rows), ["Guam"], ["Arizona", "Guam"]
    ) == (35.0, 5.0)
    with pytest.raises(SystemExit):
        builder.parse_wic_states(
            _xlsx(rows), ["Guam"], ["Arizona", "Alaska", "Guam"]
        )


def test_school_tables_must_agree_on_cash_and_commodities():
    import pytest

    builder = _builder()
    head = [builder.SCHOOL_HEADER.get(i, f"col{i}") for i in range(9)]
    units = [None, "-----Millions of Dollars-----"]
    year = [2024, 16280.1, 5755.2, 4.7, 22039.9, 1554.5, 8.8, 1563.3, 23603.2]
    school = _xlsx([head, units, year])

    def nslp(cash, commodities):
        return _xlsx(
            [
                ["Fiscal Year"]
                + [None] * 5
                + ["Cash Payments", "Total Commodity Costs"],
                ["ANNUAL SUMMARY"],
                ["FY 2024", 0, 0, 0, 0, 0, cash, commodities],
                ["MONTHLY DATA"],
            ]
        )

    got = builder.school_meals(school, nslp(16280.1e6, 1563.3e6))
    assert [round(x) for x in got] == [16280100000, 5755200000, 1563300000]
    # A commodity column rescaled to thousands, with cash still matching.
    with pytest.raises(SystemExit):
        builder.school_meals(school, nslp(16280.1e6, 1563.3e3))
    with pytest.raises(SystemExit):
        builder.school_meals(school, nslp(16280.1e3, 1563.3e6))


SUMMER_EBT_NOTE = (
    "3 The 2024 summer P-EBT benefit was $120 per child. Oklahoma did not "
    "participate in the Summer EBT program in 2024, but three tribal nations "
    "participated and covered eligible children within their boundaries, "
    "regardless of tribal affiliation. As such, Oklahoma is included as a "
    "Summer EBT participant in the school lunch calculation. 4 Nine states"
)


def test_summer_ebt_endnote_must_read_in_full():
    import pytest

    builder = _builder()
    wrapped = SUMMER_EBT_NOTE.replace(" tribal ", "\ntribal ", 1)
    assert builder.summer_ebt_note(wrapped) == (120.0, 3)
    for old, new in (
        ("Oklahoma did not participate", "Oklahoma did participate"),
        ("is included as", "is not included as"),
        ("per child", "per eligible child"),
        ("three tribal", "several tribal"),
    ):
        with pytest.raises(SystemExit):
            builder.summer_ebt_note(SUMMER_EBT_NOTE.replace(old, new))


def _snap_zip(fy24_title=None, fy25_title=None, drop=None):
    import io
    import zipfile

    import openpyxl

    builder = _builder()
    areas = [
        a
        for a in builder.STATES_AND_DC + builder.SNAP_TERRITORIES
        if a != drop
    ]
    head = ["Fiscal Year and Month", "Households", "Persons", "Cost"]

    def book(fy, title, months):
        wb = openpyxl.Workbook()
        us = wb.active
        us.title = "US Summary"
        title = title or builder.SNAP_TITLE.format(fy=fy)
        us.append([None])
        us.append([title])
        us.append(head)
        for m in months:
            us.append([m, 1, 1, 10.0])
        us.append(["Total", 1, 1, 10.0 * len(areas)])
        region = wb.create_sheet("NERO")
        region.append([None])
        region.append([title])
        region.append(head)
        for a in areas:
            region.append([a, None, None, None])
            region.append(["Total", 1, 1, 10.0])
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()

    months = builder.MONTHS
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "FY24.xlsx",
            book(2024, fy24_title, [f"{m} 2024" for m in months[:9]]),
        )
        zf.writestr(
            "FY25.xlsx",
            book(2025, fy25_title, [f"{m} 2024" for m in months[9:]]),
        )
    return buf.getvalue()


def test_snap_parsers_check_scope_year_and_areas():
    import pytest

    builder = _builder()
    total, by_area = builder.parse_snap(_snap_zip())
    assert total == 10.0 * len(by_area) and "Guam" in by_area
    assert builder.parse_snap_calendar(_snap_zip()) == 120.0
    included = builder.SNAP_TITLE.format(fy=2024).replace(
        "P-EBT/Other Excluded", "P-EBT/Other Included"
    )
    with pytest.raises(SystemExit):
        builder.parse_snap(_snap_zip(fy24_title=included))
    with pytest.raises(SystemExit):
        builder.parse_snap_calendar(_snap_zip(fy24_title=included))
    wrong_year = builder.SNAP_TITLE.format(fy=2024)
    with pytest.raises(SystemExit):
        builder.parse_snap_calendar(_snap_zip(fy25_title=wrong_year))
    with pytest.raises(SystemExit):
        builder.parse_snap(_snap_zip(drop="Wyoming"))


def test_snapshots_match_their_pins():
    import hashlib

    builder = _builder()
    snapshots = {
        name: spec
        for name, spec in builder.SOURCES.items()
        if "snapshot" in spec
    }
    assert set(snapshots) == {"fns_wic_states", "fns_nslp", "irs_eitc_stats"}
    for name, spec in snapshots.items():
        data = (builder.SNAPSHOTS / spec["snapshot"]).read_bytes()
        if "passage" in spec:
            assert data.endswith(b"\n") and not data.endswith(b"\n\n"), name
            want = spec["passage_sha256"]
            data = data[:-1]
        else:
            want = spec["sha256"]
        assert hashlib.sha256(data).hexdigest() == want, name


VARIANTS = REPO / "web" / "src" / "lib" / "variantPresets.js"


def test_aca_child_cap_copy_matches_the_code():
    rules = json.loads(
        (REPO / "povcalc/data/hipm_benchmarks.json").read_text()
    )["rules"]
    cap = rules["max_rated_children"]
    age = rules["child_rating_age"]

    words = {3: "three"}
    paper = " ".join(PAPER.read_text().split())
    assert f"at most {words[cap]} children under {age}" in paper
    for path in (APP, VARIANTS):
        text = path.read_text()
        # The ACA cap, not the SPM reference family ("2-adult, 2-child").
        caps = set(re.findall(r"(\d+)-child (?=cap|rating|\(|<|&lt;)", text))
        assert caps == {str(cap)}, (path.name, caps)
        ages = set(re.findall(r"\d+-child \(?`?(?:<|&lt;)(\d+)", text))
        assert ages == {str(age)}, (path.name, ages)


def test_live_check_tells_a_changed_file_from_a_changed_figure(
    monkeypatch, tmp_path, capsys
):
    import copy
    import sys

    import pytest

    builder = _builder()
    spec = builder.SOURCES["fns_wic_states"]
    snapshot = (builder.SNAPSHOTS / spec["snapshot"]).read_bytes()
    calls = []

    def replaced(url, cache, fresh=False):
        calls.append(fresh)
        return snapshot + b"x"

    monkeypatch.setattr(builder, "_get", replaced)
    # A replaced publisher file is parsed and reported in live mode only, and
    # its provenance keeps the pinned checksum.
    drift = []
    data, prov = builder._fetch(
        "fns_wic_states", tmp_path, live=True, drift=drift
    )
    assert drift == ["fns_wic_states"] and data == snapshot + b"x"
    assert calls == [True]
    assert prov["sha256"] == spec["sha256"]
    data, _ = builder._fetch("fns_wic_states", tmp_path)
    assert data == snapshot
    # A source without a snapshot must still match its pin, live or not.
    with pytest.raises(SystemExit):
        builder._fetch("irs_afr", tmp_path, live=True, drift=[])

    committed = json.loads(BENCH.read_text())

    def same_figures(cache, live, drift):
        assert live
        drift.append("fns_wic_states")
        return committed

    def new_figure(cache, live, drift):
        drift.append("fns_wic_states")
        bench = copy.deepcopy(committed)
        bench["rows"]["wic"]["value_dollars"] += 1e8
        return bench

    argv = ["build", "--check", "--live", "--cache", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(builder, "build", same_figures)
    builder.main()
    assert (
        "::warning::Publishers replaced fns_wic_states"
        in capsys.readouterr().out
    )
    monkeypatch.setattr(builder, "build", new_figure)
    with pytest.raises(SystemExit, match="changed sources: fns_wic_states"):
        builder.main()
    monkeypatch.setattr(sys, "argv", ["build", "--live"])
    with pytest.raises(SystemExit):
        builder.main()


def test_live_reads_skip_the_download_cache(monkeypatch, tmp_path):
    import hashlib
    import io
    import urllib.request

    builder = _builder()
    url = "https://example.org/replaced-in-place.xlsx"
    cached = tmp_path / hashlib.sha256(url.encode()).hexdigest()[:24]
    cached.write_bytes(b"earlier download")
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda req, timeout: io.BytesIO(b"current")
    )
    assert builder._get(url, tmp_path) == b"earlier download"
    assert builder._get(url, tmp_path, fresh=True) == b"current"


def _manifest(filename: str, sha: str, url: str) -> bytes:
    return (
        "files:\n  2025:\n"
        f"    filename: {filename}\n    sha256: {sha}\n    source_url: {url}\n"
    ).encode()


def test_chronicle_files_must_match_the_pin_and_live_reads_the_publisher(
    monkeypatch, tmp_path
):
    import hashlib

    import pytest

    builder = _builder()
    spec = builder.SOURCES["chronicle_wic"]
    publisher = "https://www.fna.usda.gov/wisummary-11.xlsx"
    pinned = b"the pinned workbook"
    served = {"chronicle": pinned, "publisher": pinned + b" replaced"}
    manifest_sha = {"value": spec["pin_sha256"]}
    calls = []

    def fake_get(url, cache, fresh=False):
        calls.append((url, fresh))
        if url.endswith("manifest.yaml"):
            return _manifest(spec["file"], manifest_sha["value"], publisher)
        return served["publisher" if url == publisher else "chronicle"]

    monkeypatch.setattr(builder, "_get", fake_get)
    monkeypatch.setitem(
        builder.SOURCES,
        "chronicle_wic",
        {**spec, "pin_sha256": hashlib.sha256(pinned).hexdigest()},
    )
    manifest_sha["value"] = builder.SOURCES["chronicle_wic"]["pin_sha256"]
    data, prov = builder._fetch("chronicle_wic", tmp_path)
    assert data == pinned and prov["via"] == "PolicyEngine Chronicle"
    assert prov["publisher_url"] == publisher
    # Live: the publisher's current file, read fresh, flagged as drift.
    drift = []
    calls.clear()
    data, prov = builder._fetch(
        "chronicle_wic", tmp_path, live=True, drift=drift
    )
    assert data == served["publisher"] and drift == ["chronicle_wic"]
    assert (publisher, True) in calls
    assert prov["sha256"] == builder.SOURCES["chronicle_wic"]["pin_sha256"]
    # A Chronicle source not marked live ignores --live.
    assert not builder.SOURCES["chronicle_ssa_5j1"].get("live")
    # A Chronicle commit whose manifest names another file fails. (An
    # all-digit value would parse as a YAML integer and fail the format
    # check first, so use valid hex that differs from the pin.)
    manifest_sha["value"] = "f" * 64
    with pytest.raises(SystemExit, match="Chronicle's manifest gives"):
        builder._fetch("chronicle_wic", tmp_path)
    # So does a Chronicle file that does not match its own manifest.
    manifest_sha["value"] = builder.SOURCES["chronicle_wic"]["pin_sha256"]
    served["chronicle"] = b"swapped"
    with pytest.raises(SystemExit, match="does not match pinned"):
        builder._fetch("chronicle_wic", tmp_path)


def _sheet(name: str, rows: list[list]) -> bytes:
    import io

    import openpyxl

    wb = openpyxl.Workbook()
    wb.active.title = name
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# The 50 states and DC, typed here independently of the builder's list so
# a state dropped from STATES_AND_DC fails the OASDI tests.
FIFTY_STATES_AND_DC = (
    "Alabama",
    "Alaska",
    "Arizona",
    "Arkansas",
    "California",
    "Colorado",
    "Connecticut",
    "Delaware",
    "District of Columbia",
    "Florida",
    "Georgia",
    "Hawaii",
    "Idaho",
    "Illinois",
    "Indiana",
    "Iowa",
    "Kansas",
    "Kentucky",
    "Louisiana",
    "Maine",
    "Maryland",
    "Massachusetts",
    "Michigan",
    "Minnesota",
    "Mississippi",
    "Missouri",
    "Montana",
    "Nebraska",
    "Nevada",
    "New Hampshire",
    "New Jersey",
    "New Mexico",
    "New York",
    "North Carolina",
    "North Dakota",
    "Ohio",
    "Oklahoma",
    "Oregon",
    "Pennsylvania",
    "Rhode Island",
    "South Carolina",
    "South Dakota",
    "Tennessee",
    "Texas",
    "Utah",
    "Vermont",
    "Virginia",
    "Washington",
    "West Virginia",
    "Wisconsin",
    "Wyoming",
)


def _j1_workbook(builder, values: dict) -> bytes:
    rows = [
        ["5.J OASDI Current-Pay Benefits: Geographic Data"],
        [
            "Table 5.J1\u2014Estimated total annual benefits paid, by\xa0type "
            "of benefit: By\xa0state or other area, 2024 (in millions "
            "of\xa0dollars)"
        ],
        ["State or area", None, None, "Total, OASDI", "Retirement"],
        [None, None, "All areas", values["All areas"], 1],
    ]
    rows += [[s, None, None, values[s], 1] for s in FIFTY_STATES_AND_DC]
    rows += [["Outlying areas"], ["Guam", None, None, 313, 230]]
    rows += [
        ["Totals do not necessarily equal the sum of rounded components."]
    ]
    return _sheet("5.J1", rows)


def _j1_page(builder, values: dict) -> bytes:
    cells = "".join(
        f'<tr><th scope="row">{k}</th><td>{v:,}</td></tr>'
        for k, v in values.items()
    )
    return (
        "<table><caption>Table 5.J1\u2014Estimated total annual benefits paid, "
        "by type of benefit: By state or other area, 2024</caption>"
        '<tr><th scope="col">State or area</th><th scope="col">Total, OASDI</th>'
        f"</tr>{cells}</table>"
    ).encode()


def test_oasdi_comes_from_the_workbook_and_must_match_the_web_page():
    import pytest

    builder = _builder()
    assert len(FIFTY_STATES_AND_DC) == 51
    values = {"All areas": 1_000, **{s: 10 for s in FIFTY_STATES_AND_DC}}
    book = _j1_workbook(builder, values)
    all_areas, states = builder.ssa_5j1(book, _j1_page(builder, values))
    assert all_areas == 1_000e6
    assert states == 10e6 * 51
    other = {**values, "Wyoming": 11}
    with pytest.raises(SystemExit, match="disagree on \\['Wyoming'\\]"):
        builder.ssa_5j1(book, _j1_page(builder, other))
    missing = {k: v for k, v in values.items() if k != "Alaska"}
    with pytest.raises(SystemExit, match="missing rows"):
        builder.ssa_5j1(
            _j1_workbook(builder, {**values}), _j1_page(builder, missing)
        )


def test_ssi_comes_from_table_7b1_in_thousands():
    import pytest

    builder = _builder()
    title = (
        "Table 7.B1\u2014Number of recipients of federally administered "
        "payments, December 2024, and total payment amounts for calendar year "
        "2024, by eligibility category and state or other area"
    )
    head = [
        "State or area",
        None,
        None,
        "Number",
        None,
        None,
        None,
        "Total payments (thousands of dollars)\xa0a",
    ]
    sub = [None, None, None, "Total", "Aged", "Blind", "Disabled", "Total"]
    body = [
        [None, None, "All areas", 7, 1, 1, 5, 63_079_493],
        ["Alabama", None, None, 1, 0, 0, 1, 1_150_120],
        [
            "a.",
            "Totals do not necessarily equal the sum of rounded components.",
        ],
    ]
    book = _sheet("7.B1", [["7.B SSI: State Data"], [title], head, sub, *body])
    assert builder.parse_ssa_7b1(book) == 63_079_493_000
    with pytest.raises(SystemExit, match="unexpected title"):
        builder.parse_ssa_7b1(
            _sheet(
                "7.B1",
                [
                    ["x"],
                    [
                        title.replace("2024,", "2023,").replace(
                            "year 2024", "year 2023"
                        )
                    ],
                    head,
                    sub,
                    *body,
                ],
            )
        )
    with pytest.raises(SystemExit):
        builder.parse_ssa_7b1(
            _sheet(
                "7.B1", [["x"], [title], head, [None] * 7 + ["Average"], *body]
            )
        )


def test_parsed_amounts_reject_nan_and_infinity():
    import pytest

    builder = _builder()
    assert builder._num("12.5") == 12.5
    assert builder._num(3) == 3.0
    for bad in ("NaN", "nan", "inf", "-Infinity", float("nan")):
        with pytest.raises(SystemExit):
            builder._num(bad)
