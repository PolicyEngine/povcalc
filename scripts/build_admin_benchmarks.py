"""Build the 2024 administrative benchmarks for Table 7 from pinned sources.

Every value comes from a downloaded source file whose SHA-256 the script checks
before parsing; nothing is typed in by hand. SNAP, SSI, OASDI, TANF, WIC and
school meal totals come from PolicyEngine Chronicle at a pinned commit, which
stores the agency files with their checksums; each must also match the checksum
pinned here, so a later Chronicle commit cannot swap a file unnoticed. Chronicle
does not yet hold FNS's state WIC food costs or monthly school lunch table, the
IRS credit figures or Census's Summer EBT rule, so the script reads those from
the publishers with checksums pinned here: Census's P60-287 through a fixed
Internet Archive copy. USDA replaces its workbooks in place each month and IRS
edits its pages, so for those the script reads copies committed under
data/admin_benchmark_sources/ (for an IRS page, the passage it parses), checked
against the same pins. With --check, --live downloads the publishers' current
files instead (never from --cache), for those copies and for the Chronicle
files USDA replaces in place: the check fails if a source cannot be read or
parsed, or if any value in the rebuilt benchmark files changes, printed in
Table 7 or not; it only warns when a publisher replaced a file but the rebuilt
files are identical.

Writes:
- povcalc/data/admin_benchmarks_2024.json (canonical)
- web/public/data/admin_benchmarks_2024.json (the copy the Explorer loads)
- paper/_generated/table7.md (Table 7; the paper includes it)

Usage:
  python scripts/build_admin_benchmarks.py [--cache DIR]   # fetch, verify, parse, write all
  python scripts/build_admin_benchmarks.py --table-only    # rebuild table7.md from committed JSON
  python scripts/build_admin_benchmarks.py --check         # fail if a rebuild differs
  python scripts/build_admin_benchmarks.py --check --live  # same, from the publishers' current files
The full build needs network access and ``pdftotext`` (poppler) for the PDFs.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT_JSON = REPO / "povcalc" / "data" / "admin_benchmarks_2024.json"
WEB_JSON = REPO / "web" / "public" / "data" / "admin_benchmarks_2024.json"
TABLE_MD = REPO / "paper" / "_generated" / "table7.md"
SUMMARY_JSON = REPO / "web" / "public" / "data" / "summary.json"
SNAPSHOTS = REPO / "data" / "admin_benchmark_sources"

CHRONICLE_COMMIT = "b60788720c8fa67209b888ba31e10d4de015ed56"
CHRONICLE_RAW = f"https://raw.githubusercontent.com/PolicyEngine/chronicle/{CHRONICLE_COMMIT}/"

# A Chronicle file must match both Chronicle's own manifest at the pinned
# commit and ``pin_sha256``. ``live`` marks a file USDA replaces in place each
# month: --live compares the publisher's current copy, at the URL Chronicle's
# manifest records. The other sources carry a pinned checksum here.
SOURCES = {
    "chronicle_snap": {
        "chronicle_dir": "db/data/usda_snap/fy69_to_current_fy2025",
        "file": "snap-zip-fy69tocurrent-11.zip",
        "pin_sha256": "3feaab40ff04c232351fb5cd4f74378cd071c061f87c5e71e4c2e0b1f601a611",
        "live": True,
    },
    # Chronicle's hand-extracted SSA file; the build checks the 7.B1 and 5.J1
    # workbooks against it.
    "chronicle_ssa": {
        "chronicle_dir": "db/data/ssa/annual_statistical_supplement_2025",
        "file": "ssa_oasdi_ssi_2024.csv",
        "pin_sha256": "ebc5a7327f818e3fe21c51d1cffe6f80f585e468802d3948dc2cfbf7a0cc384b",
    },
    "chronicle_ssi_7b1": {
        "chronicle_dir": "db/data/ssa/ssi_table_7b1_2024",
        "file": "7b.xlsx",
        "pin_sha256": "6363d2efb1e9f76a672ef380ad41e6a2426ebe63c86a31d5dd78534a3aa31bd6",
    },
    "chronicle_ssa_5j1": {
        "chronicle_dir": "db/data/ssa/oasdi_table_5j1_2024",
        "file": "5j.xlsx",
        "pin_sha256": "d3bf5467192e52505d1442ba203c03ef0c0909d6332320d98f0d9cfad3cbd755",
    },
    # The Internet Archive's copy of SSA's 5.J web page, decoded; the build
    # requires it to agree with the workbook. The gzip bytes the archive served
    # hash to 17fc4889..., the pin povcalc used before Chronicle held them.
    "chronicle_ssa_5j1_page": {
        "chronicle_dir": "db/data/ssa/oasdi_table_5j1_2024",
        "file": "5j_wayback_20261112032528.html",
        "pin_sha256": "6a569c4a89cc8cb7c0c5b171acc71252b04d25dc7fbf32357189ece70d48fe85",
    },
    "chronicle_tanf": {
        "chronicle_dir": "db/data/hhs_acf/tanf_financial_2024",
        "file": "fy-2024-tanf-moe-financial-data.xlsx",
        "pin_sha256": "e14c29171ac508247fb95119caf9af3c1db1ca04865b3b182556c2b48459e2ba",
    },
    "chronicle_wic": {
        "chronicle_dir": "db/data/usda_fns/wic_program_participation_costs",
        "file": "wisummary-11.xlsx",
        "pin_sha256": "e18388a810f5dccc1313e5877703e222fe328e5107a9601ed20a97e70e15340f",
        "live": True,
    },
    "chronicle_school": {
        "chronicle_dir": "db/data/usda_fns/school_food_program_costs",
        "file": "cncost-11.xlsx",
        "pin_sha256": "cad9ed982521ecd98e1c9959c49ad22535d80589acb29e72d6830e2c2386da67",
        "live": True,
    },
    # USDA replaces these workbooks in place each month ("Data as of ..."), so
    # the build reads the copies in data/admin_benchmark_sources/ (``snapshot``)
    # that match the pins; --live compares the publisher's current file.
    "fns_wic_states": {
        "url": "https://www.fns.usda.gov/sites/default/files/resource-files/24wicfood-costs-11.xlsx",
        "sha256": "81d21e29ec5544a2c8da834ba6fbd1eaa287b95120733b3774ce0abe30950990",
        "snapshot": "24wicfood-costs-11.xlsx",
    },
    "fns_nslp": {
        "url": "https://www.fns.usda.gov/sites/default/files/resource-files/36slmonthly-11.xlsx",
        "sha256": "8dd4ebc3a18edf29e9706489e68d39a4f9aeb35dec2251d911ef01a7664f613b",
        "snapshot": "36slmonthly-11.xlsx",
    },
    "census_p60_287": {
        "url": (
            "https://web.archive.org/web/20261116132853id_/"
            "https://www2.census.gov/library/publications/2025/demo/p60-287.pdf"
        ),
        "sha256": "b99624bfd024a4f9396594d23a845d5bd581f8094401a3b469aa0a3fb6c799d1",
        "original_url": "https://www2.census.gov/library/publications/2025/demo/p60-287.pdf",
        "via": "Internet Archive copy (fixed bytes)",
    },
    "irs_afr": {
        "url": "https://www.irs.gov/pub/irs-prior/p5456--112024.pdf",
        "sha256": "d8505f6f22f139fc7bec4461b4019b7785caf1709436ed2bb3cc3c59a2b7706e",
    },
    # IRS pages change their navigation often, so for this one the checksum
    # covers the extracted passage the parser reads, not the whole page, and
    # the snapshot holds that passage.
    "irs_eitc_stats": {
        "url": (
            "https://www.irs.gov/credits-deductions/individuals/"
            "earned-income-tax-credit/earned-income-tax-credit-statistics"
        ),
        "passage": "eitc_stats",
        "passage_sha256": "0f0b484d92e9db7b936fcefc0e9c1c2da9e85c8ef49e59498ea1174b26c9790d",
        "snapshot": "irs_eitc_statistics_passage.txt",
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

# Territories in each program's national total. Puerto Rico, American Samoa and
# the Northern Mariana Islands get nutrition block grants instead of SNAP.
SNAP_TERRITORIES = ["Guam", "Virgin Islands"]
WIC_TERRITORIES = [
    "American Samoa",
    "Guam",
    "Northern Marianas",
    "Puerto Rico",
    "Virgin Islands",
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


def _get(url: str, cache: Path, fresh: bool = False) -> bytes:
    """Download ``url``, reusing the copy in ``cache`` unless ``fresh`` is set.

    ``fresh`` is for files a publisher replaces in place: the live check must
    see what the publisher serves now, not an earlier run's download.
    """
    dest = cache / hashlib.sha256(url.encode()).hexdigest()[:24]
    if dest.exists() and not fresh:
        return dest.read_bytes()
    req = urllib.request.Request(
        url, headers={"User-Agent": "povcalc-benchmarks/1.0"}
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = resp.read()
            break
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == 2:
                raise SystemExit(f"could not download {url}: {e}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == 2:
                raise SystemExit(f"could not download {url}: {e}") from e
        time.sleep(15 * (attempt + 1))
    dest.write_bytes(data)
    return data


def _manifest_entry(manifest: str, filename: str) -> dict:
    """Return the ``files`` entry of a Chronicle manifest whose filename matches.

    Reads only the manifest's ``files`` mapping, so a filename mentioned in the
    notes or in another entry can never lend its checksum. Fails if no entry
    matches, an entry lacks a SHA-256, the entries disagree on it, or they give
    no publisher URL or conflicting ones.
    """
    import yaml

    class UniqueKeys(yaml.SafeLoader):
        pass

    def mapping(loader, node, deep=False):
        keys = [loader.construct_object(k, deep=deep) for k, _ in node.value]
        dup = {k for k in keys if keys.count(k) > 1}
        if dup:
            raise SystemExit(
                f"Chronicle manifest: duplicate keys {sorted(dup)}"
            )
        return loader.construct_mapping(node, deep=deep)

    UniqueKeys.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping
    )

    def is_url(u) -> bool:
        if not isinstance(u, str) or re.search(r"\s", u):
            return False
        try:
            parts = urllib.parse.urlsplit(u)
            parts.port  # raises ValueError for a malformed port
        except ValueError:
            return False
        return parts.scheme in ("http", "https") and bool(parts.hostname)

    doc = yaml.load(manifest, Loader=UniqueKeys)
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
    for e in matches:
        for field in ("download_url", "source_url"):
            if field in e and not is_url(e[field]):
                raise SystemExit(
                    f"Chronicle manifest: {field} for {filename} is not a URL"
                )
    urls = {
        e["download_url"] if "download_url" in e else e["source_url"]
        for e in matches
        if "download_url" in e or "source_url" in e
    }
    if len(urls) != 1 or not is_url(next(iter(urls))):
        raise SystemExit(
            f"Chronicle manifest: missing or conflicting publisher URL for {filename}"
        )
    lists = [e.get("source_urls", []) for e in matches]
    if not all(isinstance(x, list) and all(map(is_url, x)) for x in lists):
        raise SystemExit(
            f"Chronicle manifest: source_urls for {filename} is not a list of URLs"
        )
    return {
        "sha256": next(iter(shas)),
        "publisher_url": next(iter(urls)),
        "publisher_urls": sorted({u for x in lists for u in x}),
    }


def _page_text(data: bytes) -> str:
    """Visible text of an HTML page, whitespace collapsed."""
    import html

    try:
        data = gzip.decompress(data)
    except OSError:
        pass
    text = re.sub(
        r"<(script|style)[^>]*>.*?</\1>",
        " ",
        data.decode("utf-8", "replace"),
        flags=re.S,
    )
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def _between(text: str, start: str, end: str) -> str:
    """The one passage from ``start`` through ``end``; fails if absent or repeated."""
    i = text.find(start)
    if i < 0 or text.find(start, i + 1) >= 0:
        raise SystemExit(f"expected one passage starting {start[:50]!r}")
    j = text.find(end, i)
    if j < 0:
        raise SystemExit(f"passage starting {start[:50]!r} has no end")
    return text[i : j + len(end)]


def passage_eitc_stats(data: bytes) -> str:
    """The IRS EITC statistics table, its scope note and its starred footnote."""
    return _between(
        _page_text(data),
        "Earned Income Tax Credit statistics are estimates based on samples.",
        "Compliance Data Warehouse (CDW).",
    )


PASSAGES = {"eitc_stats": passage_eitc_stats}


def _fetch(
    name: str, cache: Path, live: bool = False, drift: list | None = None
) -> tuple[bytes, dict]:
    """Read one source, check its checksum, and return (bytes, provenance).

    A source with a ``snapshot`` is read from data/admin_benchmark_sources/
    unless ``live`` is set, and a Chronicle source marked ``live`` from
    Chronicle unless ``live`` is set. In live mode a publisher file that no
    longer matches its pin is still parsed, and its name goes on ``drift``, so
    the caller can tell a changed file from a changed figure.
    """
    spec = SOURCES[name]
    if "chronicle_dir" in spec:
        manifest = _get(
            CHRONICLE_RAW + spec["chronicle_dir"] + "/manifest.yaml", cache
        ).decode()
        entry = _manifest_entry(manifest, spec["file"])
        want = spec["pin_sha256"]
        if entry["sha256"] != want:
            raise SystemExit(
                f"{name}: Chronicle's manifest gives sha256 {entry['sha256']}, "
                f"not the pinned {want}"
            )
        from_publisher = live and spec.get("live", False)
        if from_publisher:
            data = _get(entry["publisher_url"], cache, fresh=True)
        else:
            data = _get(
                CHRONICLE_RAW + spec["chronicle_dir"] + "/" + spec["file"],
                cache,
            )
        prov = {
            "via": "PolicyEngine Chronicle",
            "chronicle_commit": CHRONICLE_COMMIT,
            "chronicle_path": spec["chronicle_dir"] + "/" + spec["file"],
            "publisher_url": entry["publisher_url"],
        }
        if entry["publisher_urls"]:
            prov["publisher_urls"] = entry["publisher_urls"]
        got = _sha256(data)
        if got != want:
            if from_publisher and drift is not None:
                drift.append(name)
            else:
                raise SystemExit(
                    f"{name}: sha256 {got} does not match pinned {want}"
                )
        prov["sha256"] = want
        return data, prov
    key = "passage_sha256" if "passage" in spec else "sha256"
    want = spec[key]
    if "snapshot" in spec and not live:
        data = (SNAPSHOTS / spec["snapshot"]).read_bytes()
        if "passage" in spec:
            # Passage snapshots end with one newline that the passage lacks
            # (CRLF if a checkout converted it; .gitattributes pins LF).
            data = data.removesuffix(b"\n").removesuffix(b"\r")
    else:
        data = _get(spec["url"], cache, fresh=live and "snapshot" in spec)
        if "passage" in spec:
            data = PASSAGES[spec["passage"]](data).encode()
    got = _sha256(data)
    if got != want:
        if live and drift is not None and "snapshot" in spec:
            drift.append(name)
        else:
            raise SystemExit(
                f"{name}: {key} {got} does not match pinned {want}"
            )
    prov = {"via": spec.get("via", "publisher"), "url": spec["url"]}
    if "original_url" in spec:
        prov["original_url"] = spec["original_url"]
    if "snapshot" in spec:
        prov["snapshot"] = (
            (SNAPSHOTS / spec["snapshot"]).relative_to(REPO).as_posix()
        )
    prov[key] = want
    return data, prov


def _xlsx_rows(data: bytes, sheet: str | None = None):
    import openpyxl

    wb = openpyxl.load_workbook(
        io.BytesIO(data), data_only=True, read_only=True
    )
    ws = wb[sheet] if sheet else wb.worksheets[0]
    for row in ws.iter_rows(values_only=True):
        yield [c for c in row]


def _num(value) -> float:
    """Parse a published amount, rejecting NaN and infinities.

    float() accepts the strings "NaN" and "inf", and NaN compares false
    with everything, so a non-finite cell would slip through every
    cross-check below.
    """
    out = float(value)
    if not math.isfinite(out):
        raise SystemExit(f"non-finite amount in a source file: {value!r}")
    return out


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
    """Index of the one row whose cells equal the expected labels; fails otherwise."""
    hits = [
        i
        for i, r in enumerate(rows)
        if all(
            len(r) > col and _norm(r[col]) == label
            for col, label in expected.items()
        )
    ]
    if len(hits) != 1:
        raise SystemExit(
            f"header {expected} found {len(hits)} times; the source layout changed"
        )
    return hits[0]


SNAP_TITLE = (
    "SNAP Monthly State Participation and Benefit Summary P-EBT/Other Excluded "
    "- Public Data, Fiscal Year {fy}"
)


def _snap_sheet(wb, sheet: str, fy: int) -> list:
    """Rows of one sheet of FNS's SNAP workbook for fiscal year ``fy``.

    Fails unless the sheet's title names that year and excludes P-EBT, and its
    header has the cost column.
    """
    rows = [list(r) for r in wb[sheet].iter_rows(values_only=True)]
    title = SNAP_TITLE.format(fy=fy)
    if [_norm(r[0]) for r in rows[:5] if r].count(title) != 1:
        raise SystemExit(f"SNAP {sheet}: title is not {title!r}")
    _header_row(rows, {0: "Fiscal Year and Month", 3: "Cost"})
    return rows


def parse_snap(data: bytes) -> tuple[float, dict[str, float]]:
    """FY2024 SNAP benefit cost (P-EBT excluded) and each state's or territory's cost.

    Reads the US Summary 'Total' row and every state block on the regional
    sheets, and fails unless the blocks cover exactly the states, DC and
    SNAP_TERRITORIES, once each, and add up to the US total.
    """
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        book = zf.read("FY24.xlsx")
    import openpyxl

    wb = openpyxl.load_workbook(
        io.BytesIO(book), data_only=True, read_only=True
    )
    us = _snap_sheet(wb, "US Summary", 2024)
    total = _num(_only_row(us, "Total")[3])
    by_area: dict[str, float] = {}
    for sheet in wb.sheetnames:
        if sheet == "US Summary":
            continue
        rows = _snap_sheet(wb, sheet, 2024)
        area = None
        for r in rows:
            label = _norm(r[0]) if r else ""
            if label and all(c is None for c in r[1:4]):
                area = label
            elif label == "Total" and area:
                if area != sheet and r[3] != "--":
                    if area in by_area:
                        raise SystemExit(f"SNAP: {area} appears twice")
                    by_area[area] = _num(r[3])
                area = None
    expected = set(STATES_AND_DC) | set(SNAP_TERRITORIES)
    if set(by_area) != expected:
        raise SystemExit(
            f"SNAP: areas differ from the states, DC and territories: "
            f"missing {sorted(expected - set(by_area))}, "
            f"extra {sorted(set(by_area) - expected)}"
        )
    if abs(sum(by_area.values()) - total) > 1:
        raise SystemExit("SNAP: state blocks do not add up to the US total")
    return total, by_area


MONTHS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]


def parse_snap_calendar(data: bytes, year: int = 2024) -> float:
    """SNAP benefit cost for calendar ``year``: Jan-Sep from FY ``year``, Oct-Dec from FY ``year + 1``."""
    import openpyxl

    total = 0.0
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for fy, months in ((year, MONTHS[:9]), (year + 1, MONTHS[9:])):
            book = zf.read(f"FY{fy % 100:02d}.xlsx")
            wb = openpyxl.load_workbook(
                io.BytesIO(book), data_only=True, read_only=True
            )
            rows = _snap_sheet(wb, "US Summary", fy)
            for m in months:
                total += _num(_only_row(rows, f"{m} {year}")[3])
    return total


def parse_ssa_csv(data: bytes) -> dict[str, float]:
    """2024 values from Chronicle's SSA file; fails on a repeated variable."""
    out: dict[str, float] = {}
    for r in csv.DictReader(io.StringIO(data.decode())):
        if r["period"] == "2024":
            if r["variable"] in out:
                raise SystemExit(f"SSA: {r['variable']} repeated for 2024")
            out[r["variable"]] = _num(r["value"])
    for key in ("ssi_payments", "social_security_benefits"):
        if key not in out:
            raise SystemExit(f"SSA: {key} missing for 2024")
    return out


