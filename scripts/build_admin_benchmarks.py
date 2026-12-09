"""Build the 2024 administrative benchmarks for Table 7 from pinned sources.

Every value comes from a downloaded source file whose SHA-256 the script checks
before parsing; nothing is typed in by hand. SNAP, SSI, all-areas OASDI and TANF
come from PolicyEngine Chronicle at a pinned commit, which stores the agency
files with their checksums. Chronicle does not yet hold WIC, school meals, SSA's
by-state OASDI table or the IRS refundable-credit outlays, so the script reads
those from the publishers (SSA's page through the Internet Archive, because
ssa.gov refuses scripted requests) with checksums pinned here.

Writes:
- povcalc/data/admin_benchmarks_2024.json (canonical)
- web/public/data/admin_benchmarks_2024.json (the copy the Explorer loads)
- paper/_generated/table7.md (Table 7; the paper includes it)

Usage:
  python scripts/build_admin_benchmarks.py [--cache DIR]   # fetch, verify, parse, write all
  python scripts/build_admin_benchmarks.py --table-only    # rebuild table7.md from committed JSON
The full build needs network access and ``pdftotext`` (poppler) for the IRS PDF.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT_JSON = REPO / "povcalc" / "data" / "admin_benchmarks_2024.json"
WEB_JSON = REPO / "web" / "public" / "data" / "admin_benchmarks_2024.json"
TABLE_MD = REPO / "paper" / "_generated" / "table7.md"
SUMMARY_JSON = REPO / "web" / "public" / "data" / "summary.json"

CHRONICLE_COMMIT = "a9c008d87a856549cda25035a9eff6cb489a8dcb"
CHRONICLE_RAW = f"https://raw.githubusercontent.com/PolicyEngine/chronicle/{CHRONICLE_COMMIT}/"

# Chronicle files take their checksum from Chronicle's own manifest at the
# pinned commit; the others carry a pinned checksum here.
SOURCES = {
    "chronicle_snap": {
        "chronicle_dir": "db/data/usda_snap/fy69_to_current_fy2025",
        "file": "snap-zip-fy69tocurrent-11.zip",
    },
    "chronicle_ssa": {
        "chronicle_dir": "db/data/ssa/annual_statistical_supplement_2025",
        "file": "ssa_oasdi_ssi_2024.csv",
    },
    "chronicle_tanf": {
        "chronicle_dir": "db/data/hhs_acf/tanf_financial_2024",
        "file": "fy-2024-tanf-moe-financial-data.xlsx",
    },
    "fns_wic": {
        "url": "https://www.fns.usda.gov/sites/default/files/resource-files/wisummary-11.xlsx",
        "sha256": "e18388a810f5dccc1313e5877703e222fe328e5107a9601ed20a97e70e15340f",
    },
    "fns_school": {
        "url": "https://www.fns.usda.gov/sites/default/files/resource-files/cncost-11.xlsx",
        "sha256": "cad9ed982521ecd98e1c9959c49ad22535d80589acb29e72d6830e2c2386da67",
    },
    "ssa_5j": {
        "url": (
            "https://web.archive.org/web/20261112032528id_/"
            "https://www.ssa.gov/policy/docs/statcomps/supplement/2025/5j.html"
        ),
        "sha256": "17fc488935123e27bf00e8a051b2d7fb580bca767c0f7bfb53a81c8f2f6c77cb",
        "original_url": "https://www.ssa.gov/policy/docs/statcomps/supplement/2025/5j.html",
        "via": "Internet Archive copy (ssa.gov refuses scripted requests)",
    },
    "irs_afr": {
        "url": "https://www.irs.gov/pub/irs-prior/p5456--112024.pdf",
        "sha256": "d8505f6f22f139fc7bec4461b4019b7785caf1709436ed2bb3cc3c59a2b7706e",
    },
    # IRS updates this page about once a year; when it does, the checksum
    # check fails and the benchmark needs a deliberate update.
    "irs_eitc_stats": {
        "url": (
            "https://www.irs.gov/credits-deductions/individuals/"
            "earned-income-tax-credit/earned-income-tax-credit-statistics"
        ),
        "sha256": "f6f6bcc004ef96f04d881fc21058cae6e48b1b9c63a94776f60bda1f5cc49768",
    },
}

TANF_EXCLUDING = (
    "Basic Assistance (excluding Relative Foster Care Maintenance Payments "
    "and Adoption and Guardianship Subsidies)"
)

STATES_AND_DC = [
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
]

# Table 7 rows, in order: (key in summary.json transfer aggregates, label).
TABLE_ROWS = [
    ("snap", "SNAP"),
    ("ssi", "SSI"),
    ("tanf", "TANF / Cash PA"),
    ("wic", "WIC"),
    ("school_lunch", "School meals"),
    ("housing", "Housing subsidies (capped)"),
    ("eitc", "EITC"),
    ("actc", "Refundable CTC (ACTC)"),
    ("social_security", "Social Security"),
]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _get(url: str, cache: Path) -> bytes:
    dest = cache / hashlib.sha256(url.encode()).hexdigest()[:24]
    if dest.exists():
        return dest.read_bytes()
    req = urllib.request.Request(
        url, headers={"User-Agent": "povcalc-benchmarks/1.0"}
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = resp.read()
    dest.write_bytes(data)
    return data


def _manifest_entry(manifest: str, filename: str) -> dict:
    """Return the ``files`` entry of a Chronicle manifest whose filename matches.

    Reads only the manifest's ``files`` mapping, so a filename mentioned in the
    notes or in another entry can never lend its checksum. Fails if no entry
    matches, an entry lacks a SHA-256, or two entries disagree.
    """
    import yaml

    doc = yaml.safe_load(manifest)
    files = doc.get("files") if isinstance(doc, dict) else None
    if not isinstance(files, dict):
        raise SystemExit("Chronicle manifest has no files mapping")
    matches = [
        e
        for e in files.values()
        if isinstance(e, dict) and e.get("filename") == filename
    ]
    if not matches:
        raise SystemExit(f"Chronicle manifest has no entry for {filename}")
    shas = {str(e.get("sha256", "")) for e in matches}
    if len(shas) != 1 or not re.fullmatch(r"[0-9a-f]{64}", next(iter(shas))):
        raise SystemExit(
            f"Chronicle manifest: bad or conflicting sha256 for {filename}"
        )
    return matches[0]


def _fetch(name: str, cache: Path) -> tuple[bytes, dict]:
    """Download one source, check its checksum, and return (bytes, provenance)."""
    spec = SOURCES[name]
    if "chronicle_dir" in spec:
        manifest = _get(
            CHRONICLE_RAW + spec["chronicle_dir"] + "/manifest.yaml", cache
        ).decode()
        entry = _manifest_entry(manifest, spec["file"])
        want = entry["sha256"]
        data = _get(
            CHRONICLE_RAW + spec["chronicle_dir"] + "/" + spec["file"], cache
        )
        prov = {
            "via": "PolicyEngine Chronicle",
            "chronicle_commit": CHRONICLE_COMMIT,
            "chronicle_path": spec["chronicle_dir"] + "/" + spec["file"],
            "publisher_url": entry.get("download_url")
            or entry.get("source_url"),
        }
    else:
        want = spec["sha256"]
        data = _get(spec["url"], cache)
        prov = {"via": spec.get("via", "publisher"), "url": spec["url"]}
        if "original_url" in spec:
            prov["original_url"] = spec["original_url"]
    got = _sha256(data)
    if got != want:
        raise SystemExit(f"{name}: sha256 {got} does not match pinned {want}")
    prov["sha256"] = got
    return data, prov


def _xlsx_rows(data: bytes, sheet: str | None = None):
    import openpyxl

    wb = openpyxl.load_workbook(
        io.BytesIO(data), data_only=True, read_only=True
    )
    ws = wb[sheet] if sheet else wb.worksheets[0]
    for row in ws.iter_rows(values_only=True):
        yield [c for c in row]


def _norm(cell) -> str:
    return (
        " ".join(str(cell).replace("\xa0", " ").split())
        if cell is not None
        else ""
    )


def _only_row(rows: list, first_cell: str) -> list:
    """The single row whose first cell is ``first_cell``; fails on none or several."""
    hits = [r for r in rows if r and _norm(r[0]) == first_cell]
    if len(hits) != 1:
        raise SystemExit(
            f"expected one row starting {first_cell!r}, found {len(hits)}"
        )
    return hits[0]


def _header_row(rows: list, expected: dict[int, str]) -> int:
    """Index of the row whose cells start with the expected labels; fails if absent."""
    for i, r in enumerate(rows):
        if all(
            len(r) > col and _norm(r[col]).startswith(label)
            for col, label in expected.items()
        ):
            return i
    raise SystemExit(f"header {expected} not found; the source layout changed")


def parse_snap(data: bytes) -> float:
    """FY2024 SNAP benefit cost, US Summary 'Total' row (P-EBT excluded)."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        book = zf.read("FY24.xlsx")
    rows = list(_xlsx_rows(book, "US Summary"))
    _header_row(rows, {0: "Fiscal Year and Month", 3: "Cost"})
    return float(_only_row(rows, "Total")[3])


