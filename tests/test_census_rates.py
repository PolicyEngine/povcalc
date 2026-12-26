"""Compare Poverty Explorer percentages with Census's printed rates."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
SUMMARY = TESTS.parent / "web/public/data/summary.json"
PRINTED = json.loads(
    (TESTS / "fixtures/census_printed_rates.json").read_text()
)
RATES = {
    (row["preset"], str(row["year"]), row["field"]): row
    for row in PRINTED["rates"]
}
EPSILON = 1e-9

# Signed gaps in percentage points (Explorer minus Census).
EXCEPTIONS = {
    ("opm", "2022", "nonmetro_pct"): -0.4657,
    ("opm", "2024", "nonmetro_pct"): -0.1703,
    ("opm", "2025", "nonmetro_pct"): -0.4461,
    ("spm", "2022", "nonmetro_pct"): -0.4526,
    ("spm", "2025", "nonmetro_pct"): -0.6813,
    ("spm_consistent_2026", "2019", "nonmetro_pct"): -0.1519,
    ("spm_consistent_2026", "2024", "nonmetro_pct"): 0.1935,
}
HIPM_GAPS = {
    ("2018", "all_pct"): -0.0757,
    ("2019", "all_pct"): -0.0830,
    ("2020", "all_pct"): -0.2605,
    ("2021", "all_pct"): -0.0745,
    ("2022", "all_pct"): -0.1026,
    ("2022", "child_pct"): -0.3133,
    ("2022", "working_age_pct"): -0.0966,
    ("2022", "older_adult_pct"): 0.4511,
    ("2022", "uninsured_pct"): 0.8686,
    ("2023", "all_pct"): -0.0833,
    ("2023", "child_pct"): -0.3633,
    ("2023", "working_age_pct"): -0.1436,
    ("2023", "older_adult_pct"): 0.2682,
    ("2023", "uninsured_pct"): 0.6701,
    ("2023", "deep_50_pct"): -0.1542,
    ("2024", "all_pct"): -0.1438,
    ("2024", "child_pct"): -0.3526,
    ("2024", "working_age_pct"): -0.2473,
    ("2024", "older_adult_pct"): 0.3442,
    ("2024", "uninsured_pct"): -0.1729,
    ("2024", "deep_50_pct"): -0.2223,
}


def test_printed_cells_are_complete():
    assert len(RATES) == len(PRINTED["rates"]) == 147
    assert EXCEPTIONS.keys() <= RATES.keys()
    assert HIPM_GAPS.keys() == {(y, f) for p, y, f in RATES if p == "hipm"}
    assert all(row["report"] in PRINTED["reports"] for row in RATES.values())


def check_rate(presets, key):
    preset, year, field = key
    row = RATES[key]
    ours = presets.get(year, {}).get(preset, {}).get(field, "missing")
    context = (
        f"{preset} {year} {field}: Census {row['rate']}, ours {ours} "
        f"({row['report']}, table {row['table']}, {row['location']})"
    )
    assert isinstance(ours, (int, float)), context
    gap = ours - row["rate"]
    if preset == "hipm":
        # HIPM approximates Census's rules, so each gap has a baseline.
        baseline = HIPM_GAPS[year, field]
        action = "update the HIPM baseline"
    elif key in EXCEPTIONS:
        baseline = EXCEPTIONS[key]
        action = "the exception needs a new look"
    else:
        # The same survey underlies both rates. Allow 0.15 points for
        # Census rounding (0.05) and privacy changes to the public file,
        # without adding the survey's margin of error.
        assert abs(gap) <= 0.15 + EPSILON, f"{context}: gap {gap:+.4f}"
        return

    direction = "grew" if abs(gap) > abs(baseline) else "shrank"
    if gap * baseline < 0:
        direction = "changed sign"
    assert abs(gap - baseline) <= 0.05 + EPSILON, (
        f"{context}: gap {direction} from {baseline:+.4f} to {gap:+.4f}, "
        f"{action}"
    )


@pytest.fixture(scope="module")
def presets():
    return json.loads(SUMMARY.read_text())["presets"]


@pytest.mark.parametrize("key", list(RATES), ids="-".join)
def test_census_rate(presets, key):
    check_rate(presets, key)


@pytest.fixture
def copy_of_presets(presets):
    return deepcopy(presets)


def test_detects_shifted_rate(copy_of_presets):
    copy_of_presets["2024"]["opm"]["all_pct"] += 0.4
    with pytest.raises(AssertionError, match="opm 2024 all_pct.*gap"):
        check_rate(copy_of_presets, ("opm", "2024", "all_pct"))


def test_detects_swapped_age_groups(copy_of_presets):
    rates = copy_of_presets["2024"]["spm"]
    rates["child_pct"], rates["older_adult_pct"] = (
        rates["older_adult_pct"],
        rates["child_pct"],
    )
    for field in ("child_pct", "older_adult_pct"):
        with pytest.raises(AssertionError, match=f"spm 2024 {field}.*gap"):
            check_rate(copy_of_presets, ("spm", "2024", field))


def test_detects_previous_year(copy_of_presets):
    copy_of_presets["2024"] = copy_of_presets["2023"]
    with pytest.raises(AssertionError, match="opm 2024 child_pct.*gap"):
        check_rate(copy_of_presets, ("opm", "2024", "child_pct"))


def test_detects_missing_field(copy_of_presets):
    del copy_of_presets["2024"]["hipm"]["deep_50_pct"]
    with pytest.raises(AssertionError, match="hipm 2024 deep_50_pct.*missing"):
        check_rate(copy_of_presets, ("hipm", "2024", "deep_50_pct"))


def test_detects_gap_that_changes_sign(copy_of_presets):
    rates = copy_of_presets["2024"]["hipm"]
    printed = RATES["hipm", "2024", "child_pct"]["rate"]
    rates["child_pct"] = 2 * printed - rates["child_pct"]
    with pytest.raises(AssertionError, match="gap changed sign"):
        check_rate(copy_of_presets, ("hipm", "2024", "child_pct"))
