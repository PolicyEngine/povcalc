"""Tier-1 checks on the real Microcosm UK data through policyengine.py.

Skipped unless ``policyengine[uk]`` is installed and the certified dataset
is already materialised under ``~/.cache/povcalc/uk/data/`` (the test never
downloads private data). Runs the step 0 gate and builds a 500-household
sample of the 2024 bundle with ``scripts/uk/build_uk_bundles.py``.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("policyengine")
pytest.importorskip("policyengine_uk")

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = 500
YEAR = 2024


def _builder():
    path = ROOT / "scripts/uk/build_uk_bundles.py"
    spec = importlib.util.spec_from_file_location("uk_build_bundles", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _certified_dataset_cached(builder) -> bool:
    try:
        from policyengine.provenance.manifest import get_release_manifest
    except ImportError:
        return False
    manifest = get_release_manifest("uk")
    reference = manifest.datasets[manifest.default_dataset]
    return (builder.CACHE_DIR / "data" / reference.path).is_file()


@pytest.fixture(scope="module")
def built():
    builder = _builder()
    if not _certified_dataset_cached(builder):
        pytest.skip("certified Microcosm UK dataset not in the local cache")
    cwd = os.getcwd()
    try:
        sim = builder.managed_simulation()
        gate = builder.run_gate(sim, YEAR, dataset_path=None)
        result = builder.extract_year(sim, YEAR, sample=SAMPLE)
    finally:
        os.chdir(cwd)
    return builder, sim, gate, result


def test_managed_bundle_provenance(built):
    _, sim, _, result = built
    bundle = sim.policyengine_bundle
    assert bundle["model_version"] == "3.0.1"
    assert bundle["compatibility_basis"] == "compatibility_checked_exact_pair"
    assert (
        bundle["runtime_dataset_sha256"]
        == (bundle["certified_data_artifact_sha256"])
    )
    assert result["bundle"]["policyengine_bundle"]["bundle_id"] == "uk-6.28.0"


def test_gate_passes(built):
    _, _, gate, _ = built
    assert gate["passed"], gate["failures"]
    assert gate["variables_missing"] == []
    assert gate["components_unmapped"] == []
    assert gate["enum_mismatches"] == []


def test_tier1_float_audit(built):
    builder, _, _, result = built
    audit = result["audit"]["float"]
    assert builder.tier1_problems(audit) == []
    # The model sums in float32, so the allowance grows with the amounts
    # (FLOAT_TOLERANCE plus FLOAT32_RELATIVE_TOLERANCE of the components).
    assert audit["identity_bhc_max_excess_over_tolerance"] <= 0
    assert audit["equivalisation_mismatches"] == {"bhc": 0, "ahc": 0}
    assert set(audit["absolute_flag_mismatches_float"].values()) == {0}


def test_tier1_integer_audit_on_sample(built):
    _, _, _, result = built
    bundle = result["bundle"]
    assert len(bundle["household"]["w_all"]) == SAMPLE
    assert bundle["synthetic"] is False
    integer = result["audit"]["integer"]
    assert integer["ok"], integer["problems"]
    assert integer["bhc_pre_mismatches"] == 0
    assert integer["equivalisation_mismatches"] == {"bhc": 0, "ahc": 0}
    assert set(integer["absolute_flag_mismatches_off_band"].values()) == {0}


def test_sample_bundle_is_never_written_to_the_tree(built):
    _, _, _, result = built
    text = json.dumps(result["bundle"]["policyengine_bundle"])
    assert "web/public" not in text