def parse_ssa_csv(data: bytes) -> dict[str, float]:
    out = {}
    for r in csv.DictReader(io.StringIO(data.decode())):
        if r["period"] == "2024":
            out[r["variable"]] = float(r["value"])
    return out


def parse_tanf(data: bytes, line: str = "Basic Assistance") -> float:
    """FY2024 TANF + MOE spending on one Table A.1 line, all funds."""
    rows = list(_xlsx_rows(data, "A.1 Fed & State by Category"))
    _header_row(rows, {0: "Spending Category", 3: "All Funds"})
    return float(_only_row(rows, line)[3])


def parse_wic(data: bytes) -> float:
    """FY2024 WIC food costs (net of infant formula rebates), millions -> dollars."""
    rows = list(_xlsx_rows(data))
    _header_row(
        rows, {0: "Fiscal Year", 2: "Food Costs (Millions of Dollars)"}
    )
    return float(_only_row(rows, "2024")[2]) * 1e6


def parse_school(data: bytes) -> tuple[float, float, float]:
    """FY2024 NSLP cash, SBP cash and commodity costs, millions -> dollars."""
    rows = list(_xlsx_rows(data))
    head = _header_row(
        rows,
        {
            0: "Fiscal Year",
            1: "Cash Payments National School Lunch",
            2: "Cash Payments School Breakfast",
            7: "Commodity Costs Total",
        },
    )
    if not any(
        "Millions" in _norm(c) for r in rows[head : head + 6] for c in r
    ):
        raise SystemExit("school meals: units row (millions) not found")
    row = _only_row(rows, "2024")
    return float(row[1]) * 1e6, float(row[2]) * 1e6, float(row[7]) * 1e6


