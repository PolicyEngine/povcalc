"""Transcribe povcalc UK reference data from the pinned source files.

Reads only the files in this folder (HBAI FYE 2025 data tables, the UK
Data Service SN 5828 documentation workbooks, ONS time series and the
legislation.gov.uk XML of the Acts) plus the generated
``povcalc/uk/data/pe_uk_parameters.json``, and writes:

- ``povcalc/uk/data/hbai_medians_and_lines.json``
- ``povcalc/uk/data/inflation_indices.json``
- ``povcalc/uk/data/hbai_benchmarks.json``
- ``povcalc/uk/data/statutory_targets.json``
- ``povcalc/uk/data/deprivation_and_persistence_benchmarks.json``

Standard library only (the ODS and XLSX readers below parse the zipped
XML directly), so ``--check`` runs in the offline test suite. Every source
file is checked against the SHA-256 in ``SOURCES`` before it is read, and
every transcribed number carries its file, sheet or section, row and
column. No value is typed here: the tables and labels name where to look.

Usage::

    python -I data/uk_benchmark_sources/build_uk_reference_data.py
    python -I data/uk_benchmark_sources/build_uk_reference_data.py --check

The two UK Data Service SN 5828 workbooks (UKDS terms need permission to
redistribute) and the two "latest text" legislation XMLs (their commentary
IDs trip GitHub secret scanning) are not committed, so a clone may not have
them: see ``NOT_REDISTRIBUTED`` and the README for their URLs. Without them ``--check`` skips the outputs they feed, and a
rebuild leaves those outputs as they are rather than overwriting them.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "povcalc" / "uk" / "data"
GENERATED_BY = "data/uk_benchmark_sources/build_uk_reference_data.py"
RETRIEVED_ON = "2026-12-13"

HBAI_ZIP_URL = (
    "https://assets.publishing.service.gov.uk/media/"
    "69c2902a7e02b81c0d1c7762/hbai-data_tables-2025.zip"
)
HBAI_ZIP_SHA256 = (
    "bd015fc244b1bbb0b81a1fb4456f891e5ca9a89b1f70dad57bfa8e5c10e20cea"
)
HBAI_TITLE = (
    "DWP, Households Below Average Income: an analysis of the UK income "
    "distribution, FYE 1995 to FYE 2025, data tables (March 2026)"
)
SN5828 = "https://doc.ukdataservice.ac.uk/doc/5828/mrdoc/excel/"
ONS_GEN = "https://www.ons.gov.uk/generator?format=csv&uri="
LEG = "https://www.legislation.gov.uk/"

SOURCES = {
    "hbai_summary": {
        "file": "hbai_fye2025/summary-hbai-1994-95-2024-25-tables.ods",
        "sha256": (
            "52444df217aa299b48d23efa5a9b7c7172d9b02cf8264fd9a0153fdba86a5a53"
        ),
        "title": HBAI_TITLE + ", summary tables",
        "url": HBAI_ZIP_URL,
    },
    "hbai_income_values": {
        "file": (
            "hbai_fye2025/income-values-and-inequality-measures-hbai-"
            "1994-95-2024-25-tables.ods"
        ),
        "sha256": (
            "c52b86356fe9c415a04582a5a47518a27cec0ef03ef8a5e2dab4b345be5ab16d"
        ),
        "title": HBAI_TITLE + ", income values and inequality measures",
        "url": HBAI_ZIP_URL,
    },
    "hbai_population_db": {
        "file": (
            "hbai_fye2025/population-hbai-detailed-breakdown-2024-25-"
            "tables.ods"
        ),
        "sha256": (
            "b1a30753e79543496007fa588c2968b30ee817c9f079a1e9680c54ce0ca95047"
        ),
        "title": HBAI_TITLE + ", population detailed breakdown",
        "url": HBAI_ZIP_URL,
    },
    "hbai_children_db": {
        "file": (
            "hbai_fye2025/children-hbai-detailed-breakdown-2024-25-tables.ods"
        ),
        "sha256": (
            "5360d41df0e13aa66e6b540b8d54d5862d04fc2d741b1c05eeb70ff7163458e5"
        ),
        "title": HBAI_TITLE + ", children detailed breakdown",
        "url": HBAI_ZIP_URL,
    },
    "sn5828_variables_guide": {
        "file": (
            "ukds_sn5828/5828_hbai_2425_harmonised_dataset_variables_"
            "guide.xlsx"
        ),
        "sha256": (
            "9b00f770689254e5db876bfafef49219460057123da622f1c27b436b22bd5da6"
        ),
        "title": (
            "DWP, HBAI harmonised dataset FYE 2025 variables guide (UK Data "
            "Service SN 5828), Deflators sheet"
        ),
        "url": SN5828
        + "5828_hbai_2425_harmonised_dataset_variables_guide.xlsx",
    },
    "sn5828_absolute_median": {
        "file": (
            "ukds_sn5828/5828_hbai_2425_harmonised_dataset_net_absolute_"
            "median_household_income_over_time.xlsx"
        ),
        "sha256": (
            "234bc7866fb4ce74facc7d55c482fb658bb358a2603739bdbb1c113070661d69"
        ),
        "title": (
            "DWP, HBAI harmonised dataset (UK Data Service SN 5828), net "
            "absolute median household income values over time"
        ),
        "url": SN5828
        + (
            "5828_hbai_2425_harmonised_dataset_net_absolute_median_"
            "household_income_over_time.xlsx"
        ),
    },
    "ons_d7bt": {
        "file": "ons/d7bt.csv",
        "sha256": (
            "fe1d758dfed5205f458062a27097983e266989c8a2d262642b80c4e827a3bfab"
        ),
        "title": "ONS series D7BT (MM23), CPI index 00: all items, 2015=100",
        "url": ONS_GEN
        + "/economy/inflationandpriceindices/timeseries/d7bt/mm23",
        "series_id": "D7BT",
    },
    "ons_l522": {
        "file": "ons/l522.csv",
        "sha256": (
            "9d251036cc9f58b8e867dcc12a137c28dce1b3d27df0b5204331d931b6e25ce5"
        ),
        "title": "ONS series L522 (MM23), CPIH index 00: all items, 2015=100",
        "url": ONS_GEN
        + "/economy/inflationandpriceindices/timeseries/l522/mm23",
        "series_id": "L522",
    },
    "ons_chaw": {
        "file": "ons/chaw.csv",
        "sha256": (
            "4df04c33271b81da8b7271ccbd063cddce7a0148cf5fdea17d5692ee9c540340"
        ),
        "title": "ONS series CHAW (MM23), RPI all items index, Jan 1987=100",
        "url": ONS_GEN
        + "/economy/inflationandpriceindices/timeseries/chaw/mm23",
        "series_id": "CHAW",
    },
    "ons_kab9": {
        "file": "ons/kab9.csv",
        "sha256": (
            "6794d995870831cf308285c5060771a6667b86020b12c87603319e9e8b5a31dd"
        ),
        "title": (
            "ONS series KAB9 (EMP), average weekly earnings, whole economy "
            "level, seasonally adjusted total pay excluding arrears"
        ),
        "url": ONS_GEN
        + (
            "/employmentandlabourmarket/peopleinwork/earningsandworkinghours"
            "/timeseries/kab9/emp"
        ),
        "series_id": "KAB9",
    },
    "cpa2010_enacted": {
        "file": "legislation/ukpga_2010_9_enacted.xml",
        "sha256": (
            "e9bad35d8250b0da557cafdd0429229b824f4a51bca6275d3bf428d2f8b0c1f2"
        ),
        "title": "Child Poverty Act 2010 (c. 9), as enacted",
        "url": LEG + "ukpga/2010/9/enacted",
    },
    "cpa2010_persistent_regs": {
        "file": "legislation/uksi_2014_3232_made.xml",
        "sha256": (
            "dc7d089ae26561f5cf06f8430a5562ef1adc7a2a9879f7be1f0790549902f80b"
        ),
        "title": (
            "Child Poverty Act 2010 (Persistent Poverty Target) Regulations "
            "2014 (SI 2014/3232), as made"
        ),
        "url": LEG + "uksi/2014/3232/made",
        "retrieved_on": "2026-12-27",
    },
    "cpa2010_current": {
        "file": "legislation/ukpga_2010_9_current.xml",
        "sha256": (
            "28cae34a8cf4e59228f8f49991149d2fee73fe53df431877d2c10e0e617fb6f4"
        ),
        "title": "Life Chances Act 2010 (c. 9), latest available text",
        "url": LEG + "ukpga/2010/9",
    },
    "wrwa2016_s7": {
        "file": "legislation/ukpga_2016_7_section_7_enacted.xml",
        "sha256": (
            "fb24101297dfdc4996f910f52c53d0635e26836edee37ef5455fc40877238fb4"
        ),
        "title": "Welfare Reform and Work Act 2016 (c. 7), section 7",
        "url": LEG + "ukpga/2016/7/section/7/enacted",
    },
    "cpsa2017": {
        "file": "legislation/asp_2017_6_current.xml",
        "sha256": (
            "3fc57bb6afd0ce4279115a627ad167cb7a7d0b105de7d3f55444c2c74e74a430"
        ),
        "title": "Child Poverty (Scotland) Act 2017 (asp 6), latest text",
        "url": LEG + "asp/2017/6",
    },
}

GROUP_TABLES = {
    # group -> (percentage sheet, number sheet) in the summary workbook
    "all": ("1_3a", "1_3b"),
    "children": ("1_4a", "1_4b"),
    "working_age": ("1_5a", "1_5b"),
    "pensioners": ("1_6a", "1_6b"),
}
# Columns of tables 1.3a to 1.6b (0-based): year label, then the four
# headline measures.
SUMMARY_COLUMNS = {
    ("relative", "bhc"): 2,
    ("absolute", "bhc"): 4,
    ("relative", "ahc"): 7,
    ("absolute", "ahc"): 9,
}
PERIOD_COLUMN = 1
FIRST_UK_YEAR_LABEL = "FRS (UK)"
# The absolute reference year changed in the FYE 2025 edition: FYE 2022
# onward use FYE 2025, earlier years FYE 2011 (summary table notes and the
# SN 5828 absolute median workbook).
FYE2025_ANCHOR_FROM = 2021

REGION_CODES = {
    "North East": "NORTH_EAST",
    "North West": "NORTH_WEST",
    "Yorkshire and the Humber": "YORKSHIRE",
    "East Midlands": "EAST_MIDLANDS",
    "West Midlands": "WEST_MIDLANDS",
    "East": "EAST_OF_ENGLAND",
    "London": "LONDON",
    "South East": "SOUTH_EAST",
    "South West": "SOUTH_WEST",
}
COUNTRY_CODES = {
    "England": "ENGLAND",
    "Wales": "WALES",
    "Scotland": "SCOTLAND",
    "Northern Ireland": "NORTHERN_IRELAND",
}
TENURE_CODES = {
    "Owned outright": "OWNED_OUTRIGHT",
    "Buying with a mortgage": "OWNED_WITH_MORTGAGE",
    "Social rented sector tenants": "SOCIAL_RENTED",
    "All rented privately": "RENT_PRIVATELY",
}
FAMILY_CODES = {
    "Couple with children": "COUPLE_WITH_CHILDREN",
    "Single with children": "LONE_PARENT",
    "Couple without children": None,
    "Single without children": None,
    "Pensioner couple": None,
    "Single pensioner": None,
}
SHARE_LABELS = ("0.5", "0.6", "0.7")

# --------------------------------------------------------------------------
# Readers
# --------------------------------------------------------------------------

_ODS_T = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
_ODS_O = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
_ODS_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}p"
_REPEAT_CAP = 64


def _ods_cell(cell):
    value = cell.get(_ODS_O + "value")
    if value is not None:
        return value
    text = " ".join("".join(p.itertext()) for p in cell.iter(_ODS_TEXT))
    return text or None


def read_ods(path: Path) -> dict:
    """Return ``{sheet: [(row_number, [cells])]}``; rows are 1-based."""
    with zipfile.ZipFile(path) as archive:
        root = ET.fromstring(archive.read("content.xml"))
    sheets = {}
    for table in root.iter(_ODS_T + "table"):
        rows, number = [], 0
        for row in table.iter(_ODS_T + "table-row"):
            repeat = int(row.get(_ODS_T + "number-rows-repeated", "1"))
            cells = []
            for cell in row:
                if cell.tag not in (
                    _ODS_T + "table-cell",
                    _ODS_T + "covered-table-cell",
                ):
                    continue
                n = int(cell.get(_ODS_T + "number-columns-repeated", "1"))
                cells.extend([_ods_cell(cell)] * min(n, _REPEAT_CAP))
            while cells and cells[-1] is None:
                cells.pop()
            for _ in range(repeat if cells else 0):
                number += 1
                rows.append((number, cells))
            if not cells:
                number += repeat
        sheets[table.get(_ODS_T + "name")] = rows
    return sheets


_XL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_XL_REL = (
    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
)


def _xl_col(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx(path: Path) -> dict:
    """Return ``{sheet: [(row_number, [cells])]}`` for an XLSX file."""
    with zipfile.ZipFile(path) as archive:
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for si in shared.iter(_XL + "si"):
                strings.append(
                    "".join(t.text or "" for t in si.iter(_XL + "t"))
                )
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in rels}
        sheets = {}
        for sheet in workbook.iter(_XL + "sheet"):
            target = targets[sheet.get(_XL_REL + "id")].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            rows = []
            for row in ET.fromstring(archive.read(target)).iter(_XL + "row"):
                cells = {}
                for c in row.iter(_XL + "c"):
                    v, kind = c.find(_XL + "v"), c.get("t")
                    if kind == "inlineStr":
                        value = "".join(
                            x.text or "" for x in c.iter(_XL + "t")
                        )
                    elif v is None:
                        continue
                    elif kind == "s":
                        value = strings[int(v.text)]
                    else:
                        value = v.text
                    cells[_xl_col(c.get("r"))] = value
                if cells:
                    width = max(cells) + 1
                    rows.append(
                        (
                            int(row.get("r")),
                            [cells.get(i) for i in range(width)],
                        )
                    )
            sheets[sheet.get("name")] = rows
    return sheets


_MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def read_ons_monthly(path: Path) -> tuple[dict, dict]:
    """Return ``(header, {(year, month): value})`` from an ONS CSV."""
    header, months = {}, {}
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.reader(f):
            if len(row) < 2:
                continue
            key, value = row[0].strip(), row[1].strip()
            m = re.fullmatch(r"(\d{4}) ([A-Z]{3})", key)
            if m and m.group(2) in _MONTHS:
                months[(int(m.group(1)), _MONTHS.index(m.group(2)) + 1)] = (
                    float(value)
                )
            elif not re.fullmatch(r"\d{4}( Q\d)?", key):
                header[key] = value
    return header, months


def act_sections(path: Path) -> dict:
    """Return ``{section number: text}`` for the body of an Act."""
    root = ET.parse(path).getroot()
    body = next(e for e in root.iter() if e.tag.endswith("}Body"))
    sections = {}
    for el in body.iter():
        if not el.tag.endswith("}P1"):
            continue
        number = None
        for child in el:
            if child.tag.endswith("}Pnumber"):
                number = "".join(child.itertext()).strip()
        if number and number not in sections:
            sections[number] = " ".join("".join(el.itertext()).split())
    return sections


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_path(key: str) -> Path:
    entry = SOURCES[key]
    path = HERE / entry["file"]
    got = sha256(path)
    if got != entry["sha256"]:
        raise ValueError(
            f"{entry['file']} has sha256 {got}, pinned {entry['sha256']}"
        )
    return path


def provenance(key: str, **where) -> dict:
    entry = SOURCES[key]
    return {
        "source_title": entry["title"],
        "source_url": entry["url"],
        "pinned_file": "data/uk_benchmark_sources/" + entry["file"],
        "sha256": entry["sha256"],
        "retrieved_on": entry.get("retrieved_on", RETRIEVED_ON),
        **where,
    }


def fy_start(label: str) -> int | None:
    """``"2024/25"``, ``"2024-25"`` or ``"24/25"`` -> 2024."""
    label = str(label).strip()
    m = re.fullmatch(r"(\d{4})\s*[/-]\s*\d{2}", label)
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"(\d{2})/(\d{2})", label)
    if m:
        two = int(m.group(1))
        return (1900 if two >= 50 else 2000) + two
    return None


def fye_label(year: int) -> str:
    return f"FYE {year + 1}"


def number(cell) -> float | None:
    try:
        return float(cell)
    except (TypeError, ValueError):
        return None


def table_title(rows) -> str:
    return rows[0][1][0] if rows and rows[0][1] else ""


def year_rows(rows, start_row: int = 0):
    """Yield ``(row_number, year, cells, geography, suite)`` for rows of a
    1994/95-to-2024/25 time-series table (later duplicates win)."""
    geography, suite = "GB", None
    for row_number, cells in rows:
        if row_number < start_row:
            continue
        first = (cells[0] or "") if cells else ""
        if first.startswith(FIRST_UK_YEAR_LABEL):
            geography = "UK"
        label = cells[PERIOD_COLUMN] if len(cells) > PERIOD_COLUMN else None
        if label and "suite of questions" in str(label):
            suite = str(label)
            continue
        year = fy_start(label) if label else None
        if year is None:
            continue
        yield row_number, year, cells, geography, suite


# --------------------------------------------------------------------------
# Medians and lines
# --------------------------------------------------------------------------


def _quintile_median_series(rows, key: str, sheet: str) -> dict:
    """Table 1.2b: the quintile 3 (median) column, by BHC/AHC block."""
    out, block = {"bhc": {}, "ahc": {}}, None
    median_col = None
    for row_number, cells in rows:
        first = str(cells[0] or "") if cells else ""
        if first.startswith("Income Before Housing Costs"):
            block = "bhc"
            continue
        if first.startswith("Income After Housing Costs"):
            block = "ahc"
            continue
        if median_col is None:
            for i, c in enumerate(cells):
                if c and "Quintile 3 (median)" in str(c):
                    median_col = i
        if block is None or median_col is None:
            continue
        year = fy_start(first)
        value = number(cells[median_col]) if len(cells) > median_col else None
        if year is None or value is None:
            continue
        out[block][str(year)] = {
            "value": value,
            **provenance(key, sheet=sheet, row=row_number, column=median_col),
        }
    return out


def _sn5828_anchor_medians() -> dict:
    """FYE 2011 and FYE 2025 reference-year medians in their own prices,
    from the SN 5828 net absolute median workbook (unrounded weekly)."""
    key = "sn5828_absolute_median"
    sheet = "Net Absolute Median Income"
    rows = read_xlsx(source_path(key))[sheet]
    out = {"bhc": {}, "ahc": {}}
    reference = None
    for row_number, cells in rows:
        label = str(cells[0] or "").strip() if cells else ""
        if (
            len(cells) > 1
            and cells[1]
            and "Absolute Median Income" in str(cells[1])
        ):
            m = re.search(r"Net (\d{4})/(\d{2})", str(cells[1]))
            reference = int(m.group(1)) if m else None
            continue
        year = fy_start(label)
        if year is None or reference is None or year != reference:
            continue
        for variant, col in (("bhc", 1), ("ahc", 2)):
            out[variant][str(year)] = {
                "value": number(cells[col]),
                "reference_year": reference,
                **provenance(key, sheet=sheet, row=row_number, column=col),
            }
    return out


def _line_2_4ts() -> dict:
    """Table 2.4ts: 60% of median for a couple with no children."""
    key = "hbai_income_values"
    sheet = "2_4ts"
    rows = read_ods(source_path(key))[sheet]
    years, block, section, out = None, None, None, {"bhc": {}, "ahc": {}}
    for row_number, cells in rows:
        first = str(cells[0] or "") if cells else ""
        if years is None and len(cells) > 2 and fy_start(str(cells[1] or "")):
            years = {i: fy_start(str(c)) for i, c in enumerate(cells) if c}
            continue
        if first.startswith("Income Before Housing Costs"):
            block = "bhc"
        elif first.startswith("Income After Housing Costs"):
            block = "ahc"
        elif first in ("Median", "60% of median", "Mean"):
            section = first
        elif first == "Couple no children" and section == "60% of median":
            for col, year in (years or {}).items():
                value = number(cells[col]) if col < len(cells) else None
                if year is not None and value is not None:
                    out[block][str(year)] = {
                        "value": value,
                        **provenance(
                            key, sheet=sheet, row=row_number, column=col
                        ),
                    }
    return out


def build_medians_and_lines(pe: dict) -> dict:
    key = "hbai_summary"
    real = _quintile_median_series(
        read_ods(source_path(key))["1_2b"], key, "1_2b"
    )
    anchors = _sn5828_anchor_medians()
    # Table 1.2b is in average 2024/25 prices, so only its 2024/25 value
    # is a contemporary median in its own year's prices. The FYE 2011
    # median in FYE 2011 prices comes from SN 5828.
    latest = max(int(y) for y in real["bhc"])
    published = {"bhc": {}, "ahc": {}}
    published_sources = {"bhc": {}, "ahc": {}}
    for variant in ("bhc", "ahc"):
        for year, rec in sorted(anchors[variant].items()):
            published[variant][year] = rec["value"]
            published_sources[variant][year] = rec
        rec = real[variant][str(latest)]
        published[variant][str(latest)] = rec["value"]
        published_sources[variant][str(latest)] = rec
    values = pe["values"]
    path = "household.poverty.absolute_poverty_threshold_{}"
    path11 = "household.poverty.absolute_poverty_threshold_fye2011_{}"
    absolute = {
        "fye2025": {
            v: {
                y: x
                for y, x in values[path.format(v)].items()
                if int(y) >= FYE2025_ANCHOR_FROM
            }
            for v in ("bhc", "ahc")
        },
        "fye2011": {v: dict(values[path11.format(v)]) for v in ("bhc", "ahc")},
    }
    anchor_years = sorted(int(y) for y in anchors["bhc"])
    return {
        "generated_by": GENERATED_BY,
        "description": (
            "HBAI medians and lines, weekly pounds per equivalised couple "
            "with no children (modified OECD scale). Keys are "
            "policyengine-uk periods (2024 = FYE 2025)."
        ),
        "published_median_week": published,
        "published_median_week_sources": published_sources,
        "absolute_line_week": absolute,
        "absolute_line_week_source": {
            "source_title": (
                "policyengine-uk parameters "
                "household.poverty.absolute_poverty_threshold_{bhc,ahc} "
                "(FYE 2022 onward, FYE 2025 reference year) and "
                "household.poverty.absolute_poverty_threshold_fye2011_"
                "{bhc,ahc}, via povcalc/uk/data/pe_uk_parameters.json"
            ),
            "source_url": "https://pypi.org/project/policyengine-uk/3.0.1/",
            "generated_file": "povcalc/uk/data/pe_uk_parameters.json",
            "note": (
                "Values after FYE 2025 are policyengine-uk's uprating by "
                "the OBR CPI forecast and are projections."
            ),
        },
        "anchor_year": {
            "fye2025": max(anchor_years),
            "fye2011": min(anchor_years),
        },
        "real_median_week_2024_25_prices": real,
        "line_60pct_couple_no_children_week_2024_25_prices": _line_2_4ts(),
    }


# --------------------------------------------------------------------------
# Inflation indices
# --------------------------------------------------------------------------


def _hbai_deflators() -> dict:
    key = "sn5828_variables_guide"
    sheet = "Deflators"
    rows = read_xlsx(source_path(key))[sheet]
    annual_col = bhc_col = ahc_col = None
    out = {"bhc": {}, "ahc": {}}
    for row_number, cells in rows:
        if bhc_col is None:
            for i, c in enumerate(cells):
                if c == "BHCYRDEF":
                    bhc_col = i
                elif c == "AHCYRDEF":
                    ahc_col = i
                elif c == "Annual":
                    annual_col = i
            continue
        if annual_col is None or len(cells) <= ahc_col:
            continue
        year = fy_start(str(cells[annual_col] or ""))
        if year is None:
            continue
        for variant, col in (("bhc", bhc_col), ("ahc", ahc_col)):
            value = number(cells[col])
            if value is not None:
                out[variant][str(year)] = {
                    "value": round(value, 1),
                    **provenance(key, sheet=sheet, row=row_number, column=col),
                }
    return out


def _ons_fy_average(key: str) -> tuple[dict, dict]:
    header, months = read_ons_monthly(source_path(key))
    out = {}
    years = sorted({y for y, _ in months})
    for start in years:
        span = [(start, m) for m in range(4, 13)] + [
            (start + 1, m) for m in range(1, 4)
        ]
        if all(k in months for k in span):
            out[str(start)] = sum(months[k] for k in span) / len(span)
    return header, out


def _project(series: dict, obr: dict, first: int, last: int) -> int:
    """Extend ``series`` to ``last`` by the OBR index ratio; return the
    first projected year (or ``last + 1`` if none)."""
    base = max(int(y) for y in series)
    for year in range(base + 1, last + 1):
        series[str(year)] = series[str(base)] * obr[str(year)] / obr[str(base)]
    return base + 1


def build_inflation_indices(pe: dict) -> dict:
    values = pe["values"]
    obr = "gov.economic_assumptions.indices.obr."
    last = max(int(y) for y in values[obr + "consumer_price_index"])
    first = 2010
    indices, notes = {}, {}

    deflators = _hbai_deflators()
    entry = {}
    projection_from = None
    for variant in ("bhc", "ahc"):
        series = {
            y: r["value"]
            for y, r in deflators[variant].items()
            if int(y) >= first
        }
        projection_from = _project(
            series, values[obr + "consumer_price_index"], first, last
        )
        entry[variant] = series
    indices["hbai_deflator"] = {
        **entry,
        "projection_from": projection_from,
        "label": (
            "HBAI annual deflators BHCYRDEF (CPI including mortgage "
            "interest, ground rent and dwelling insurance) and AHCYRDEF "
            "(CPI excluding rents, maintenance repairs and water charges)"
        ),
        "rounding": "published to one decimal place",
        "source": provenance("sn5828_variables_guide", sheet="Deflators"),
        "projection_source": (
            "Years from projection_from carry the last outturn by "
            "policyengine-uk's gov.economic_assumptions.indices.obr."
            "consumer_price_index, the index its absolute poverty lines "
            "uprate by (pe_uk_parameters.json)."
        ),
    }
    notes["hbai_deflator"] = deflators

    ons = {
        "cpi": ("ons_d7bt", "consumer_price_index"),
        "cpih": ("ons_l522", "cpih"),
        "rpi": ("ons_chaw", "rpi"),
        "awe": ("ons_kab9", "average_earnings"),
    }
    for name, (key, obr_name) in ons.items():
        header, fy = _ons_fy_average(key)
        series = {y: v for y, v in fy.items() if int(y) >= first}
        projection_from = _project(series, values[obr + obr_name], first, last)
        indices[name] = {
            "bhc": series,
            "ahc": dict(series),
            "projection_from": projection_from,
            "label": header.get("Title"),
            "method": (
                "financial-year (April to March) mean of the monthly series"
            ),
            "source": provenance(
                key,
                series_id=SOURCES[key]["series_id"],
                release_date=header.get("Release date"),
            ),
            "projection_source": (
                "Years from projection_from carry the last complete "
                f"financial year by policyengine-uk's {obr}{obr_name} "
                "(pe_uk_parameters.json)."
            ),
        }
    return {
        "generated_by": GENERATED_BY,
        "description": (
            "Annual price and earnings indices keyed by policyengine-uk "
            "period (2024 = FYE 2025). Indices without BHC/AHC variants "
            "repeat the same series under both keys."
        ),
        "indices": indices,
        "pending": {
            "hci": {
                "status": "pending",
                "reason": (
                    "ONS Household Costs Indices not yet pinned; the index "
                    "is not offered until a source file is added here."
                ),
                "source_url": (
                    "https://www.ons.gov.uk/economy/inflationandpriceindices"
                    "/bulletins/householdcostsindicesforukhouseholds/latest"
                ),
            }
        },
        "hbai_deflator_cells": notes["hbai_deflator"],
    }


# --------------------------------------------------------------------------
# Benchmarks
# --------------------------------------------------------------------------


def _preset(measure: str, variant: str, year: int) -> str | None:
    if measure == "relative":
        return f"hbai_relative_{variant}"
    if year >= FYE2025_ANCHOR_FROM:
        return f"hbai_absolute_{variant}"
    return f"hbai_absolute_fye2011_{variant}"


def _headline_records(summary: dict) -> tuple[list, list]:
    key = "hbai_summary"
    records, series = [], {}
    for group, (pct_sheet, num_sheet) in GROUP_TABLES.items():
        for sheet, unit in ((pct_sheet, "percent"), (num_sheet, "millions")):
            rows = summary[sheet]
            title = table_title(rows)
            for row_number, year, cells, geo, suite in year_rows(rows):
                for (measure, variant), col in SUMMARY_COLUMNS.items():
                    value = number(cells[col]) if col < len(cells) else None
                    if value is None:
                        continue
                    preset = _preset(measure, variant, year)
                    anchor = (
                        None
                        if measure == "relative"
                        else (
                            "fye2025"
                            if year >= FYE2025_ANCHOR_FROM
                            else "fye2011"
                        )
                    )
                    rec = {
                        "id": f"{preset}.{group}.{unit}.{year}",
                        "preset": preset,
                        "measure": f"{measure}_low_income_60",
                        "housing_costs": variant,
                        "group": group,
                        "year": year,
                        "period": fye_label(year),
                        "value": value,
                        "unit": unit,
                        "geography": geo,
                        "anchor": anchor,
                        **provenance(
                            key,
                            table=title.split(":")[0],
                            sheet=sheet,
                            row=row_number,
                            column=col,
                        ),
                    }
                    records.append(rec)
                    sid = f"{preset}.{group}.{unit}"
                    s = series.setdefault(
                        sid,
                        {
                            "id": sid,
                            "preset": preset,
                            "group": group,
                            "unit": unit,
                            "housing_costs": variant,
                            "anchor": anchor,
                            "values": {},
                            "geography": {},
                            **provenance(
                                key, table=title.split(":")[0], sheet=sheet
                            ),
                        },
                    )
                    s["values"][str(year)] = value
                    s["geography"][str(year)] = geo
    return records, list(series.values())


def _share_columns(rows) -> dict:
    """Map ``(variant, share)`` to a column in a detailed-breakdown table.

    The header row lists the shares 0.5, 0.6, 0.7 once per block; the last
    two blocks are the income-threshold rates before and after housing
    costs (the children's tables put material deprivation blocks first).
    """
    for _, cells in rows[:12]:
        starts = [
            i
            for i in range(len(cells) - 2)
            if tuple(cells[i : i + 3]) == SHARE_LABELS
        ]
        if len(starts) >= 2:
            bhc, ahc = starts[-2], starts[-1]
            return {
                (variant, label.split(".")[1] + "0"): start + k
                for variant, start in (("bhc", bhc), ("ahc", ahc))
                for k, label in enumerate(SHARE_LABELS)
            }
    raise ValueError("no 0.5/0.6/0.7 header row found")


def _breakdown_records(
    key: str, sheet: str, group: str, wanted: dict, breakdown: str
) -> list:
    rows = read_ods(source_path(key))[sheet]
    title = table_title(rows).split(":")[0]
    if not any("Income thresholds" in str(c) for _, r in rows[:10] for c in r):
        raise ValueError(f"{sheet}: no income-threshold block")
    columns = _share_columns(rows)
    out = []
    for row_number, cells in rows:
        label = str(cells[0] or "").strip() if cells else ""
        if label not in wanted:
            continue
        for (variant, share), col in columns.items():
            value = number(cells[col]) if col < len(cells) else None
            if value is None:
                continue
            suffix = "" if share == "60" else f"_{share}"
            preset = f"hbai_relative_{variant}{suffix}"
            out.append(
                {
                    "id": f"{preset}.{group}.{breakdown}.{label}",
                    "preset": preset,
                    "group": group,
                    "breakdown": breakdown,
                    "category": label,
                    "code": wanted[label],
                    "year": 2024,
                    "period": fye_label(2024),
                    "value": value,
                    "unit": "percent",
                    "geography": "UK",
                    "three_year_average": breakdown == "region",
                    **provenance(
                        key,
                        table=title,
                        sheet=sheet,
                        row=row_number,
                        column=col,
                    ),
                }
            )
    return out


def _source_year(rows) -> int | None:
    for _, cells in rows[:8]:
        for c in cells:
            m = re.search(r"Source: FRS (\d{4})/(\d{2})", str(c or ""))
            if m:
                return int(m.group(1))
    return None


def _share_records(key: str, sheet: str, group: str, total: str) -> list:
    rows = read_ods(source_path(key))[sheet]
    year = _source_year(rows)
    recs = [
        r
        for r in _breakdown_records(key, sheet, group, {total: None}, "total")
        if r["preset"].endswith(("_50", "_70"))
    ]
    for r in recs:
        r["year"], r["period"] = year, fye_label(year)
        r["id"] = f"{r['preset']}.{group}.{year}"
        del r["breakdown"], r["category"], r["code"], r["three_year_average"]
    return recs


def _combined_cpa_records(summary: dict) -> list:
    """Table 1.4c: children in combined low income (below 70% of the
    contemporary median) and material deprivation, BHC: the published
    CPA 2010 combined measure."""
    key, sheet = "hbai_summary", "1_4c"
    rows = summary[sheet]
    header = None
    for _, cells in rows:
        if any("Relative low income below 70" in str(c) for c in cells):
            header = cells
            break
    col = next(
        i
        for i, c in enumerate(header)
        if "Relative low income below 70" in str(c)
    )
    out = []
    for row_number, year, cells, geo, suite in year_rows(rows):
        value = number(cells[col]) if col < len(cells) else None
        if value is None:
            continue
        out.append(
            {
                "id": (
                    f"cpa2010_combined_low_income.children.{year}"
                    + (f".{suite.split()[0]}_suite" if suite else "")
                ),
                "preset": "cpa2010_combined_low_income",
                "group": "children",
                "year": year,
                "period": fye_label(year),
                "value": value,
                "unit": "percent",
                "geography": "UK",
                "material_deprivation_suite": suite,
                "note": (
                    "Published combined measure (low income and material "
                    "deprivation); povcalc computes only the low-income "
                    "leg, so this is a differently defined comparator."
                ),
                **provenance(
                    key,
                    table=table_title(rows).split(":")[0],
                    sheet=sheet,
                    row=row_number,
                    column=col,
                ),
            }
        )
    return out


def build_benchmarks() -> dict:
    summary = read_ods(source_path("hbai_summary"))
    records, series = _headline_records(summary)
    # The Child Poverty Act 2010 relative and absolute measures are the
    # HBAI children BHC series (statutory_targets.json gives the basis).
    statutory = []
    for rec in records:
        if rec["group"] != "children" or rec["housing_costs"] != "bhc":
            continue
        if rec["preset"] == "hbai_relative_bhc":
            statutory.append({**rec, "preset": "cpa2010_relative"})
        elif rec["preset"] == "hbai_absolute_fye2011_bhc":
            statutory.append({**rec, "preset": "cpa2010_absolute"})
    for rec in statutory:
        rec["id"] = rec["id"].replace(
            rec["id"].split(".")[0], rec["preset"], 1
        )
    pop, kids = "hbai_population_db", "hbai_children_db"
    breakdowns = (
        _breakdown_records(pop, "3_6db", "all", TENURE_CODES, "tenure")
        + _breakdown_records(
            pop, "3_6db", "all", {**REGION_CODES, **COUNTRY_CODES}, "region"
        )
        + _breakdown_records(pop, "3_5db", "all", FAMILY_CODES, "family_type")
    )
    shares = _share_records(
        pop, "3_5db", "all", "All individuals (millions=100%)"
    ) + _share_records(kids, "4_5db", "children", "All children")
    return {
        "generated_by": GENERATED_BY,
        "description": (
            "Published HBAI rates (percent) and counts (millions of "
            "individuals) for the presets povcalc computes. Years are "
            "policyengine-uk periods (2024 = FYE 2025). Absolute rates use "
            "the FYE 2025 reference year from FYE 2022 and the FYE 2011 "
            "reference year before (preset hbai_absolute_fye2011_*). "
            "Rates before FYE 2003 cover Great Britain. Regional rates are "
            "three-year averages."
        ),
        "hbai_zip": {
            "source_url": HBAI_ZIP_URL,
            "sha256": HBAI_ZIP_SHA256,
            "note": (
                "The members read here are pinned individually; the zip's "
                "hash is recorded so they can be re-extracted."
            ),
        },
        "records": records
        + statutory
        + shares
        + breakdowns
        + _combined_cpa_records(summary),
        "series": series,
        "pending": {
            "scotland2017": {
                "status": "pending",
                "reason": (
                    "Scottish Government Poverty and Income Inequality in "
                    "Scotland tables not yet pinned."
                ),
                "source_url": ("https://data.gov.scot/poverty/"),
            },
            "working_age_and_pensioner_50_70": {
                "status": "pending",
                "reason": (
                    "Working-age and pensioner detailed breakdown tables "
                    "(5.5db, 6.5db) are in the HBAI zip but not pinned yet."
                ),
                "source_url": HBAI_ZIP_URL,
            },
        },
    }


# --------------------------------------------------------------------------
# Statutory targets
# --------------------------------------------------------------------------


def _percent(text: str, pattern: str) -> list[float]:
    return [float(x) / 100 for x in re.findall(pattern, text)]


def build_statutory_targets() -> dict:
    cpa = act_sections(source_path("cpa2010_enacted"))
    scot = act_sections(source_path("cpsa2017"))
    wrwa = act_sections(source_path("wrwa2016_s7"))
    persistent_regs = act_sections(source_path("cpa2010_persistent_regs"))

    def leg(key, section, **extra):
        return provenance(key, section=section, **extra)

    def line_share(text):
        return _percent(
            text,
            r"less than (\d+)% of (?:the )?(?:amount of )?"
            r"(?:median|the adjusted base amount)",
        )[0]

    def target(text):
        return _percent(text, r"less than (\d+)% of children")[0]

    def fy_from(text):
        m = re.search(r"financial year beginning with 1 April (\d{4})", text)
        return int(m.group(1))

    scot_targets = {}
    for section, name in (("1", "final"), ("2", "interim")):
        text = scot[section]
        shares = _percent(text, r"less than (\d+)% fall within")
        scot_targets[name] = {
            "year": fy_from(text),
            "relative": shares[0],
            "absolute": shares[1],
            "combined_low_income_and_material_deprivation": shares[2],
            "persistent": shares[3],
            **leg("cpsa2017", section),
        }
    cpa_section7 = cpa["7"]
    renamed = "Life Chances Act 2010" in json.dumps(
        act_sections(source_path("cpa2010_current"))
    )
    return {
        "generated_by": GENERATED_BY,
        "description": (
            "Statutory child poverty measures and targets, transcribed "
            "from the legislation.gov.uk XML. Shares are fractions; years "
            "are policyengine-uk periods (the financial year beginning 1 "
            "April of that year)."
        ),
        "cpa2010": {
            "relative": {
                "line_median_share": line_share(cpa["3"]),
                "target_share": target(cpa["3"]),
                **leg("cpa2010_enacted", "3"),
            },
            "combined_low_income_and_material_deprivation": {
                "line_median_share": line_share(cpa["4"]),
                "target_share": target(cpa["4"]),
                **leg("cpa2010_enacted", "4"),
            },
            "absolute": {
                "line_median_share": line_share(cpa["5"]),
                "target_share": target(cpa["5"]),
                "base_year": fy_from(cpa["5"]),
                **leg("cpa2010_enacted", "5"),
            },
            "persistent": {
                "line_median_share": line_share(cpa["6"]),
                "target_share": _percent(
                    persistent_regs["2"], r"target percentage is (\d+)%"
                )[0],
                "target_source": provenance(
                    "cpa2010_persistent_regs", section="regulation 2"
                ),
                "note": (
                    "Section 6(3) left the percentage to regulations; "
                    "SI 2014/3232 set it from 31 December 2014."
                ),
                **leg("cpa2010_enacted", "6"),
            },
            "target_year": {
                "value": fy_from(cpa["2"]),
                **leg("cpa2010_enacted", "2"),
            },
            "housing_costs": {
                "value": (
                    "bhc"
                    if "are not to include housing costs" in cpa_section7
                    else None
                ),
                "evidence": (
                    "s7(2): the deductions prescribed in calculating net "
                    "household income are not to include housing costs"
                ),
                **leg("cpa2010_enacted", "7"),
            },
            "repealed_targets": {
                "value": "Sections 1 to 11" in wrwa["7"],
                "evidence": (
                    "Welfare Reform and Work Act 2016 s7(1) repeals "
                    "sections 1 to 11 of the Child Poverty Act 2010"
                ),
                **leg("wrwa2016_s7", "7"),
            },
            "renamed_life_chances_act_2010": {
                "value": renamed,
                "evidence": (
                    "The latest text's short title reads Life Chances Act "
                    "2010, by virtue of the Welfare Reform and Work Act 2016"
                ),
                **leg("cpa2010_current", "short title"),
            },
        },
        "scotland2017": {
            "relative": {
                "line_median_share": line_share(scot["3"]),
                **leg("cpsa2017", "3"),
            },
            "absolute": {
                "line_median_share": line_share(scot["4"]),
                "base_year": fy_from(scot["4"]),
                **leg("cpsa2017", "4"),
            },
            "combined_low_income_and_material_deprivation": {
                "line_median_share": _percent(
                    scot["5"], r"less than (\d+)% of median"
                )[0],
                **leg("cpsa2017", "5"),
            },
            "persistent": {
                "line_median_share": _percent(
                    scot["6"], r"less than (\d+)% of median"
                )[0],
                **leg("cpsa2017", "6"),
            },
            "targets": scot_targets,
            "housing_costs": {
                "value": (
                    "ahc"
                    if "deductions to be made in calculating net household "
                    "income include housing costs" in scot["7"]
                    else None
                ),
                "median_geography": (
                    "uk"
                    if "median equivalised net household income for the "
                    "United Kingdom" in scot["7"]
                    else None
                ),
                **leg("cpsa2017", "7"),
            },
            "outturns": {
                "status": "pending",
                "source_url": "https://data.gov.scot/poverty/",
            },
        },
    }


# --------------------------------------------------------------------------
# Material deprivation (persistence pending)
# --------------------------------------------------------------------------


def build_deprivation() -> dict:
    key = "hbai_summary"
    summary = read_ods(source_path(key))
    records = []
    for sheet, group in (
        ("1_4g", "children"),
        ("1_5h", "working_age"),
        ("1_6c", "pensioners"),
    ):
        rows = summary[sheet]
        title = table_title(rows)
        pct_col = num_col = None
        for _, cells in rows:
            if "Percentage" not in cells:
                continue
            pct_col = cells.index("Percentage")
            num_col = cells.index("Number (millions)")
            break
        for row_number, year, cells, geo, suite in year_rows(rows):
            for unit, col in (("percent", pct_col), ("millions", num_col)):
                value = (
                    number(cells[col])
                    if col is not None and col < len(cells)
                    else None
                )
                if value is None:
                    continue
                records.append(
                    {
                        "id": (
                            f"material_deprivation.{group}.{unit}.{year}"
                            + (f".{suite.split()[0]}_suite" if suite else "")
                        ),
                        "measure": "material_deprivation",
                        "group": group,
                        "year": year,
                        "period": fye_label(year),
                        "value": value,
                        "unit": unit,
                        "question_suite": suite,
                        "reference_only": True,
                        **provenance(
                            key,
                            table=title.split(":")[0],
                            sheet=sheet,
                            row=row_number,
                            column=col,
                        ),
                    }
                )
    return {
        "generated_by": GENERATED_BY,
        "description": (
            "Reference-only material deprivation series from HBAI (the "
            "model holds no deprivation items). Where a year was published "
            "on two question suites the later suite is kept and named."
        ),
        "records": records,
        "pending": {
            "persistent_low_income": {
                "status": "pending",
                "reason": "DWP Income Dynamics tables not yet pinned.",
                "source_url": (
                    "https://www.gov.uk/government/collections/"
                    "income-dynamics-statistics"
                ),
            }
        },
    }


# --------------------------------------------------------------------------


# Sources that are not committed with the repository, the output each feeds
# and why. A clone may lack them; every other pinned file must exist.
UKDS_TERMS = "UK Data Service terms need permission to redistribute it"
SECRET_SCAN = (
    "its legislation.gov.uk commentary IDs trip secret scanning; Open "
    "Government Licence, fetch it from legislation.gov.uk"
)
NOT_REDISTRIBUTED = {
    "sn5828_absolute_median": ("hbai_medians_and_lines.json", UKDS_TERMS),
    "sn5828_variables_guide": ("inflation_indices.json", UKDS_TERMS),
    "cpa2010_current": ("statutory_targets.json", SECRET_SCAN),
    "cpsa2017": ("statutory_targets.json", SECRET_SCAN),
}


def absent_sources() -> list[str]:
    """Keys of the not-committed sources missing from this folder."""
    return [
        key
        for key in NOT_REDISTRIBUTED
        if not (HERE / SOURCES[key]["file"]).exists()
    ]


def skipped_outputs() -> dict:
    """Outputs that cannot be rebuilt here, mapped to the missing files
    (with the reason each is not committed)."""
    skipped: dict = {}
    for key in absent_sources():
        output, reason = NOT_REDISTRIBUTED[key]
        skipped.setdefault(output, []).append((SOURCES[key]["file"], reason))
    return skipped


def outputs(skip=()) -> dict:
    pe = json.loads((DATA / "pe_uk_parameters.json").read_text("utf-8"))
    builders = {
        "hbai_medians_and_lines.json": lambda: build_medians_and_lines(pe),
        "inflation_indices.json": lambda: build_inflation_indices(pe),
        "hbai_benchmarks.json": build_benchmarks,
        "statutory_targets.json": build_statutory_targets,
        "deprivation_and_persistence_benchmarks.json": build_deprivation,
    }
    return {
        name: build() for name, build in builders.items() if name not in skip
    }


def render(data: dict) -> bytes:
    text = json.dumps(data, indent=1, allow_nan=False, ensure_ascii=False)
    return (text + "\n").encode("utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    absent = absent_sources()
    # Every other pinned file must be present and match its pin, even when
    # the output it feeds is skipped for a missing not-committed file.
    for key in SOURCES:
        if key not in absent:
            source_path(key)
    skipped = skipped_outputs()
    for name, missing in skipped.items():
        action = "skipped" if args.check else "left unchanged"
        for file, reason in missing:
            print(
                f"{name} {action}: data/uk_benchmark_sources/{file} is not "
                f"committed ({reason}); download it from the URL in "
                "data/uk_benchmark_sources/README.md to check or rebuild it",
                file=sys.stderr,
            )
    built = {name: render(data) for name, data in outputs(skipped).items()}
    if args.check:
        stale = [
            name
            for name, contents in built.items()
            if not (DATA / name).exists()
            or (DATA / name).read_bytes() != contents
        ]
        if stale:
            print(
                f"Rebuild with {GENERATED_BY}: {', '.join(stale)}",
                file=sys.stderr,
            )
        return int(bool(stale))
    for name, contents in built.items():
        (DATA / name).write_bytes(contents)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
