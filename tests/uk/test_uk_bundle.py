"""UK unit bundles: schema, fixture, identities and builder guards.

Runs with no policyengine-uk and no network.
"""

from __future__ import annotations

import copy
import gzip
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from povcalc.uk import bundle as ukb

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/fixtures/uk/units_uk_fixture.json"
GROUPS = ROOT / "povcalc/uk/data/hbai_component_groups.json"
BUILD_RECORD = ROOT / "povcalc/uk/data/policyengine_uk_build.json"

# Section 3.4 (policyengine-uk 3.0.1, unchanged at 3.4.11): the HBAI adds
# and subtracts and the AHC subtracts. Names only.
HBAI_ADDS = """
employment_income self_employment_income savings_interest_income
other_investment_income tax_free_savings_income
individual_savings_account_dividend_income dividend_income
miscellaneous_income property_income_after_finance_costs sublet_income
private_pension_income private_transfer_income maintenance_income
spousal_maintenance_income free_school_meals free_school_fruit_veg
free_school_milk free_tv_licence_value child_benefit council_tax_benefit
esa_income esa_contrib housing_benefit income_support jsa_income
jsa_contrib pension_credit universal_credit working_tax_credit
child_tax_credit attendance_allowance afcs bsp war_widows_pension
widowed_parents_allowance carers_allowance dla iidb incapacity_benefit pip
adult_disability_payment child_disability_payment sda state_pension
maternity_allowance statutory_sick_pay statutory_maternity_pay
statutory_paternity_pay ssmg cost_of_living_support_payment
winter_fuel_allowance pawhp tax_free_childcare
healthy_start_vouchers_in_income best_start_grant best_start_foods
scottish_child_payment carer_support_payment scottish_carer_supplement
warm_home_discount winter_heating_payment energy_bills_rebate
household_energy_payment
""".split()
HBAI_SUBTRACTS = """
council_tax scottish_high_value_council_tax domestic_rates income_tax
isa_cash_interest_flat_rate_charge national_insurance
student_loan_repayments trading_loss employee_pension_contributions
personal_pension_contributions maintenance_expenses external_child_payments
LVT
""".split()
AHC_SUBTRACTS = """
rent water_and_sewerage_charges mortgage_interest_repayment
structural_insurance_payments housing_service_charges
""".split()
SPEC_FLAGS = """
include_employment_income include_self_employment_income
include_investment_income include_private_pension_income
include_private_transfers include_state_pension include_universal_credit
include_legacy_means_tested include_pension_credit include_child_benefit
include_scottish_child_payment include_disability_benefits
include_carer_benefits include_contributory_benefits include_other_benefits
include_council_tax_support include_inkind_benefits deduct_income_tax
deduct_national_insurance deduct_council_tax deduct_pension_contributions
deduct_student_loan_repayments deduct_maintenance_paid
""".split()


def _load_script(name: str):
    path = ROOT / "scripts/uk" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"uk_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def fixture() -> dict:
    return json.loads(FIXTURE.read_text())


@pytest.fixture(scope="module")
def make_fixture():
    return _load_script("make_uk_fixture")


@pytest.fixture(scope="module")
def builder():
    return _load_script("build_uk_bundles")


@pytest.fixture(scope="module")
def synthetic_bundles() -> dict[int, dict]:
    return {
        year: ukb.read_bundle_file(
            ukb.WEB_DATA_DIR / ukb.bundle_filename(year, synthetic=True)
        )
        for year in ukb.UK_BUNDLE_YEARS
    }


# ----------------------------------------------------------------------
# Schema
# ----------------------------------------------------------------------


def test_fixture_and_synthetic_bundles_validate(fixture, synthetic_bundles):
    ukb.validate_uk_bundle(fixture)
    for year, bundle in synthetic_bundles.items():
        ukb.validate_uk_bundle(bundle)
        assert bundle["year"] == year
        assert bundle["synthetic"] is True
        assert bundle["dataset"] == "synthetic"
        assert bundle["fiscal_year_label"] == f"FYE {year + 1}"
        assert bundle["codes"] == ukb.CODES
        assert "fixture_ref" in bundle