def parse_ssa_5j1(data: bytes) -> tuple[float, float]:
    """Table 5.J1 OASDI benefits, 2024: (all areas, 50 states + DC), millions -> dollars."""
    try:
        data = gzip.decompress(data)
    except OSError:
        pass
    text = data.decode("utf-8", "replace")
    start = text.index(
        "Estimated total annual benefits paid, by type of benefit: By state"
    )
    table = text[start : text.index("</table>", start)]
    caption = (
        table[: table.index("</caption>")]
        if "</caption>" in table
        else table[:400]
    )
    if "2024" not in caption:
        raise SystemExit("5.J1: table caption does not name 2024")
    cols = [
        " ".join(re.sub(r"<[^>]+>", " ", c).split())
        for c in re.findall(
            r'<th[^>]*scope="col"[^>]*>(.*?)</th>', table, re.S
        )
    ]
    if cols[:2] != ["State or area", "Total, OASDI"]:
        raise SystemExit(f"5.J1: unexpected columns {cols[:2]}")
    names = re.findall(r'scope="row">([^<]+)</th>', table)
    if len(names) != len(set(n.strip() for n in names)):
        raise SystemExit("5.J1: duplicate row names")
    vals = {
        name.strip(): float(val.replace(",", ""))
        for name, val in re.findall(
            r'scope="row">([^<]+)</th>\s*<td>([\d,]+)</td>', table
        )
    }
    missing = [s for s in STATES_AND_DC if s not in vals]
    if missing:
        raise SystemExit(f"5.J1: missing rows {missing}")
    return vals["All areas"] * 1e6, sum(vals[s] for s in STATES_AND_DC) * 1e6