def parse_tanf(data: bytes, line: str = "Basic Assistance") -> float:
    """FY2024 TANF + MOE spending on one Table A.1 line, all funds."""
    rows = list(_xlsx_rows(data, "A.1 Fed & State by Category"))
    _header_row(rows, {0: "Spending Category", 3: "All Funds"})
    return _num(_only_row(rows, line)[3])


def parse_wic(data: bytes) -> float:
    """FY2024 WIC food costs (net of infant formula rebates), millions -> dollars."""
    rows = list(_xlsx_rows(data))
    _header_row(
        rows, {0: "Fiscal Year", 2: "Food Costs (Millions of Dollars)"}
    )
    return _num(_only_row(rows, "2024")[2]) * 1e6


def parse_wic_states(
    data: bytes, areas: list[str], expected: list[str] | None = None
) -> tuple[float, float]:
    """FY2024 WIC food costs: the TOTAL row and the sum over ``areas``, in dollars.

    Indented rows are a state's own and tribal agencies, listed under the state
    row that totals them. The check is that each state row equals its indented
    rows, the state rows add up to TOTAL, no state row repeats, the state rows
    are exactly ``expected`` when given, and each named area appears once.
    """
    rows = list(_xlsx_rows(data))
    head = _header_row(rows, {0: "State / Indian Tribe", 4: "FY 2024"})
    total = _num(_only_row(rows, "TOTAL")[4])
    states: list[list] = []  # [name, value, sum of indented rows or None]
    for r in rows[head + 1 :]:
        if not r or not _norm(r[0]) or _norm(r[0]) == "TOTAL":
            continue
        if not isinstance(r[4], (int, float)):
            continue
        if str(r[0])[:1].isspace():
            if not states:
                raise SystemExit("WIC: indented row before any state row")
            states[-1][2] = (states[-1][2] or 0.0) + _num(r[4])
        else:
            states.append([_norm(r[0]), _num(r[4]), None])
    names = [name for name, _, _ in states]
    if len(set(names)) != len(names):
        raise SystemExit("WIC: a state row appears twice")
    if expected is not None and set(names) != set(expected):
        raise SystemExit(
            f"WIC: areas differ from the expected list: "
            f"missing {sorted(set(expected) - set(names))}, "
            f"extra {sorted(set(names) - set(expected))}"
        )
    for name, value, parts in states:
        if parts is not None and abs(parts - value) > 1:
            raise SystemExit(f"WIC: {name} does not equal its agencies")
    if abs(sum(v for _, v, _ in states) - total) > 1:
        raise SystemExit("WIC: state rows do not add up to the TOTAL row")
    picked = 0.0
    for area in areas:
        hits = [v for name, v, _ in states if name == area]
        if len(hits) != 1:
            raise SystemExit(
                f"WIC: expected one {area} row, found {len(hits)}"
            )
        picked += hits[0]
    return total, picked


