"""Offline checks for the packaged policy parameters and their exports.

The PE parameters workflow runs this file on bare Python with only pytest
installed, so it imports nothing from povcalc or its dependencies.
"""

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "povcalc" / "data"
WORKFLOW = ROOT / ".github" / "workflows" / "pe-parameters.yml"


def _offline_test_files() -> list[str]:
    """Return the test files the workflow's bare offline job runs."""
    commands = [
        line
        for line in WORKFLOW.read_text(encoding="utf-8").splitlines()
        if "-m pytest" in line
    ]
    assert len(commands) == 1, commands
    return re.findall(r"tests/\S+\.py", commands[0])


def test_offline_job_files_import_only_stdlib_and_pytest():
    files = _offline_test_files()
    assert "tests/test_pe_parameters.py" in files
    for file in files:
        tree = ast.parse((ROOT / file).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, f"{file}: relative import"
                modules = [node.module]
            else:
                continue
            for module in modules:
                top = module.partition(".")[0]
                assert top == "pytest" or top in sys.stdlib_module_names, (
                    f"{file}:{node.lineno} imports {module}, which the "
                    "offline job does not install"
                )


def assert_policy_json_provenance(build_path: Path) -> None:
    parameters = json.loads((DATA / "pe_parameters.json").read_text())
    guidelines = json.loads((DATA / "fpl_guidelines.json").read_text())
    overlay_build = json.loads(build_path.read_text())
    pin = overlay_build["parameter_pin"]
    assert pin["version"]
    for artifact in (parameters, guidelines):
        assert artifact["generated_by"] == "scripts/build_pe_parameters.py"
        assert artifact["policyengine_us"] == pin


def test_policy_json_provenance():
    assert_policy_json_provenance(DATA / "policyengine_us_build.json")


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
