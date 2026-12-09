"""Offline checks for the packaged policy parameters and their exports."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "povcalc" / "data"


def test_policy_json_provenance():
    parameters = json.loads((DATA / "pe_parameters.json").read_text())
    guidelines = json.loads((DATA / "fpl_guidelines.json").read_text())
    overlay_build = json.loads(
        (DATA / "policyengine_us_build.json").read_text()
    )
    pin = overlay_build["parameter_pin"]
    assert pin["version"]
    for artifact in (parameters, guidelines):
        assert artifact["generated_by"] == "scripts/build_pe_parameters.py"
        assert artifact["policyengine_us"] == pin


def test_guidelines_and_ratios_match_pe_parameters():
    parameters = json.loads((DATA / "pe_parameters.json").read_text())
    guidelines = json.loads((DATA / "fpl_guidelines.json").read_text())[
        "years"
    ]
    ratios = parameters["derived"]["ak_hi_ratio_4p"]
    values = parameters["values"]
    years = {str(year) for year in range(2018, 2026)}
    assert set(guidelines) == set(ratios) == years
    for series in values.values():
        assert set(series) == years
    for year, table in guidelines.items():
        four_person = {}
        for area, key in (
            ("CONTIGUOUS_US", "contiguous_48_dc"),
            ("AK", "alaska"),
            ("HI", "hawaii"),
        ):
            base = values[f"gov.hhs.fpg.first_person.{area}"][year]
            increment = values[f"gov.hhs.fpg.additional_person.{area}"][year]
            assert table[key] == {"base_1": base, "increment": increment}
            four_person[area] = base + 3 * increment
        assert ratios[year] == {
            area: four_person[area] / four_person["CONTIGUOUS_US"]
            for area in ("AK", "HI")
        }


def test_browser_reference_has_current_policy_and_methods():
    reference = json.loads(
        (ROOT / "web/public/data/reference.json").read_text()
    )
    for key in ("pe_parameters", "methods"):
        assert reference[key] == json.loads((DATA / f"{key}.json").read_text())
    assert (
        reference["fpl_guidelines"]
        == json.loads((DATA / "fpl_guidelines.json").read_text())["years"]
    )
