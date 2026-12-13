"""Invariants for generated exports and their threshold arithmetic."""

from dataclasses import replace
from fractions import Fraction
from itertools import product
from random import Random

import numpy as np
import pytest
from stata_subset import run_data_steps
from test_povcalc import (
    _add_spm_aggregates,
    _assert_do_file_reproduces_engine,
    _do_file_frames,
    _synthetic_asec,
    _synthetic_households,
    _synthetic_tables,
    _varied_tables,
)

import povcalc
from povcalc import engine
from povcalc import spec as spec_module
from povcalc.asec import assemble_asec_microdata
from povcalc.engine import (
    compute_resources,
    compute_thresholds,
    evaluate_measure,
)
from povcalc.export import generate_python_snippet, generate_stata_do
from povcalc.reference import (
    REFERENCE_YEARS,
    load_fpl_guidelines,
    load_inflation_indices,
    load_opm_threshold_matrices,
)
from povcalc.spec import PRESETS, PovertyMeasure

NATIVE_SEED = 0x3A1724
NATIVE_CASE_COUNT = 84
ANCHOR_SEED = 0x171832
_POOL = (
    "pool_cohabiting_partners",
    "pool_foster_children",
    "pool_unrelated_children_under_15",
)
_CASH = (
    "include_social_security",
    "include_ssi",
    "include_tanf",
    "include_unemployment_insurance",
    "include_workers_comp",
    "include_child_support_received",
)
_INKIND = (
    "include_snap",
    "include_housing_subsidies",
    "include_school_lunch",
    "include_liheap",
    "include_wic",
    "include_broadband_subsidies",
)
_TAX = (
    "include_federal_income_tax",
    "include_eitc",
    "include_refundable_ctc",
    "include_other_refundable_credits",
    "include_state_income_tax",
    "include_payroll_tax",
)
_INDEXES = ("cpi_u", "c_cpi_u", "pce")
_GEOGRAPHIES = ("none", "acs_rent_index", "alaska_hawaii")


def _native_cases():
    """Mix flags within supported and diagnosed native export strata."""
    rng = Random(NATIVE_SEED)
    for number in range(NATIVE_CASE_COUNT):
        kind = number % 12
        year = rng.choice(REFERENCE_YEARS)
        anchor = rng.choice((None, year, *REFERENCE_YEARS))
        structure = {
            0: "component_basket",
            1: "component_basket",
            8: "component_basket",
            2: "orshansky_food_multiplier",
            3: "orshansky_food_multiplier",
            4: "orshansky_food_multiplier",
            5: "orshansky_food_multiplier",
        }.get(kind, "administrative_guideline")
        cohab = kind not in (4, 5, 6, 9)
        if kind == 8:
            cohab = bool(rng.getrandbits(1))
        geography = "none"
        if structure == "administrative_guideline":
            geography = rng.choice(_GEOGRAPHIES)
        elif structure == "component_basket":
            geography = (
                rng.choice(_GEOGRAPHIES) if kind == 8 else "acs_rent_index"
            )
            if kind != 8:
                anchor = rng.choice((None, year))
        elif not cohab:
            anchor = rng.choice((None, year))

        changes = {name: bool(rng.getrandbits(1)) for name in (*_CASH, *_TAX)}
        changes.update({name: bool(rng.getrandbits(1)) for name in _INKIND})
        changes.update(dict.fromkeys(_POOL, cohab))
        if kind == 9:
            changes[rng.choice(_POOL)] = True
        changes.update(
            pool_related_subfamilies=kind != 9 or bool(rng.getrandbits(1)),
            exclude_unrelated_children_under_15=(
                bool(rng.getrandbits(1)) if cohab else True
            ),
            transfer_source=rng.choice(
                ("reported_receipt", "reported_dollars_only")
            )
            if cohab
            else "reported_dollars_only",
            tax_model="census_tax_model",
            deduct_work_and_childcare=cohab and bool(rng.getrandbits(1)),
            cap_work_and_childcare=bool(rng.getrandbits(1)),
            deduct_medical_oop=bool(rng.getrandbits(1)),
            deduct_child_support_paid=cohab and bool(rng.getrandbits(1)),
            threshold_structure=structure,
            geographic_adjustment=geography,
            equivalence_scale="three_parameter"
            if structure == "component_basket"
            else rng.choice(
                ("orshansky_48cell", "hhs_guideline", "linear_per_person")
            ),
            housing_tenure_split=kind in (0, 1) or bool(rng.getrandbits(1)),
            anchor_year=anchor,
            inflation_index=rng.choice(_INDEXES),
            threshold_multiplier=rng.choice((0, 0.5, 1, 1.38, 2, 3.25)),
        )
        if kind == 8:
            changes[
                rng.choice(
                    (
                        "ce_include_clothing",
                        "ce_include_telephone",
                        "ce_include_internet",
                        "ce_include_inkind",
                    )
                )
            ] = False
            changes.update(
                equivalence_scale=rng.choice(
                    (
                        "three_parameter",
                        "nas_two_parameter",
                        "linear_per_person",
                    )
                ),
                harmonize_ce_methodology=bool(rng.getrandbits(1)),
                nas_child_weight=rng.choice((0.5, 0.7, 0.9)),
                nas_economy_scale=rng.choice((0.6, 0.7, 0.8)),
                ce_reference_share=rng.choice((0.81, 0.82, 0.83)),
                other_needs_multiplier=rng.choice((1.15, 1.2, 1.25)),
            )
        if kind == 10:
            changes[
                rng.choice(
                    (
                        "include_health_insurance_benefit",
                        "include_health_insurance_need",
                    )
                )
            ] = True
        if kind == 11:
            if rng.getrandbits(1):
                changes["tax_model"] = rng.choice(("taxsim", "policyengine"))
                changes[rng.choice(_TAX)] = True
            else:
                changes["transfer_source"] = "policyengine"
                changes[rng.choice(_INKIND)] = True
        yield year, PovertyMeasure(name="seeded", label="Seeded", **changes)


