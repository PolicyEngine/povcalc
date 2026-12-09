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
import datetime as dt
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
}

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


def _manifest_entry(manifest: str, filename: str) -> dict[str, str]:
    """Return the scalar fields of the manifest entry whose filename matches.

    Chronicle manifests list each file as an indented mapping with
    ``filename``, ``sha256`` and URLs. Only that entry's own fields are read,
    so another file's checksum can never be used.
    """
    lines = manifest.splitlines()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped != f"filename: {filename}":
            continue
        indent = len(line) - len(line.lstrip())
        # The entry starts at the first line with this indent above the match
        # and runs until a line with a smaller indent.
        start = i
        while start > 0:
            prev = lines[start - 1]
            if prev.strip() and len(prev) - len(prev.lstrip()) < indent:
                break
            start -= 1
        fields: dict[str, str] = {}
        for entry_line in lines[start:]:
            if (
                entry_line.strip()
                and len(entry_line) - len(entry_line.lstrip()) < indent
            ):
                if fields:
                    break
                continue
            if len(entry_line) - len(entry_line.lstrip()) != indent:
                continue
            key, _, value = entry_line.strip().partition(":")
            if value.strip():
                fields[key] = value.strip().strip("'\"")
        if re_sha.fullmatch(fields.get("sha256", "")):
            return fields
    raise SystemExit(f"Chronicle manifest has no sha256 for {filename}")


re_sha = re.compile(r"[0-9a-f]{64}")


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


def _first_row(rows, first_cell: str):
    for row in rows:
        if row and row[0] is not None and str(row[0]).strip() == first_cell:
            return row
    raise SystemExit(f"row starting {first_cell!r} not found")