def parse_irs(data: bytes) -> tuple[float, float]:
    """FY2024 EITC and ACTC refundable outlays, AFR PDF page 157, millions."""
    if not shutil.which("pdftotext"):
        raise SystemExit("pdftotext (poppler) is required to read the IRS AFR")
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(data)
        tmp.flush()
        text = subprocess.run(
            ["pdftotext", "-layout", "-f", "157", "-l", "157", tmp.name, "-"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    if "(In Millions)" not in text:
        raise SystemExit(
            "IRS AFR page 157: units line '(In Millions)' not found"
        )
    years = re.search(
        r"^\s*\(In Millions\)\s+(\d{4})\s+(\d{4})\s*$", text, re.M
    )
    if not years:
        raise SystemExit("IRS AFR page 157: fiscal-year header not found")
    col = [years.group(1), years.group(2)].index("2024")

    def first_number(label: str) -> float:
        hits = re.findall(
            rf"^\s*{label}\s+\$?\s*([\d,]+)\s+\$?\s*([\d,]+)\s*$", text, re.M
        )
        if len(hits) != 1:
            raise SystemExit(
                f"IRS AFR: expected one {label!r} row on PDF page 157"
            )
        return float(hits[0][col].replace(",", "")) * 1e6

    return first_number("Earned Income Tax Credit"), first_number(
        "Additional Child Tax Credit"
    )


def parse_eitc_stats(data: bytes) -> float:
    """Total EITC on tax-year 2024 returns from the IRS EITC statistics table."""
    import html

    text = data.decode("utf-8", "replace")
    cells_by_row = [
        [
            " ".join(html.unescape(re.sub(r"<[^>]+>", " ", c)).split())
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S)
        ]
        for r in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S)
    ]
    header = [
        r for r in cells_by_row if r and r[0].lower().startswith("tax year")
    ]
    if len(header) != 1 or not any("Total EITC" in c for c in header[0]):
        raise SystemExit("IRS EITC statistics: header row not found")
    col = next(i for i, c in enumerate(header[0]) if "Total EITC" in c)
    hits = [r for r in cells_by_row if r and r[0].rstrip("*") == "2024"]
    if len(hits) != 1:
        raise SystemExit("IRS EITC statistics: expected one tax-year 2024 row")
    m = re.fullmatch(r"\$([\d.]+) billion", hits[0][col])
    if not m:
        raise SystemExit(
            f"IRS EITC statistics: unexpected amount {hits[0][col]!r}"
        )
    return float(m.group(1)) * 1e9


