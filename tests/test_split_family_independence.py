"""Split-family OPM outcomes on synthetic households."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from test_povcalc import _synthetic_households

from povcalc import (
    PRESETS,
    build_web_unit_bundle,
    compute_resources,
    compute_thresholds,
    load_opm_threshold_matrices,
)

TARGET_FIPS = 6
SPLIT_OPM = replace(PRESETS["opm"], pool_related_subfamilies=False)


def _engine_outcomes(frame):
    target = frame["GESTFIPS"].eq(TARGET_FIPS).to_numpy()
    thresholds = compute_thresholds(frame, SPLIT_OPM)[0]
    poor = compute_resources(frame, SPLIT_OPM, overlays={}) < thresholds
    return list(zip(thresholds[target], poor[target], strict=True))


def _export_outcomes(frame):
    split = build_web_unit_bundle(frame, overlays={})["split_related"]
    row = split["fips"].index(TARGET_FIPS)
    threshold = split["orsh_thresh"][row]
    return [(threshold, split["cash"][row] < threshold)] * split["nper"][row]


@pytest.fixture(
    params=[_engine_outcomes, _export_outcomes], ids=["cps", "web"]
)
def outcomes(request):
    return request.param


@pytest.fixture(scope="module")
def households():
    return _synthetic_households().assign(A_FAMTYP=1, POV_UNIV=1)


def _target_family(households, ages, cash):
    members = households["PH_SEQ"].eq(2) & households["PF_SEQ"].eq(1)
    return households.loc[members].assign(
        A_AGE=ages,
        A_FAMREL=[1, 2],
        GESTFIPS=TARGET_FIPS,
        raw21_income=[cash, 0],
    )


def _two_adult_thresholds(households):
    year = int(households["reference_year"].iloc[0])
    matrix = load_opm_threshold_matrices()[year]
    return int(matrix[2, 0, False]), int(matrix[2, 0, True])


def test_split_family_outcome_is_independent_of_other_households(
    households, outcomes
):
    rng = np.random.default_rng(20261211)
    younger_threshold, older_threshold = _two_adult_thresholds(households)
    subfamily_household = households[households["PH_SEQ"].eq(3)].assign(
        A_FAMREL=[1, 1], A_FAMTYP=[1, 3], GESTFIPS=12
    )

    for _ in range(20):
        ages = [rng.integers(18, 65), rng.integers(65, 86)]
        cash = rng.integers(older_threshold, younger_threshold)
        target = _target_family(households, ages, cash)
        other_ids = rng.choice(
            [1, 4, 5], size=rng.integers(0, 4), replace=False
        )
        others = households[households["PH_SEQ"].isin(other_ids)].assign(
            GESTFIPS=36
        )
        combined = pd.concat([target, subfamily_household, others])
        combined = combined.iloc[rng.permutation(len(combined))]

        alone = outcomes(target)
        assert alone == outcomes(combined)
        assert alone == [(younger_threshold, True)] * len(target)


@pytest.mark.parametrize("column", ["A_FAMREL", "A_FAMTYP"])
def test_split_family_falls_back_to_maximum_age(households, outcomes, column):
    younger_threshold, older_threshold = _two_adult_thresholds(households)
    cash = (younger_threshold + older_threshold) // 2
    target = _target_family(households, [40, 70], cash).drop(columns=column)

    assert outcomes(target) == [(older_threshold, False)] * len(target)
