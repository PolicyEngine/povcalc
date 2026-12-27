"""Only synthetic UK outputs may sit in committed locations (design
Amendments A1.5 and A2.1)."""

from __future__ import annotations

import gzip
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB_UK = ROOT / "web" / "public" / "data" / "uk"
LOCAL = WEB_UK / "local"
#: Committed files whose schema carries the ``synthetic`` flag.
FLAGGED = (
    ROOT / "povcalc" / "uk" / "data" / "receipt_uk.json",
    WEB_UK / "summary.json",
    WEB_UK / "reference.json",
)


def _git(*args: str) -> str:
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    done = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True
    )
    if done.returncode not in (0, 1):
        pytest.skip(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


@pytest.mark.parametrize("path", FLAGGED, ids=lambda p: p.name)
def test_committed_outputs_are_synthetic(path):
    assert json.loads(path.read_text(encoding="utf-8"))["synthetic"] is True


def test_committed_bundles_are_synthetic():
    bundles = sorted(WEB_UK.glob("units_uk_*.json.gz"))
    assert bundles, "no committed UK bundles"
    for path in bundles:
        assert "synthetic" in path.name, path.name
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            assert json.load(handle)["synthetic"] is True, path.name


def test_fixtures_are_synthetic():
    fixtures = ROOT / "tests" / "fixtures" / "uk"
    bundle = json.loads(
        (fixtures / "units_uk_fixture.json").read_text("utf-8")
    )
    assert bundle["synthetic"] is True
    expected = json.loads(
        (fixtures / "expected_results.json").read_text("utf-8")
    )
    assert expected["synthetic"] is True


def test_local_demo_folder_is_ignored_and_untracked():
    assert _git("ls-files", "web/public/data/uk/local") == ""
    probe = "web/public/data/uk/local/units_uk_2024.json.gz"
    assert _git("check-ignore", probe).strip() == probe


def test_no_microdata_files_are_tracked():
    tracked = _git("ls-files").splitlines()
    bad = [p for p in tracked if p.endswith((".h5", ".hdf5", ".parquet"))]
    assert not bad, bad


# ----------------------------------------------------------------------
# The committed Microcosm UK build record: provenance and pass/fail only
# ----------------------------------------------------------------------

BUILD_RECORD = ROOT / "povcalc" / "uk" / "data" / "policyengine_uk_build.json"
RECEIPT = ROOT / "povcalc" / "uk" / "data" / "receipt_uk.json"
#: Every field the committed record may hold. None is computed from the
#: microdata: pins, the bundle id, the published dataset's identity, the
#: build date, the period labels, the weight scale and pass/fail flags.
RECORD_KEYS = {
    "description",
    "synthetic",
    "aggregates_withheld",
    "data_derived_values_withheld",
    "policyengine",
    "policyengine_requirement",
    "policyengine_uk",
    "policyengine_core",
    "bundle_id",
    "built_on",
    "dataset",
    "period_convention",
    "weight_scale",
    "compatibility_gate",
    "tier1_audit",
}
DATASET_KEYS = {
    "repo_id",
    "release",
    "build",
    "uri",
    "revision",
    "sha256",
    "built_with_model_version",
    "compatibility_basis",
    "certified_by",
    "sha256_verified",
}
#: The only numbers allowed: configuration, not data.
NUMERIC_PATHS = {
    "weight_scale",
    "compatibility_gate.year",
    "tier1_audit.years[]",
}


def _numeric_paths(value, path=""):
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return set()
    if isinstance(value, (int, float)):
        return {path}
    if isinstance(value, dict):
        out = set()
        for k, v in value.items():
            out |= _numeric_paths(v, f"{path}.{k}" if path else str(k))
        return out
    if isinstance(value, list):
        out = set()
        for v in value:
            out |= _numeric_paths(v, f"{path}[]")
        return out
    raise TypeError(type(value))


def _committed_records():
    record = json.loads(BUILD_RECORD.read_text(encoding="utf-8"))
    embedded = json.loads(RECEIPT.read_text(encoding="utf-8"))[
        "policyengine_uk_build"
    ]
    return {"policyengine_uk_build.json": record, "receipt_uk.json": embedded}


@pytest.mark.parametrize(
    "name", ["policyengine_uk_build.json", "receipt_uk.json"]
)
def test_committed_build_record_has_no_data_derived_fields(name):
    record = _committed_records()[name]
    if record is None:
        pytest.skip("no build record embedded")
    assert set(record) <= RECORD_KEYS, set(record) - RECORD_KEYS
    assert set(record.get("dataset") or {}) <= DATASET_KEYS
    assert set(record.get("compatibility_gate") or {}) <= {
        "year",
        "fiscal_year_label",
        "passed",
    }
    assert set(record.get("tier1_audit") or {}) <= {"years", "passed"}
    assert _numeric_paths(record) <= NUMERIC_PATHS, (
        _numeric_paths(record) - NUMERIC_PATHS
    )


def test_receipt_embeds_the_committed_build_record():
    records = _committed_records()
    assert records["receipt_uk.json"] == records["policyengine_uk_build.json"]


def test_committed_gate_summaries_hold_no_data_derived_numbers():
    for path in (RECEIPT, WEB_UK / "summary.json"):
        gate = json.loads(path.read_text(encoding="utf-8")).get(
            "compatibility_gate"
        )
        if not gate:
            continue
        assert _numeric_paths(gate) <= {"year"}, (path.name, gate)
