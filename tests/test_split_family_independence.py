"""Split-family OPM outcomes on synthetic households."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
import test_engine_invariants as invariants
from stata_subset import run_data_steps
from test_povcalc import (
    _add_spm_aggregates,
    _synthetic_households,
    _synthetic_tables,
)

from povcalc import (
    PRESETS,
    assemble_asec_microdata,
    build_web_unit_bundle,
    compute_resources,
    compute_thresholds,
    generate_stata_do,
    load_hipm_benchmarks,
    load_opm_threshold_matrices,
)
from povcalc.asec import UNRECORDED_FAMILY_CODE
from povcalc.engine import (
    _betson_three_parameter_scale,
    _custom_unit_head_inputs,
    _equivalence_scale_for_unit,
    _resolve_custom_unit_ids,
    _unit_context,
)
from povcalc.reference import lookup_state_aca_silver_annual

references = invariants.references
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


def _one_family_tables(ages, relations):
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
    return people, family, households.iloc[:1]


def _one_family(ages, relations):
    return assemble_asec_microdata(*_one_family_tables(ages, relations), 2025)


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


POOLING = {
    "pool_cohabiting_partners": "SPM_WCOHABIT",
    "pool_foster_children": "SPM_WFOSTER22",
    "pool_unrelated_children_under_15": "SPM_WUI_LT15",
}
POOLED_SPECS = [replace(PRESETS["opm"], **{flag: True}) for flag in POOLING]
SCALES = ("three_parameter", "orshansky_48cell", "nas_two_parameter")


def _whole(spec):
    return replace(
        spec, pool_related_subfamilies=True, **dict.fromkeys(POOLING, True)
    )


def _sharing_tables(ages, coverage, subfamily):
    """A secondary family alone or sharing one SPM unit with two families."""
    target, family, households = _one_family_tables(
        ages, [1] + [3] * (len(ages) - 1)
    )
    target = target.assign(
        PF_SEQ=4, A_FAMTYP=4, A_FAMNUM=0, COV=coverage, MCARE=2
    )
    target.loc[target.A_AGE == 20, "MCARE"] = 1
    family = family.assign(FFPOS=4, FTYPE=4)
    if subfamily is not None:
        # The subfamily shares PF_SEQ with the primary family. Its own
        # A_FAMNUM can match the secondary family's PF_SEQ.
        others, primary, _ = _one_family_tables(
            [55, 20, 35, 19, 18, 17], [1, 3, 4, 4, 4, 4]
        )
        others = others.assign(
            A_FAMTYP=[1, 1, 3, 3, 3, 3],
            A_FAMNUM=[0, 0] + [subfamily] * 4,
            A_FAMREL=[1, 3, 1, 3, 3, 3],
            COV=1,
            SPM_HEAD=0,
        )
        target = pd.concat([target, others], ignore_index=True)
        family = pd.concat([family, primary], ignore_index=True)
    kids = (target.A_AGE < 18).sum()
    people = target.reset_index(drop=True).assign(
        P_SEQ=np.arange(1, len(target) + 1),
        SPM_NUMPER=len(target),
        SPM_NUMKIDS=kids,
        SPM_NUMADULTS=len(target) - kids,
        SPM_HAGE=ages[0],
        SPM_WCOHABIT=int(subfamily is not None),
    )
    _add_spm_aggregates(people)
    return people, family, households


def test_seeded_family_health_and_outcomes_are_independent(references):
    """Neither other families' children nor their numbers affect this family."""
    rng = np.random.default_rng(4601)
    related = replace(
        PRESETS["opm"],
        include_health_insurance_need=True,
        include_health_insurance_benefit=True,
    )
    split = replace(related, pool_related_subfamilies=False)
    cases, expected = [], []
    medicare = load_hipm_benchmarks()["years"]["2025"][
        "medicare_benchmark_annual"
    ]
    for _ in range(8):
        ages = [rng.integers(40, 60), 21, 20, 17, 16, 15]
        ages.extend(rng.integers(0, 15, size=rng.integers(1, 5)))
        coverage = rng.integers(1, 3, size=len(ages))
        coverage[2:5] = [1, 1, 2]
        # Age 21 counts separately. The 20-year-old has Medicare. The
        # three highest ACA child rates belong to ages 17, 16 and 15.
        rates = lookup_state_aca_silver_annual([6] * 6, ages[:6], 2025)
        rates[2] = medicare
        hin, hib = rates.sum(), rates[coverage[:6] == 1].sum()
        for number in (None, rng.integers(5, 100), 4):
            tables = _sharing_tables(ages, coverage, number)
            frame = assemble_asec_microdata(*tables, 2025)
            bundle = build_web_unit_bundle(frame, overlays={})
            if number is None:
                resources, thresholds, poor = invariants.cps_arrays(
                    frame, related
                )
                outcome = dict(
                    resources=resources[0],
                    threshold=thresholds[0],
                    poor=poor[0],
                )
            members = frame.PF_SEQ == 4
            for spec, section in (
                (related, "related"),
                (split, "split_related"),
            ):
                cases.append((bundle, spec))
                expected.append(outcome)
                for field, amount in (("hin", hin), ("hib", hib)):
                    assert bundle[section][field][0] == round(amount)
                # Foster pooling leaves the families separate even though
                # partners would pool. Exercise both bases for partial pooling.
                for foster in (False, True):
                    measure = replace(spec, pool_foster_children=foster)
                    ctx = _unit_context(frame, measure)
                    for field, amount in (("hin", hin), ("hib", hib)):
                        np.testing.assert_allclose(
                            ctx[field][members], amount, atol=0.001, rtol=0
                        )
                    res = compute_resources(
                        frame, measure, ctx=ctx, overlays={}
                    )
                    cut = compute_thresholds(frame, measure, ctx=ctx)[0]
                    np.testing.assert_array_equal(
                        res[members], outcome["resources"]
                    )
                    np.testing.assert_array_equal(
                        cut[members], outcome["threshold"]
                    )
    for result, outcome in zip(
        invariants.browser(references, cases), expected, strict=True
    ):
        assert result["unit_results"][0] == outcome