def build(cache: Path) -> dict:
    snap_b, snap_p = _fetch("chronicle_snap", cache)
    ssa_b, ssa_p = _fetch("chronicle_ssa", cache)
    tanf_b, tanf_p = _fetch("chronicle_tanf", cache)
    wic_b, wic_p = _fetch("fns_wic", cache)
    sch_b, sch_p = _fetch("fns_school", cache)
    j1_b, j1_p = _fetch("ssa_5j", cache)
    irs_b, irs_p = _fetch("irs_afr", cache)
    eitc_stats_b, eitc_stats_p = _fetch("irs_eitc_stats", cache)

    ssa = parse_ssa_csv(ssa_b)
    oasdi_all, oasdi_states = parse_ssa_5j1(j1_b)
    if abs(oasdi_all - ssa["social_security_benefits"]) > 1e6:
        raise SystemExit(
            "SSA Table 5.J1 all-areas total disagrees with Chronicle"
        )
    nslp, sbp, commodities = parse_school(sch_b)
    eitc, actc = parse_irs(irs_b)

    def row(value, period, concept, publisher, table, prov, note=None):
        return {
            "value_dollars": round(value, 2),
            "value_billions": round(value / 1e9, 1),
            "period": period,
            "concept": concept,
            "publisher": publisher,
            "table": table,
            "source": prov,
            "note": note,
        }

    rows = {
        "snap": row(
            parse_snap(snap_b),
            "FY2024",
            "SNAP benefits issued (excludes P-EBT and administrative costs)",
            "USDA Food and Nutrition Service",
            "SNAP Data Tables, FY24 'US Summary', Total cost",
            snap_p,
        ),
        "ssi": row(
            ssa["ssi_payments"],
            "CY2024",
            "Federally administered SSI payments, all areas (includes federally administered state supplements; excludes state-administered supplements)",
            "Social Security Administration",
            "Annual Statistical Supplement 2025, Table 7.B1",
            ssa_p,
        ),
        "tanf": row(
            parse_tanf(tanf_b, TANF_EXCLUDING),
            "FY2024",
            "TANF and state MOE expenditures on basic assistance, excluding relative foster care maintenance payments and adoption and guardianship subsidies, all funds",
            "HHS Administration for Children and Families",
            "TANF and MOE Financial Data FY2024, Table A.1",
            tanf_p,
            "CPS ASEC public assistance (PAW_VAL) also counts general assistance, emergency and diversion payments, and refugee cash assistance; ACF counts emergency and diversion payments outside basic assistance.",
        ),
        "wic": row(
            parse_wic(wic_b),
            "FY2024",
            "WIC food costs, net of infant formula rebates (excludes nutrition services and administration)",
            "USDA Food and Nutrition Service",
            "WIC Program Participation and Costs",
            wic_p,
        ),
        "school_lunch": row(
            nslp + sbp,
            "FY2024",
            "Federal cash payments for the National School Lunch Program (lunches and snacks) and the School Breakfast Program; excludes commodities",
            "USDA Food and Nutrition Service",
            "Federal Cost of School Food Programs",
            sch_p,
            "CPS ASEC SPM_SCHLUNCH values lunches at USDA reimbursement plus commodity rates, assigns no value to breakfasts or snacks, and adds Summer EBT for households in participating states that report it but not SNAP.",
        ),
        "housing": None,
        "eitc": row(
            eitc,
            "FY2024",
            "EITC payments in excess of tax liability (refundable outlays)",
            "Internal Revenue Service",
            "FY2024 Agency Financial Report, p. 149 (PDF p. 157)",
            irs_p,
            "Total EITC on tax-year 2024 returns (IRS administrative data, EITC statistics page) is in tax_year_2024_total_dollars.",
        ),
        "actc": row(
            actc,
            "FY2024",
            "ACTC payments in excess of tax liability (refundable outlays)",
            "Internal Revenue Service",
            "FY2024 Agency Financial Report, p. 149 (PDF p. 157)",
            irs_p,
        ),
        "social_security": row(
            oasdi_states,
            "CY2024",
            "OASDI benefits paid to residents of the 50 states and DC",
            "Social Security Administration",
            "Annual Statistical Supplement 2025, Table 5.J1 (sum of state rows)",
            j1_p,
            f"All areas, including territories and beneficiaries abroad: ${oasdi_all / 1e9:,.1f}B (Chronicle).",
        ),
    }
    rows["school_lunch"]["nslp_cash_dollars"] = round(nslp, 2)
    rows["school_lunch"]["commodity_dollars"] = round(commodities, 2)
    rows["tanf"]["basic_assistance_all_dollars"] = round(parse_tanf(tanf_b), 2)
    rows["eitc"]["tax_year_2024_total_dollars"] = round(
        parse_eitc_stats(eitc_stats_b), 2
    )
    rows["eitc"]["tax_year_2024_total_source"] = eitc_stats_p
    rows["social_security"]["all_areas_dollars"] = round(oasdi_all, 2)
    bench = {
        "generated_by": "scripts/build_admin_benchmarks.py",
        "reference_year": 2024,
        "chronicle_commit": CHRONICLE_COMMIT,
        "housing_note": (
            "No administrative total measures the Census-modeled SPM housing subsidy, "
            "which Census values as market rent minus the total tenant payment and caps "
            "at the housing portion of the applicable SPM threshold minus that payment; "
            "HUD outlays do not reflect this cap."
        ),
        "rows": rows,
    }
    bench["explorer_note"] = plain(caption(bench))
    return bench


