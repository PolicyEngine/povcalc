"""Checks for the packaged health prices and limits."""

import csv
import json
import subprocess
import sys

import pytest

from povcalc.asec import default_asec_zip_path
from povcalc.export import build_web_reference
from scripts.build_hipm_benchmarks import (
    BENCHMARKS,
    CARRIED_OVER,
    GENERATED_BY,
    INPUTS,
    PRICES,
    ROOT,
    areas_for_year,
    county_areas,
)


def run_builder(*args):
    subprocess.run(
        [sys.executable, "-B", GENERATED_BY, *args], cwd=ROOT, check=True
    )


def test_offline_rebuild():
    run_builder("--check")


def test_each_county_has_its_own_years_rating_area():
    fixes = json.loads((INPUTS / "rating_area_fixes.json").read_text())
    _, areas = county_areas(fixes)
    maps = {
        year: areas_for_year(areas, fixes["overrides"], year)
        for year in range(2018, 2026)
    }
    # The Texas Department of Insurance counts 177 counties in area 26
    # of the map that applied through 2022.
    texas = [a for c, a in maps[2022].items() if c.startswith("48")]
    assert len(texas) == 254 and texas.count("26") == 177
    # South Dakota moved Tripp County in 2019, Nebraska moved Cass County in
    # 2021 and Maine moved Penobscot County in 2025.
    for county, last, before, after in [
        ("46123", 2018, "1", "4"),
        ("31025", 2020, "1", "2"),
        ("23019", 2024, "3", "4"),
    ]:
        assert maps[last][county] == before
        assert maps[last + 1][county] == after
    # Most of Middlesex County, Massachusetts lives outside the dearest area.
    assert maps[2024]["25017"] == "5"


def test_the_web_export_leaves_out_the_new_schedules():
    exported = build_web_reference()["hipm_benchmarks"]
    assert set(exported) == set(CARRIED_OVER)


def test_all_priced_areas():
    years = json.loads(PRICES.read_text())["years"]
    with (INPUTS / "areas.csv").open() as f:
        expected = {
            (year, level, state + ("-" if level == "cbsa" else "") + area)
            for year, level, state, area in list(csv.reader(f))[1:]
        }
    actual = {
        (year, level, key)
        for year, areas in years.items()
        for level, prices in areas.items()
        for key in prices
    }
    assert len(expected) == 4975
    assert actual == expected
    assert "09-47930" not in years["2025"]["cbsa"]
    assert "09" in years["2025"]["state"]


def test_prices_and_cost_limits():
    benchmarks = json.loads(BENCHMARKS.read_text())
    for year, areas in json.loads(PRICES.read_text())["years"].items():
        legal = benchmarks["years"][year]["aca_oop_max_individual"]
        assert benchmarks["csr"][year][-1] == legal
        for level, prices in areas.items():
            for key, (monthly, individual, family) in prices.items():
                assert 200 <= monthly <= 1300, (year, level, key)
                assert 0 < family == 2 * individual <= 2 * legal, (
                    year,
                    level,
                    key,
                )


@pytest.mark.parametrize("year", range(2018, 2026))
def test_survey_areas_and_index(year):
    if not default_asec_zip_path(year).is_file():
        pytest.skip("CPS ASEC ZIP is not cached")
    run_builder("--index", str(year))