SCHOOL_HEADER = {
    0: "Fiscal Year",
    1: "Cash Payments National School Lunch",
    2: "Cash Payments School Breakfast 3]",
    7: "Commodity Costs Total 2]",
}


def parse_school(data: bytes) -> tuple[float, float, float]:
    """FY2024 NSLP and SBP cash payments and total commodity costs, millions -> dollars."""
    rows = list(_xlsx_rows(data))
    head = _header_row(rows, SCHOOL_HEADER)
    below = [
        _norm(r[1]) for r in rows[head + 1 :] if len(r) > 1 and _norm(r[1])
    ]
    if not below or not re.fullmatch(r"-+Millions of Dollars-+", below[0]):
        raise SystemExit(
            "school meals: the units row under the header changed"
        )
    row = _only_row(rows, "2024")
    return _num(row[1]) * 1e6, _num(row[2]) * 1e6, _num(row[7]) * 1e6


def school_meals(school: bytes, nslp: bytes) -> tuple[float, float, float]:
    """FY2024 NSLP cash, SBP cash and NSLP commodities, in dollars.

    The two FNS tables report in different units (millions; dollars), so
    requiring their cash and commodity figures to agree checks both scales.
    """
    nslp_cash, sbp_cash, commodities = parse_school(school)
    monthly_cash, monthly_commodities = parse_nslp(nslp)
    if abs(monthly_cash - nslp_cash) > 1:
        raise SystemExit("NSLP cash payments disagree between FNS tables")
    if abs(monthly_commodities - commodities) > 1:
        raise SystemExit("NSLP commodity costs disagree between FNS tables")
    return nslp_cash, sbp_cash, monthly_commodities


