"""Check HIPM prices, person amounts and published rates."""

import csv
import json
import subprocess
import sys
import zipfile

import numpy as np
import pandas as pd
import pytest
from test_povcalc import _synthetic_tables, _with_corrections

from povcalc import asec, health
from povcalc.asec import assemble_asec_microdata, default_asec_zip_path
from povcalc.export import build_web_reference, build_web_unit_bundle
from scripts.build_hipm_benchmarks import (
    BENCHMARKS,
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
    benchmarks = json.loads(BENCHMARKS.read_text())
    schedules = json.loads((INPUTS / "schedules.json").read_text())
    index = schedules["aca_silver_40_monthly_index"]
    assert "aca_silver_40_monthly_index" not in benchmarks
    assert exported == {
        "years": {
            y: {"aca_silver_40_monthly": price} for y, price in index.items()
        }
    }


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


def test_survey_requires_health_columns(tmp_path, monkeypatch):
    path = tmp_path / "asec.zip"
    fields = [c for c in asec.PERSON_CORE_COLUMNS if c != "TAX_ID"]
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("pppub25.csv", ",".join(fields) + "\n")
    monkeypatch.setattr(asec, "ensure_asec_zip", lambda *args, **kwargs: path)
    with pytest.raises(ValueError, match="Missing CPS health columns.*TAX_ID"):
        asec.load_asec_microdata(2024)


def person(kind="GRP", age=41, **fields):
    row = dict(
        A_AGE=age,
        COV=1 if kind else 2,
        SPM_ID=1,
        TAX_ID=1,
        PH_SEQ=1,
        GESTFIPS=4,
        GTCO=0,
        GTCBSA=0,
        MCAID_CYR=3,
        HTOTVAL=0,
        PTOTVAL=0,
        PHIP_VAL=0,
        PEMCPREM=0,
        PMED_VAL=0,
        POTC_VAL=0,
    )
    for name in health.COVERAGE:
        row[name] = 1 if name == kind else 2
        row["I_" + name] = 0
    return {**row, **fields}


@pytest.fixture
def prices(monkeypatch):
    areas = {
        "state": {s: [500, 8000, 16000] for s in ("04", "25", "36", "50")},
        "county": {},
        "cbsa": {},
    }
    monkeypatch.setattr(
        health, "load_hipm_area_prices", lambda: {"2024": areas}
    )
    return areas


@pytest.mark.parametrize(
    "row,expected",
    [
        (
            person("DIR", PTOTVAL=100000, PHIP_VAL=6000, PMED_VAL=9000),
            [7668, 0, 0, 8000],
        ),
        (
            person("DIR", PTOTVAL=29160, PHIP_VAL=6000, PMED_VAL=5000),
            [7668, 7084.80, 0, 3150],
        ),
        (
            person(
                "MCAID",
                MCAID_CYR=2,
                HTOTVAL=20000,
                PHIP_VAL=1500,
                PMED_VAL=1500,
            ),
            [7668, 3834, 1000, 1000],
        ),
        (
            person("MCAID", HTOTVAL=20000, PHIP_VAL=1500, PMED_VAL=1500),
            [7668, 7668, 1000, 1000],
        ),
        (person(PHIP_VAL=12000, PMED_VAL=9000), [7668, 7668, 7668, 8000]),
        (
            person("MCARE", 70, PHIP_VAL=3000, PEMCPREM=2096, PMED_VAL=12000),
            [17786, 17786, 2096, 12000],
        ),
        (
            person(
                "MCARE",
                70,
                MCAID=1,
                HTOTVAL=10000,
                PHIP_VAL=404,
                PEMCPREM=2096,
                PMED_VAL=700,
            ),
            [17786, 17786, 500, 500],
        ),
        (person(None, 70, PMED_VAL=20000), [18000, 0, 0, 8000]),
        (person(GESTFIPS=25), [7668, 7668, 0, 0]),
        (person(MCAID=1, I_MCAID=1, PMED_VAL=1500), [7668, 7668, 0, 1500]),
        (person(age=31), [6810, 6810, 0, 0]),
        (
            person("CHAMPVA", PTOTVAL=20000, PMED_VAL=5000),
            [7668, 7668, 0, 3150],
        ),
        (
            person(
                "DIR", PTOTVAL=None, PHIP_VAL=-10, PMED_VAL=-100, POTC_VAL=10
            ),
            [7668, 0, 0, 10],
        ),
        (person("MCAID", HTOTVAL=-100, PMED_VAL=500), [7668, 7668, 0, 0]),
    ],
)
def test_person_amounts(prices, row, expected):
    amounts = health.health_amounts(pd.DataFrame([row]), 2024)
    assert list(amounts) == ["hin", "hib", "prem", "nonprem_moop"]
    np.testing.assert_allclose(amounts.iloc[0], expected)


@pytest.mark.parametrize(
    "people,expected",
    [
        ([person(age=31), person(age=0, COV=0)], [6810, 0]),
        (
            [person(age=a, GESTFIPS=36) for a in (41, 41, 9)],
            [6000, 6000, 5100],
        ),
        ([person(age=a, GESTFIPS=50) for a in (41, 9, 7)], [6000, 2790, 2790]),
        (
            [person(age=a) for a in (41, 17, 10, 8, 6)],
            [7668, 5154, 4590, 4590, 0],
        ),
        (
            [person(age=a, TAX_ID=t) for t in (1, 2) for a in (41, 9, 7)],
            [7668, 4590, 4590] * 2,
        ),
        (
            [person("MCARE", GESTFIPS=36), person(age=12, GESTFIPS=36)],
            [17786, 4200],
        ),
        ([person(age=12, GESTFIPS=36)], [6000]),
    ],
)
def test_tax_unit_prices(prices, people, expected):
    amounts = health.health_amounts(pd.DataFrame(people), 2024)
    np.testing.assert_allclose(amounts.hin, expected)
    np.testing.assert_allclose(amounts.hib, expected)
    assert not amounts[["prem", "nonprem_moop"]].to_numpy().any()


def test_shared_expenses_and_separate_duals(prices):
    people = [
        person(PMED_VAL=20000, PHIP_VAL=20000),
        person(POTC_VAL=1000, PHIP_VAL=1000),
        person("MCARE", PMED_VAL=15000, PEMCPREM=2000),
        person("MCARE", MCAID=1, HTOTVAL=10000, PMED_VAL=700, PEMCPREM=2000),
        person(None, PMED_VAL=9000),
    ]
    amounts = health.health_amounts(pd.DataFrame(people), 2024)
    np.testing.assert_allclose(
        amounts.nonprem_moop, [16000 * 20 / 21, 16000 / 21, 15000, 500, 8000]
    )
    np.testing.assert_allclose(
        amounts.prem, [15336 * 20 / 21, 15336 / 21, 2000, 500, 0]
    )
    assert amounts.hib.iloc[:2].sum() == pytest.approx(
        amounts.prem.iloc[:2].sum()
    )
    assert (amounts.hib <= amounts.hin).all()


def test_each_web_table_adds_up_its_own_units_people(monkeypatch):
    persons, families, households = _synthetic_tables()
    # Household 3 gets two eligible unrelated people: one in the first
    # person's SPM unit and one in an SPM unit of their own.
    extra = [persons.iloc[[-1]].assign(P_SEQ=n, PF_SEQ=n) for n in (2, 3)]
    extra[1]["SPM_ID"] = 3002
    persons = pd.concat([persons, *extra], ignore_index=True)
    families = pd.concat(
        [families, *(families.iloc[[-1]].assign(FFPOS=n) for n in (2, 3))],
        ignore_index=True,
    )
    # Each person is one decimal place, and each amount has its own digit.
    # So a sum shows who is in it, how often, and which amount it adds up.
    names = ["hin", "hib", "prem", "nonprem_moop"]
    monkeypatch.setattr(
        asec,
        "health_amounts",
        lambda frame, year: pd.DataFrame(
            {
                name: digit * 10.0 ** frame["PERSON"].to_numpy()
                for digit, name in enumerate(names, 1)
            },
            index=frame.index,
        ),
    )
    persons["PERSON"] = range(len(persons))
    frame = _with_corrections(
        assemble_asec_microdata(persons, families, households, 2025)
    )
    bundle = build_web_unit_bundle(frame, overlays={})
    # People 0 to 2 are a parent and a related subfamily. Person 4 is an
    # unrelated child outside the official universe.
    expected = {
        "cohabiting": [111, 11000, 1100000, 10000000],
        "related": [111, 1000, 100000, 1000000, 10000000],
        "split_related": [1, 110, 1000, 100000, 1000000, 10000000],
    }
    for table, sums in expected.items():
        for digit, name in enumerate(["hin", "hib", "prem", "nonprem"], 1):
            assert bundle[table][name] == [digit * s for s in sums]


def test_direct_buyers_share_one_contribution_in_proportion_to_need(prices):
    # Together these buyers earn 200% of the previous year's guideline.
    people = [person("DIR", age, PTOTVAL=19720) for age in (41, 31)]
    amounts = health.health_amounts(pd.DataFrame(people), 2024)
    need = np.array([7668, 6810])
    np.testing.assert_allclose(amounts.hib, need - 788.80 * need / need.sum())


def test_household_offer_blocks_credit_and_lower_limit(prices):
    buyer = person("DIR", PTOTVAL=29160, PMED_VAL=5000)
    people = [
        buyer,
        person("MIL", TAX_ID=2),
        {**buyer, "PH_SEQ": 2, "SPM_ID": 2},
    ]
    amounts = health.health_amounts(pd.DataFrame(people), 2024)
    np.testing.assert_allclose(amounts.hib, [0, 7668, 7084.8])
    np.testing.assert_allclose(amounts.nonprem_moop, [5000, 0, 3150])


def test_price_priority_and_missing_limit(prices):
    prices["county"]["04001"] = [300, 7000, 14000]
    prices["cbsa"]["04-12345"] = [400, 0, 0]
    rows = [
        person(GTCO=county, GTCBSA=metro, TAX_ID=i, PMED_VAL=10000)
        for i, (county, metro) in enumerate([(1, 12345), (0, 12345), (2, 0)])
    ]
    amounts = health.health_amounts(pd.DataFrame(rows), 2024)
    np.testing.assert_allclose(
        amounts.hin, 12 * 1.278 * np.array([300, 400, 500])
    )
    np.testing.assert_allclose(amounts.nonprem_moop, [7000, 9450, 8000])


def _receipt():
    return json.loads(
        (ROOT / "povcalc/data/receipt_2021_2025.json").read_text()
    )


def test_receipt_health_rates():
    # Independent public-use calculation, 2018 through 2025. Check the
    # age groups, uninsured and both depth lines as well as the headline.
    expected = {
        "all_pct": [
            15.6744,
            14.4332,
            11.6424,
            9.6926,
            14.3085,
            14.8926,
            14.8844,
            14.9239,
        ],
        "child_pct": [
            17.6719,
            16.0647,
            12.9869,
            7.4790,
            15.3017,
            16.7401,
            16.0750,
            16.0937,
        ],
        "working_age_pct": [
            15.5360,
            14.3584,
            11.7588,
            10.2847,
            14.0643,
            14.6023,
            14.5012,
            14.5122,
        ],
        "older_adult_pct": [
            13.4010,
            12.5192,
            9.4782,
            10.4888,
            13.9094,
            13.6055,
            14.7379,
            14.9016,
        ],
        "uninsured_pct": [
            47.4352,
            46.8882,
            39.0888,
            34.4264,
            44.5738,
            44.8723,
            43.9695,
            43.3710,
        ],
        "deep_50_pct": [
            6.3370,
            5.8174,
            4.9225,
            3.9666,
            5.7214,
            5.6762,
            5.5402,
            5.6767,
        ],
        "near_200_pct": [
            43.0190,
            40.3657,
            37.4274,
            35.5663,
            41.8251,
            42.2952,
            42.3705,
            42.2850,
        ],
    }
    presets = _receipt()["presets"]
    for field, targets in expected.items():
        for year, target in enumerate(targets, 2018):
            actual = presets[str(year)]["hipm"][field]
            assert actual == pytest.approx(target, abs=0.01), (year, field)
    for year in ("2022", "2023", "2024"):
        rates = presets[year]
        assert (
            rates["hipm"]["older_adult_pct"] < rates["spm"]["older_adult_pct"]
        )


def test_receipt_near_census():
    # SEHSD-WP2024-24, Table 2 and Appendix Table 6, and SEHSD-WP2025-14,
    # Table 3 and Appendix Tables 1 and 4. Tolerances are percentage points.
    presets = _receipt()["presets"]
    for field, first, tolerance, targets in [
        ("all_pct", 2018, 0.30, [15.5, 14.2, 11.6, 9.6]),
        ("all_pct", 2022, 0.15, [14.3, 14.8, 14.8]),
        ("child_pct", 2022, 0.20, [15.2, 16.6, 16.0]),
        ("working_age_pct", 2022, 0.15, [14.0, 14.5, 14.4]),
        ("older_adult_pct", 2022, 0.25, [13.9, 13.8, 14.8]),
        ("uninsured_pct", 2022, 0.30, [44.5, 44.7, 43.9]),
        ("deep_50_pct", 2023, 0.15, [5.6, 5.5]),
        ("near_200_pct", 2023, 0.15, [42.3, 42.3]),
    ]:
        for year, target in enumerate(targets, first):
            actual = presets[str(year)]["hipm"][field]
            assert actual == pytest.approx(target, abs=tolerance), (
                year,
                field,
            )


def test_receipt_pooled_state_rates():
    # The receipt covers 2023–25. Compare with the independent public-use
    # calculation pooled over those years. Census's table covers 2022–24.
    expected = {
        "AL": 17.12,
        "AK": 15.71,
        "AZ": 16.16,
        "AR": 14.57,
        "CA": 19.23,
        "CO": 12.64,
        "CT": 11.69,
        "DE": 11.58,
        "DC": 16.11,
        "FL": 18.96,
        "GA": 17.38,
        "HI": 12.45,
        "ID": 11.57,
        "IL": 13.51,
        "IN": 12.01,
        "IA": 9.04,
        "KS": 10.76,
        "KY": 14.61,
        "LA": 20.91,
        "ME": 7.62,
        "MD": 11.85,
        "MA": 12.38,
        "MI": 11.5,
        "MN": 8.9,
        "MS": 20.06,
        "MO": 11.28,
        "MT": 11.32,
        "NE": 9.37,
        "NV": 17.38,
        "NH": 7.99,
        "NJ": 13.37,
        "NM": 16.38,
        "NY": 16.26,
        "NC": 16.06,
        "ND": 9.76,
        "OH": 10.67,
        "OK": 14.13,
        "OR": 12.09,
        "PA": 11.99,
        "RI": 10.95,
        "SC": 13.68,
        "SD": 9.58,
        "TN": 13.44,
        "TX": 18.69,
        "UT": 11.27,
        "VT": 9.1,
        "VA": 11.9,
        "WA": 11.56,
        "WV": 14.44,
        "WI": 9.32,
        "WY": 11.76,
    }
    rows = _receipt()["state_3yr_2023_2025"]
    actual = {row["abbr"]: row["hipm_pct"] for row in rows}
    assert actual == pytest.approx(expected, abs=0.01)