def _money(x: float) -> str:
    return f"\\${x:,.1f}B"


def caption(bench: dict) -> str:
    """Table 7's caption (Pandoc markdown with citations), from the benchmark rows."""
    rows = bench["rows"]
    nslp = rows["school_lunch"]["nslp_cash_dollars"] / 1e9
    oasdi_all = rows["social_security"]["all_areas_dollars"] / 1e9
    tanf_all = rows["tanf"]["basic_assistance_all_dollars"] / 1e9
    eitc_ty = rows["eitc"]["tax_year_2024_total_dollars"] / 1e9
    return (
        "2024 aggregate weighted program dollars (\\$B) in CPS ASEC (reported receipt; "
        "EITC and ACTC from the Census Tax Model), PolicyEngine US simulated on CPS ASEC "
        "inputs (SNAP, SSI, TANF, WIC, and school meals at full take-up among units "
        "PolicyEngine US models as eligible; EITC and ACTC computed; CPS housing subsidies "
        "and Social Security passed through unchanged), and administrative totals for the "
        "period shown: SNAP benefits [@usda2026snap]; federally administered SSI payments, "
        "including federally administered state supplements, and OASDI benefits paid to "
        "residents of the 50 states and DC [@ssa2025supplement] (all areas, including "
        f"territories and beneficiaries abroad: {_money(round(oasdi_all, 1))}); federal TANF "
        "and state MOE spending on basic assistance, excluding relative foster care "
        "maintenance payments and adoption and guardianship subsidies [@acf2026tanf2024] "
        f"(including them: {_money(round(tanf_all, 1))}); WIC food costs net of infant "
        "formula rebates [@usda2026wic]; federal cash payments for the National School "
        "Lunch Program (lunches and snacks) and the School Breakfast Program, excluding "
        "USDA Foods [@usda2026schoolfood] (National School Lunch Program alone: "
        f"{_money(round(nslp, 1))}); and EITC and ACTC refundable outlays, the payments in "
        "excess of tax liability [@irs2024afr]. SNAP, SSI, and TANF come from PolicyEngine "
        "Chronicle [@policyengine2026chronicle]; `scripts/build_admin_benchmarks.py` "
        "downloads each source, checks its checksum, and builds this table. No "
        "administrative total matches the Census-modeled housing subsidy: Census values it "
        "as market rent minus the total tenant payment and caps it at the housing portion "
        "of the applicable SPM threshold minus that payment [@census2025spmtechdoc], a cap "
        "HUD outlays do not reflect. For the CPS ASEC school lunch value, Census gives each "
        "child reported as usually eating school lunch the USDA reimbursement rate plus "
        "commodity value for every day of the school year, assigns no value to breakfasts "
        "or snacks, and adds Summer EBT (\\$120 per child in 2024) for households in "
        "participating states that report it but not SNAP [@census2025p60287; "
        "@shrider2023schoollunch]. The CPS ASEC public assistance amount (`PAW_VAL`) "
        "includes general assistance, emergency and diversion payments, and refugee cash "
        "assistance along with TANF; ACF counts emergency and diversion payments outside "
        "basic assistance. The CPS ASEC's EITC and ACTC values are Census Tax Model "
        "estimates of total credits, not survey reports; IRS administrative data count "
        f"{_money(round(eitc_ty, 1))} of EITC on tax-year 2024 returns, after math-error "
        "corrections and before amended returns, examinations, or other adjustments "
        "[@irs2026eitcstats]."
    )