def parse_snap(data: bytes) -> float:
    """FY2024 SNAP benefit cost, US Summary 'Total' row (P-EBT excluded)."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        book = zf.read("FY24.xlsx")
    row = _first_row(_xlsx_rows(book, "US Summary"), "Total")
    return float(row[3])


def parse_ssa_csv(data: bytes) -> dict[str, float]:
    out = {}
    for r in csv.DictReader(io.StringIO(data.decode())):
        if r["period"] == "2024":
            out[r["variable"]] = float(r["value"])
    return out


def parse_tanf(data: bytes) -> float:
    """FY2024 TANF + MOE 'Basic Assistance', all funds (Table A.1)."""
    row = _first_row(
        _xlsx_rows(data, "A.1 Fed & State by Category"), "Basic Assistance"
    )
    return float(row[3])


def parse_wic(data: bytes) -> float:
    """FY2024 WIC food costs (net of infant formula rebates), millions."""
    row = _first_row(_xlsx_rows(data), "2024")
    return float(row[2]) * 1e6


def parse_school(data: bytes) -> tuple[float, float]:
    """FY2024 NSLP and SBP cash payments, millions -> dollars."""
    for row in _xlsx_rows(data):
        if row and row[0] is not None and str(row[0]).strip() == "2024":
            return float(row[1]) * 1e6, float(row[2]) * 1e6
    raise SystemExit("school meals: FY2024 row not found")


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

    def first_number(label: str) -> float:
        m = re.search(rf"^\s*{label}\s+\$?\s*([\d,]+)", text, re.M)
        if not m:
            raise SystemExit(f"IRS AFR: {label!r} not found on PDF page 157")
        return float(m.group(1).replace(",", "")) * 1e6

    return first_number("Earned Income Tax Credit"), first_number(
        "Additional Child Tax Credit"
    )


def build(cache: Path) -> dict:
    snap_b, snap_p = _fetch("chronicle_snap", cache)
    ssa_b, ssa_p = _fetch("chronicle_ssa", cache)
    tanf_b, tanf_p = _fetch("chronicle_tanf", cache)
    wic_b, wic_p = _fetch("fns_wic", cache)
    sch_b, sch_p = _fetch("fns_school", cache)
    j1_b, j1_p = _fetch("ssa_5j", cache)
    irs_b, irs_p = _fetch("irs_afr", cache)

    ssa = parse_ssa_csv(ssa_b)
    oasdi_all, oasdi_states = parse_ssa_5j1(j1_b)
    if abs(oasdi_all - ssa["social_security_benefits"]) > 1e6:
        raise SystemExit(
            "SSA Table 5.J1 all-areas total disagrees with Chronicle"
        )
    nslp, sbp = parse_school(sch_b)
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
            "Federally administered SSI payments, all areas (includes federally administered state supplements)",
            "Social Security Administration",
            "Annual Statistical Supplement 2025, Table 7.B1",
            ssa_p,
        ),
        "tanf": row(
            parse_tanf(tanf_b),
            "FY2024",
            "TANF and state MOE expenditures on basic assistance, all funds",
            "HHS Administration for Children and Families",
            "TANF and MOE Financial Data FY2024, Table A.1",
            tanf_p,
            "CPS ASEC public assistance (PAW_VAL) also counts general assistance.",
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
            "Federal cash payments for school lunch (NSLP) and breakfast (SBP); excludes commodities",
            "USDA Food and Nutrition Service",
            "Federal Cost of School Food Programs",
            sch_p,
            f"CPS ASEC values school lunch only (SPM_SCHLUNCH); NSLP cash payments alone were ${nslp / 1e9:.1f}B.",
        ),
        "housing": None,
        "eitc": row(
            eitc,
            "FY2024",
            "EITC payments in excess of tax liability (refundable outlays)",
            "Internal Revenue Service",
            "FY2024 Agency Financial Report, p. 149 (PDF p. 157)",
            irs_p,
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
    rows["social_security"]["all_areas_dollars"] = round(oasdi_all, 2)
    return {
        "generated_by": "scripts/build_admin_benchmarks.py",
        "generated_on": dt.date.today().isoformat(),
        "reference_year": 2024,
        "chronicle_commit": CHRONICLE_COMMIT,
        "housing_note": (
            "No administrative total measures the Census-modeled SPM housing subsidy, "
            "which Census caps at the shelter portion of the threshold; HUD outlays are uncapped."
        ),
        "rows": rows,
    }


def _money(x: float) -> str:
    return f"\\${x:,.1f}B"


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
    nslp = rows["school_lunch"]["nslp_cash_dollars"] / 1e9
    oasdi_all = rows["social_security"]["all_areas_dollars"] / 1e9
    caption = (
        ": 2024 aggregate weighted program dollars (\\$B) in CPS ASEC (reported receipt; "
        "EITC and ACTC from the Census Tax Model), PolicyEngine US simulated on CPS ASEC "
        "inputs (SNAP, SSI, TANF, WIC, and school meals at full take-up among units "
        "PolicyEngine US models as eligible; EITC and ACTC computed; CPS housing subsidies "
        "and Social Security passed through unchanged), and administrative totals for the "
        "period shown: SNAP benefits [@usda2026snap]; federally administered SSI payments, "
        "including state supplements, and OASDI benefits paid to residents of the 50 states "
        f"and DC [@ssa2025supplement] (all areas, including territories and beneficiaries "
        f"abroad: {_money(round(oasdi_all, 1))}); TANF and state MOE spending on basic "
        "assistance [@acf2026tanf2024]; WIC food costs net of infant formula rebates "
        "[@usda2026wic]; federal cash payments for school lunch and breakfast "
        f"[@usda2026schoolfood] (lunch alone: {_money(round(nslp, 1))}); and EITC and ACTC "
        "refundable outlays, the payments in excess of tax liability [@irs2024afr]. SNAP, "
        "SSI, and TANF come from PolicyEngine Chronicle [@policyengine2026chronicle]; "
        "`scripts/build_admin_benchmarks.py` downloads each source, checks its checksum, "
        "and builds this table. No administrative total matches the Census-modeled housing "
        "subsidy, which Census caps at the housing portion of the threshold. The CPS ASEC "
        "values school lunch only and counts general assistance with TANF. Its EITC and "
        "ACTC values are Census Tax Model estimates of total credits, not survey reports; "
        "IRS statistics put total EITC for tax year 2024 at \\$70.6B [@irs2026eitcstats]. "
        "{#tbl-admin}"
    )
    return "\n".join(lines) + "\n\n" + caption + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--table-only", action="store_true")
    args = ap.parse_args()
    summary = json.loads(SUMMARY_JSON.read_text())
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
