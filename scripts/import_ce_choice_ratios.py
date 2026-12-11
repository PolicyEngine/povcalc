"""Import spm-calculator's CE choice ratios into povcalc and the web app.

spm-calculator's ``scripts/build_ce_choice_ratios.py`` reruns its CE
Interview replication under each combination of the five threshold choices
BLS makes and writes each cell's threshold over the baseline's. This script
reads that receipt at a pinned spm-calculator commit, checks it, and writes
the ratios and their replicate standard errors to
``povcalc/data/ce_choice_ratios.json`` and the identical web copy.

    python scripts/import_ce_choice_ratios.py --commit <spm-calculator sha>

``--receipt`` reads a local copy instead of fetching from GitHub. The
output records the commit and the receipt's SHA-256 either way, so a
reviewer can fetch the receipt at that commit and compare; nothing in CI
does that for them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "PolicyEngine/spm-calculator"
RECEIPT_PATH = "spm_calculator/data/current/ce_choice_ratios_2019_2025.json"
OUTPUTS = (
    ROOT / "povcalc" / "data" / "ce_choice_ratios.json",
    ROOT / "web" / "public" / "data" / "ce_choice_ratios.json",
)
# Ratios and standard errors keep six decimals: under a dollar on any
# published threshold, before the engines round thresholds to dollars.
DECIMALS = 6


def fetch_receipt(commit: str) -> bytes:
    url = (
        f"https://raw.githubusercontent.com/{REPOSITORY}/{commit}/"
        f"{RECEIPT_PATH}"
    )
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def _rounded(values: list) -> list:
    """Round each value; None marks a ratio the receipt suppresses."""
    out = []
    for value in values:
        if value is None:
            out.append(None)
            continue
        if not math.isfinite(value):
            raise ValueError(f"Non-finite value {value!r} in the receipt.")
        out.append(round(float(value), DECIMALS))
    return out


def convert(raw: bytes, commit: str) -> dict:
    """Return povcalc's ratio file for the receipt bytes ``raw``."""
    receipt = json.loads(raw)
    baseline = receipt["baseline_key"]
    ratios: dict = {}
    errors: dict = {}
    for year in map(str, receipt["targets"]):
        cells = receipt["cells"][year]
        if cells[baseline] != [1.0] * len(receipt["ratio_order"]):
            raise ValueError(f"{year}: the baseline ratio is not exactly 1.")
        ratios[year] = {}
        errors[year] = {}
        for key, cell in sorted(cells.items()):
            if isinstance(cell, dict):
                ratios[year][key] = {"unavailable": cell["unavailable"]}
                continue
            se = receipt["cell_standard_errors"][year].get(key)
            if not isinstance(se, list):
                raise ValueError(f"{year} {key}: no standard errors.")
            # Every ratio that ships carries its standard error.
            if [v is None for v in se] != [v is None for v in cell]:
                raise ValueError(
                    f"{year} {key}: ratios and standard errors differ in "
                    "which values are suppressed."
                )
            if None in cell and key not in receipt["suppressed"][year]:
                raise ValueError(
                    f"{year} {key}: a ratio is null with no reason."
                )
            ratios[year][key] = _rounded(cell)
            errors[year][key] = _rounded(se)
    document = {
        "generated_by": "scripts/import_ce_choice_ratios.py",
        "source": {
            "repository": REPOSITORY,
            "commit": commit,
            "path": RECEIPT_PATH,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "generated_on": receipt["generated_on"],
        },
        "method": receipt["method"],
        "limitations": receipt["limitations"],
        "choices": receipt["choices"],
        "key_order": receipt["key_order"],
        "ratio_order": receipt["ratio_order"],
        "baseline_key": baseline,
        "decimals": DECIMALS,
        "ratios": ratios,
        "standard_errors": errors,
    }
    document["min_group_rows"] = receipt["min_group_rows"]
    document["suppressed"] = receipt["suppressed"]
    document["no_standard_error"] = receipt["no_standard_error"]
    return document


def _change(ratio: float, se: float) -> str:
    change = (ratio - 1.0) * 100.0
    sign = "+" if change > 0.05 else "−" if change < -0.05 else ""
    # A positive standard error under 0.05 points would print as 0.0.
    error = "<0.1" if 0 < se * 100 < 0.05 else f"{se * 100:.1f}"
    return f"{sign}{abs(change):.1f}% ({error})"


def paper_table(document: dict, year: int) -> list[str]:
    """Return the paper's table rows: each one-choice change for ``year``.

    Each cell shows the percent change from the replication's threshold
    under BLS's current-method choices and, in parentheses, its standard
    error in percentage points.
    """
    columns = ["renter", "owner_with_mortgage", "owner_without_mortgage"]
    columns.append("pooled")
    position = {n: i for i, n in enumerate(document["ratio_order"])}
    defaults = document["baseline_key"].split("|")
    cells = document["ratios"][str(year)]
    errors = document["standard_errors"][str(year)]
    rows = [
        "| Choice | Alternative | Renters | Owners with a mortgage "
        "| Owners without one | Pooled |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for i, choice in enumerate(document["choices"]):
        for option in choice["options"][1:]:
            key = "|".join(
                [*defaults[:i], option["value"], *defaults[i + 1 :]]
            )
            cell = cells[key]
            if isinstance(cell, dict):
                values = ["—"] * len(columns)
            else:
                se = errors[key]
                values = [
                    "—"
                    if cell[position[c]] is None
                    else _change(cell[position[c]], se[position[c]])
                    for c in columns
                ]
            rows.append(
                f"| {choice['label']} | {option['label']} | "
                + " | ".join(values)
                + " |"
            )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--commit", required=True)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    raw = (
        args.receipt.read_bytes()
        if args.receipt
        else fetch_receipt(args.commit)
    )
    document = convert(raw, args.commit)
    text = json.dumps(document, separators=(",", ":"), sort_keys=True)
    for path in OUTPUTS:
        path.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote {path.relative_to(ROOT)} ({len(text):,} bytes)")


if __name__ == "__main__":
    main()
