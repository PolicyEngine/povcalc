"""The 2009-2017 rates and comparability notes that summary.json publishes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from povcalc import PRESETS, REFERENCE_YEARS
from povcalc.historical import HISTORICAL_RELEASES, HISTORICAL_YEARS
from povcalc.reference import (
    FIRST_CE_CHOICE_YEAR,
    census_geoadj_housing_shares,
    load_ce_components,
    load_spm_base_thresholds,
    load_trend_comparability,
)
from scripts import build_all_artifacts as build

REPO = Path(__file__).resolve().parents[1]
RECEIPT_PATH = REPO / "povcalc/data/historical_receipt_2009_2017.json"
RECEIPT = json.loads(RECEIPT_PATH.read_text(encoding="utf-8"))
SUMMARY = json.loads(
    (REPO / "web/public/data/summary.json").read_text(encoding="utf-8")
)
BLOCK = SUMMARY["historical_series"]
NOTES = load_trend_comparability()
MEASURES = NOTES["measures"]
BREAKS = {item["id"]: item for item in NOTES["breaks"]}
YEAR_NOTES = {item["id"]: item for item in NOTES["year_notes"]}
RECEIPT_KEYS = {
    "opm": "opm",
    "spm": "spm",
    "spm_taxsim": "spm_taxsim",
    "spm_anchored_2019_cpi_u": "spm_anchored_2019_cpi_u",
}
SPM_LINES = ["spm", "spm_taxsim", "spm_anchored_2019_cpi_u"]
SPAN = [*HISTORICAL_YEARS, *REFERENCE_YEARS]


def later_rate(measure: str, year: int) -> float:
    section, key = MEASURES[measure]["continues"]
    return SUMMARY[section][str(year)][key]["all_pct"]


def line_runs(measure: str) -> list[tuple[int, int]]:
    """Return the first and last year of each unbroken stretch of a line."""
    starts = [SPAN[0]] + [
        item["to_year"]
        for item in NOTES["breaks"]
        if item["line_break"] and measure in item["measures"]
    ]
    return list(zip(starts, [*(year - 1 for year in starts[1:]), SPAN[-1]]))


def test_summary_rates_equal_the_receipt():
    assert list(BLOCK["measures"]) == list(RECEIPT_KEYS)
    assert list(BLOCK["series"]) == [str(year) for year in HISTORICAL_YEARS]
    for year, rates in BLOCK["series"].items():
        assert list(rates) == list(RECEIPT_KEYS)
        for measure, key in RECEIPT_KEYS.items():
            source = RECEIPT["series"][year][key]
            assert rates[measure] == {
                "all_pct": source["all_pct"],
                "child_pct": source["child_pct"],
                "working_age_pct": source["working_age_pct"],
                "older_adult_pct": source["senior_pct"],
                "poor_thousands": source["poor_thousands"],
            }


def test_summary_carries_the_receipts_own_versions():
    digest = hashlib.sha256(RECEIPT_PATH.read_bytes()).hexdigest()
    assert BLOCK["receipt_sha256"] == digest
    assert BLOCK["versions"] == RECEIPT["versions"]
    assert BLOCK["generated_on"] == RECEIPT["generated_on"]
    assert BLOCK["reference_years"] == list(HISTORICAL_YEARS)
    # A changed receipt or note must reach the site through the script.
    assert BLOCK == build.historical_series()


def test_historical_series_leaves_every_2018_2025_value_alone():
    others = {k: v for k, v in SUMMARY.items() if k != "historical_series"}
    receipt = json.loads(build.RECEIPT_OUT.read_text(encoding="utf-8"))
    assert others == receipt
    assert SUMMARY["reference_years"] == list(REFERENCE_YEARS)
    assert not set(SUMMARY["presets"]) & set(BLOCK["series"])


def test_continued_measures_keep_one_definition_across_2018():
    for measure in MEASURES:
        rates = [later_rate(measure, year) for year in REFERENCE_YEARS]
        assert all(0 < rate < 30 for rate in rates)
        gap = rates[0] - BLOCK["series"]["2017"][measure]["all_pct"]
        assert abs(gap) < 2, measure


def test_the_files_official_flag_stays_off_the_site():
    # Its definition changes in 2014, and the Explorer's OPM+ preset, which
    # adds noncash benefits to income, is a different measure.
    assert list(MEASURES) == list(RECEIPT_KEYS)
    assert not {"opm_plus", "official_plus"} & set(MEASURES)
    keys = {info["receipt_key"] for info in MEASURES.values()}
    assert "official_plus_file_flag" not in keys
    assert PRESETS["opm_plus"].include_snap


def test_lines_break_where_census_says_the_series_do():
    # SPM technical documentation, section 3.1: the SPM series breaks at 2013,
    # 2017 and 2019. P60-283 Table A-3 prints the official 2013 and 2017 twice.
    first = [(2009, 2013), (2014, 2017)]
    assert line_runs("opm") == [*first, (2018, 2025)]
    for measure in SPM_LINES:
        assert line_runs(measure) == [*first, (2018, 2019), (2020, 2025)]


def test_every_break_gives_the_rate_census_published_both_ways():
    for item in BREAKS.values():
        if not item["line_break"]:
            continue
        both = {effect["measure"] for effect in item["published_effects"]}
        assert both == {"opm", "spm"} & set(item["measures"])


def test_only_the_official_rate_changes_population_counts_in_2010():
    # P60-283: Table A-3 note 6 puts the official series on 2010 Census
    # counts from 2010, and Table B-2 note 8 puts the SPM on them from 2009.
    assert [
        (item["from_year"], item["measures"], item["line_break"])
        for item in BREAKS.values()
        if item["kind"] == "population_controls"
    ] == [(2009, ["opm"], False), (2020, ["opm", *SPM_LINES], False)]
    # The 2020 rates here keep the file's weights, so they differ from
    # Census's reweighted 11.5% and 9.2% (Table A-3 note 2, Table B-2 note 3).
    note = BREAKS["population_controls_2021"]["note"]
    shown = [round(later_rate(key, 2020), 1) for key in ("opm", "spm")]
    assert "11.5% for the official rate and 9.2% for the SPM" in note
    assert "come to {}% and {}%".format(*shown) in note


def test_custom_measures_break_where_their_own_method_changes():
    custom = NOTES["custom_measures"]
    assert custom["first_year"] == REFERENCE_YEARS[0]
    components, spm = custom["breaks"]
    # BLS's component thresholds use its earlier method in 2018 only.
    assert (components["from_year"], components["to_year"]) == (2018, 2019)
    assert (
        components["applies_when"]
        == "yearly_threshold_from_spending_components"
    )
    assert "earlier 30th-36th percentile" in load_ce_components()["note_2018"]
    published = BREAKS[spm["id"]]
    assert spm["from_year"] == published["from_year"]
    assert spm["to_year"] == published["to_year"]
    # The guideline presets count the same cash income as the official one.
    exempt = "cash_income_against_official_or_guideline_thresholds"
    assert spm["applies_unless"] == exempt
    guidelines = [
        spec
        for spec in PRESETS.values()
        if spec.threshold_structure == "administrative_guideline"
    ]
    assert len(guidelines) == 4
    flags = [name for name in vars(guidelines[0]) if name[:8] == "include_"]
    for spec in guidelines:
        for name in flags:
            assert getattr(spec, name) == getattr(PRESETS["opm"], name)


def test_anchored_line_says_the_rent_adjustment_changes_too():
    # The anchored threshold keeps each year's own SPM_GEOADJ.
    shares = [census_geoadj_housing_shares(year) for year in (2019, 2020)]
    assert all(shares[0][key] > shares[1][key] for key in shares[0])
    note = BREAKS["spm_method_2020"]["measure_notes"][SPM_LINES[-1]]
    assert "local rent adjustment" in note


def test_taxsim_note_lists_the_limits_of_the_series():
    note = MEASURES["spm_taxsim"]["note"]
    for limit in (
        "don't identify tax units",
        "no child in our unit",
        "also a dependent",
        "retirement accounts",
        "capital gains",
        "state income tax",
        "Making Work Pay",
    ):
        assert limit in note
    # Nothing checks the rebuilt units, and no script here sizes the limits.
    for claim in ("verified", "exact", "%"):
        assert claim not in note


def test_spm_method_break_is_where_the_published_thresholds_change():
    method = BREAKS["spm_method_2020"]
    assert method["measures"] == SPM_LINES
    assert method["to_year"] == FIRST_CE_CHOICE_YEAR
    # Census SEHSD-WP2026-17, Table 1, original 2011 methodology: the Explorer's
    # 2019 thresholds are these, not BLS's corrected 2019 thresholds.
    original_2019 = {1: 29234, 2: 24980, 3: 28881}
    assert load_spm_base_thresholds()[2019] == original_2019
    corrected = load_ce_components()["years"]["2019"][
        "published_bls_thresholds_082"
    ]
    assert [round(value) for value in corrected.values()] == [
        29076,
        24515,
        28913,
    ]


def test_breaks_and_notes_are_complete():
    sources = NOTES["sources"]
    items = [*NOTES["breaks"], *NOTES["year_notes"]]
    assert len({item["id"] for item in items}) == len(items)
    cited = set()
    for item in items:
        assert item["note"].endswith(".")
        assert item["measures"]
        assert set(item["measures"]) <= set(MEASURES)
        effects = item.get("published_effects", [])
        cited |= {*item["sources"], *(e["source"] for e in effects)}
        assert set(item.get("measure_notes", {})) <= set(item["measures"])
        for effect in effects:
            assert effect["measure"] in item["measures"]
    assert cited == set(sources)
    assert all(
        source["url"].startswith("https://") for source in sources.values()
    )
    for item in NOTES["breaks"]:
        assert item["to_year"] == item["from_year"] + 1
        assert {item["from_year"], item["to_year"]} <= set(SPAN)
        assert isinstance(item["line_break"], bool)
    years = [item["from_year"] for item in NOTES["breaks"]]
    assert years == sorted(years)


def test_published_effects_start_from_the_rates_shown():
    # Census prints each old rate to a tenth of a point.
    for item in BREAKS.values():
        for effect in item.get("published_effects", []):
            year, measure = effect["year"], effect["measure"]
            shown = (
                BLOCK["series"][str(year)][measure]["all_pct"]
                if year in HISTORICAL_YEARS
                else later_rate(measure, year)
            )
            assert round(shown, 1) == effect["old_pct"], (year, measure)
            for printed in (effect["old_pct"], effect["new_pct"]):
                assert f"{printed}%" in item["note"] or year == 2024


def test_2013_note_matches_the_five_eighths_file():
    note = YEAR_NOTES["sample_2013"]
    assert note["year"] == 2013
    assert note["sample_share"] == [5, 8]
    assert "five-eighths" in note["note"]
    assert "_5x8_" in HISTORICAL_RELEASES[2013]["asec_file"]
    records = BLOCK["person_records"]
    assert records == {
        year: audit["n_persons"]
        for year, audit in RECEIPT["microdata_audits"].items()
    }
    assert min(records, key=records.get) == "2013"
    assert records["2013"] < 0.75 * records["2012"]


@pytest.fixture
def site(tmp_path, monkeypatch):
    """Point the script at small stand-ins for the receipt and summary."""
    payload = {"versions": {"povcalc": "test"}, "presets": {"2018": [0.1]}}
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(build, "RECEIPT_OUT", receipt)
    monkeypatch.setattr(build, "WEB_DATA_DIR", tmp_path)
    monkeypatch.setattr(build, "load_asec_microdata", pytest.fail)
    monkeypatch.setattr("sys.argv", ["build", "--historical-only"])
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(payload), encoding="utf-8")
    return payload, receipt, summary


def test_historical_only_adds_one_key_and_reads_no_microdata(site):
    payload, receipt, summary = site
    before = receipt.read_bytes()
    build.main()
    written = summary.read_text(encoding="utf-8")
    expected = json.dumps(payload, separators=(",", ":"))[:-1]
    assert written.startswith(expected + ',"historical_series":{')
    assert json.loads(written) == {**payload, "historical_series": BLOCK}
    assert receipt.read_bytes() == before
    # A second run finds the key already there and writes the same file.
    build.main()
    assert summary.read_text(encoding="utf-8") == written


def test_historical_only_stops_when_the_summary_is_stale(site):
    payload, _, summary = site
    stale = json.dumps({**payload, "presets": {"2018": [0.2]}})
    summary.write_text(stale, encoding="utf-8")
    with pytest.raises(ValueError, match="Receipt and summary differ"):
        build.main()
    assert summary.read_text(encoding="utf-8") == stale


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"all_years_core_zero": False}, "identity mismatches"),
        ({"reference_years": [2009]}, "covers other years"),
    ],
)
def test_bad_historical_receipt_stops_the_build(
    tmp_path, monkeypatch, change, message
):
    path = tmp_path / "historical.json"
    path.write_text(json.dumps({**RECEIPT, **change}), encoding="utf-8")
    monkeypatch.setattr(build, "HISTORICAL_IN", path)
    with pytest.raises(ValueError, match=message):
        build.historical_series()


def test_comparability_file_is_the_one_source():
    assert BLOCK["measures"] == MEASURES
    assert {"measures": MEASURES, **BLOCK["comparability"]} == NOTES