def _random_native_frame(year, rng):
    """Vary reported amounts and preserve the source-file identities."""
    persons, families, households = _varied_tables(year)
    persons["MARSUPWT"] = [rng.randrange(100, 50000) for _ in persons.index]
    wage = np.array([rng.randrange(0, 3001) for _ in persons.index])
    wage[persons["A_AGE"].to_numpy() < 18] = 0
    raw_earnings = persons[["WSAL_VAL", "SEMP_VAL", "FRSE_VAL"]].sum(axis=1)
    wage[persons["PEARNVAL"] != raw_earnings] = 0
    persons["WSAL_VAL"] += wage
    persons["PEARNVAL"] += wage
    other_income = np.zeros(len(persons), dtype=int)
    for column in ("SSI_VAL", "PAW_VAL", "UC_VAL", "WC_VAL", "CSP_VAL"):
        values = np.array([rng.randrange(0, 301) for _ in persons.index])
        values[persons["A_AGE"].to_numpy() < 18] = 0
        persons[column] += values
        other_income += values
    persons["POTHVAL"] += other_income
    persons["PTOTVAL"] += wage + other_income
    # Census reports the combined value on the primary-family record.
    for row in families.itertuples():
        mask = (persons["PH_SEQ"] == row.FH_SEQ) & (
            persons["PF_SEQ"] == row.FFPOS
        )
        if row.FTYPE == 1:
            pool = families.loc[
                (families["FH_SEQ"] == row.FH_SEQ) & (families["FTYPE"] == 3),
                "FFPOS",
            ]
            mask |= (persons["PH_SEQ"] == row.FH_SEQ) & persons["PF_SEQ"].isin(
                pool
            )
        families.loc[row.Index, "FTOTVAL"] += (wage + other_income)[mask].sum()
    for column in ("HFDVAL", "HENGVAL"):
        households[column] = [rng.randrange(0, 1000) for _ in households.index]
    family_types = families.set_index(["FH_SEQ", "FFPOS"])["FTYPE"]
    persons["A_FAMTYP"] = [
        family_types.loc[household, family]
        for household, family in zip(persons["PH_SEQ"], persons["PF_SEQ"])
    ]
    persons["A_FAMNUM"] = persons["PF_SEQ"]
    medical = ["PHIP_VAL", "PEMCPREM", "PMED_VAL", "POTC_VAL"]
    for column in (
        *medical,
        "FEDTAX_BC",
        "EIT_CRED",
        "ACTC_CRD",
        "STATETAX_A",
        "FICA",
    ):
        persons[column] = [rng.randrange(1000) for _ in persons.index]
    other_credits = [rng.randrange(1000) for _ in persons.index]
    persons["FEDTAX_AC"] = (
        persons["FEDTAX_BC"]
        - persons["EIT_CRED"]
        - persons["ACTC_CRD"]
        - other_credits
    )
    persons["SPM_MEDXPNS"] = (
        persons[medical]
        .sum(axis=1)
        .groupby(persons["SPM_ID"])
        .transform("sum")
    )
    _add_spm_aggregates(persons)
    unit_count = persons["SPM_ID"].nunique()
    for column, sign in (
        ("SPM_SCHLUNCH", 1),
        ("SPM_ENGVAL", 1),
        ("SPM_WICVAL", 1),
        ("SPM_BBSUBVAL", 1),
        ("SPM_CHILDSUPPD", -1),
        ("SPM_CHILDCAREXPNS", 0),
    ):
        amounts = dict(
            zip(
                persons["SPM_ID"].unique(),
                [rng.randrange(0, 1001) for _ in range(unit_count)],
            )
        )
        persons[column] = persons["SPM_ID"].map(amounts)
        persons["SPM_RESOURCES"] += sign * persons[column]
    persons["SPM_POOR"] = (
        persons["SPM_RESOURCES"] < persons["SPM_POVTHRESHOLD"]
    ).astype(int)
    frame = assemble_asec_microdata(persons, families, households, year)
    return "random amounts", frame, set(persons.columns)


