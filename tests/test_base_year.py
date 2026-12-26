from dataclasses import replace

import numpy as np
from test_engine_invariants import cps_arrays
from test_povcalc import _synthetic_asec

from povcalc import PRESETS, REFERENCE_YEARS, compute_resources


def test_a_base_year_moves_no_resources():
    for year in REFERENCE_YEARS:
        frame = _synthetic_asec(year).assign(SPM_CAPHOUSESUB=12000)
        for spec in PRESETS.values():
            plain = compute_resources(frame, replace(spec, anchor_year=None))
            for base in REFERENCE_YEARS:
                np.testing.assert_array_equal(
                    compute_resources(frame, replace(spec, anchor_year=base)),
                    plain,
                    err_msg=f"{year} {spec.name} from {base}",
                )


def test_current_base_keeps_resources_thresholds_and_status():
    for year in REFERENCE_YEARS:
        frame = _synthetic_asec(year).assign(SPM_CAPHOUSESUB=12000)
        for spec in PRESETS.values():
            if (
                spec.include_health_insurance_need
                or spec.include_health_insurance_benefit
            ):
                continue
            plain = cps_arrays(frame, replace(spec, anchor_year=None))
            same = cps_arrays(frame, replace(spec, anchor_year=year))
            np.testing.assert_array_equal(
                same, plain, err_msg=f"{year} {spec.name}"
            )
