"""The 2009-2017 rates and comparability notes that summary.json publishes."""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import math
import re
from pathlib import Path

import pandas as pd
import pytest
from test_historical import _run_build

from povcalc import (
    PRESETS,
    REFERENCE_YEARS,
    PovertyMeasure,
    evaluate_measure,
    load_inflation_indices,
    load_opm_threshold_matrices,
)
from povcalc.historical import (
    HISTORICAL_RELEASES,
    HISTORICAL_SPM_BASE_THRESHOLDS,
    HISTORICAL_YEARS,
)
from povcalc.reference import (
    FIRST_CE_CHOICE_YEAR,
    census_geoadj_housing_shares,
    load_ce_components,
    load_spm_base_thresholds,
    load_trend_comparability,
)
from scripts import build_all_artifacts as build
from scripts import build_historical_2009_2017 as build_hist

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


def test_continued_measures_stay_close_across_2018():
    for measure in MEASURES:
        rates = [later_rate(measure, year) for year in REFERENCE_YEARS]
        assert all(0 < rate < 30 for rate in rates)
        gap = rates[0] - BLOCK["series"]["2017"][measure]["all_pct"]
        assert abs(gap) < 2, measure


def test_no_measure_publishes_anothers_rates():
    # Anchored SPM starts from the 2019 thresholds, so it equals the ordinary
    # SPM in 2019 and in no other year.
    for year in SPAN:
        rates = {
            measure: (
                BLOCK["series"][str(year)][measure]["all_pct"]
                if year in HISTORICAL_YEARS
                else later_rate(measure, year)
            )
            for measure in MEASURES
        }
        anchored = rates["spm_anchored_2019_cpi_u"]
        assert (anchored == rates["spm"]) == (year == 2019), year
        assert len(set(rates.values())) == len(rates) - (year == 2019), year


# The spec behind each 2018-2025 series the four measures continue, as
# scripts/build_all_artifacts.py evaluates it.
LATER_SPECS = {
    **{("presets", key): spec for key, spec in PRESETS.items()},
    ("model_comparisons", "spm_taxsim"): PovertyMeasure.from_preset(
        "spm", tax_model="taxsim"
    ),
}