def _warned_native_differences(native, spec, frame, person_columns):
    overlay = frame[["PH_SEQ", "P_SEQ"]].assign(
        fedtax_bc=2100.5,
        eitc=1200.5,
        actc=300.5,
        ssi=650.5,
        tanf=275.5,
        snap=650.5,
        school_lunch=125.5,
    )
    resources = compute_resources(
        frame, spec, overlays={"tax": overlay, "transfer": overlay}
    )
    thresholds, _ = compute_thresholds(frame, spec)
    built = run_data_steps(native, frame, person_columns)
    universe = built["alt_univ"].to_numpy() == 1
    expected_universe = (
        (frame["POV_UNIV"] == 1).to_numpy()
        if spec.exclude_unrelated_children_under_15
        else np.ones(len(frame), dtype=bool)
    )
    np.testing.assert_array_equal(universe, expected_universe)
    different_status = not np.array_equal(
        built["alt_poor"].to_numpy()[universe],
        (resources < thresholds)[universe],
    )
    different_values = not (
        np.array_equal(
            built["alt_resources"].to_numpy()[universe], resources[universe]
        )
        and np.array_equal(
            built["alt_threshold"].to_numpy()[universe], thresholds[universe]
        )
    )
    return different_values, different_status


def test_seeded_native_stata_matches_engine_or_warns():
    rng = Random(NATIVE_SEED + 1)
    frames = {
        year: [*_do_file_frames(year), _random_native_frame(year, rng)]
        for year in REFERENCE_YEARS
    }
    runs = 0
    warnings = warned_value_differences = warned_status_differences = 0
    for number, (year, spec) in enumerate(_native_cases()):
        label = f"seed={NATIVE_SEED} case={number} year={year} spec={spec!r}"
        native = generate_stata_do(spec, year)
        assert generate_stata_do(spec, year) == native, label
        warns = "* WARNING:" in native
        assert warns == (number % 12 >= 8), label
        if warns:
            warnings += 1
            _, frame, person_columns = frames[year][-1]
            value_differs, status_differs = _warned_native_differences(
                native, spec, frame, person_columns
            )
            warned_value_differences += value_differs
            warned_status_differences += status_differs
            continue
        for frame_label, frame, person_columns in frames[year]:
            _assert_do_file_reproduces_engine(
                native, spec, frame, person_columns, f"{label} {frame_label}"
            )
            runs += 1
    assert runs == 2 * NATIVE_CASE_COUNT
    assert warnings == NATIVE_CASE_COUNT // 3
    assert (
        0 < warned_status_differences <= warned_value_differences <= warnings
    )
    print(
        f"Native Stata seed={NATIVE_SEED} amount seed={NATIVE_SEED + 1} "
        f"specs={NATIVE_CASE_COUNT} parity runs={runs} warned runs={warnings} "
        f"warned dollar differences={warned_value_differences} "
        f"warned status differences={warned_status_differences}"
    )


