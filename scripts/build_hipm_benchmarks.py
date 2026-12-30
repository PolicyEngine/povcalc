"""Build health benchmark tables from the reduced public files.

Use --check for an offline byte comparison. Use --index YEAR to check the
weighted price for one income year against the cached CPS ASEC survey.
"""

import argparse
import csv
import gzip
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "data" / "hipm_sources"
DATA = ROOT / "povcalc" / "data"
BENCHMARKS = DATA / "hipm_benchmarks.json"
PRICES = DATA / "hipm_area_prices.json"
GENERATED_BY = "scripts/build_hipm_benchmarks.py"
MICROCOSM_FIELDS = ("state_aca_silver_40_monthly", "aca_age_curves_to_40")
MICROCOSM_YEAR_FIELDS = (
    "medicare_benchmark_annual",
    "medicare_ma_moop_cap_individual",
)


def verify_inputs():
    for line in (INPUTS / "SHA256SUMS").read_text().splitlines():
        expected, name = line.split()
        if (
            hashlib.sha256((INPUTS / name).read_bytes()).hexdigest()
            != expected
        ):
            raise ValueError(f"Checksum mismatch for {name}")


def rows(name):
    with gzip.open(INPUTS / name, "rt", encoding="latin1", newline="") as f:
        yield from csv.reader(f)


def county_name(name):
    name = re.sub(
        r" (county|parish|city and borough|borough|census area|municipality|municipio)$",
        "",
        name.lower().replace("saint ", "st "),
    )
    return re.sub("[^a-z0-9]", "", name)


def county_areas(fixes):
    """Match CMS county names to Census codes within each state."""
    states = {}
    counties = {}
    for state, fips, code, name, _ in rows("dl/dd/county.txt.gz"):
        states[state] = fips
        counties[state, county_name(name)] = fips + code
        if name.lower().endswith(" city"):
            # A county of the same name takes priority over an independent city.
            counties.setdefault((state, county_name(name[:-5])), fips + code)

    aliases = fixes["aliases"]["counties"]
    spellings = fixes["spellings"]["names"]
    areas = defaultdict(set)
    for state, label, name, *_ in rows("dl/gra_raw.csv.gz"):
        match = re.match(r"Rating Area (\d+)", label)
        if not match or not name.strip():
            continue
        key = county_name(name)
        fips = (
            aliases.get(f"{state}-{key}")
            or counties.get((state, key))
            or counties.get((state, spellings.get(key)))
        )
        if fips:
            areas[fips].add(match[1])
    return states, areas


def areas_for_year(areas, overrides, year):
    """Give each county its one rating area for the year."""
    # The CMS pages describe the current map. Some states use ZIP codes
    # instead of counties, and several maps changed during these years.
    replacements = defaultdict(set)
    for group in overrides:
        if int(year) <= group.get("through", int(year)):
            for area, counties in group["areas"].items():
                for county in counties:
                    replacements[county].add(area)
    # HealthCare.gov's yearly plan lists name the area for each county.
    federal = defaultdict(set)
    for county, area, first, last in rows("dl/federal_county_areas.csv.gz"):
        if int(first) <= int(year) <= int(last):
            federal[county].add(area)
    matched = areas | replacements | federal
    split = [county for county, codes in matched.items() if len(codes) > 1]
    if split:
        raise ValueError(f"Several {year} rating areas: {split}")
    return {county: min(codes) for county, codes in matched.items()}


def metro_counties():
    """Keep each state's part of a CBSA separate in each Census list."""
    lists = []
    for vintage in ("13", "18", "23"):
        metros = defaultdict(list)
        for row in rows(f"dl/dd/l{vintage}.csv.gz"):
            if row[0][:5].isdigit() and row[9].isdigit():
                state = row[9].zfill(2)
                metros[f"{state}-{row[0][:5]}"].append(
                    state + row[10].zfill(3)
                )
        lists.append(metros)
    return lists


class Plan(NamedTuple):
    # This order breaks price ties by plan ID within a rating area.
    monthly: float
    plan_id: str
    individual: int
    family: int | None


def plan_limits(row):
    # Prefer the medical limit. Some plans give only a combined limit.
    # A family cell can also contain a smaller "per person" amount.
    individual = int((row[4] or row[6]).strip().lstrip("$").replace(",", ""))
    group = re.search(r"([\d,]+) per group", row[5] or row[7])
    return individual, int(group[1].replace(",", "")) if group else None