def test_partial_pooling_rates_only_members_present():
    """A pooled pair of families regains two premiums when a third leaves."""
    tables = _sharing_tables([43, 17, 16, 15, 14], [1, 1, 2, 1, 1], 4)
    frame = assemble_asec_microdata(*tables, 2025)
    pooled = replace(SPLIT_OPM, pool_cohabiting_partners=True)
    pair = frame[frame.A_FAMTYP != 3]
    # The whole unit rates children aged 20, 19 and 18. After removing
    # the subfamily, it rates 20, 17 and 16. The 16-year-old is uninsured.
    for members, spec, rated in (
        (frame, _whole(pooled), [43, 55, 35, 20, 19, 18]),
        (frame, pooled, [43, 55, 35, 20, 19, 18]),
        (pair, pooled, [43, 55, 20, 17, 16]),
    ):
        ctx = _unit_context(members, spec)
        rates = lookup_state_aca_silver_annual([6] * len(rated), rated, 2025)
        assert ctx["unit_id"].nunique() == 1
        np.testing.assert_allclose(ctx["hin"], rates.sum(), atol=0.001, rtol=0)
        np.testing.assert_allclose(
            ctx["hib"], rates[np.array(rated) != 16].sum(), atol=0.001, rtol=0
        )
    # Splitting also restores the subfamily's own 17-year-old, excluded
    # from both the related family's and the whole SPM unit's benchmarks.
    sub = frame.A_FAMTYP == 3
    amount = lookup_state_aca_silver_annual(
        [6] * 4, frame.A_AGE[sub], 2025
    ).sum()
    ctx = _unit_context(frame, SPLIT_OPM)
    split = build_web_unit_bundle(frame, overlays={})["split_related"]
    for field in ("hin", "hib"):
        np.testing.assert_allclose(ctx[field][sub], amount, atol=0.001, rtol=0)
        assert split[field][-1] == round(amount)


def test_split_ids_preserve_order_and_match_stata_and_fallback():
    native = generate_stata_do(SPLIT_OPM, 2025)
    for number in (2, 4, 99):
        tables = _sharing_tables([43, 10], [1, 1], number)
        frame = assemble_asec_microdata(*tables, 2025)
        ids = frame.split_unit_id
        target, primary, sub = ids.drop_duplicates()
        assert primary < min(target, sub)
        assert (sub < target) == (number < 4)
        fallback = _resolve_custom_unit_ids(
            frame.drop(columns="split_unit_id"), SPLIT_OPM
        )
        np.testing.assert_array_equal(fallback, ids)
        built = run_data_steps(native, frame, tables[0].columns)
        np.testing.assert_array_equal(built.split_unit_id, ids)
        np.testing.assert_array_equal(
            built.alt_resources,
            compute_resources(frame, SPLIT_OPM, overlays={}),
        )
        assert build_web_unit_bundle(frame, overlays={})["split_related"][
            "nper"
        ] == [2, 2, 4]

    # Without person family codes, PF_SEQ alone defines the split.
    tables = _synthetic_tables()
    frame = assemble_asec_microdata(*tables, 2025)
    built = run_data_steps(native, frame, tables[0].columns)
    np.testing.assert_array_equal(built.split_unit_id, frame.split_unit_id)


