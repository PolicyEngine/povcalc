"""The Python side of the Python/JavaScript parity test.

``tests/fixtures/uk/expected_results.json`` is what the Python engine
returns on the synthetic fixture; ``web/src/uk/engine/ukEngine.test.js``
checks the browser engine against it. This test keeps the file current.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "uk" / "make_uk_expected_results.py"


def _module():
    spec = importlib.util.spec_from_file_location("uk_expected", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_expected_results_match_the_python_engine():
    module = _module()
    data = module.build()
    assert module.EXPECTED.read_text("utf-8") == module.render(data), (
        "expected_results.json is stale: run "
        "python scripts/uk/make_uk_expected_results.py"
    )
    presets = [c for c in data["cases"] if "preset" in c]
    randoms = [c for c in data["cases"] if "spec" in c and "year" not in c]
    assert len(randoms) == module.RANDOM_SPECS
    assert presets and all(c["result"] for c in data["cases"])