def exchange_files():
    files = defaultdict(list)
    with gzip.open(INPUTS / "dl/sbe_list.txt.gz", "rt") as f:
        for line in f:
            state, year, _ = line.split()
            files[year].append(("sbe", f"_{state}{year}"))
    return files


def rating_area_plans(year, exchanges, states, schedules):
    """Pick one silver plan per rating area, regardless of service area."""
    factors = schedules["federal_age_factors"]
    groups = defaultdict(list)
    for directory, suffix in [("ffm", year), *exchanges]:
        plans = {
            row[1]: (states[row[0]], *plan_limits(row))
            for row in rows(f"{directory}/plans{suffix}.csv.gz")
        }
        rates = defaultdict(dict)
        for row in rows(f"{directory}/rate{suffix}.csv.gz"):
            plan, label = row[:2]
            if plan not in plans or row[4] in ("", "NULL"):
                continue
            amount = float(row[4].replace("$", "").replace(",", ""))
            if 50 < amount < 5000:
                age = row[2] if directory == "ffm" else row[3]
                key = age if age in ("27", "40") else "other"
                prices = rates[plan, label.removeprefix("Rating Area ")]
                prices[key] = min(amount, prices.get(key, amount))

        for (plan, area), prices in rates.items():
            state, individual, family = plans[plan]
            if state in schedules["family_tiers"]:
                price = prices.get("other")
            elif "40" in prices:
                price = prices["40"]
            elif "27" in prices:
                price = prices["27"] * factors[40] / factors[27]
            else:
                price = prices.get("other")
            if price is not None:
                groups[state, area].append(
                    Plan(price, plan, individual, family)
                )

    return {
        key: sorted(plans)[1] if len(plans) > 1 else plans[0]
        for key, plans in groups.items()
    }


def area_prices(schedules):
    fixes = json.loads((INPUTS / "rating_area_fixes.json").read_text())
    states, areas = county_areas(fixes)
    metros = metro_counties()
    exchanges = exchange_files()
    wanted = defaultdict(list)
    with (INPUTS / "areas.csv").open() as f:
        for row in csv.DictReader(f):
            wanted[row["year"]].append(
                (row["level"], row["state_fips"], row["area"])
            )

    years = {}
    for year, keys in wanted.items():
        plans = rating_area_plans(year, exchanges[year], states, schedules)
        counties = {}
        by_state = defaultdict(list)
        for county, code in areas_for_year(
            areas, fixes["overrides"], year
        ).items():
            state = county[:2]
            plan = plans.get((state, code))
            if plan:
                # For state and metro ties use the larger limits, not the ID.
                counties[county] = (plan.monthly, plan.individual, plan.family)
                by_state[state].append(counties[county])

        output = years[year] = {"state": {}, "county": {}, "cbsa": {}}
        for level, state, area in keys:
            key = state + area
            if level == "state":
                price = max(by_state[state])
            elif level == "county":
                price = counties[key]
            else:
                key = f"{state}-{area}"
                for vintage in metros:
                    matches = [
                        counties[c]
                        for c in vintage.get(key, ())
                        if c in counties
                    ]
                    if matches:
                        price = max(matches)
                        break
                else:
                    raise ValueError(
                        f"No counties priced for {year} CBSA {key}"
                    )
            monthly, individual, family = price
            if state not in schedules["family_tiers"]:
                # Every state uses the federal curve here, its own or not.
                monthly /= schedules["federal_age_factors"][40]
            output[level][key] = [round(monthly, 2), individual, family]
    return {
        "generated_by": GENERATED_BY,
        "source": "CMS Marketplace and state exchange silver plans, CMS rating areas and Census county and CBSA lists. See data/hipm_sources/README.md.",
        "columns": ["age21_monthly", "moop_self", "moop_family"],
        "years": years,
    }


def household_prices(households, year, prices, schedules):
    """Check every published area code, including CBSAs with a known county."""
    factor = schedules["federal_age_factors"][40]
    seen = {level: set() for level in prices}
    monthly = []
    for state_id, county_id, metro_id in households[
        ["GESTFIPS", "GTCO", "GTCBSA"]
    ].itertuples(index=False, name=None):
        state = f"{state_id:02d}"
        county = f"{state}{county_id:03d}"
        metro = f"{state}-{metro_id:05d}"
        seen["state"].add(state)
        if county_id > 0:
            seen["county"].add(county)
        if metro_id > 0:
            seen["cbsa"].add(metro)

        row = (
            prices["county"].get(county)
            or prices["cbsa"].get(metro)
            or prices["state"][state]
        )
        monthly.append(
            row[0] if state in schedules["family_tiers"] else row[0] * factor
        )

    for level, codes in seen.items():
        missing = {"09-47930"} if (year, level) == ("2025", "cbsa") else set()
        if (
            codes - prices[level].keys() != missing
            or prices[level].keys() - codes
        ):
            raise ValueError(
                f"Unexpected {year} {level} codes: {codes ^ prices[level].keys()}"
            )
    return monthly