@pytest.mark.parametrize("base", ["opm_unit_id", "split_unit_id"])
def test_partial_pooling_cannot_alias_a_family_id(base):
    frame = pd.DataFrame(
        {
            base: [1, 10_000_000_001, 2, 0, 3],
            "SPM_ID": [1, 2, 0, 3, 2**63 - 1],
            "SPM_WCOHABIT": [1, 0, 1, 0, 1],
        }
    )
    spec = replace(
        SPLIT_OPM,
        pool_related_subfamilies=base == "opm_unit_id",
        pool_cohabiting_partners=True,
    )
    assert _resolve_custom_unit_ids(frame, spec).nunique() == len(frame)


@pytest.mark.parametrize(
    "column, value",
    [
        ("PF_SEQ", 100),
        ("A_FAMNUM", 100),
        ("A_FAMNUM", -1),
        ("A_FAMNUM", 1.5),
        ("PH_SEQ", 2**62),
    ],
)
def test_invalid_family_numbers_are_rejected(column, value):
    tables = _sharing_tables([43, 10], [1, 1], 4)
    frame = assemble_asec_microdata(*tables, 2025).assign(**{column: value})
    if column == "A_FAMNUM":
        people, families, households = tables
        with pytest.raises(ValueError, match=column):
            assemble_asec_microdata(
                people.assign(A_FAMNUM=value), families, households, 2025
            )
    with pytest.raises(ValueError, match=column):
        _resolve_custom_unit_ids(
            frame.drop(columns="split_unit_id"), SPLIT_OPM
        )
    with pytest.raises(AssertionError, match=column):
        run_data_steps(
            generate_stata_do(SPLIT_OPM, 2025), frame, tables[0].columns
        )


@pytest.mark.parametrize(
    "column, value",
    [
        ("split_unit_id", -1),
        ("SPM_ID", -1),
        ("SPM_ID", 2**63),
    ],
)
def test_invalid_pooling_ids_are_rejected(column, value):
    frame = pd.DataFrame(
        {"split_unit_id": [1], "SPM_ID": [2], "SPM_WCOHABIT": [1]}
    )
    with pytest.raises(ValueError, match=column):
        _resolve_custom_unit_ids(
            frame.assign(**{column: value}),
            replace(SPLIT_OPM, pool_cohabiting_partners=True),
        )


def _assert_matches_spm_unit(frame, spec):
    """``spec`` puts everyone in one whole SPM unit, so it must count the
    SPM unit's children and set its threshold."""
    ctx = _unit_context(frame, spec)
    assert pd.Series(ctx["unit_id"]).nunique() == 1
    np.testing.assert_array_equal(ctx["kids"], frame.SPM_NUMKIDS)
    np.testing.assert_array_equal(ctx["adults"], frame.SPM_NUMADULTS)
    whole = _whole(spec)
    np.testing.assert_array_equal(
        compute_thresholds(frame, spec)[0], compute_thresholds(frame, whole)[0]
    )
    whole_ctx = _unit_context(frame, whole)
    for scale in SCALES:
        np.testing.assert_allclose(
            *(
                _equivalence_scale_for_unit(
                    each,
                    replace(
                        spec,
                        threshold_structure="component_basket",
                        equivalence_scale=scale,
                    ),
                )
                for each in (ctx, whole_ctx)
            )
        )


def _spm_unit(frame):
    """Give one household the SPM scale of its own member counts."""
    ctx = {"adults": frame.SPM_NUMADULTS, "kids": frame.SPM_NUMKIDS}
    return frame.assign(SPM_EQUIVSCALE=_betson_three_parameter_scale(**ctx))


@pytest.mark.parametrize(
    "ages, relations, split_kids, kids",
    [
        ([42, 17, 1], [1, 1, 3], [0, 1, 1], 2),
        ([42, 17, 20], [1, 1, 2], [0, 0, 0], 1),
        ([42, 20, 17], [1, 1, 2], [0, 0, 0], 1),
    ],
    ids=["parent", "householder", "spouse"],
)
@pytest.mark.parametrize("spec", POOLED_SPECS, ids=POOLING)
def test_minor_in_a_subfamily_is_a_child_of_the_family_that_pools_it(
    spec, ages, relations, split_kids, kids
):
    """A 17-year-old who heads a related subfamily, or is married to its
    head, isn't its child, but is a child of the family that pools it (#34)."""
    people, families, households = _synthetic_tables()
    home = people.loc[people.PH_SEQ == 1].assign(
        A_AGE=ages,
        A_FAMTYP=[1, 3, 3],
        A_FAMREL=relations,
        SPM_HAGE=42,
        SPM_NUMKIDS=kids,
        SPM_NUMADULTS=3 - kids,
    )
    frame = _spm_unit(
        assemble_asec_microdata(home, families, households, 2025)
    )
    assert frame.rec_opm_relu18_raw.tolist() == [kids] * 3
    assert _unit_context(frame, SPLIT_OPM)["kids"].tolist() == split_kids
    # The page reads the bundle's units: the householder, then the subfamily.
    split = build_web_unit_bundle(frame, overlays={})["split_related"]
    assert split["kids"] == split_kids[:2]
    _assert_matches_spm_unit(frame, spec)