def test_fixture_is_the_base_year_synthetic_bundle(fixture, synthetic_bundles):
    base = synthetic_bundles[ukb.UK_BUNDLE_YEARS[0]]
    assert ukb.bundle_bytes(fixture) == ukb.bundle_bytes(base)


def test_reported_benefits_only_in_base_year(synthetic_bundles):
    for year, bundle in synthetic_bundles.items():
        has = all(c in bundle["household"] for c in ukb.REPORTED_COLUMNS)
        assert has == (year == bundle["base_year"])


def _mutations():
    def drop_column(b):
        del b["household"]["emp"]

    def short_column(b):
        b["household"]["rent"] = b["household"]["rent"][:-1]

    def negative_weight(b):
        b["household"]["w_child"][0] = -1

    def zero_weight(b):
        b["benefit_unit"]["w_all"][0] = 0

    def unknown_region(b):
        b["household"]["region"][0] = len(ukb.CODES["region"])

    def unknown_tenure(b):
        b["benefit_unit"]["tenure"][1] = -1

    def unknown_mis(b):
        b["household"]["mis_type"][0] = -2

    def float_money(b):
        b["household"]["ni"][0] = 1.5

    def wrong_schema(b):
        b["schema"] = "povcalc-uk-units/0"

    def bad_link(b):
        b["benefit_unit"]["hh"][0] = len(b["household"]["w_all"])

    def reported_outside_base(b):
        b["year"] = b["base_year"] + 1
        b["fiscal_year_label"] = ukb.fiscal_year_label(b["year"])

    def missing_pe(b):
        del b["pe"]["rel_poor_ahc"]

    def bad_flag(b):
        b["pe"]["abs_poor_bhc"][0] = 2

    def nan_scalar(b):
        b["pe"]["median_bhc"] = float("nan")

    def missing_codes(b):
        del b["codes"]["mis_type"]

    def bad_any_dis(b):
        b["household"]["any_dis"][0] = 3

    def synthetic_mismatch(b):
        b["synthetic"] = False

    return [
        drop_column,
        short_column,
        negative_weight,
        zero_weight,
        unknown_region,
        unknown_tenure,
        unknown_mis,
        float_money,
        wrong_schema,
        bad_link,
        reported_outside_base,
        missing_pe,
        bad_flag,
        nan_scalar,
        missing_codes,
        bad_any_dis,
        synthetic_mismatch,
    ]


@pytest.mark.parametrize("mutate", _mutations(), ids=lambda f: f.__name__)
def test_validation_rejects_malformed_bundles(fixture, mutate):
    bundle = copy.deepcopy(fixture)
    mutate(bundle)
    with pytest.raises(ValueError, match="Invalid UK bundle"):
        ukb.validate_uk_bundle(bundle)


def test_benefit_unit_table_is_optional(fixture):
    bundle = copy.deepcopy(fixture)
    del bundle["benefit_unit"]
    ukb.validate_uk_bundle(bundle)


# ----------------------------------------------------------------------
# Loading
# ----------------------------------------------------------------------


