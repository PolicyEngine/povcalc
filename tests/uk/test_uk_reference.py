"""Offline checks for the UK reference data (piece 2).

Runs with no policyengine-uk and no network. The rebuild of
pe_uk_parameters.json skips when the model is not installed.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "povcalc" / "uk" / "data"
SOURCES_DIR = ROOT / "data" / "uk_benchmark_sources"
TRANSCRIBER = SOURCES_DIR / "build_uk_reference_data.py"
PE_BUILDER = ROOT / "scripts" / "uk" / "build_pe_uk_parameters.py"
PENNY = 0.005 + 1e-9
STATUSES = {"sourced", "povcalc_choice", "pending_verification", "pending"}
CONTRACT_KEYS = {
    "pe_parameters",
    "methods",
    "equivalence_scales",
    "medians_and_lines",
    "inflation_indices",
    "benchmarks",
    "statutory_targets",
    "smc",
    "mis",
    "destitution",
    "fuel_poverty",
    "deprivation_and_persistence",
    "component_groups",
    "budgets",
}
RECORD_FILES = (
    "hbai_benchmarks.json",
    "smc_benchmarks.json",
    "fuel_poverty_benchmarks.json",
    "deprivation_and_persistence_benchmarks.json",
)


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _json(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def transcriber():
    return _load_module(TRANSCRIBER, "uk_reference_transcriber")


@pytest.fixture(scope="module")
def ref():
    from povcalc.uk.reference import load_uk_reference

    return load_uk_reference()


# --------------------------------------------------------------------------
# Sources and pins
# --------------------------------------------------------------------------


def _check_pins(transcriber, source_dir: Path) -> list[str]:
    """Assert every pinned file in source_dir matches its SHA-256 and
    return the not-redistributed files that are absent (and so unchecked).
    Any other missing file fails."""
    absent = []
    for key, entry in transcriber.SOURCES.items():
        path = source_dir / entry["file"]
        if not path.exists() and key in transcriber.NOT_REDISTRIBUTED:
            absent.append(entry["file"])
            continue
        assert path.exists(), f"{key}: {entry['file']} missing"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == entry["sha256"], key
    return absent


def _check_rebuild(transcriber) -> list[str]:
    """Assert every output that can be rebuilt here matches the committed
    file and return the outputs skipped for want of a not-committed
    source."""
    skipped = transcriber.skipped_outputs()
    for name, data in transcriber.outputs(skipped).items():
        assert (transcriber.DATA / name).read_bytes() == (
            transcriber.render(data)
        ), f"{name} is stale: run python -I {TRANSCRIBER.relative_to(ROOT)}"
    return sorted(skipped)


def _skip_reason(what: list[str]) -> str:
    return (
        "not committed (UK Data Service terms, or legislation XML that trips "
        "secret scanning), so not checked here: "
        + ", ".join(what)
        + "; see data/uk_benchmark_sources/README.md to download"
    )


def test_pinned_files_match_their_sha256(transcriber):
    absent = _check_pins(transcriber, SOURCES_DIR)
    if absent:
        pytest.skip(_skip_reason(absent))


def test_readme_lists_every_pinned_file(transcriber):
    readme = (SOURCES_DIR / "README.md").read_text(encoding="utf-8")
    for entry in transcriber.SOURCES.values():
        assert entry["file"] in readme, entry["file"]
        assert entry["sha256"] in readme, entry["file"]


def test_transcribed_files_match_a_rebuild(transcriber):
    skipped = _check_rebuild(transcriber)
    if skipped:
        pytest.skip(_skip_reason(skipped))


@pytest.fixture()
def without_uncommitted(transcriber, tmp_path, monkeypatch):
    """The transcriber pointed at a copy of the sources without the
    not-committed files, and at a copy of the data folder it may write to."""
    sources = tmp_path / "sources"
    for key, entry in transcriber.SOURCES.items():
        if key in transcriber.NOT_REDISTRIBUTED:
            continue
        target = sources / entry["file"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(SOURCES_DIR / entry["file"])
    data = tmp_path / "data"
    data.mkdir()
    for path in DATA.glob("*.json"):
        (data / path.name).write_bytes(path.read_bytes())
    monkeypatch.setattr(transcriber, "HERE", sources)
    monkeypatch.setattr(transcriber, "DATA", data)
    return transcriber, sources, data


UNCOMMITTED_OUTPUTS = [
    "hbai_medians_and_lines.json",
    "inflation_indices.json",
    "statutory_targets.json",
]


def test_absent_uncommitted_sources_skip_only_their_outputs(
    without_uncommitted, capsys
):
    transcriber, sources, data = without_uncommitted
    assert sorted(_check_pins(transcriber, sources)) == sorted(
        transcriber.SOURCES[k]["file"] for k in transcriber.NOT_REDISTRIBUTED
    )
    assert _check_rebuild(transcriber) == UNCOMMITTED_OUTPUTS
    assert sorted(transcriber.outputs(transcriber.skipped_outputs())) == [
        "deprivation_and_persistence_benchmarks.json",
        "hbai_benchmarks.json",
    ]
    assert transcriber.main(["--check"]) == 0
    err = capsys.readouterr().err
    for name in UNCOMMITTED_OUTPUTS:
        assert f"{name} skipped" in err
    # A rebuild leaves the dependent outputs alone but rewrites the rest.
    for name in UNCOMMITTED_OUTPUTS:
        (data / name).write_text("sentinel", encoding="utf-8")
    (data / "hbai_benchmarks.json").write_text("stale", encoding="utf-8")
    assert transcriber.main([]) == 0
    assert "left unchanged" in capsys.readouterr().err
    for name in UNCOMMITTED_OUTPUTS:
        assert (data / name).read_text(encoding="utf-8") == "sentinel"
    assert (data / "hbai_benchmarks.json").read_bytes() == (
        DATA / "hbai_benchmarks.json"
    ).read_bytes()


@pytest.mark.parametrize("key", ["hbai_summary", "cpa2010_enacted"])
def test_absent_other_source_still_fails(without_uncommitted, key):
    transcriber, sources, _ = without_uncommitted
    (sources / transcriber.SOURCES[key]["file"]).unlink()
    with pytest.raises(AssertionError, match=key):
        _check_pins(transcriber, sources)
    with pytest.raises(FileNotFoundError):
        transcriber.main(["--check"])


def test_every_record_has_a_source():
    for name in RECORD_FILES:
        for rec in _json(name)["records"]:
            assert rec.get("source_title"), (name, rec.get("id"))
            assert rec.get("source_url"), (name, rec.get("id"))
            assert rec.get("sha256") or rec.get("source_sha256"), (
                name,
                rec.get("id"),
            )
            assert isinstance(rec["value"], (int, float)), rec["id"]


def test_record_ids_are_unique():
    for name in RECORD_FILES:
        ids = [r["id"] for r in _json(name)["records"]]
        assert len(ids) == len(set(ids)), name


def test_every_method_has_a_source_and_status():
    for key, entry in _json("methods.json")["methods"].items():
        assert entry.get("value") is not None, key
        assert entry.get("source") and entry.get("source_url"), key
        assert entry.get("status") in STATUSES, key


def test_budgets_and_scales_have_sources():
    for name, key in (
        ("mis_budgets.json", "budgets"),
        ("destitution_thresholds.json", "thresholds"),
    ):
        for table in _json(name)[key].values():
            for label, entry in table.items():
                assert entry.get("source_title"), (name, label)
                assert entry.get("source_url"), (name, label)
    for name, scale in _json("equivalence_scales.json")["scales"].items():
        assert scale.get("source") and scale.get("source_url"), name


def test_index_and_median_sources():
    for name, entry in _json("inflation_indices.json")["indices"].items():
        assert entry["source"]["source_url"], name
        assert entry["source"]["sha256"], name
    lines = _json("hbai_medians_and_lines.json")
    for variant, series in lines["published_median_week"].items():
        sources = lines["published_median_week_sources"][variant]
        assert set(series) == set(sources)
        for year, rec in sources.items():
            assert rec["value"] == series[year]
            assert rec["sha256"] and rec["source_url"]


# --------------------------------------------------------------------------
# Internal consistency
# --------------------------------------------------------------------------


def _method(name):
    return _json("methods.json")["methods"][name]["value"]


def test_60pct_line_equals_headline_share_times_median():
    lines = _json("hbai_medians_and_lines.json")
    share = _method("headline_median_share")
    latest = str(lines["anchor_year"]["fye2025"])
    table = lines["line_60pct_couple_no_children_week_2024_25_prices"]
    for variant in ("bhc", "ahc"):
        median = lines["published_median_week"][variant][latest]
        line = table[variant][latest]["value"]
        assert math.isclose(line, share * median, rel_tol=1e-9)


def test_fye2025_absolute_line_equals_parameter():
    lines = _json("hbai_medians_and_lines.json")
    pe = _json("pe_uk_parameters.json")["values"]
    share = _method("headline_median_share")
    anchor = str(lines["anchor_year"]["fye2025"])
    for variant in ("bhc", "ahc"):
        median = lines["published_median_week"][variant][anchor]
        param = pe[f"household.poverty.absolute_poverty_threshold_{variant}"]
        assert abs(share * median - param[anchor]) < PENNY


@pytest.mark.parametrize("anchor", ["fye2025", "fye2011"])
def test_deflator_carried_lines_reproduce_parameters(anchor):
    """FYE 2025 line carried back by HBAI's deflators to FYE 2022-2024,
    and the FYE 2011 line carried forward to FYE 2025, equal the
    policyengine-uk parameter values to the penny."""
    lines = _json("hbai_medians_and_lines.json")
    deflator = _json("inflation_indices.json")["indices"]["hbai_deflator"]
    pe = _json("pe_uk_parameters.json")["values"]
    share = _method("headline_median_share")
    base = lines["anchor_year"][anchor]
    latest = lines["anchor_year"]["fye2025"]
    suffix = "" if anchor == "fye2025" else "_fye2011"
    years = (
        range(lines["anchor_year"]["fye2025"] - 3, latest + 1)
        if anchor == "fye2025"
        else range(base, latest + 1)
    )
    for variant in ("bhc", "ahc"):
        median = lines["published_median_week"][variant][str(base)]
        index = deflator[variant]
        param = pe[
            f"household.poverty.absolute_poverty_threshold{suffix}_{variant}"
        ]
        for year in years:
            carried = share * median * index[str(year)] / index[str(base)]
            assert abs(carried - param[str(year)]) < PENNY, (variant, year)


def test_absolute_line_table_matches_parameters():
    lines = _json("hbai_medians_and_lines.json")["absolute_line_week"]
    pe = _json("pe_uk_parameters.json")["values"]
    for variant in ("bhc", "ahc"):
        p11 = pe[
            f"household.poverty.absolute_poverty_threshold_fye2011_{variant}"
        ]
        assert lines["fye2011"][variant] == p11
        p25 = pe[f"household.poverty.absolute_poverty_threshold_{variant}"]
        for year, value in lines["fye2025"][variant].items():
            assert p25[year] == value


def test_indices_cover_fye2011_to_last_bundle_year():
    from povcalc.uk.spec import UK_BUNDLE_YEARS

    indices = _json("inflation_indices.json")["indices"]
    anchor = _json("hbai_medians_and_lines.json")["anchor_year"]["fye2011"]
    for name, entry in indices.items():
        for variant in ("bhc", "ahc"):
            years = {int(y) for y in entry[variant]}
            needed = set(range(anchor, max(UK_BUNDLE_YEARS) + 1))
            assert needed <= years, (name, variant, needed - years)
        assert entry["projection_from"] <= max(UK_BUNDLE_YEARS) + 1


def test_weeks_per_year_matches_the_model_constant():
    pe = _json("pe_uk_parameters.json")
    assert (
        _method("weeks_per_year") == pe["constants"]["weeks_in_year"]["value"]
    )


def test_statutory_shares_agree_with_methods():
    targets = _json("statutory_targets.json")
    share = _method("headline_median_share")
    broad = _method("broad_median_share_70")
    for act in ("cpa2010", "scotland2017"):
        assert targets[act]["relative"]["line_median_share"] == share
        combined = targets[act]["combined_low_income_and_material_deprivation"]
        assert combined["line_median_share"] == broad
    # Regulations set the persistent-poverty target the Act left open.
    persistent = targets["cpa2010"]["persistent"]
    assert persistent["target_share"] == 0.07
    assert "2014/3232" in persistent["target_source"]["source_title"]
    assert targets["cpa2010"]["housing_costs"]["value"] == "bhc"
    assert targets["scotland2017"]["housing_costs"]["value"] == "ahc"
    assert targets["scotland2017"]["housing_costs"]["median_geography"] == "uk"
    final = targets["scotland2017"]["targets"]["final"]
    interim = targets["scotland2017"]["targets"]["interim"]
    assert interim["year"] < final["year"]
    assert interim["relative"] > final["relative"]


def test_benchmarks_have_headline_comparators():
    recs = _json("hbai_benchmarks.json")["records"]
    latest = _json("hbai_medians_and_lines.json")["anchor_year"]["fye2025"]
    for preset in (
        "hbai_relative_bhc",
        "hbai_relative_ahc",
        "hbai_absolute_bhc",
        "hbai_absolute_ahc",
    ):
        for group in ("all", "children", "working_age", "pensioners"):
            found = [
                r
                for r in recs
                if r["preset"] == preset
                and r["group"] == group
                and r["year"] == latest
                and r["unit"] == "percent"
                and "breakdown" not in r
            ]
            assert len(found) == 1, (preset, group)
    # The FYE 2011 anchor applies only to years before FYE 2022.
    anchor_from = min(
        r["year"] for r in recs if r["preset"] == "hbai_absolute_bhc"
    )
    assert all(
        r["year"] < anchor_from
        for r in recs
        if r["preset"] == "hbai_absolute_fye2011_bhc"
    )


# --------------------------------------------------------------------------
# load_uk_reference and helpers
# --------------------------------------------------------------------------


def test_reference_contract_keys_and_serialisable(ref):
    assert CONTRACT_KEYS <= set(ref)
    json.dumps(ref, allow_nan=False)


def test_reference_methods_hold_every_preset_key(ref):
    from povcalc.uk.spec import PRESET_METHOD_KEYS

    for key in PRESET_METHOD_KEYS.values():
        assert ref["methods"][key]["value"] is not None, key
    for key in ("weeks_per_year", "median_convention", "weight_scale"):
        assert key in ref["methods"]


def test_reference_scales_match_parameters(ref):
    pe = ref["pe_parameters"]["values"]
    scales = ref["equivalence_scales"]
    for variant in ("bhc", "ahc"):
        weights = scales["modified_oecd"][variant]
        base = f"household.demographic.equiv.{variant}."
        assert weights["first_adult"] == pe[base + "first_adult"]["2024"]
        assert weights["other_adult"] == pe[base + "second_adult"]["2024"]
        assert weights["child_14_plus"] == pe[base + "child_over_14"]["2024"]
        assert weights["child_under_14"] == pe[base + "child_under_14"]["2024"]
    assert scales["smc"]["any"] == scales["modified_oecd"]["ahc"]
    assert scales["square_root"]["form"] == "power"
    for name in ("oecd_original", "square_root", "per_capita"):
        assert "any" in scales[name]


def test_reference_budgets_cover_bundle_years(ref):
    from povcalc.uk.spec import UK_BUNDLE_YEARS

    for standard in ("mis", "destitution"):
        for year in UK_BUNDLE_YEARS:
            table = ref["budgets"][standard][str(year)]
            assert table, (standard, year)
            for entry in table.values():
                assert entry["value"] > 0


def test_reference_is_a_fresh_copy():
    from povcalc.uk.reference import load_uk_reference

    # Mutate a private copy: the module-scoped ``ref`` fixture is shared
    # with the tests below.
    copy = load_uk_reference()
    copy["methods"]["headline_median_share"]["value"] = None
    assert load_uk_reference()["methods"]["headline_median_share"]["value"]


def test_helpers():
    from povcalc.uk import reference as r

    lines = _json("hbai_medians_and_lines.json")
    year = lines["anchor_year"]["fye2025"]
    assert (
        r.published_median(year, "hbai")
        == (lines["published_median_week"]["ahc"][str(year)])
    )
    assert math.isclose(
        r.published_line("contemporary", year),
        _method("headline_median_share")
        * lines["published_median_week"]["bhc"][str(year)],
    )
    assert (
        r.published_line("fye2025", year, "hbai")
        == (lines["absolute_line_week"]["fye2025"]["ahc"][str(year)])
    )
    deflator = _json("inflation_indices.json")["indices"]["hbai_deflator"]
    assert math.isclose(
        r.uk_inflation_factor("hbai_deflator", year - 1, year, "none"),
        deflator["bhc"][str(year)] / deflator["bhc"][str(year - 1)],
    )
    w = r.equivalence_weights("modified_oecd", "hbai")
    assert w["form"] == "additive"
    with pytest.raises(ValueError):
        r.uk_inflation_factor("no_such_index", year, year)
    with pytest.raises(ValueError):
        r.published_median(1900)
    with pytest.raises(ValueError):
        r.published_line("bundle_year", year)


def test_engine_runs_every_preset_on_the_fixture(ref):
    engine = pytest.importorskip("povcalc.uk.engine")
    spec = pytest.importorskip("povcalc.uk.spec")
    fixture = ROOT / "tests" / "fixtures" / "uk" / "units_uk_fixture.json"
    if not fixture.exists():
        pytest.skip("fixture bundle not present")
    bundle = json.loads(fixture.read_text(encoding="utf-8"))
    for name, measure in spec.build_uk_presets(ref["methods"]).items():
        result = engine.evaluate_uk_measure(bundle, measure, ref=ref)
        assert 0 <= result["all_pct"] <= 100, name


# --------------------------------------------------------------------------
# Generated PolicyEngine UK parameters (needs the model)
# --------------------------------------------------------------------------


def test_pe_uk_parameters_provenance():
    pe = _json("pe_uk_parameters.json")
    assert pe["generated_by"] == "scripts/uk/build_pe_uk_parameters.py"
    assert pe["policyengine_uk"] and pe["policyengine"]


def test_pe_uk_parameters_match_a_rebuild():
    pytest.importorskip("policyengine_uk")
    builder = _load_module(PE_BUILDER, "build_pe_uk_parameters")
    contents = builder.render(builder.build(builder.parameter_values()))
    assert (DATA / "pe_uk_parameters.json").read_bytes() == contents