def _pooled_pair(column, ages):
    """Two people from different families who pool into one SPM unit."""
    people, families, households = _synthetic_tables()
    minors = sum(age < 18 for age in ages[1:])
    pair = people.loc[people.PH_SEQ == 2].assign(
        A_FAMTYP=[2, 5],
        A_FAMREL=0,
        A_AGE=ages,
        SPM_HAGE=ages[0],
        SPM_NUMKIDS=minors,
        SPM_NUMADULTS=2 - minors,
        SPM_WUI_LT15=0,
    )
    pair[column] = 1
    return _spm_unit(assemble_asec_microdata(pair, families, households, 2025))


@pytest.mark.parametrize("flag", POOLING)
def test_pooled_families_take_the_spm_unit_count_and_head(flag):
    rng = np.random.default_rng(3402)
    spec = replace(PRESETS["opm"], **{flag: True})
    for _ in range(12):
        head = rng.integers(25, 85)
        other = (
            rng.integers(25, 85)
            if flag == "pool_cohabiting_partners"
            else rng.integers(0, 15)
        )
        frame = _pooled_pair(POOLING[flag], [head, other])
        assert _unit_context(frame, SPLIT_OPM)["kids"].tolist() == [0, 0]
        _assert_matches_spm_unit(frame, spec)


def test_a_partner_over_65_does_not_make_the_unit_elderly():
    """The SPM unit's head sets the 65-and-over threshold, not its oldest
    member."""
    frame = _pooled_pair("SPM_WCOHABIT", [40, 70])
    spec = replace(PRESETS["opm"], pool_cohabiting_partners=True)
    younger, older = _two_adult_thresholds(frame)
    assert younger != older
    assert compute_thresholds(frame, spec)[0].tolist() == [younger] * 2


def test_an_incomplete_spm_unit_counts_only_the_people_present():
    """Filtering a frame can leave part of an SPM unit. Its own totals then
    describe people who are gone."""
    people, families, households = _synthetic_tables()
    home = people.loc[people.PH_SEQ == 1].assign(
        A_AGE=[42, 30, 1],
        A_FAMTYP=[1, 5, 5],
        A_FAMREL=[1, 0, 0],
        SPM_NUMPER=4,
        SPM_NUMKIDS=2,
        SPM_WCOHABIT=1,
    )
    families = families.assign(FTYPE=[1, 5, *families.FTYPE[2:]])
    frame = assemble_asec_microdata(home, families, households, 2025)
    ctx = _unit_context(
        frame, replace(PRESETS["opm"], pool_cohabiting_partners=True)
    )
    assert pd.Series(ctx["unit_id"]).nunique() == 1
    assert ctx["kids"].tolist() == [0, 0, 0]


def test_a_unit_from_two_spm_units_takes_neither_ones_count():
    """If a unit mixes people from two SPM units, as a colliding ID could,
    everyone in it still gets one child count and one threshold."""
    people, families, households = _synthetic_tables()
    pair = people.loc[people.PH_SEQ == 2].assign(
        A_FAMTYP=[2, 5], A_FAMREL=0, A_AGE=[40, 10], SPM_HAGE=40
    )
    frame = assemble_asec_microdata(pair, families, households, 2025)
    other = frame.assign(SPM_ID=frame.SPM_ID + 1, SPM_NUMPER=4, SPM_NUMKIDS=3)
    mixed = pd.concat([frame, other], ignore_index=True).assign(
        split_unit_id=1
    )
    ctx = _unit_context(mixed, SPLIT_OPM)
    assert ctx["nper"].tolist() == [4] * 4
    assert ctx["kids"].tolist() == [0] * 4
    assert len(set(compute_thresholds(mixed, SPLIT_OPM)[0])) == 1


def test_a_minor_living_alone_is_one_person_without_codes(households):
    """Without family codes, a lone 16-year-old heads a one-person unit. The
    child count must not add a second person to it."""
    alone = (
        households[households["PH_SEQ"].eq(4)]
        .iloc[:1]
        .assign(A_AGE=16, A_FAMREL=UNRECORDED_FAMILY_CODE)
    )
    ctx = _unit_context(alone, SPLIT_OPM)
    assert (ctx["kids"].tolist(), ctx["adults"].tolist()) == ([0], [1])
    split = build_web_unit_bundle(alone, overlays={})["split_related"]
    assert (split["kids"], split["adults"]) == ([0], [1])