def parse_nslp(data: bytes) -> tuple[float, float]:
    """FY2024 NSLP cash payments and NSLP commodity costs, in dollars."""
    rows = list(_xlsx_rows(data))
    _header_row(
        rows,
        {0: "Fiscal Year", 6: "Cash Payments", 7: "Total Commodity Costs"},
    )
    labels = [_norm(r[0]) if r else "" for r in rows]
    if (
        labels.count("ANNUAL SUMMARY") != 1
        or labels.count("MONTHLY DATA") != 1
    ):
        raise SystemExit("NSLP: annual summary section not found")
    annual = rows[
        labels.index("ANNUAL SUMMARY") + 1 : labels.index("MONTHLY DATA")
    ]
    row = _only_row(annual, "FY 2024")
    return _num(row[6]), _num(row[7])


def _pdftotext(data: bytes, *args: str) -> str:
    """Text of a PDF given as bytes, through poppler on stdin."""
    if not shutil.which("pdftotext"):
        raise SystemExit("pdftotext (poppler) is required to read PDF sources")
    return subprocess.run(
        ["pdftotext", *args, "-", "-"],
        input=data,
        check=True,
        capture_output=True,
    ).stdout.decode("utf-8", "replace")


SUMMER_EBT_NOTE = re.compile(
    r"The 2024 summer P-EBT benefit was \$(\d+) per child\. Oklahoma did not "
    r"participate in the Summer EBT program in 2024, but (\w+) tribal nations "
    r"participated and covered eligible children within their boundaries, "
    r"regardless of tribal affiliation\. As such, Oklahoma is included as a "
    r"Summer EBT participant in the school lunch calculation\."
)
NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def summer_ebt_note(text: str) -> tuple[float, int]:
    """P60-287 endnote 3: the Summer EBT benefit per child and the number of
    Oklahoma tribal nations. Fails unless the whole note reads as the paper and
    caption describe it."""
    hits = SUMMER_EBT_NOTE.findall(" ".join(text.split()))
    if len(hits) != 1 or hits[0][1] not in NUMBER_WORDS:
        raise SystemExit("P60-287: the Summer EBT endnote changed")
    return _num(hits[0][0]), NUMBER_WORDS[hits[0][1]]


