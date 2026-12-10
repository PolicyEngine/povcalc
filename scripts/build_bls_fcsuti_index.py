"""Add BLS's posted FCSUti CPI-U to povcalc/data/inflation_indices.json.

BLS posts an annual FCSUti price index (food, clothing, shelter, utilities,
telephone and internet) beside CPI-U and C-CPI-U on its research poverty
thresholds pages. PolicyEngine Chronicle does not hold the series yet, so this
script reads a committed copy of the page's table from
data/inflation_index_sources/, checks it against the SHA-256 pinned here,
parses the FCSUti column and writes it as ``indices.bls_fcsuti``; nothing is
typed in by hand. It also sets the file's ``count``. The file's other 24
series come from a generator that was never committed (see its
``generated_by``), so the script leaves them as they are.

Usage:
  python scripts/build_bls_fcsuti_index.py          # write the entry
  python scripts/build_bls_fcsuti_index.py --check  # fail if a rebuild differs
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INDICES_JSON = REPO / "povcalc" / "data" / "inflation_indices.json"
SNAPSHOT = (
    REPO
    / "data"
    / "inflation_index_sources"
    / "bls_spm_chart_2025data_table.html"
)
SNAPSHOT_SHA256 = (
    "883f57b213813695d871232fdde0e43562db63356e2a4622408595fce0d5f64d"
)
URL = "https://www.bls.gov/pir/spm/spm_chart_2025data.htm"
RETRIEVED = "2026-12-10"
PAGE_MODIFIED = "2026-09-24"
KEY = "bls_fcsuti"
HEADER = ["Annual Average", "CPI-U", "C-CPI-U", "FCSUti"]
# BLS prints a dash for a value it has not published yet.
UNPUBLISHED = {"-", "\u2013", "\u2014"}


class _TableText(HTMLParser):
    """Collect a table's caption and the text of each row's cells."""

    def __init__(self) -> None:
        super().__init__()
        self.caption: list[str] = []
        self.rows: list[list[str]] = []
        self._in_caption = False
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "caption":
            self._in_caption = True
        elif tag == "tr":
            self.rows.append([])
        elif tag in ("th", "td"):
            self._cell = []

    def handle_endtag(self, tag):
        if tag == "caption":
            self._in_caption = False
        elif tag in ("th", "td") and self._cell is not None:
            self.rows[-1].append(" ".join("".join(self._cell).split()))
            self._cell = None

    def handle_data(self, data):
        if self._in_caption:
            self.caption.append(data)
        if self._cell is not None:
            self._cell.append(data)


def read_snapshot(path: Path = SNAPSHOT) -> bytes:
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != SNAPSHOT_SHA256:
        raise SystemExit(
            f"{path} has SHA-256 {digest}, expected {SNAPSHOT_SHA256}"
        )
    return data


def parse_table(table: bytes) -> tuple[int, dict[str, dict[str, float]]]:
    """Return the table's base year and each column's values by year."""
    parser = _TableText()
    parser.feed(table.decode("utf-8"))
    caption = " ".join("".join(parser.caption).split())
    base = re.search(r"\((\d{4})=100\)", caption)
    if "FCSUti" not in caption or base is None:
        raise SystemExit(f"unexpected caption {caption!r}")
    rows = [row for row in parser.rows if row]
    if rows[0] != HEADER:
        raise SystemExit(f"unexpected header {rows[0]!r}")
    columns: dict[str, dict[str, float]] = {name: {} for name in HEADER[1:]}
    for row in rows[1:]:
        if not re.fullmatch(r"\d{4}", row[0]):
            continue
        if len(row) != len(HEADER):
            raise SystemExit(f"unexpected row {row!r}")
        for name, cell in zip(HEADER[1:], row[1:]):
            if re.fullmatch(r"\d+\.\d+", cell):
                columns[name][row[0]] = float(cell)
            elif cell not in UNPUBLISHED:
                raise SystemExit(f"unexpected cell {cell!r} in {row!r}")
    fcsuti = columns["FCSUti"]
    years = [int(year) for year in fcsuti]
    if years != list(range(years[0], years[-1] + 1)):
        raise SystemExit(f"FCSUti years are not consecutive: {years}")
    base_year = int(base.group(1))
    for name, values in columns.items():
        if values.get(str(base_year)) != 100.0:
            raise SystemExit(f"{name} is not 100 in base year {base_year}")
    return base_year, columns


def cpi_u_comparison(
    base_year: int, posted: dict[str, float], cpi_u: dict[str, float]
) -> str:
    """Compare the table's CPI-U column with cpi_u rebased to its base."""
    years = sorted(set(posted) & set(cpi_u))
    last = years[-1]

    def rebased(year: str) -> float:
        return cpi_u[year] / cpi_u[str(base_year)] * 100

    gap = max(abs(posted[y] - rebased(y)) for y in years[:-1])
    implied = posted[last] * cpi_u[str(base_year)] / 100
    return (
        f"The same table's CPI-U column matches cpi_u rebased to "
        f"{base_year} to within {gap:.3f} for {years[0]}-{years[-2]}, but "
        f"its {last} value ({posted[last]:.3f}) implies a {last} CPI-U "
        f"annual average of about {implied:.2f}, against {cpi_u[last]} in "
        f"cpi_u; the page does not say how BLS averaged {last}."
    )


def build_entry(table: bytes, cpi_u: dict[str, float]) -> dict:
    base_year, columns = parse_table(table)
    values = columns["FCSUti"]
    first, last = min(values), max(values)
    return {
        "official_id": None,
        "fred_id": None,
        "label": "BLS FCSUti CPI-U (published research series)",
        "category": "aggregate",
        "source": (
            f"BLS research poverty thresholds, FCSUti column, {URL} "
            f"(annual averages, {base_year}=100)"
        ),
        "retrieved": RETRIEVED,
        "note": (
            "Published by BLS, not computed here: the FCSUti column of BLS's "
            "table of annual CPI-U, C-CPI-U and FCSUti index levels for "
            f"{first}-{last} ({base_year}=100), copied as posted (page last "
            f"modified {PAGE_MODIFIED}; the table's bytes are in "
            "data/inflation_index_sources/ and "
            "scripts/build_bls_fcsuti_index.py parses them). The page gives "
            "no CPI series ID for it. Only ratios between years enter "
            f"povcalc, so the {base_year} base does not matter. "
            + cpi_u_comparison(base_year, columns["CPI-U"], cpi_u)
        ),
        "values": values,
    }


def render(table: bytes, current: dict) -> str:
    out = dict(current)
    indices = dict(current["indices"])
    indices[KEY] = build_entry(table, indices["cpi_u"]["values"])
    out["indices"] = indices
    out["count"] = len(indices)
    return json.dumps(out, indent=1) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--check",
        action="store_true",
        help="fail if the committed file differs from a rebuild",
    )
    args = ap.parse_args()
    committed = INDICES_JSON.read_text(encoding="utf-8")
    fresh = render(read_snapshot(), json.loads(committed))
    if args.check:
        if fresh != committed:
            raise SystemExit(
                f"{INDICES_JSON.relative_to(REPO)} differs from a rebuild; "
                "run scripts/build_bls_fcsuti_index.py"
            )
        print(f"{INDICES_JSON.relative_to(REPO)} matches a rebuild")
        return
    INDICES_JSON.write_text(fresh, encoding="utf-8")
    print(f"wrote {KEY} to {INDICES_JSON.relative_to(REPO)}")


if __name__ == "__main__":
    main()
