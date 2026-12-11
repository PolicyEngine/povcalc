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
from povcalc.asec import UNRECORDED_FAMILY_CODE
from povcalc.engine import _unit_context

TARGET_FIPS = 6
SPLIT_OPM = replace(PRESETS["opm"], pool_related_subfamilies=False)


def _engine_outcomes(frame, spec=SPLIT_OPM):
    target = frame["GESTFIPS"].eq(TARGET_FIPS).to_numpy()
    thresholds = compute_thresholds(frame, spec)[0]
    poor = compute_resources(frame, spec, overlays={}) < thresholds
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
    _check_independence(households, outcomes)


# Custom units that pool partners or foster children use the same head rule,
# so they had the same dependence on other households (#24).
@pytest.mark.parametrize(
    "spec",
    [
        replace(PRESETS["opm"], pool_cohabiting_partners=True),
        replace(PRESETS["opm"], pool_foster_children=True),
        replace(PRESETS["opm"], pool_unrelated_children_under_15=True),
    ],
    ids=["partners", "foster", "unrelated_children"],
)
def test_pooled_custom_unit_outcome_is_independent_of_other_households(
    households, spec
):
    _check_independence(
        households, lambda frame: _engine_outcomes(frame, spec)
    )


def _check_independence(households, outcomes):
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


@pytest.mark.parametrize("column", ["A_FAMREL", "A_FAMTYP"])
def test_unrecorded_unit_falls_back_beside_recorded_households(
    households, outcomes, column
):
    """A unit whose codes are unrecorded takes its oldest member as head,
    even when another household in the frame has codes and a subfamily."""
    younger_threshold, older_threshold = _two_adult_thresholds(households)
    cash = (younger_threshold + older_threshold) // 2
    target = _target_family(households, [40, 70], cash).assign(
        **{column: UNRECORDED_FAMILY_CODE}
    )
    subfamily_household = households[households["PH_SEQ"].eq(3)].assign(
        A_FAMREL=[1, 1], A_FAMTYP=[1, 3], GESTFIPS=12
    )
    combined = pd.concat([subfamily_household, target])

    assert outcomes(target) == outcomes(combined)
    assert outcomes(target) == [(older_threshold, False)] * len(target)


def test_assembled_frame_without_family_codes_counts_children_by_age():
    """assemble_asec_microdata marks missing family codes as unrecorded, so
    every split unit counts its members under 18 and takes its oldest
    member as head, in the engine and in the web bundle."""
    frame = _synthetic_households()
    assert (frame["A_FAMREL"] == UNRECORDED_FAMILY_CODE).all()
    assert (frame["A_FAMTYP"] == UNRECORDED_FAMILY_CODE).all()
    groups = frame.groupby("split_unit_id", sort=False)
    nper = groups["P_SEQ"].transform("count")
    under_18 = groups["A_AGE"].transform(lambda ages: (ages < 18).sum())
    expected_kids = np.minimum(under_18, np.maximum(nper - 1, 0))
    expected_hage = groups["A_AGE"].transform("max")
    assert (expected_kids > 0).any()

    ctx = _unit_context(frame, SPLIT_OPM)
    assert ctx["kids"].tolist() == expected_kids.tolist()
    assert ctx["hage"].tolist() == expected_hage.tolist()

    split = build_web_unit_bundle(frame, overlays={})["split_related"]
    in_universe = frame[frame["POV_UNIV"] == 1]
    by_unit = in_universe.groupby("split_unit_id", sort=False)
    unit_kids = by_unit["A_AGE"].apply(lambda ages: (ages < 18).sum())
    unit_nper = by_unit["P_SEQ"].count()
    unit_hage = by_unit["A_AGE"].max()
    exported = {
        (n, k, h)
        for n, k, h in zip(split["nper"], split["kids"], split["hage"])
    }
    assert exported == {
        (int(n), int(min(k, max(n - 1, 0))), int(h))
        for n, k, h in zip(unit_nper, unit_kids, unit_hage)
    }