def parse_p60_summer_ebt(data: bytes) -> tuple[float, int]:
    """P60-287's Summer EBT endnote, read from the PDF."""
    return summer_ebt_note(_pdftotext(data))


def parse_ssa_5j1(data: bytes) -> dict[str, float]:
    """Table 5.J1 Total OASDI by state or area, 2024, in millions, from SSA's web page."""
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
        name.strip(): _num(val.replace(",", ""))
        for name, val in re.findall(
            r'scope="row">([^<]+)</th>\s*<td>([\d,]+)</td>', table
        )
    }
    return vals


def _ssa_rows(rows: list, value_col: int) -> dict[str, float]:
    """Numeric cells of one column of an SSA supplement sheet, by row label.

    SSA puts state labels in column A and the "All areas" label in column C.
    """
    out: dict[str, float] = {}
    for r in rows:
        label = _norm(r[0]) or (_norm(r[2]) if len(r) > 2 else "")
        if not label or len(r) <= value_col:
            continue
        value = r[value_col]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if label in out:
                raise SystemExit(f"SSA sheet: row {label!r} repeated")
            out[label] = _num(value)
    return out


def parse_ssa_5j1_xlsx(data: bytes) -> dict[str, float]:
    """Table 5.J1 Total OASDI by state or area, 2024, in millions, from SSA's workbook."""
    rows = list(_xlsx_rows(data, "5.J1"))
    title = _norm(rows[1][0]) if len(rows) > 1 and rows[1] else ""
    if not title.startswith("Table 5.J1") or not title.endswith(
        "2024 (in millions of dollars)"
    ):
        raise SystemExit(f"5.J1 workbook: unexpected title {title!r}")
    _header_row(rows, {0: "State or area", 3: "Total, OASDI"})
    return _ssa_rows(rows, 3)