def price_index(year, prices, schedules):
    """Use only the household locations, coverage flags and person weights."""
    import numpy as np
    import pandas as pd

    from povcalc.asec import ASEC_RELEASES, ensure_asec_zip, find_zip_member
    from povcalc.health import COVERAGE, MEDICARE, main_coverage

    survey = ASEC_RELEASES[int(year)]["survey_year"]
    with ZipFile(ensure_asec_zip(int(year))) as archive:

        def read(prefix, columns):
            name = find_zip_member(
                archive, f"{prefix}pub{str(survey)[-2:]}.csv"
            )
            with archive.open(name) as f:
                return pd.read_csv(f, usecols=columns)

        households = read("hh", ["H_SEQ", "GESTFIPS", "GTCO", "GTCBSA"])
        people = read(
            "pp",
            [
                "PH_SEQ",
                "MARSUPWT",
                "COV",
                *COVERAGE,
                *("I_" + c for c in COVERAGE),
            ],
        )

    households["price"] = household_prices(households, year, prices, schedules)
    price = people["PH_SEQ"].map(households.set_index("H_SEQ")["price"])

    use = (people["COV"] != 0) & (main_coverage(people) != MEDICARE)
    return round(
        float(np.average(price[use], weights=people.loc[use, "MARSUPWT"])), 2
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="compare both files without writing",
    )
    mode.add_argument(
        "--index",
        metavar="YEAR",
        help="check one income year using the cached survey",
    )
    args = parser.parse_args()

    verify_inputs()
    schedules = json.loads((INPUTS / "schedules.json").read_text())
    prices = area_prices(schedules)
    if args.index:
        year = args.index
        if year not in prices["years"]:
            parser.error(f"Unknown income year {year}")
        actual = price_index(year, prices["years"][year], schedules)
        expected = schedules["aca_silver_40_monthly_index"][year]
        print(
            f"{year} weighted monthly price ${actual:.2f} (expected ${expected:.2f})"
        )
        return int(actual != expected)

    old = json.loads(BENCHMARKS.read_text())
    index = schedules.pop("aca_silver_40_monthly_index")
    sources = schedules["schedule_sources"]
    sources["aca_silver_40_monthly"] = sources.pop(
        "aca_silver_40_monthly_index"
    )
    benchmarks = {
        "source": "Public-use approximation of Census's Health-Inclusive Poverty Measure (HIPM). See schedule_sources and data/hipm_sources/README.md.",
        "notes": [
            "The CPS measure uses hipm_area_prices.json, the federal age curve, family tiers and Medicare spending per beneficiary.",
            "The age-40 monthly index moves insurance need and gross benefits together with a base year.",
            "Only Microcosm uses the older state averages, age curves, Medicare premium benchmark and Medicare Advantage cost limit.",
        ],
        "years": {
            year: {
                "aca_silver_40_monthly": value,
                "aca_oop_max_individual": schedules["csr"][year][-1],
                **{
                    key: old["years"][year][key]
                    for key in MICROCOSM_YEAR_FIELDS
                },
            }
            for year, value in index.items()
        },
        **{key: old[key] for key in MICROCOSM_FIELDS},
        "generated_by": GENERATED_BY,
        "carried_over": [
            *MICROCOSM_FIELDS,
            *(f"years.*.{key}" for key in MICROCOSM_YEAR_FIELDS),
        ],
        **schedules,
    }
    outputs = {
        BENCHMARKS: json.dumps(benchmarks, indent=1, allow_nan=False),
        PRICES: json.dumps(prices, separators=(",", ":"), allow_nan=False),
    }
    stale = []
    for path, text in outputs.items():
        contents = (text + "\n").encode()
        if not args.check:
            path.write_bytes(contents)
        elif not path.exists() or path.read_bytes() != contents:
            stale.append(path.name)
    if stale:
        print(
            f"Rebuild with {GENERATED_BY}: {', '.join(stale)}", file=sys.stderr
        )
    return int(bool(stale))


if __name__ == "__main__":
    raise SystemExit(main())