def test_load_uk_bundle_falls_back_to_synthetic(tmp_path, monkeypatch):
    monkeypatch.setattr(ukb, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(ukb, "WEB_DATA_DIR", ukb.WEB_DATA_DIR)
    for year in ukb.UK_BUNDLE_YEARS:
        bundle = ukb.load_uk_bundle(year)
        assert bundle["synthetic"] is True
        assert ukb.SYNTHETIC_NOTICE in bundle["notices"]
        assert bundle["source_path"].endswith(
            ukb.bundle_filename(year, synthetic=True)
        )


def test_load_uk_bundle_prefers_cache(tmp_path, monkeypatch, fixture):
    monkeypatch.setattr(ukb, "CACHE_DIR", tmp_path)
    year = fixture["year"]
    ukb.write_bundle_file(fixture, tmp_path / ukb.bundle_filename(year))
    bundle = ukb.load_uk_bundle(year)
    assert bundle["source_path"] == str(tmp_path / ukb.bundle_filename(year))


def test_load_uk_bundle_explicit_path_and_errors(tmp_path, fixture):
    plain = tmp_path / "bundle.json"
    ukb.write_bundle_file(fixture, plain)
    assert ukb.load_uk_bundle(fixture["year"], plain)["year"] == 2024
    with pytest.raises(ValueError, match="not 2025"):
        ukb.load_uk_bundle(2025, plain)
    with pytest.raises(FileNotFoundError):
        ukb.load_uk_bundle(2024, tmp_path / "missing.json.gz")


def test_gzip_output_is_byte_stable(tmp_path, fixture):
    first = ukb.write_bundle_file(fixture, tmp_path / "a.json.gz")
    second = ukb.write_bundle_file(fixture, tmp_path / "b.json.gz")
    assert first.read_bytes() == second.read_bytes()


# ----------------------------------------------------------------------
# Identities and weights
# ----------------------------------------------------------------------


def test_integer_identities_hold(synthetic_bundles):
    for year, bundle in synthetic_bundles.items():
        audit = ukb.verify_uk_bundle_identities(bundle)
        assert audit.ok, (year, audit.problems)
        assert audit.skipped == []
        assert audit.bhc_pre_mismatches == 0
        assert audit.reset_mismatches == 0
        assert audit.ahc_mismatches == 0
        assert audit.equivalisation_mismatches == {"bhc": 0, "ahc": 0}
        assert set(audit.absolute_flag_mismatches.values()) == {0}
        assert set(audit.relative_flag_mismatches.values()) == {0}
        assert audit.median_recomputed == audit.median_bundle
        # Each table's residual is bounded by its rounding steps.
        n_groups = len(ukb.ADD_COLUMNS) + len(ukb.SUBTRACT_COLUMNS)
        assert audit.max_abs_resid_household <= n_groups / 2 + 1
        assert audit.max_abs_resid_benefit_unit <= n_groups + 1
        assert bundle["audit"]["ok"] is True


def test_identities_catch_a_broken_column(fixture):
    bundle = copy.deepcopy(fixture)
    bundle["household"]["emp"][3] += 1
    audit = ukb.verify_uk_bundle_identities(bundle)
    assert not audit.ok
    assert audit.bhc_pre_mismatches == 1


def test_weight_groups_are_conserved(synthetic_bundles):
    for bundle in synthetic_bundles.values():
        for name in ("household", "benefit_unit"):
            t = bundle[name]
            w = {c: np.asarray(t[c]) for c in ukb.WEIGHT_COLUMNS}
            assert np.array_equal(
                w["w_child"] + w["w_wa"] + w["w_pen"], w["w_all"]
            )
            assert np.all(w["w_dis"] <= w["w_all"])
            assert np.all(w["w_inwork"] <= w["w_all"])
            assert np.all(w["w_all"] % np.asarray(t["nper"]) == 0)
        hh, bu = bundle["household"], bundle["benefit_unit"]
        link = np.asarray(bu["hh"])
        for c in ("w_all", "w_child", "w_wa", "w_pen", "nper", "n_adult"):
            sums = np.bincount(link, weights=bu[c], minlength=len(hh[c]))
            assert np.array_equal(sums.astype(np.int64), hh[c]), c
        for c in ukb.MONEY_COLUMNS + (ukb.RESIDUAL_COLUMN,):
            if c == ukb.RESIDUAL_COLUMN:
                continue
            sums = np.bincount(link, weights=bu[c], minlength=len(hh[c]))
            assert np.array_equal(sums.astype(np.int64), hh[c]), c


def test_allocate_rounded_sums_exactly():
    rng = np.random.default_rng(7)
    n_hh = 50
    link = np.sort(rng.integers(0, n_hh, 200))
    link[:n_hh] = np.arange(n_hh)
    link = np.sort(link)
    values = rng.normal(0, 3000, len(link)).round(2)
    household, unit = ukb.allocate_rounded(values, link, n_hh)
    sums = np.bincount(link, weights=unit, minlength=n_hh).astype(np.int64)
    assert np.array_equal(sums, household)
    assert np.array_equal(
        household,
        np.rint(np.bincount(link, weights=values, minlength=n_hh)),
    )
    assert np.all(np.abs(unit - values) < 1)


def test_inverse_cdf_median():
    assert ukb.inverse_cdf_median([3, 1, 2], [1, 1, 1]) == 2
    assert ukb.inverse_cdf_median([1, 2], [1, 1]) == 1
    assert ukb.inverse_cdf_median([1, 2], [1, 3]) == 2
    assert ukb.inverse_cdf_median([5, 9, 7], [0, 2, 2]) == 7
    assert ukb.inverse_cdf_median([4], [10]) == 4


# ----------------------------------------------------------------------
# Fixture content
# ----------------------------------------------------------------------


def test_fixture_is_deterministic(make_fixture, synthetic_bundles):
    first = make_fixture.build_bundles()
    second = make_fixture.build_bundles()
    for year in ukb.UK_BUNDLE_YEARS:
        assert ukb.bundle_bytes(first[year]) == ukb.bundle_bytes(second[year])
        assert ukb.bundle_bytes(first[year]) == ukb.bundle_bytes(
            synthetic_bundles[year]
        )
    assert make_fixture.main(["--check"]) == 0


def test_fixture_covers_edge_cases(fixture):
    hh, pe = fixture["household"], fixture["pe"]
    edges = fixture["edge_cases"]
    assert min(pe["bhc_pre"]) < 0
    negative = edges["negative_bhc"][0]
    assert pe["bhc_pre"][negative] < 0 and pe["bhc"][negative] == 0
    assert pe["ahc"][edges["housing_above_income"][0]] < 0
    link = np.asarray(fixture["benefit_unit"]["hh"])
    units = np.bincount(link)
    assert units.max() >= 3
    assert units[edges["three_benefit_units"][0]] == 3
    for index in edges["pensioners_only"]:
        assert hh["n_pen"][index] == hh["nper"][index] > 0
    for key in ("region", "country", "tenure"):
        assert set(hh[key]) == set(range(len(fixture["codes"][key])))
    assert set(hh["famtype"]) == set(range(len(fixture["codes"]["famtype"])))
    assert set(hh["work"]) == set(range(len(fixture["codes"]["work"])))
    assert -1 in hh["mis_type"]
    assert sum(1 for x in hh["resid_bhc"] if x) > 0
    assert 0 in hh["w_child"] and 0 in hh["w_pen"]
    # Ties at the median and a household exactly on the absolute line.
    ref = fixture["fixture_ref"]
    weights = ref["equivalence_scales"]["modified_oecd"]["bhc"]
    eq = np.asarray(pe["bhc"]) / ukb.additive_factor(hh, weights)
    assert np.sum(eq == pe["median_bhc"]) > 1
    on_line = edges["on_absolute_line"][0]
    assert eq[on_line] == pe["abs_line_bhc"]
    assert pe["abs_poor_bhc"][on_line] == 0


def test_fixture_ref_has_the_reference_shape(fixture):
    ref = fixture["fixture_ref"]
    assert ref["synthetic"] is True
    for key in (
        "headline_median_share",
        "weeks_per_year",
        "median_convention",
        "energy_burden_share",
        "smc_median_share",
        "smc_smoothing_years",
        "weight_scale",
    ):
        assert "value" in ref["methods"][key] and ref["methods"][key]["source"]
    assert ref["methods"]["weight_scale"]["value"] == fixture["weight_scale"]
    scales = ref["equivalence_scales"]
    assert {"bhc", "ahc"} <= set(scales["modified_oecd"])
    lines = ref["medians_and_lines"]
    for anchor in ("fye2025", "fye2011"):
        for basis in ("bhc", "ahc"):
            assert set(lines["absolute_line_week"][anchor][basis]) == {
                str(y) for y in ukb.UK_BUNDLE_YEARS
            }
    years = {str(y) for y in range(2010, max(ukb.UK_BUNDLE_YEARS) + 1)}
    for entry in ref["inflation_indices"].values():
        assert set(entry["bhc"]) == years and set(entry["ahc"]) == years
    labels = set(fixture["codes"]["mis_type"])
    for standard in ("mis", "destitution"):
        for year in ukb.UK_BUNDLE_YEARS:
            assert set(ref["budgets"][standard][str(year)]) == labels
    groups = json.loads(GROUPS.read_text())["groups"]
    assert set(ref["component_groups"]) == set(groups)


def test_pe_block_matches_fixture_ref_lines(synthetic_bundles):
    for year, bundle in synthetic_bundles.items():
        ref = bundle["fixture_ref"]
        weeks = ref["methods"]["weeks_per_year"]["value"]
        lines = ref["medians_and_lines"]["absolute_line_week"]
        for prefix, anchor in (("abs", "fye2025"), ("abs11", "fye2011")):
            for basis in ("bhc", "ahc"):
                expected = lines[anchor][basis][str(year)] * weeks
                assert bundle["pe"][f"{prefix}_line_{basis}"] == expected


# ----------------------------------------------------------------------
# Component map
# ----------------------------------------------------------------------


def test_every_hbai_component_is_mapped_once():
    data = json.loads(GROUPS.read_text())
    groups = data["groups"]
    assert tuple(groups) == ukb.ADD_COLUMNS[:-1] + (
        "oth_add",
    ) + ukb.SUBTRACT_COLUMNS or set(groups) == set(
        ukb.ADD_COLUMNS + ukb.SUBTRACT_COLUMNS
    )
    assert set(groups) == set(ukb.ADD_COLUMNS + ukb.SUBTRACT_COLUMNS)
    adds = [
        v for g in groups.values() if g["sign"] == 1 for v in g["variables"]
    ]
    subs = [
        v for g in groups.values() if g["sign"] == -1 for v in g["variables"]
    ]
    assert sorted(adds) == sorted(HBAI_ADDS)
    assert sorted(subs) == sorted(HBAI_SUBTRACTS)
    for column in ukb.ADD_COLUMNS:
        assert groups[column]["sign"] == 1
    for column in ukb.SUBTRACT_COLUMNS:
        assert groups[column]["sign"] == -1
    housing = [v for g in data["housing"].values() for v in g["variables"]]
    assert sorted(housing) == sorted(AHC_SUBTRACTS)
    assert set(data["housing"]) == set(ukb.HOUSING_COLUMNS)
    assert set(data["extras"]) == set(
        ukb.OTHER_HOUSING_COLUMNS + ukb.COST_COLUMNS
    )


def test_component_flags_follow_amendment_a2(builder):
    groups = json.loads(GROUPS.read_text())["groups"]
    flags = {g["flag"] for g in groups.values()} - {None}
    assert flags == set(SPEC_FLAGS)
    assert groups["oth_add"]["flag"] is None
    assert groups["oth_sub"]["flag"] is None
    assert groups["tloss"]["flag"] == "include_self_employment_income"


def test_route_components_sends_unknown_names_to_catch_all(builder):
    groups = builder.load_component_groups()
    routed, unknown = builder.route_components(
        HBAI_ADDS + ["new_benefit"], HBAI_SUBTRACTS + ["new_levy"], groups
    )
    assert unknown == ["new_benefit", "new_levy"]
    assert "new_benefit" in routed["oth_add"]
    assert "new_levy" in routed["oth_sub"]
    assert routed["uc"] == ["universal_credit"]
    # A known name with the wrong sign also falls to the catch-all.
    routed, unknown = builder.route_components(["income_tax"], [], groups)
    assert unknown == ["income_tax"] and routed["oth_add"] == ["income_tax"]


def test_mapping_matches_installed_model_when_present():
    module = pytest.importorskip(
        "policyengine_uk.variables.household.income.hbai_household_net_income"
    )
    assert sorted(module.HBAI_HOUSEHOLD_NET_INCOME_ADDS) == sorted(HBAI_ADDS)
    assert sorted(module.HBAI_HOUSEHOLD_NET_INCOME_SUBTRACTS) == sorted(
        HBAI_SUBTRACTS
    )


# ----------------------------------------------------------------------
# Builder guards (no model needed)
# ----------------------------------------------------------------------


def test_builder_imports_without_the_model(builder):
    assert builder.POLICYENGINE_PIN == "policyengine[uk]==6.28.0"
    text = (ROOT / "scripts/uk/requirements-policyengine-uk.txt").read_text()
    assert text.split() == ["policyengine[uk]==6.28.0"]


def test_builder_refuses_web_public_without_approval(builder):
    public = ROOT / "web/public/data/uk"
    for path in (
        public,
        public / "real",
        ROOT / "web/public",
        ROOT / "web/public/data/uk/local/../",
        ukb.LOCAL_DEMO_DIR / ".." / "x",
        ROOT,
        ROOT / "paper",
        ROOT / "tests/fixtures/uk/new",
    ):
        with pytest.raises(PermissionError):
            builder.check_output_dir(path)
        with pytest.raises(PermissionError):
            builder.check_output_dir(path, local_demo=True)
    assert builder.check_output_dir(public, approval=True) == public.resolve()
    with pytest.raises(PermissionError):
        builder.check_output_dir(ROOT / "paper", approval=True)


def test_builder_guard_ignores_how_the_path_is_spelled(builder, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(ROOT / "web", target_is_directory=True)
    with pytest.raises(PermissionError):
        builder.check_output_dir(link / "public")
    shouted = Path(str(ROOT).upper())
    if not shouted.exists():
        pytest.skip("this disk tells upper from lower case")
    with pytest.raises(PermissionError):
        builder.check_output_dir(shouted / "web" / "public")


def test_builder_allows_local_demo_and_cache(builder, tmp_path):
    local = ukb.LOCAL_DEMO_DIR
    with pytest.raises(PermissionError):
        builder.check_output_dir(local)
    assert builder.check_output_dir(local, local_demo=True) == local.resolve()
    assert builder.check_output_dir(tmp_path) == tmp_path.resolve()


def test_builder_main_refuses_before_any_model_run(builder, monkeypatch):
    def no_model():
        raise AssertionError("model started before the path check")

    monkeypatch.setattr(builder, "managed_simulation", no_model)
    with pytest.raises(PermissionError):
        builder.main(["--out", str(ROOT / "web/public/data/uk")])


def test_composition_codes():
    codes = ukb.CODES
    out = _load_script("build_uk_bundles").composition_codes(
        n_adult=[1, 2, 1, 2, 2, 1, 2],
        n_pen=[0, 0, 0, 2, 1, 1, 0],
        n_u14=[0, 0, 1, 0, 0, 0, 3],
        n_14p=[0, 0, 1, 0, 0, 0, 2],
        n_working_age=[1, 2, 1, 0, 1, 0, 2],
        n_working=[1, 1, 0, 0, 0, 0, 2],
        n_units=[1, 1, 1, 1, 1, 1, 2],
    )
    mis = [codes["mis_type"][i] if i >= 0 else None for i in out["mis_type"]]
    assert mis == [
        "SINGLE_WORKING_AGE",
        "COUPLE_WORKING_AGE",
        "LONE_PARENT_2",
        "COUPLE_PENSIONER",
        None,
        "SINGLE_PENSIONER",
        None,
    ]
    work = [codes["work"][i] for i in out["work"]]
    assert work == [
        "ALL_ADULTS_WORKING",
        "SOME_WORKING",
        "WORKLESS",
        "PENSIONER_HOUSEHOLD",
        "WORKLESS",
        "PENSIONER_HOUSEHOLD",
        "ALL_ADULTS_WORKING",
    ]
    famtype = [codes["famtype"][i] for i in out["famtype"]]
    assert famtype[:4] == [
        "SINGLE",
        "COUPLE_NO_CHILDREN",
        "LONE_PARENT",
        "COUPLE_NO_CHILDREN",
    ]
    assert famtype[-1] == "MULTI_UNIT"


# ----------------------------------------------------------------------
# Committed build record
# ----------------------------------------------------------------------


def test_build_record_holds_pins_and_pass_fail_only():
    if not BUILD_RECORD.exists():
        pytest.skip("policyengine_uk_build.json not written yet")
    record = json.loads(BUILD_RECORD.read_text())
    assert record["policyengine_requirement"] == "policyengine[uk]==6.28.0"
    assert record["aggregates_withheld"] is True
    assert record["data_derived_values_withheld"] is True
    assert record["dataset"]["sha256"]
    assert set(record["compatibility_gate"]) == {
        "year",
        "fiscal_year_label",
        "passed",
    }
    assert isinstance(record["compatibility_gate"]["passed"], bool)
    if "tier1_audit" in record:
        assert set(record["tier1_audit"]) == {"years", "passed"}
        assert isinstance(record["tier1_audit"]["passed"], bool)
    for key in ("audits", "bundles", "policyengine_crosscheck"):
        assert key not in record


def test_committed_record_is_derived_from_the_local_one(builder):
    local = {
        "policyengine": "6.28.0",
        "policyengine_requirement": "policyengine[uk]==6.28.0",
        "bundle_id": "uk-6.28.0",
        "built_on": "2026-12-13",
        "dataset": {"release": "r", "sha256": "abc", "n_rows": 12345},
        "weight_scale": 100,
        "compatibility_gate": {
            "year": 2024,
            "passed": True,
            "seconds": 3.2,
            "aggregates": {"a": {"relative_gap": 0.01}},
        },
        "audits": {
            "2024": {
                "float": {
                    "identity_bhc_mismatches": 0,
                    "reset_mismatches": 0,
                    "ahc_mismatches": 0,
                    "child_count_mismatches": 0,
                    "adult_type_mismatches": 0,
                    "adult_child_type_sum_mismatches": 0,
                    "equivalisation_mismatches": {"bhc": 0},
                    "absolute_flag_mismatches_float": {},
                    "relative_flag_mismatches_float": {},
                    "person_weight_total_relative_gap": 1e-9,
                    "median_engine_vs_model_relative_gap": {"bhc": 1e-7},
                },
                "integer": {"ok": True, "n_households": 12345},
            }
        },
        "bundles": {"units_uk_2024.json.gz": "deadbeef"},
        "policyengine_crosscheck": {"2024": {"x": {"abs_diff": 1e-9}}},
    }
    record = builder.committed_record(local)
    text = json.dumps(record)
    assert "12345" not in text and "deadbeef" not in text
    assert "relative_gap" not in text and "abs_diff" not in text
    assert record["compatibility_gate"] == {
        "year": 2024,
        "fiscal_year_label": None,
        "passed": True,
    }
    assert record["tier1_audit"] == {"years": [2024], "passed": True}
    assert record["dataset"] == {"release": "r", "sha256": "abc"}
    # The cross-check and the median check count towards the pass.
    checks = local["policyengine_crosscheck"]
    gaps = local["audits"]["2024"]["float"]

    def passed():
        return builder.committed_record(local)["tier1_audit"]["passed"]

    for bad in (None, {"error": "x"}, {}, {"2024": {"x": {"abs_diff": 0.01}}}):
        local["policyengine_crosscheck"] = bad
        assert passed() is False, bad
    local["policyengine_crosscheck"] = checks
    for bad in ({"bhc": 0.02}, {"bhc": None}, {"bhc": float("nan")}):
        gaps["median_engine_vs_model_relative_gap"] = bad
        assert passed() is False, bad


def test_no_bundle_is_written_until_every_check_passes(
    builder, monkeypatch, tmp_path, fixture
):
    class Sim:
        policyengine_bundle: dict = {}

    result = {"bundle": fixture, "audit": {"float": {}}, "scalars": {}}
    checks: dict = {}
    monkeypatch.setattr(builder, "managed_simulation", Sim)
    monkeypatch.setattr(builder, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(builder, "BUILD_RECORD", tmp_path / "record.json")
    monkeypatch.setattr(builder, "run_gate", lambda *a, **k: {"passed": True})
    monkeypatch.setattr(builder, "extract_year", lambda *a, **k: result)
    monkeypatch.setattr(
        builder, "crosscheck_with_policyengine", lambda *a: checks
    )
    monkeypatch.setenv("HUGGING_FACE_TOKEN", "unused")
    out = tmp_path / "out"
    args = ["--years", "2024", "--out", str(out)]
    assert builder.main(args) == 3
    assert not list(tmp_path.rglob("*.json.gz"))
    checks["2024"] = {"in_poverty_bhc": {"abs_diff": 0.0}}
    assert builder.main(args) == 0
    assert (out / "units_uk_2024.json.gz").is_file()


def test_source_households_come_from_the_dataset(builder):
    from types import SimpleNamespace

    import pandas as pd

    table = pd.DataFrame(
        {"household_id": [3, 1, 2], "source_household_id": [30, 10, 10]}
    )
    sim = SimpleNamespace(
        dataset=SimpleNamespace(
            get_year=lambda year: SimpleNamespace(household=table)
        ),
        calculate=lambda name, year: np.array([1, 2, 3]),
    )
    # In the model's household order, not the table's.
    assert builder.source_household_ids(sim, 2024).tolist() == [10, 10, 30]
    del table["source_household_id"]
    with pytest.raises(AssertionError, match="source_household_id"):
        builder.source_household_ids(sim, 2024)


def test_reported_variables_fall_in_the_schema_groups(builder):
    groups = builder.reported_by_group(builder.load_component_groups())
    assert set(groups) == set(ukb.REPORTED_GROUPS)
    assert groups["uc"] == ["universal_credit_reported"]
    assert groups["carer"] == ["carers_allowance_reported"]


def test_a_residual_beyond_rounding_fails_the_audit(fixture):
    bundle = json.loads(json.dumps(fixture))
    ref = bundle["fixture_ref"]
    assert ukb.verify_uk_bundle_identities(bundle, ref=ref).ok
    # Move a component's amount into the residual: the sum still holds.
    bundle["household"]["resid_bhc"][0] += 500
    bundle["household"]["oth_sub"][0] += 500
    audit = ukb.verify_uk_bundle_identities(bundle, ref=ref)
    assert any("rounding" in p for p in audit.problems)


def test_old_bundles_are_refused_with_the_reason(fixture):
    old = {**fixture, "schema": "povcalc-uk-units/1"}
    with pytest.raises(ValueError, match="rebuild the bundle"):
        ukb.validate_uk_bundle(old)


def test_no_real_unit_bundle_in_the_tree():
    """Every bundle-like file git tracks says it is synthetic, whatever its
    name or folder."""
    import subprocess

    done = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True
    )
    if done.returncode:
        pytest.skip("not a git checkout")
    found = 0
    for name in filter(None, done.stdout.split("\0")):
        path = ROOT / name
        if not name.endswith((".json", ".json.gz", ".gz")):
            continue
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        if b"povcalc-uk-units" not in raw and b'"benefit_unit"' not in raw:
            continue
        data = json.loads(raw)
        if not isinstance(data, dict) or "household" not in data:
            continue
        found += 1
        assert data.get("synthetic") is True, name
    assert found >= 4