def ssa_5j1(workbook: bytes, page: bytes) -> tuple[float, float]:
    """OASDI benefits paid in 2024, in dollars: (all areas, 50 states + DC).

    Reads SSA's workbook and requires the archived web page of the same table
    to agree on the all-areas total and every state row.
    """
    book, html = parse_ssa_5j1_xlsx(workbook), parse_ssa_5j1(page)
    keys = ["All areas", *STATES_AND_DC]
    missing = [k for k in keys if k not in book or k not in html]
    if missing:
        raise SystemExit(f"5.J1: missing rows {missing}")
    differ = [k for k in keys if book[k] != html[k]]
    if differ:
        raise SystemExit(f"5.J1: workbook and web page disagree on {differ}")
    return book["All areas"] * 1e6, sum(book[s] for s in STATES_AND_DC) * 1e6


def parse_ssa_7b1(data: bytes) -> float:
    """Table 7.B1 federally administered SSI payments, calendar 2024, all areas, in dollars."""
    rows = list(_xlsx_rows(data, "7.B1"))
    title = _norm(rows[1][0]) if len(rows) > 1 and rows[1] else ""
    if not title.startswith("Table 7.B1") or "calendar year 2024" not in title:
        raise SystemExit(f"7.B1 workbook: unexpected title {title!r}")
    head = _header_row(
        rows,
        {0: "State or area", 7: "Total payments (thousands of dollars) a"},
    )
    if _norm(rows[head + 1][7]) != "Total":
        raise SystemExit("7.B1 workbook: payments column changed")
    return _ssa_rows(rows[head + 2 :], 7)["All areas"] * 1e3


def parse_irs(data: bytes) -> tuple[float, float]:
    """FY2024 EITC and ACTC refundable outlays, AFR PDF page 157, millions."""
    text = _pdftotext(data, "-layout", "-f", "157", "-l", "157")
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
        return _num(hits[0][col].replace(",", "")) * 1e6

    return first_number("Earned Income Tax Credit"), first_number(
        "Additional Child Tax Credit"
    )


def parse_eitc_stats(passage: bytes) -> tuple[float, float]:
    """Tax-year 2024 EITC returns (millions) and dollars from the IRS statistics table.

    The starred 2024 row must be the one IRS's footnote calls actual volume.
    """
    text = passage.decode()
    if "Tax year Return count Total EITC" not in text:
        raise SystemExit("IRS EITC statistics: header row not found")
    hits = re.findall(r"2024\* ([\d.]+) million \$([\d.]+) billion", text)
    if len(hits) != 1:
        raise SystemExit("IRS EITC statistics: expected one starred 2024 row")
    if "*This is the actual volume, not an estimate." not in text:
        raise SystemExit(
            "IRS EITC statistics: actual-volume footnote not found"
        )
    return _num(hits[0][0]), _num(hits[0][1]) * 1e9


