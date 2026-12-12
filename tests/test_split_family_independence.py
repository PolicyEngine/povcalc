"""Split-family OPM outcomes on synthetic households."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from test_povcalc import _synthetic_households, _synthetic_tables

from povcalc import (
    PRESETS,
    assemble_asec_microdata,
    build_web_unit_bundle,
    compute_resources,
    compute_thresholds,
    load_opm_threshold_matrices,
)
from povcalc.asec import UNRECORDED_FAMILY_CODE
from povcalc.engine import _custom_unit_head_inputs, _unit_context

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


# Specs that pool partners, foster children or unrelated children also build
# custom units with this head rule, so they had the same dependence (#24).
# These households have no one to pool, so their units are families.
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


def test_recorded_adult_child_is_not_counted_as_a_child(households):
    """A_FAMREL 3 marks a child only under 18."""
    target = _target_family(households, [40, 19], 0).assign(A_FAMREL=[1, 3])
    assert _unit_context(target, SPLIT_OPM)["kids"].tolist() == [0, 0]
    split = build_web_unit_bundle(target, overlays={})["split_related"]
    assert split["kids"] == [0]


def test_codes_missing_after_a_concat_count_as_unrecorded(households):
    """Concatenating a frame without codes leaves NaN codes, which count
    as unrecorded, so that family keeps its child under the age rule."""
    family = households["PH_SEQ"].eq(2) & households["PF_SEQ"].eq(1)
    target = (
        households.loc[family]
        .assign(GESTFIPS=TARGET_FIPS)
        .drop(columns=["A_FAMREL", "A_FAMTYP"])
    )
    assert (target["A_AGE"] < 18).sum() == 1
    subfamily_household = households[households["PH_SEQ"].eq(3)].assign(
        A_FAMREL=[1, 1], A_FAMTYP=[1, 3], GESTFIPS=12
    )
    combined = pd.concat([subfamily_household, target])
    assert combined["A_FAMREL"].isna().sum() == len(target)

    in_target = combined["GESTFIPS"].eq(TARGET_FIPS).to_numpy()
    kids = _unit_context(combined, SPLIT_OPM)["kids"][in_target]
    assert kids.tolist() == [1] * len(target)
    split = build_web_unit_bundle(combined, overlays={})["split_related"]
    assert split["kids"][split["fips"].index(TARGET_FIPS)] == 1


def test_partly_recorded_unit_takes_the_age_rule(households, outcomes):
    """One member without codes puts the whole unit on the age rule."""
    younger_threshold, older_threshold = _two_adult_thresholds(households)
    cash = (younger_threshold + older_threshold) // 2
    target = _target_family(households, [40, 70], cash).assign(
        A_FAMREL=[1, UNRECORDED_FAMILY_CODE]
    )
    assert outcomes(target) == [(older_threshold, False)] * len(target)
    assert _unit_context(target, SPLIT_OPM)["hage"].tolist() == [70, 70]


def test_famrel_zero_is_a_recorded_code():
    """A_FAMREL 0 ("not in a family") is recorded: a unit with such a
    member still takes its head from codes 0 and 1, so an older spouse
    does not head it. A unit with an unrecorded member takes its oldest."""
    frame = pd.DataFrame(
        {
            "A_AGE": [40, 70, 30, 40, 70, 30],
            "A_FAMREL": [1, 2, 0, 1, 2, UNRECORDED_FAMILY_CODE],
            "A_FAMTYP": [1, 1, 1, 1, 1, 1],
        }
    )
    uid = np.array([1, 1, 1, 2, 2, 2])
    is_kid, head_age = _custom_unit_head_inputs(frame, uid)
    assert is_kid.tolist() == [0] * 6
    unit_head = pd.Series(head_age).groupby(uid).max().tolist()
    assert unit_head == [40, 70]


def _one_family(ages, relations):
    people, families, households = _synthetic_tables()
    n = len(ages)
    kids = sum(
        age < 18 and rel in (3, 4)
        for age, rel in zip(ages, relations, strict=True)
    )
    people = people.iloc[[0] + [2] * (n - 1)].assign(
        PF_SEQ=1,
        P_SEQ=np.arange(1, n + 1),
        A_FAMTYP=1,
        A_FAMREL=relations,
        FAMREL=relations,
        A_AGE=ages,
        SPM_NUMPER=n,
        SPM_HAGE=ages[0],
        SPM_NUMKIDS=kids,
        SPM_NUMADULTS=n - kids,
    )
    family = families.iloc[:1].assign(FPERSONS=n, FRELU18=kids)
    return assemble_asec_microdata(people, family, households.iloc[:1], 2025)


def test_niece_counts_in_both_family_bundles():
    frame = _one_family([25, 3, 12], [1, 3, 4])
    bundle = build_web_unit_bundle(frame, overlays={})
    for name in ("related", "split_related"):
        assert bundle[name]["kids"] == [2]
        assert bundle[name]["adults"] == [1]
        assert bundle[name]["orsh_thresh"] == [frame.rec_opm_threshold.iloc[0]]


def test_split_family_matches_reconstructed_related_family():
    rng = np.random.default_rng(3401)
    for _ in range(24):
        n = rng.integers(3, 13)
        ages = rng.integers(0, 24, size=n)
        ages[:2] = rng.integers(17, 85, size=2)
        relations = [1, 2, *rng.choice([3, 4], size=n - 2)]
        frame = _one_family(ages, relations)
        kids, _ = _custom_unit_head_inputs(frame, frame.split_unit_id)
        assert kids.sum() == frame.rec_opm_relu18_raw.iloc[0]
        assert kids.sum() == frame.SPM_NUMKIDS.iloc[0]
        np.testing.assert_array_equal(
            compute_thresholds(frame, SPLIT_OPM)[0], frame.rec_opm_threshold
        )


@pytest.mark.parametrize(
    "flag, column",
    [
        ("pool_foster_children", "SPM_WFOSTER22"),
        ("pool_unrelated_children_under_15", "SPM_WUI_LT15"),
    ],
)
def test_pooled_child_matches_spm_count_and_threshold(flag, column):
    people, families, households = _synthetic_tables()
    pair = people.loc[people.PH_SEQ == 2].assign(
        A_FAMTYP=[2, 5], A_FAMREL=0, SPM_WUI_LT15=0
    )
    pair[column] = 1
    rng = np.random.default_rng(3402)
    spec = replace(PRESETS["opm"], **{flag: True})
    full = replace(
        spec,
        pool_foster_children=True,
        pool_unrelated_children_under_15=True,
        pool_cohabiting_partners=True,
    )
    for _ in range(12):
        adult = rng.integers(25, 85)
        pair["A_AGE"] = [adult, rng.integers(0, 15)]
        pair["SPM_HAGE"] = adult
        frame = assemble_asec_microdata(pair, families, households, 2025)
        assert _unit_context(frame, SPLIT_OPM)["kids"].tolist() == [0, 0]
        ctx = _unit_context(frame, spec)
        assert ctx["unit_id"].nunique() == 1
        np.testing.assert_array_equal(ctx["kids"], frame.SPM_NUMKIDS)
        np.testing.assert_array_equal(
            compute_thresholds(frame, spec)[0],
            compute_thresholds(frame, full)[0],
        )
