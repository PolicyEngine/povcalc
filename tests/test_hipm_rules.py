"""Checks for the packaged health prices and limits."""

import csv
import json
import subprocess
import sys

import pytest

from povcalc.asec import default_asec_zip_path
from scripts.build_hipm_benchmarks import (
    BENCHMARKS,
    GENERATED_BY,
    INPUTS,
    PRICES,
    ROOT,
)


def run_builder(*args):
    subprocess.run(
        [sys.executable, "-B", GENERATED_BY, *args], cwd=ROOT, check=True
    )


def test_offline_rebuild():
    run_builder("--check")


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
