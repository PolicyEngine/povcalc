"""Rebuild only the fixed-weight FCSUti approximation offline.

Run python scripts/build_fcsuti_cpi.py with --check to compare without writing.
Install the project's dev dependencies for the pinned CPI inputs.
"""

import argparse
import json
from importlib.metadata import version
from pathlib import Path

from spm_calculator import fcsuti_cpi as cpi

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "povcalc/data/inflation_indices.json"
SOURCE = (
    "spm-calculator 1.1.0: get_packaged_cpi_series for each CPI_SERIES "
    "component, then combine_cpi_series with FCSUTI_WEIGHTS and base year "
    "2021, rounded to four decimals"
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if version("spm-calculator") != "1.1.0":
        raise SystemExit("Install spm-calculator==1.1.0 to rebuild fcsuti_cpi")

    original = DATA.read_text(encoding="utf-8")
    data = json.loads(original)
    start, end = data["years"]
    components = {
        name: cpi.get_packaged_cpi_series(series_id, start, end)
        for name, series_id in cpi.CPI_SERIES.items()
    }
    levels = cpi.combine_cpi_series(
        components, cpi.FCSUTI_WEIGHTS, start, end, base_year=2021
    )
    entry = data["indices"]["fcsuti_cpi"]
    entry["source"] = SOURCE
    entry["values"] = {str(y): round(v, 4) for y, v in levels.items()}
    fresh = json.dumps(data, indent=1) + "\n"
    if fresh != original:
        if args.check:
            raise SystemExit(
                "Run python scripts/build_fcsuti_cpi.py to refresh fcsuti_cpi"
            )
        DATA.write_text(fresh, encoding="utf-8")


if __name__ == "__main__":
    main()