def plain(text: str) -> str:
    """The caption without citations or Markdown escapes, for the Explorer."""
    text = re.sub(r" \[@[^\]]+\]", "", text)
    return text.replace("\\$", "$").replace("`", "")


def render_table(bench: dict, summary: dict) -> str:
    """Table 7 and its caption, from summary.json and the benchmark JSON."""
    agg = summary["transfer_aggregates_billions"]["2024"]
    cps, pe = agg["cps_reported"], agg["pe_statutory"]
    rows = bench["rows"]
    lines = [
        "<!-- Generated by scripts/build_admin_benchmarks.py; do not edit. -->",
        "",
        "| 2024 Program | CPS ASEC Estimates | PE US Simulated (CPS) | Administrative Benchmark | Period |",
        "|---|---:|---:|---:|---|",
    ]
    for key, label in TABLE_ROWS:
        r = rows.get(key)
        admin = _money(r["value_billions"]) if r else "n/a"
        period = r["period"] if r else "—"
        lines.append(
            f"| {label} | {_money(cps[key])} | {_money(pe[key])} | {admin} | {period} |"
        )
    return "\n".join(lines) + "\n\n: " + caption(bench) + " {#tbl-admin}\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--table-only", action="store_true")
    ap.add_argument(
        "--check",
        action="store_true",
        help="rebuild from the pinned sources and fail if the committed files differ",
    )
    args = ap.parse_args()
    summary = json.loads(SUMMARY_JSON.read_text())
    if args.check:
        cache = args.cache or Path(tempfile.mkdtemp(prefix="povcalc-bench-"))
        cache.mkdir(parents=True, exist_ok=True)
        text = json.dumps(build(cache), indent=2) + "\n"
        stale = [
            str(path.relative_to(REPO))
            for path, want in (
                (OUT_JSON, text),
                (WEB_JSON, text),
                (TABLE_MD, render_table(json.loads(text), summary)),
            )
            if path.read_text() != want
        ]
        if stale:
            raise SystemExit(
                "Committed benchmark files differ from a rebuild from the pinned sources: "
                + ", ".join(stale)
            )
        print("Benchmark files match a rebuild from the pinned sources.")
        return
    if args.table_only:
        bench = json.loads(OUT_JSON.read_text())
    else:
        cache = args.cache or Path(tempfile.mkdtemp(prefix="povcalc-bench-"))
        cache.mkdir(parents=True, exist_ok=True)
        bench = build(cache)
        text = json.dumps(bench, indent=2) + "\n"
        OUT_JSON.write_text(text)
        WEB_JSON.write_text(text)
    TABLE_MD.parent.mkdir(parents=True, exist_ok=True)
    TABLE_MD.write_text(render_table(bench, summary))
    for key, label in TABLE_ROWS:
        r = bench["rows"].get(key)
        print(
            f"{label:28s} {('$%.1fB %s' % (r['value_billions'], r['period'])) if r else 'n/a'}"
        )


if __name__ == "__main__":
    main()