def _single_adult_tables(year, cash):
    people, families, households = _synthetic_tables(year)
    people = people.loc[people["PH_SEQ"] == 3].copy().reset_index(drop=True)
    families = families.loc[families["FH_SEQ"] == 3].copy()
    households = households.loc[households["H_SEQ"] == 3].copy()
    people.loc[:, ["WSAL_VAL", "PEARNVAL", "PTOTVAL"]] = cash
    families.loc[:, "FTOTVAL"] = cash
    poor = int(cash < families["FPOVCUT"].iloc[0])
    people.loc[:, "PERLIS"] = families.loc[:, "FAMLIS"] = 2 - poor
    households["HFDVAL"] = households["HENGVAL"] = 0
    _add_spm_aggregates(people)
    return people, families, households


@pytest.mark.parametrize("deduct_medical_oop", [False, True])
def test_native_related_eitc_with_absent_optional_medicare_premium(
    deduct_medical_oop,
):
    year = 2025
    base = load_opm_threshold_matrices()[year][(1, 0, False)]
    people, families, households = _single_adult_tables(year, base - 1)
    people = people.drop(columns="PEMCPREM")
    people["EIT_CRED"] = 1
    people["PHIP_VAL"] = 0
    people["PMED_VAL"] = people["SPM_MEDXPNS"] = 1
    _add_spm_aggregates(people)
    frame = assemble_asec_microdata(people, families, households, year)
    spec = PovertyMeasure.from_preset(
        "opm", include_eitc=True, deduct_medical_oop=deduct_medical_oop
    )
    resources = compute_resources(frame, spec)
    assert resources.tolist() == [base - int(deduct_medical_oop)]
    native = generate_stata_do(spec, year)
    assert "* WARNING:" not in native
    assert ("PEMCPREM" in native) == deduct_medical_oop
    built = run_data_steps(native, frame, set(people.columns))
    assert built["alt_resources"].tolist() == resources.tolist()
    assert built["alt_poor"].tolist() == [int(deduct_medical_oop)]


