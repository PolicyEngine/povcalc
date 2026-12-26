import numpy as np
import pytest
from test_engine_invariants import browser, cps_arrays
from test_engine_invariants import units as units

from povcalc import PRESETS, build_web_unit_bundle, evaluate_measure
from povcalc.export import build_web_reference


def test_every_preset_matches_on_seeded_population(units):
    bundle = build_web_unit_bundle(units, overlays={})
    cases = [(bundle, spec) for spec in PRESETS.values()]
    pages = browser(build_web_reference(), cases)
    # This population has one family per SPM unit.
    first = ~units["SPM_ID"].duplicated()
    for spec, page in zip(PRESETS.values(), pages, strict=True):
        rows = page["unit_results"]
        arrays = cps_arrays(units, spec)
        for key, values in zip(
            ("resources", "threshold", "poor"), arrays, strict=True
        ):
            np.testing.assert_allclose(
                [row[key] for row in rows],
                values[first],
                atol=1e-8,
                rtol=0,
                err_msg=f"{spec.name} {key}",
            )
        result = evaluate_measure(units, spec, overlays={})
        for key, value in result.items():
            if key.endswith("_pct"):
                assert page[key] == pytest.approx(value, abs=0.000050001), (
                    spec.name,
                    key,
                )