def made_up_families() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return one-person families and TAXSIM's taxes for them, for 2018.

    The frame has the columns both builds read. Every family has a local
    price factor other than 1 and a threshold that isn't in whole dollars,
    as in the 2009-2017 files. Each family's income sits within a dollar of
    one measure's threshold, on one side or the other.
    """
    year, geo, scale = 2018, 1.1234, 0.463
    bases = load_spm_base_thresholds()
    cpi_u = load_inflation_indices()["cpi_u"]["values"]
    official = load_opm_threshold_matrices()[year][(1, 0, False)]
    rows, taxsim = [], []

    def add(tenure, resources, census_tax=700, taxsim_tax=700, cash=None):
        # Food benefits fill the space between cash and SPM resources.
        cash = official if cash is None else cash
        rows.append(
            dict(
                SPM_TENMORTSTATUS=tenure,
                SPM_POVTHRESHOLD=bases[year][tenure] * scale * geo,
                rec_spm_totval=cash,
                SPM_FICA=census_tax,
                SPM_SNAPSUB=resources - cash + census_tax,
                SPM_RESOURCES=resources,
            )
        )
        taxsim.append(taxsim_tax)

    for tenure in (1, 2, 3):
        spm = bases[year][tenure] * scale * geo
        assert spm % 1
        price = cpi_u[str(year)] / cpi_u["2019"]
        unrounded = bases[2019][tenure] * scale * geo * price
        anchored = round(unrounded)
        assert abs(anchored - spm) > 10
        for line in (math.ceil(spm), anchored):
            add(tenure, line - 1)
            add(tenure, line)
        # Poor or not only because the anchored threshold is in whole dollars.
        add(tenure, (unrounded + anchored) / 2)
        # TAXSIM's higher or lower tax moves a family across the line.
        add(tenure, math.ceil(spm), taxsim_tax=702)
        add(tenure, math.ceil(spm) - 1, census_tax=702)
    for cash in (official - 1, official):
        add(3, 60000, cash=cash)

    people = pd.DataFrame(rows).assign(
        reference_year=year,
        SPM_EQUIVSCALE=scale,
        SPM_GEOADJ=geo,
        # Powers of two, so that the number of poor people says which they are.
        weight=lambda d: 1000.0 * 2.0 ** d.index.to_numpy(),
        PH_SEQ=lambda d: d.index + 1,
        P_SEQ=1,
        SPM_ID=lambda d: d.index + 1,
        opm_unit_id=lambda d: d.index + 1,
        SPM_POOR=lambda d: (d.SPM_RESOURCES < d.SPM_POVTHRESHOLD).astype(int),
        PERLIS=lambda d: (d.rec_spm_totval >= official) * 3 + 1,
        POV_UNIV=1,
        A_AGE=lambda d: [(10, 40, 70)[i % 3] for i in d.index],
        SPM_NUMPER=1,
        SPM_NUMADULTS=1,
        SPM_HAGE=40,
        rec_opm_nper=1,
        rec_opm_head_age=40,
        rec_spm_fica=lambda d: d.SPM_FICA,
        rec_opm_raw21_sum=lambda d: d.rec_spm_totval,
        **dict.fromkeys(
            """
            SPM_NUMKIDS SPM_FEDTAX SPM_FEDTAXBC SPM_EITC SPM_ACTC SPM_MWP
            SPM_STTAX SPM_MEDXPNS SPM_CAPWKCCXPNS SPM_CHILDSUPPD SPM_WICVAL
            SPM_SCHLUNCH SPM_CAPHOUSESUB SPM_ENGVAL SPM_BBSUBVAL FERP_VAL
            OPM_PLUS_POOR FTOTVAL FPOVCUT rec_opm_relu18_raw rec_spm_sttax
            spm_other_credits is_insured hipm_unit_hin hipm_unit_hib
            hipm_unit_prem hipm_unit_nonprem_moop opm_unit_hin opm_unit_hib
            opm_unit_prem opm_unit_nonprem_moop
            """.split()
            + [
                f"{unit}_{item}"
                for unit in ("spm", "opm")
                for item in """
                    ss ssi tanf ui wc csp_rec reported_snap reported_liheap
                    fedtax_bc eitc actc other_credits sttax fica moop
                    """.split()
            ],
            0.0,
        ),
    )
    people = people.assign(
        PTOTVAL=people.rec_spm_totval,
        SPM_TOTVAL=people.rec_spm_totval,
        spm_weight=people.weight,
        opm_weight=people.weight,
        spm_unit_weight=people.weight,
        GESTFIPS=6,
        SPM_CHILDCAREXPNS=0.0,
    )
    taxes = ["fedtax_bc", "eitc", "actc", "other_credits", "sttax"]
    overlay = people[["PH_SEQ", "P_SEQ"]].assign(
        **dict.fromkeys(taxes, 0.0), fica=[float(tax) for tax in taxsim]
    )
    return people, overlay


def test_continued_measures_keep_one_definition_across_2018(
    tmp_path, monkeypatch
):
    people, overlay = made_up_families()
    # Run the 2009-2017 build on the families, as if 2018 were one of its years.
    receipt, _, run = _run_build(monkeypatch, tmp_path, [""])
    monkeypatch.setitem(HISTORICAL_RELEASES, 2018, {})
    monkeypatch.setitem(
        HISTORICAL_SPM_BASE_THRESHOLDS, 2018, load_spm_base_thresholds()[2018]
    )
    monkeypatch.setattr(build_hist, "HISTORICAL_YEARS", (2018,))
    monkeypatch.setattr(
        build_hist, "load_historical_asec_microdata", lambda *_, **__: people
    )
    monkeypatch.setattr(
        build_hist, "build_taxsim_overlay_year", lambda *_: overlay
    )
    run()
    early = json.loads(receipt.read_text(encoding="utf-8"))["series"]["2018"]

    def poor_families(thousands: float) -> set[int]:
        return {i for i in people.index if int(thousands) >> i & 1}

    found = {}
    for measure, info in MEASURES.items():
        spec = LATER_SPECS[tuple(info["continues"])]
        later = evaluate_measure(people, spec, overlays={"tax": overlay})
        found[measure] = poor_families(later["poor_thousands"])
        assert early[info["receipt_key"]] == {
            **early[info["receipt_key"]],
            **{
                field: later[name]
                for field, name in build.HISTORICAL_RATES.items()
            },
        }, measure
    # No measure could stand in for another: each finds other families poor.
    for one, other in itertools.combinations(found, 2):
        assert found[one] != found[other], (one, other)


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
    # The revision changed these and nothing else a measure can choose, apart
    # from health insurance, which the page treats like a noncash benefit.
    assert spm["applies_when"] == (
        "yearly_spm_threshold_rent_index_noncash_benefits_or_health_insurance"
    )
    for part in (
        "SPM's poverty thresholds",
        "local rent adjustment",
        "noncash benefits",
        "health insurance",
    ):
        assert part in spm["note"]
    # Every line that shows the note breaks there.
    assert spm["note"].endswith("so its line breaks here.")
    # The guideline presets count the same cash income as the official one.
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
        "what federal employees pay toward their own retirement",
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


def test_first_published_thresholds_are_the_ones_bls_corrected():
    correction = BREAKS["spm_threshold_correction_2025"]
    years = correction["first_published_thresholds"]
    # From the revised method's first year to the last before the correction.
    assert years == list(range(FIRST_CE_CHOICE_YEAR, correction["to_year"]))
    components = load_ce_components()["years"]
    for year in REFERENCE_YEARS:
        corrected = components[str(year)]["published_bls_thresholds_082"]
        ours = load_spm_base_thresholds()[year]
        same = [round(value) for value in corrected.values()] == [
            round(value) for value in ours.values()
        ]
        assert not (same and year in years), year
        if year == correction["to_year"]:
            assert same
    for effect in correction["published_effects"]:
        assert effect["year"] in years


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


@pytest.fixture(params=["--historical-only", "--limits-only"])
def site(request, tmp_path, monkeypatch):
    """Point the script at small stand-ins for the receipt and summary.

    Both options must refresh the 2009-2017 series and keep the limits.
    """
    versions = {
        "povcalc": "test",
        "policyengine_us_build": {"version": "test"},
        "policyengine_us_known_limits": build.KNOWN_LIMITS,
    }
    payload = {"versions": versions, "presets": {"2018": [0.1]}}
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    monkeypatch.setattr(build, "RECEIPT_OUT", receipt)
    monkeypatch.setattr(build, "WEB_DATA_DIR", tmp_path)
    monkeypatch.setattr(build, "load_asec_microdata", pytest.fail)
    monkeypatch.setattr("sys.argv", ["build", request.param])
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(payload), encoding="utf-8")
    return payload, receipt, summary


def test_refresh_adds_one_key_and_reads_no_microdata(site):
    payload, receipt, summary = site
    before = receipt.read_bytes()
    build.main()
    written = summary.read_text(encoding="utf-8")
    expected = json.dumps(payload, separators=(",", ":"))[:-1]
    assert written.startswith(expected + ',"historical_series":{')
    assert json.loads(written) == {**payload, "historical_series": BLOCK}
    assert receipt.read_bytes() == before
    assert not (receipt.parent / "reference.json").exists()
    # A second run finds the key already there and writes the same file.
    build.main()
    assert summary.read_text(encoding="utf-8") == written


def test_refresh_stops_when_the_summary_is_stale(site):
    payload, receipt, summary = site
    before = receipt.read_bytes()
    stale = json.dumps({**payload, "presets": {"2018": [0.2]}})
    summary.write_text(stale, encoding="utf-8")
    with pytest.raises(ValueError, match="Receipt and summary differ"):
        build.main()
    assert summary.read_text(encoding="utf-8") == stale
    assert receipt.read_bytes() == before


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


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda r: r["series"].pop("2011"), "spm all_pct in 2011 is None"),
        (
            lambda r: r["series"]["2011"].pop("spm_taxsim"),
            "spm_taxsim child_pct in 2011 is None",
        ),
        (
            lambda r: r["series"]["2011"]["opm"].pop("child_pct"),
            "opm child_pct in 2011 is None",
        ),
        (
            lambda r: r["series"]["2011"]["opm"].update(child_pct=None),
            "opm child_pct in 2011 is None",
        ),
        (
            lambda r: r["series"]["2017"]["spm"].update(senior_pct=math.nan),
            "spm senior_pct in 2017 is nan",
        ),
        (
            lambda r: r["series"]["2009"]["spm"].update(
                poor_thousands=math.inf
            ),
            "spm poor_thousands in 2009 is inf",
        ),
        (
            lambda r: r["series"]["2009"]["spm"].update(all_pct="15.2"),
            "spm all_pct in 2009 is '15.2'",
        ),
        (
            lambda r: r["series"].update({"2018": r["series"]["2017"]}),
            "unknown year 2018",
        ),
        (
            lambda r: r["series"]["2012"].update(spm_new={}),
            "unknown measure spm_new in 2012",
        ),
        (
            lambda r: r["microdata_audits"].pop("2013"),
            "n_persons in 2013 is None",
        ),
        (
            lambda r: r["microdata_audits"].update({"2008": {}}),
            "unknown year 2008",
        ),
    ],
)
def test_missing_or_unexpected_historical_number_stops_the_build(
    site, tmp_path, monkeypatch, change, message
):
    files = site[1:]
    before = [file.read_bytes() for file in files]
    receipt = copy.deepcopy(RECEIPT)
    change(receipt)
    path = tmp_path / "historical.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    monkeypatch.setattr(build, "HISTORICAL_IN", path)
    monkeypatch.setattr(build, "REPO", tmp_path)
    with pytest.raises(ValueError, match=re.escape(message)):
        build.main()
    assert [file.read_bytes() for file in files] == before


def test_comparability_file_is_the_one_source():
    assert BLOCK["measures"] == MEASURES
    assert {"measures": MEASURES, **BLOCK["comparability"]} == NOTES