def test_native_zero_threshold_multiplier_ignores_anchored_spm_approximation():
    year = 2025
    people, families, households = _single_adult_tables(year, 20000)
    frame = assemble_asec_microdata(people, families, households, year)
    spec = PovertyMeasure.from_preset(
        "spm", anchor_year=2021, threshold_multiplier=0
    )
    native = generate_stata_do(spec, year)
    _assert_do_file_reproduces_engine(
        native, spec, frame, set(people.columns), "zero anchored SPM threshold"
    )
    assert "* WARNING:" not in native
    for multiplier in (0.5, 1):
        positive = replace(spec, threshold_multiplier=multiplier)
        assert "* WARNING:" in generate_stata_do(positive, year)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="A same-year Orshansky anchor changes geographic half-dollar rounding",
)
def test_orshansky_anchor_in_target_year_preserves_geographic_half_tie():
    year = 2025
    base = load_opm_threshold_matrices()[year][(1, 0, False)]
    cash = 2 * (base // 2)
    people, families, households = _single_adult_tables(year, cash)
    people["SPM_GEOADJ"] = (cash + 0.5) / base
    assert (people["SPM_GEOADJ"] * base).iat[0] == cash + 0.5
    frame = assemble_asec_microdata(people, families, households, year)
    spec = PovertyMeasure.from_preset(
        "opm", geographic_adjustment="acs_rent_index"
    )
    anchored = replace(spec, anchor_year=year)
    unanchored_threshold, _ = compute_thresholds(frame, spec)
    anchored_threshold, _ = compute_thresholds(frame, anchored)
    resource = compute_resources(frame, spec)[0]
    evidence = (
        f"year={year} base={base} geo={people['SPM_GEOADJ'].iat[0]!r} "
        f"resources={resource} unanchored={unanchored_threshold[0]} "
        f"anchored={anchored_threshold[0]} poverty="
        f"{resource < unanchored_threshold[0]}/{resource < anchored_threshold[0]}"
    )
    print(evidence)
    np.testing.assert_array_equal(
        anchored_threshold, unanchored_threshold, err_msg=evidence
    )


@pytest.mark.parametrize(
    ("column", "flag"),
    [("HFDVAL", "include_snap"), ("HENGVAL", "include_liheap")],
)
def test_native_reported_dollars_use_zero_for_missing_values(column, flag):
    year = 2025
    base = load_opm_threshold_matrices()[year][(1, 0, False)]
    people, families, households = _single_adult_tables(year, base - 1)
    households[column] = np.nan
    frame = assemble_asec_microdata(people, families, households, year)
    spec = PovertyMeasure.from_preset(
        "opm", transfer_source="reported_dollars_only", **{flag: True}
    )
    resources = compute_resources(frame, spec)
    thresholds, _ = compute_thresholds(frame, spec)
    native = generate_stata_do(spec, year)
    assert "* WARNING:" not in native
    # Restore the household-file value before the interpreter's data steps.
    built = run_data_steps(
        native, frame.assign(**{column: np.nan}), set(people.columns)
    )
    assert built["alt_resources"].tolist() == resources.tolist()
    assert built["alt_poor"].tolist() == (resources < thresholds).tolist()


@pytest.mark.parametrize("preset", ["cohabiting_orshansky", "fpl_100pct"])
def test_native_anchored_half_dollar_rounds_up(monkeypatch, preset):
    anchor, year = 2021, 2025
    if preset == "cohabiting_orshansky":
        spec = PovertyMeasure.from_preset("opm", **dict.fromkeys(_POOL, True))
        base = load_opm_threshold_matrices()[anchor][(1, 0, False)]
    else:
        spec = PovertyMeasure.from_preset(preset)
        base = load_fpl_guidelines()[anchor]["hawaii"]["base_1"]
    cash = 2 * (base // 2)
    ratio = (cash + 0.5) / base
    assert base * ratio == cash + 0.5
    monkeypatch.setattr("povcalc.engine.inflation_factor", lambda *args: ratio)
    monkeypatch.setattr("povcalc.export.inflation_factor", lambda *args: ratio)
    spec = replace(spec, anchor_year=anchor)
    people, families, households = _single_adult_tables(year, cash)
    frame = assemble_asec_microdata(people, families, households, year)
    native = generate_stata_do(spec, year)
    assert "* WARNING:" not in native
    first = run_data_steps(native, frame, set(people.columns))
    second = run_data_steps(native, frame, set(people.columns))
    np.testing.assert_array_equal(first.to_numpy(), second.to_numpy())
    _assert_do_file_reproduces_engine(
        native, spec, frame, set(people.columns), preset
    )
    assert first["alt_threshold"].tolist() == [cash + 1]
    assert first["alt_poor"].tolist() == [1]
    print(
        f"Anchored {preset} base={base} ratio={ratio!r} threshold={cash + 1}"
    )


def test_anchor_target_year_identity_and_monotonic_index_ratio(monkeypatch):
    rng = Random(ANCHOR_SEED)
    cases = pairs = native_runs = 0
    for year in REFERENCE_YEARS:
        _, frame, person_columns = _do_file_frames(year)[1]
        earlier = [y for y in REFERENCE_YEARS if y < year]
        for spec in (
            PovertyMeasure.from_preset("opm"),
            PovertyMeasure.from_preset(
                "spm",
                threshold_structure="orshansky_food_multiplier",
                geographic_adjustment="none",
            ),
            PovertyMeasure.from_preset("spm"),
            *(
                PovertyMeasure.from_preset(
                    "fpl_100pct", geographic_adjustment=geo
                )
                for geo in _GEOGRAPHIES
            ),
        ):
            unanchored, _ = compute_thresholds(frame, spec)
            same_year, _ = compute_thresholds(
                frame, replace(spec, anchor_year=year)
            )
            label = f"seed={ANCHOR_SEED} year={year} spec={spec!r}"
            np.testing.assert_array_equal(same_year, unanchored, err_msg=label)
            cases += 1
            if not earlier:
                continue
            anchored = replace(spec, anchor_year=rng.choice(earlier))
            low = rng.uniform(0.7, 1.3)
            high = low + rng.uniform(0.0001, 0.2)
            results = []
            for ratio in (low, high):
                monkeypatch.setattr(
                    "povcalc.engine.inflation_factor", lambda *args: ratio
                )
                monkeypatch.setattr(
                    "povcalc.export.inflation_factor", lambda *args: ratio
                )
                threshold, _ = compute_thresholds(frame, anchored)
                results.append(threshold)
                native = generate_stata_do(anchored, year)
                if "* WARNING:" not in native:
                    _assert_do_file_reproduces_engine(
                        native, anchored, frame, person_columns, label
                    )
                    native_runs += 1
            monkeypatch.undo()
            assert np.all(results[0] <= results[1]), label
            pairs += 1
    assert cases == 6 * len(REFERENCE_YEARS)
    assert pairs == 6 * (len(REFERENCE_YEARS) - 1)
    assert native_runs == 8 * (len(REFERENCE_YEARS) - 1)
    print(
        f"Anchors seed={ANCHOR_SEED} same-year cases={cases} "
        f"ratio pairs={pairs} native parity runs={native_runs}"
    )


def _export_python_script_status(frame, spec, overlays):
    resources = compute_resources(frame, spec, overlays=overlays)
    thresholds, _ = compute_thresholds(frame, spec)
    return resources < thresholds


def test_generated_python_matches_the_engine(monkeypatch, capsys):
    frames_by_year = {}
    n_cases = 0
    for year, spec in _native_cases():
        if year not in frames_by_year:
            frames_by_year[year] = _do_file_frames(year)
        for label, frame, _ in frames_by_year[year]:
            overlay = frame[["PH_SEQ", "P_SEQ"]].assign(
                fedtax_bc=np.arange(len(frame)) + 0.5,
                eitc=9.5,
                ssi=10.5,
                snap=3.5,
            )
            overlays = {
                "taxsim": overlay,
                "policyengine_tax": overlay,
                "policyengine_transfer": overlay,
            }
            monkeypatch.setattr(
                engine, "load_cached_overlays", lambda _: overlays
            )

            def load_synthetic(requested_year):
                assert requested_year == year
                return frame.copy()

            monkeypatch.setattr(povcalc, "load_asec_microdata", load_synthetic)
            code = generate_python_snippet(spec, year)
            assert code == generate_python_snippet(spec, year)
            expected = evaluate_measure(frame, spec, overlays=overlays)
            expected_status = _export_python_script_status(
                frame, spec, overlays
            )
            capsys.readouterr()
            runs = []
            for _ in range(2):
                namespace = {}
                exec(compile(code, "<povcalc export>", "exec"), namespace)
                runs.append(capsys.readouterr().out)
                assert namespace["result"] == expected, (year, spec, label)
                assert namespace["spec"] == spec
                np.testing.assert_array_equal(
                    _export_python_script_status(
                        namespace["df"], namespace["spec"], overlays
                    ),
                    expected_status,
                )
            assert runs[0] == runs[1] == f"{expected}\n"
            n_cases += 1

    with capsys.disabled():
        print(
            f"Python script seed={NATIVE_SEED} cases={n_cases}, two runs each"
        )


@pytest.mark.parametrize("action", ["python", "python_bridge"])
def test_python_exports_run_with_a_numpy_integer_anchor(
    monkeypatch, refusal_frame, action
):
    year = 2025
    frame = refusal_frame
    spec = replace(PRESETS["fpl_100pct"], anchor_year=np.int64(year))
    expected = evaluate_measure(frame, spec, overlays={})
    monkeypatch.setattr(povcalc, "load_asec_microdata", lambda _: frame)
    snippet = _export_validation(action, spec, frame)
    result_name = "result"
    if action == "python_bridge":
        snippet = snippet.split("\npython:\n", 1)[1].rsplit("\nend\n", 1)[0]
        result_name = "res"
    namespace = {}
    try:
        exec(compile(snippet, "<povcalc export>", "exec"), namespace)
    except NameError as error:
        message = f"{action} could not run: {error}"
        print(message)
        raise AssertionError(message) from error
    assert namespace[result_name] == expected


@pytest.fixture(scope="module")
def refusal_frame():
    frame = _synthetic_asec(2025)
    return frame.loc[frame["PH_SEQ"] == 3].reset_index(drop=True)


_ACTIONS = ("engine", "python", "python_bridge", "native")


def _export_validation(action, spec, frame):
    year = frame["reference_year"].iat[0]
    if action == "engine":
        # Supply both overlays so a missing file cannot mask a spec error.
        overlay = frame[["PH_SEQ", "P_SEQ"]].assign(eitc=1, snap=2)
        return evaluate_measure(
            frame, spec, overlays={"tax": overlay, "transfer": overlay}
        )
    if action == "python":
        return generate_python_snippet(spec, year)
    return generate_stata_do(spec, year, mode=action)


@pytest.mark.parametrize("action", _ACTIONS)
@pytest.mark.parametrize(
    "flag",
    [*_INKIND, "deduct_work_and_childcare", "deduct_child_support_paid"],
)
def test_export_refuses_unavailable_census_components(
    refusal_frame, flag, action
):
    spec = replace(PRESETS["opm"], **{flag: True})
    if action == "native":
        reason = "only for the full cohabiting unit"
    elif flag in _INKIND:
        reason = "Census ASEC valuation of reported in-kind receipt"
    else:
        reason = "Work/childcare expenses and child support paid"
    with pytest.raises(ValueError, match=reason):
        _export_validation(action, spec, refusal_frame)


@pytest.mark.parametrize("action", _ACTIONS)
@pytest.mark.parametrize(
    "preset, overrides, reason",
    [
        ("opm", {"threshold_structure": "bad"}, "threshold_structure"),
        *(
            (preset, {"geographic_adjustment": "bad"}, "geographic_adjustment")
            for preset in ("opm", "fpl_100pct", "spm_consistent_2026")
        ),
        ("opm", {"transfer_source": "bad"}, "transfer_source"),
        ("opm", {"tax_model": "bad", "include_eitc": True}, "tax_model"),
        (
            "fpl_100pct",
            {"inflation_index": "bad", "anchor_year": 2025},
            "inflation index",
        ),
    ],
)
def test_exports_refuse_unknown_options(
    refusal_frame, preset, overrides, reason, action
):
    spec = replace(PRESETS[preset], **overrides)
    with pytest.raises(ValueError, match=f"Unknown {reason} 'bad'"):
        _export_validation(action, spec, refusal_frame)


@pytest.mark.parametrize("action", _ACTIONS)
def test_inactive_options_stay_accepted(refusal_frame, action):
    spec = replace(PRESETS["opm"], tax_model="bad", inflation_index="bad")
    _export_validation(action, spec, refusal_frame)


@pytest.mark.parametrize("action", _ACTIONS)
@pytest.mark.parametrize(
    "year, anchor",
    [(2017, None), (2026, 2021), (2021.5, None), (2025, 2017), (2025, 2026)],
)
def test_unsupported_years_name_coverage(refusal_frame, action, year, anchor):
    spec = replace(PRESETS["fpl_100pct"], anchor_year=anchor)
    frame = refusal_frame.assign(reference_year=year)
    if year not in REFERENCE_YEARS:
        reason = f"Unsupported reference year {year}"
    else:
        reason = f"Unsupported anchor year {anchor}"
    with pytest.raises(ValueError, match=rf"{reason}.*2018.*2025"):
        _export_validation(action, spec, frame)


def test_engine_refuses_invalid_spec_before_requesting_overlays(refusal_frame):
    spec = replace(PRESETS["spm"], tax_model="taxsim", anchor_year=2017)
    with pytest.raises(ValueError, match="Unsupported anchor year 2017"):
        evaluate_measure(refusal_frame, spec, overlays={})


@pytest.mark.parametrize("action", _ACTIONS)
@pytest.mark.parametrize("missing", [2021, 2025])
def test_missing_index_year_names_coverage(
    monkeypatch, refusal_frame, action, missing
):
    index = load_inflation_indices()["cpi_u"]
    values = index["values"].copy()
    del values[str(missing)]
    monkeypatch.setitem(index, "values", values)
    spec = replace(PRESETS["fpl_100pct"], anchor_year=2021)
    with pytest.raises(
        ValueError, match=rf"cpi_u.*{missing}.*2018.*2024"
    ) as error:
        _export_validation(action, spec, refusal_frame)
    assert str(error.value).count(str(missing)) == 1


@pytest.mark.parametrize("table", ["opm", "fpl", "spm", "ce", "hipm", "ak_hi"])
def test_anchor_requires_every_threshold_table(
    monkeypatch, refusal_frame, table
):
    tables = {
        "opm": engine.load_opm_threshold_matrices(),
        "fpl": engine.load_fpl_guidelines(),
        "spm": engine.load_spm_base_thresholds(),
        "ce": engine.load_ce_components()["years"],
        "hipm": engine.load_hipm_benchmarks()["years"],
        "ak_hi": engine.load_pe_parameters()["derived"]["ak_hi_ratio_4p"],
    }
    years = tables[table]
    monkeypatch.setitem(years, 2021 if 2021 in years else "2021", None)
    spec = replace(PRESETS["opm"], anchor_year=2021)
    with pytest.raises(ValueError, match="anchor year 2021") as error:
        compute_thresholds(refusal_frame, spec)
    assert str(error.value).count("2021") == 1


def _refusal_message(action, spec, frame):
    try:
        _export_validation(action, spec, frame)
    except ValueError as error:
        return str(error)
    return None


def test_seeded_export_refusals_match_engine(refusal_frame):
    """Seeded specs include valid options, single errors and combined errors."""
    rng = Random(NATIVE_SEED + 2)
    options = {
        "threshold_structure": "bad",
        "geographic_adjustment": "bad",
        "transfer_source": "bad",
        "tax_model": "bad",
        "inflation_index": "bad",
        "anchor_year": 2017,
        "reference_year": 2026,
        "deduct_work_and_childcare": True,
        "deduct_child_support_paid": True,
        "include_snap": True,
    }
    for year, base in _native_cases():
        fields = rng.sample(list(options), rng.randrange(4))
        changes = {name: options[name] for name in fields}
        if "include_snap" in changes:
            changes.setdefault("transfer_source", "reported_receipt")
        year = changes.pop("reference_year", year)
        frame = refusal_frame.assign(reference_year=year)
        spec = replace(base, **changes)
        expected = _refusal_message("engine", spec, frame)
        for action in ("python", "python_bridge", "native"):
            actual = _refusal_message(action, spec, frame)
            if (
                action == "native"
                and expected
                and "cohabiting-unit" in expected
            ):
                assert actual and "only for the full cohabiting unit" in actual
            else:
                assert actual == expected, (action, year, spec)


def test_stata_household_refusal_has_different_scope():
    spec = replace(PRESETS["spm"], pool_household=True)
    frame = _synthetic_households()
    evaluated = _export_validation("engine", spec, frame)
    assert evaluated["reference_year"] == 2025
    assert "pool_household=True" in _export_validation("python", spec, frame)
    for action in ("native", "python_bridge"):
        with pytest.raises(
            ValueError, match="does not support household units"
        ):
            _export_validation(action, spec, frame)
    print(
        f"engine evaluated household pooling with all_pct={evaluated['all_pct']}"
    )


@pytest.mark.parametrize(
    "action",
    [
        "constructor",
        "thresholds",
        "engine",
        "native",
        "python",
        "python_bridge",
    ],
)
def test_underflowing_negative_multipliers_are_refused(refusal_frame, action):
    value = Fraction(-1, 10**324)
    spec = replace(PRESETS["opm"])
    assert value < 0 and float(value) == 0
    try:
        if action == "constructor":
            replace(spec, threshold_multiplier=value)
        else:
            object.__setattr__(spec, "threshold_multiplier", value)
            if action == "thresholds":
                compute_thresholds(refusal_frame, spec)
            else:
                _export_validation(action, spec, refusal_frame)
    except ValueError as error:
        assert "threshold_multiplier" in str(error)
    else:
        message = (
            f"{action} accepted a negative multiplier (float={float(value)!r})"
        )
        print(message)
        raise AssertionError(message)


def test_household_pooling_validates_every_flag_combination():
    fields = (
        "pool_related_subfamilies",
        "pool_cohabiting_partners",
        "pool_foster_children",
        "pool_unrelated_children_under_15",
        "exclude_unrelated_children_under_15",
    )
    count = 0
    for flags in product((False, True), repeat=len(fields)):
        kwargs = dict(zip(fields, flags, strict=True))
        if flags == (True, True, True, True, False):
            assert PovertyMeasure(
                "household", "Household", pool_household=True, **kwargs
            ).is_household_unit
        else:
            with pytest.raises(ValueError, match="pool_household requires"):
                PovertyMeasure(
                    "household", "Household", pool_household=True, **kwargs
                )
        count += 1
    print(f"Household construction cases={count}")


@pytest.mark.parametrize(
    "structure", ["orshansky_food_multiplier", "administrative_guideline"]
)
def test_ce_choices_require_the_component_basket(structure):
    with pytest.raises(ValueError, match="CE threshold choices apply only"):
        PovertyMeasure(
            "invalid", "Invalid", threshold_structure=structure, ce_years=3
        )


@pytest.mark.parametrize("field, _key", spec_module.CE_CHOICE_FIELDS)
def test_ce_choices_refuse_invalid_options(monkeypatch, field, _key):
    valid = PRESETS["spm"]
    options = {
        name: (str(getattr(valid, option)),)
        for option, name in spec_module.CE_CHOICE_FIELDS
    }
    monkeypatch.setattr(spec_module, "ce_choice_options", lambda: options)
    with pytest.raises(ValueError, match=f"{field}='bad' is not one of"):
        replace(valid, **{field: "bad"})