def build(cache: Path, live: bool = False, drift: list | None = None) -> dict:
    def fetch(name: str) -> tuple[bytes, dict]:
        return _fetch(name, cache, live, drift)

    snap_b, snap_p = fetch("chronicle_snap")
    ssa_b, ssa_p = fetch("chronicle_ssa")
    ssi_b, ssi_p = fetch("chronicle_ssi_7b1")
    j1_b, j1_p = fetch("chronicle_ssa_5j1")
    j1_page_b, j1_page_p = fetch("chronicle_ssa_5j1_page")
    tanf_b, tanf_p = fetch("chronicle_tanf")
    wic_b, wic_p = fetch("chronicle_wic")
    wic_states_b, wic_states_p = fetch("fns_wic_states")
    sch_b, sch_p = fetch("chronicle_school")
    nslp_b, nslp_p = fetch("fns_nslp")
    p60_b, p60_p = fetch("census_p60_287")
    irs_b, irs_p = fetch("irs_afr")
    eitc_stats_b, eitc_stats_p = fetch("irs_eitc_stats")

    # Chronicle's hand-extracted SSA file must agree with SSA's workbooks.
    ssa = parse_ssa_csv(ssa_b)
    ssi = parse_ssa_7b1(ssi_b)
    if abs(ssi - ssa["ssi_payments"]) > 1e3:
        raise SystemExit(
            "SSA Table 7.B1 SSI total disagrees with Chronicle's CSV"
        )
    oasdi_all, oasdi_states = ssa_5j1(j1_b, j1_page_b)
    if abs(oasdi_all - ssa["social_security_benefits"]) > 1e6:
        raise SystemExit(
            "SSA Table 5.J1 all-areas total disagrees with Chronicle's CSV"
        )
    snap_total, snap_by_area = parse_snap(snap_b)
    wic_total = parse_wic(wic_b)
    wic_states_total, wic_territories = parse_wic_states(
        wic_states_b, WIC_TERRITORIES, STATES_AND_DC + WIC_TERRITORIES
    )
    if abs(wic_states_total - wic_total) > 0.05e6:
        raise SystemExit(
            "WIC: state food costs disagree with the national table"
        )
    nslp, sbp, nslp_commodities = school_meals(sch_b, nslp_b)
    summer_ebt, tribal_nations = parse_p60_summer_ebt(p60_b)
    eitc, actc = parse_irs(irs_b)
    _, eitc_ty = parse_eitc_stats(eitc_stats_b)
    snap_territories = sum(snap_by_area[a] for a in SNAP_TERRITORIES)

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
            snap_total,
            "FY2024",
            "SNAP benefits issued (excludes P-EBT and administrative costs)",
            "USDA Food and Nutrition Administration",
            "SNAP Data Tables, FY24 'US Summary', Total cost",
            snap_p,
        ),
        "ssi": row(
            ssi,
            "CY2024",
            "Federally administered SSI payments, all areas (includes federally administered state supplements; excludes state-administered supplements)",
            "Social Security Administration",
            "Annual Statistical Supplement 2025, Table 7.B1",
            ssi_p,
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
            wic_total,
            "FY2024",
            "WIC food costs, net of infant formula rebates (excludes nutrition services and administration)",
            "USDA Food and Nutrition Administration",
            "WIC Program Participation and Costs",
            wic_p,
        ),
        "school_lunch": row(
            nslp + sbp,
            "FY2024",
            "Federal cash payments for the National School Lunch Program (lunches and snacks) and the School Breakfast Program; excludes commodities",
            "USDA Food and Nutrition Administration",
            "Federal Cost of School Food Programs",
            sch_p,
            "CPS ASEC SPM_SCHLUNCH values lunches at USDA reimbursement plus commodity rates, assigns no value to breakfasts or snacks, and imputes the 2024 Summer EBT benefit per child for households that report Summer EBT but not SNAP in states Census treats as participating, Oklahoma included.",
        ),
        "housing": None,
        "eitc": row(
            eitc,
            "FY2024",
            "EITC payments in excess of tax liability (refundable outlays)",
            "Internal Revenue Service",
            "FY2024 Agency Financial Report, p. 149 (PDF p. 157)",
            irs_p,
            "Total EITC on tax-year 2024 returns from IRS's EITC statistics page, which IRS reports as actual volume and gives no processing date for, is in tax_year_2024_total_dollars.",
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
            f"All areas, including territories and beneficiaries abroad: ${oasdi_all / 1e9:,.1f}B.",
        ),
    }
    rows["snap"]["calendar_2024_dollars"] = round(
        parse_snap_calendar(snap_b), 2
    )
    rows["snap"]["territory_dollars"] = round(snap_territories, 2)
    rows["snap"]["territories"] = SNAP_TERRITORIES
    rows["wic"]["territory_dollars"] = round(wic_territories, 2)
    rows["wic"]["territories"] = WIC_TERRITORIES
    rows["wic"]["state_food_costs_source"] = wic_states_p
    rows["school_lunch"]["nslp_cash_dollars"] = round(nslp, 2)
    rows["school_lunch"]["nslp_commodity_dollars"] = round(nslp_commodities, 2)
    rows["school_lunch"]["nslp_source"] = nslp_p
    rows["school_lunch"]["summer_ebt_per_child_dollars"] = summer_ebt
    rows["school_lunch"]["summer_ebt_oklahoma_tribal_nations"] = tribal_nations
    rows["school_lunch"]["summer_ebt_source"] = p60_p
    rows["tanf"]["basic_assistance_all_dollars"] = round(parse_tanf(tanf_b), 2)
    rows["eitc"]["tax_year_2024_total_dollars"] = round(eitc_ty, 2)
    rows["eitc"]["tax_year_2024_total_source"] = eitc_stats_p
    rows["social_security"]["all_areas_dollars"] = round(oasdi_all, 2)
    rows["social_security"]["web_page_source"] = j1_page_p
    rows["ssi"]["checked_against"] = ssa_p
    rows["social_security"]["checked_against"] = ssa_p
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
    summer_ebt = rows["school_lunch"]["summer_ebt_per_child_dollars"]
    nations = {v: k for k, v in NUMBER_WORDS.items()}[
        rows["school_lunch"]["summer_ebt_oklahoma_tribal_nations"]
    ]
    return (
        "2024 aggregate weighted program dollars (\\$B) in CPS ASEC survey year 2025 "
        "(reported receipt; "
        "EITC and ACTC from the Census Tax Model, summed over SPM units with SPM unit "
        "weights), PolicyEngine US on CPS ASEC inputs (SNAP, SSI, TANF, WIC, and "
        "school lunch calculated by starting from the benefits families report and "
        "checking who is eligible; "
        "the model values a lunch at USDA's rate for a free or reduced-price lunch "
        "minus its rate for a full-price one, including lunches a state makes free for "
        "all students, and leaves out breakfast; lunches counted only for households "
        "that reported free or reduced-price ones; SSI that includes payments for a "
        "child, cash assistance reported without TANF, and the Summer EBT in Census's "
        "lunch value kept at their CPS ASEC values; EITC and ACTC calculated as if everyone eligible claims them; CPS "
        "housing subsidies and Social Security passed through unchanged), and "
        "administrative totals for the period shown: SNAP benefits [@usda2026snap]; federally administered SSI payments, "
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
        "excess of tax liability [@irs2024afr]. The SNAP, SSI, TANF, WIC, school meal, "
        "and OASDI totals come from the agencies' files as PolicyEngine Chronicle stores "
        "them [@policyengine2026chronicle]; `scripts/build_admin_benchmarks.py` reads "
        "each source from Chronicle, the publisher, a fixed Internet Archive copy, or a "
        "committed copy of a file the publisher replaces in place, checks its checksum, "
        "and builds this table. No "
        "administrative total matches the Census-modeled housing subsidy: Census values it "
        "as market rent minus the total tenant payment and caps it at the housing portion "
        "of the applicable SPM threshold minus that payment [@census2025spmtechdoc], a cap "
        "HUD outlays do not reflect. For the CPS ASEC school lunch value, Census gives each "
        "child reported as usually eating school lunch the USDA reimbursement rate plus "
        "commodity value for every day of the school year, assigns no value to breakfasts "
        f"or snacks, and imputes the 2024 Summer EBT benefit, \\${summer_ebt:,.0f} per child, "
        "for households that report Summer EBT but not SNAP in states Census treats as "
        f"participating, including Oklahoma, where {nations} tribal nations participated "
        "though the state did not [@census2025p60287; @shrider2023schoollunch]. The CPS "
        "ASEC public assistance amount (`PAW_VAL`) includes general assistance, emergency "
        "and diversion payments, and refugee cash assistance along with TANF; ACF counts "
        "emergency and diversion payments outside basic assistance. The CPS ASEC's EITC "
        "value is the Census Tax Model's estimate of the full credit and its ACTC value "
        "the model's estimate of the refundable portion of the child tax credit; neither "
        f"is a survey report. IRS's EITC statistics count {_money(round(eitc_ty, 1))} of "
        "EITC on tax-year 2024 returns, a figure IRS reports as actual volume rather "
        "than a sample estimate [@irs2026eitcstats]."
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
        "| 2024 Program | CPS ASEC Estimates | PolicyEngine US on CPS ASEC | Administrative Benchmark | Period |",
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
    ap.add_argument(
        "--table-only",
        action="store_true",
        help="rewrite the table and its caption from the committed benchmarks",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="rebuild from the pinned sources and fail if the committed files differ",
    )
    ap.add_argument(
        "--live",
        action="store_true",
        help=(
            "with --check, download the USDA and IRS sources fresh from the "
            "publishers instead of reading the committed snapshots; fails if any "
            "rebuilt file differs, and only warns when a source file changed but "
            "every rebuilt file matches"
        ),
    )
    args = ap.parse_args()
    if args.live and not args.check:
        ap.error("--live works only with --check")
    summary = json.loads(SUMMARY_JSON.read_text())
    if args.check:
        cache = args.cache or Path(tempfile.mkdtemp(prefix="povcalc-bench-"))
        cache.mkdir(parents=True, exist_ok=True)
        drift: list[str] = []
        text = json.dumps(build(cache, args.live, drift), indent=2) + "\n"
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
                "Committed benchmark files differ from a rebuild from the "
                + ("publishers' current" if args.live else "pinned")
                + " sources: "
                + ", ".join(stale)
                + (f" (changed sources: {', '.join(drift)})" if drift else "")
            )
        if drift:
            print(
                f"::warning::Publishers replaced {', '.join(drift)}, but the "
                "rebuilt benchmark files are identical; refresh each source "
                "where it is stored (Chronicle, or the snapshot in "
                "data/admin_benchmark_sources) and update its checksum pin."
            )
            return
        print(
            "Benchmark files match a rebuild from the "
            + ("publishers' current" if args.live else "pinned")
            + " sources."
        )
        return
    if args.table_only:
        bench = json.loads(OUT_JSON.read_text())
        bench["explorer_note"] = plain(caption(bench))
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
