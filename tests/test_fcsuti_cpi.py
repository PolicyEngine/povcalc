"""Check the fixed-weight approximation independently of its writer."""

import json
from importlib.metadata import version
from pathlib import Path

from spm_calculator import fcsuti_cpi as cpi

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "povcalc/data/inflation_indices.json"
INDICES = json.loads(DATA.read_text(encoding="utf-8"))["indices"]


def test_all_levels_match_packaged_cpi():
    assert version("spm-calculator") == "1.1.0"
    components = {
        name: cpi.get_packaged_cpi_series(series_id, 2005, 2025)
        for name, series_id in cpi.CPI_SERIES.items()
    }
    levels = cpi.combine_cpi_series(
        components, cpi.FCSUTI_WEIGHTS, 2005, 2025, base_year=2021
    )
    actual = INDICES["fcsuti_cpi"]["values"]
    assert set(actual) == {str(year) for year in range(2005, 2026)}
    differences = [
        (year, actual[str(year)], round(level, 4))
        for year, level in levels.items()
        if actual[str(year)] != round(level, 4)
    ]
    assert not differences, differences


def test_explorer_years_unchanged():
    values = INDICES["fcsuti_cpi"]["values"]
    assert [values[str(y)] for y in range(2018, 2026)] == [
        92.6911,
        94.6099,
        96.6124,
        100.0,
        107.8316,
        113.9932,
        118.047,
        121.898,
    ]


def test_published_bls_levels_unchanged():
    values = INDICES["bls_fcsuti"]["values"]
    assert len(values) == 24
    assert [values[str(y)] for y in range(2002, 2026)] == [
        77.98,
        79.757,
        81.695,
        83.964,
        86.716,
        89.442,
        92.876,
        93.967,
        94.312,
        96.168,
        98.093,
        100.0,
        102.465,
        104.269,
        106.18,
        108.378,
        110.888,
        113.452,
        116.16,
        119.842,
        128.478,
        136.408,
        141.831,
        146.712,
    ]
