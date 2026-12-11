"""CE threshold choices: spm-calculator's ratios scale BLS's thresholds.

The committed ratio file is checked as data. Engine behaviour is checked on
synthetic ratio files, so the cases do not move when the receipt is
refreshed.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import math
import re
from dataclasses import asdict, fields, replace
from pathlib import Path

import numpy as np
import pytest
from test_povcalc import (
    _household_overlays,
    _microcosm_bundle,
    _synthetic_households,
)

from povcalc import PRESETS, PovertyMeasure, reference
from povcalc.engine import compute_thresholds
from povcalc.export import (
    build_web_unit_bundle,
    generate_python_snippet,
    generate_stata_do,
)
from povcalc.household import build_household_frame
from povcalc.microcosm import evaluate_microcosm_measure
from povcalc.reference import (
    CE_CHOICE_FIELDS,
    load_ce_components,
    load_fpl_guidelines,
    load_hipm_benchmarks,
    load_inflation_indices,
    load_methods,
    load_opm_threshold_matrices,
    load_pe_parameters,
    load_spm_base_thresholds,
)
from povcalc.spec import CE_CHOICE_DEFAULT_KEY

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "povcalc" / "data" / "ce_choice_ratios.json"
WEB = ROOT / "web" / "public" / "data" / "ce_choice_ratios.json"
FIXTURE = Path(__file__).with_name("fixtures") / "ce_choices_bundle.json"
ORDER = ["renter", "owner_with_mortgage", "owner_without_mortgage", "pooled"]
OPTIONS = {
    "years": ["5", "3", "1"],
    "lag": ["1", "2", "0"],
    "price_index": ["fcsuti", "cpi_u"],
    "sample": ["with_children", "two_children", "all_units"],
    "band": ["47_53", "45_55", "40_60", "30_36"],
    "tenure": [
        "pooled_band",
        "own_band",
        "rent_free_renters",
        "rent_free_owners",
    ],
}
YEARS = tuple(range(2019, 2026))
BAND = "5|1|fcsuti|with_children|40_60|pooled_band"
THREE_YEARS = "3|1|fcsuti|with_children|47_53|pooled_band"
# One year leaves owners without mortgages too few interviews, so the file
# suppresses their ratio and keeps the others.
ONE_YEAR = "1|1|fcsuti|with_children|47_53|pooled_band"
SUPPRESSED = "owner_without_mortgage rests on 19 interviews (fewer than 30)"
# Ratios in ORDER with no exact binary form, so parity checks float order.
SYNTHETIC = {
    BAND: [1.0731, 0.9412, 1.1093, 1.0187],
    ONE_YEAR: [1.0623, 0.9707, None, 1.0391],
    THREE_YEARS: [
        0.9871,
        1.0333,
        0.9517,
        1.0049,
    ],
    "5|1|cpi_u|with_children|47_53|pooled_band": [
        0.9911,
        0.9874,
        1.0061,
        0.9952,
    ],
    "5|1|fcsuti|with_children|47_53|own_band": [
        0.9402,
        1.1311,
        0.8607,
        0.9813,
    ],
    "5|1|fcsuti|all_units|47_53|pooled_band": [
        1.1271,
        1.0917,
        1.1529,
        1.1142,
    ],
}


def _document(cells, years=YEARS):
    """Return a ratio file holding ``cells`` beside the baseline."""
    ratios = {
        str(year): {CE_CHOICE_DEFAULT_KEY: [1.0] * 4, **cells}
        for year in years
    }
    return {
        "key_order": [key for _, key in CE_CHOICE_FIELDS],
        "ratio_order": ORDER,
        "baseline_key": CE_CHOICE_DEFAULT_KEY,
        "choices": [
            {
                "key": key,
                "label": key,
                "default": values[0],
                "options": [{"value": v, "label": v} for v in values],
            }
            for key, values in OPTIONS.items()
        ],
        "ratios": ratios,
        "standard_errors": {
            year: {
                key: [
                    None
                    if v is None
                    else 0.0
                    if key == CE_CHOICE_DEFAULT_KEY
                    else 0.01
                    for v in cell
                ]
                for key, cell in cells_by_key.items()
                if isinstance(cell, list)
            }
            for year, cells_by_key in ratios.items()
        },
        "min_group_rows": 30,
        "suppressed": {
            year: {
                key: SUPPRESSED
                for key, cell in cells_by_key.items()
                if isinstance(cell, list) and None in cell
            }
            for year, cells_by_key in ratios.items()
        },
    }


@pytest.fixture
def ratio_file(monkeypatch):
    def use(cells, years=YEARS):
        document = _document(cells, years)
        monkeypatch.setattr(
            reference, "load_ce_choice_ratios", lambda: document
        )
        return document

    return use


def _first_rows(df):
    return ~df["SPM_ID"].duplicated().to_numpy()


def _basket_specs():
    spm = PRESETS["spm"]
    return {
        "SPM": spm,
        "SPM without tenure split": replace(spm, housing_tenure_split=False),
        "Harmonized SPM": PRESETS["spm_consistent_2026"],
        "2021-anchored SPM": replace(spm, anchor_year=2021),
        "SPM without geography": replace(spm, geographic_adjustment="none"),
        "NAS equivalence scale": PRESETS["spm_nas_scale"],
        "Household SPM": replace(spm, pool_household=True),
    }


# The committed ratio file.


def test_spec_defaults_are_the_ratio_files_baseline():
    data = json.loads(DATA.read_text())
    spec = PovertyMeasure(name="x", label="x")
    assert spec.ce_choice_key == CE_CHOICE_DEFAULT_KEY == data["baseline_key"]
    assert not spec.uses_ce_choices
    defaults = {f.name: f.default for f in fields(PovertyMeasure)}
    for (field, key), choice in zip(CE_CHOICE_FIELDS, data["choices"]):
        assert choice["key"] == key
        assert str(defaults[field]) == choice["default"]
        assert choice["options"][0]["value"] == choice["default"]


def test_ratio_file_covers_every_combination_or_names_why_not():
    data = json.loads(DATA.read_text())
    options = [
        [option["value"] for option in choice["options"]]
        for choice in data["choices"]
    ]
    every = {"|".join(cell) for cell in itertools.product(*options)}
    assert data["ratio_order"] and sorted(data["ratio_order"]) == sorted(ORDER)
    assert [int(y) for y in data["ratios"]] == list(YEARS)
    for year, cells in data["ratios"].items():
        assert set(cells) == every, year
        assert cells[data["baseline_key"]] == [1.0] * 4
        assert data["standard_errors"][year][data["baseline_key"]] == [0.0] * 4
        for key, cell in cells.items():
            if isinstance(cell, dict):
                assert set(cell) == {"unavailable"} and cell["unavailable"]
                assert key not in data["standard_errors"][year]
                continue
            assert len(cell) == 4
            # A null (suppressed) ratio carries a null standard error and a
            # named reason; every other ratio carries a standard error.
            se = data["standard_errors"][year][key]
            assert [v is None for v in se] == [v is None for v in cell], key
            assert (None in cell) == (key in data["suppressed"][year]), key
            for value, error in zip(cell, se):
                if value is not None:
                    assert math.isfinite(value) and value > 0, key
                    assert math.isfinite(error) and error >= 0, key
    assert data["min_group_rows"] == 30


def test_ratio_file_names_its_pinned_source():
    source = json.loads(DATA.read_text())["source"]
    assert source["repository"] == "PolicyEngine/spm-calculator"
    assert re.fullmatch(r"[0-9a-f]{40}", source["commit"])
    assert re.fullmatch(r"[0-9a-f]{64}", source["sha256"])
    assert source["path"].endswith(".json")


def test_web_copy_matches_the_package_copy():
    assert WEB.read_bytes() == DATA.read_bytes()


# Engine behaviour on synthetic ratio files.


def test_default_choices_never_read_the_ratio_file(monkeypatch):
    def unread():
        raise AssertionError("read the CE ratio file")

    monkeypatch.setattr(reference, "load_ce_choice_ratios", unread)
    df = _synthetic_households()
    for spec in _basket_specs().values():
        thresholds, meta = compute_thresholds(df, spec)
        assert "ce_choices" not in meta
        assert np.isfinite(thresholds).all()


@pytest.mark.parametrize("case", _basket_specs())
def test_unit_ratios_reproduce_bls_thresholds(ratio_file, case):
    ratio_file({BAND: [1.0] * 4})
    df = _synthetic_households()
    spec = _basket_specs()[case]
    chosen = replace(spec, ce_band="40_60")
    thresholds, meta = compute_thresholds(df, chosen)
    np.testing.assert_array_equal(thresholds, compute_thresholds(df, spec)[0])
    assert meta["ce_choices"] == BAND


@pytest.mark.parametrize("case", _basket_specs())
def test_ratios_scale_each_tenure(ratio_file, case):
    # Renters double, owners with a mortgage halve, owners without one keep
    # BLS's threshold, and the pooled threshold rises by half.
    ratio_file({BAND: [2.0, 0.5, 1.0, 1.5]})
    df = _synthetic_households()
    spec = _basket_specs()[case]
    base = compute_thresholds(df, spec)[0]
    scaled = compute_thresholds(df, replace(spec, ce_band="40_60"))[0]
    # A pooled household takes its reference person's tenure.
    units = build_household_frame(df) if spec.pool_household else df
    tenure = units["SPM_TENMORTSTATUS"].to_numpy()
    if spec.housing_tenure_split:
        expected = np.select(
            [tenure == 3, tenure == 1, tenure == 2], [2.0, 0.5, 1.0]
        )
    else:
        expected = np.full(len(df), 1.5)
    # Each engine rounds the scaled threshold once, so allow a dollar.
    assert np.abs(scaled - base * expected).max() <= 1.0
    assert (scaled != base).any()


def test_unavailable_years_and_cells_raise(ratio_file):
    window = "the cached CE files do not cover its window"
    ratio_file(
        {BAND: {"unavailable": window}, ONE_YEAR: SYNTHETIC[ONE_YEAR]},
        years=(2021, 2025),
    )
    df = _synthetic_households()
    spm = PRESETS["spm"]
    with pytest.raises(ValueError, match=window):
        compute_thresholds(df, replace(spm, ce_band="40_60"))
    # A suppressed tenure ratio blocks the tenure split but not the pooled
    # threshold.
    with pytest.raises(
        ValueError, match=re.escape(f"tenure ratios: {SUPPRESSED}")
    ):
        compute_thresholds(df, replace(spm, ce_years=1))
    unsplit = replace(spm, housing_tenure_split=False)
    thresholds, meta = compute_thresholds(df, replace(unsplit, ce_years=1))
    assert meta["ce_choice_ratios"]["2"] is None
    assert (thresholds > compute_thresholds(df, unsplit)[0]).all()
    with pytest.raises(ValueError, match="2021-2025.*2019"):
        compute_thresholds(df, replace(spm, ce_years=3, anchor_year=2019))


def test_specs_reject_choices_povcalc_cannot_honor(ratio_file):
    ratio_file(SYNTHETIC)
    spm = PRESETS["spm"]
    with pytest.raises(ValueError, match="component_basket"):
        replace(PRESETS["opm"], ce_band="40_60")
    with pytest.raises(ValueError, match="ce_years=4"):
        replace(spm, ce_years=4)
    with pytest.raises(ValueError, match="ce_band='99_99'"):
        replace(spm, ce_band="99_99")
    assert replace(spm, ce_years=3).uses_ce_choices


def test_microcosm_applies_the_ratios(ratio_file):
    ratio_file({BAND: [1.0] * 4, THREE_YEARS: [0.5] * 4})
    cash = [1000.0 * k + 0.25 for k in range(80)]
    bundle = _microcosm_bundle(
        2025,
        fips=[6] * 80,
        nper=[4] * 80,
        kids=[2] * 80,
        adults=[2] * 80,
        cash=cash,
    )
    for units in (bundle["related"], bundle["cohabiting"]):
        units["ce_thresh"] = [40000.0] * 80
    for spec in (PRESETS["spm"], PRESETS["spm_consistent_2026"]):
        base = evaluate_microcosm_measure(2025, spec, bundle=bundle)
        same = evaluate_microcosm_measure(
            2025, replace(spec, ce_band="40_60"), bundle=bundle
        )
        assert same == base
        half = evaluate_microcosm_measure(
            2025, replace(spec, ce_years=3), bundle=bundle
        )
        # Cash sits a quarter dollar off each $1,000, so halving the
        # threshold before or after rounding leaves the same units poor.
        expected = evaluate_microcosm_measure(
            2025, replace(spec, threshold_multiplier=0.5), bundle=bundle
        )
        assert half["all_pct"] == expected["all_pct"]
        assert half["all_pct"] < base["all_pct"]


def test_exports_carry_or_flag_the_choices(ratio_file):
    ratio_file(SYNTHETIC)
    spec = replace(PRESETS["spm"], ce_years=3, ce_band="40_60")
    snippet = generate_python_snippet(spec, 2025)
    assert "ce_years=3" in snippet and "ce_band='40_60'" in snippet
    native = generate_stata_do(spec, 2025)
    assert "CE threshold choices 3|1|fcsuti|with_children|40_60" in native


# Python and browser parity.


def _parity_cases():
    spm = PRESETS["spm"]
    return {
        "BLS choices": spm,
        "Band 40-60": replace(spm, ce_band="40_60"),
        "Band 40-60 without tenure split": replace(
            spm, ce_band="40_60", housing_tenure_split=False
        ),
        "One year without tenure split": replace(
            spm, ce_years=1, housing_tenure_split=False
        ),
        "Harmonized, three years": replace(
            PRESETS["spm_consistent_2026"], ce_years=3
        ),
        "2021-anchored, CPI-U": replace(
            spm, anchor_year=2021, ce_price_index="cpi_u"
        ),
        "No geography, own bands": replace(
            spm, geographic_adjustment="none", ce_tenure="own_band"
        ),
        "NAS scale, all units": replace(
            PRESETS["spm_nas_scale"], ce_sample="all_units"
        ),
    }


def _write_ce_fixture(path, monkeypatch):
    document = _document(SYNTHETIC, years=(2021, 2025))
    monkeypatch.setattr(reference, "load_ce_choice_ratios", lambda: document)
    df = _synthetic_households()
    overlays = _household_overlays(df)
    bundle = build_web_unit_bundle(df, overlays=overlays)
    first = _first_rows(df)
    # The bundle's cohabiting units follow the frame's SPM unit order.
    assert bundle["cohabiting"]["ce_thresh"] == [
        float(t) for t in df["SPM_POVTHRESHOLD"].to_numpy()[first]
    ]
    cases = [
        {
            "name": name,
            "spec": asdict(spec),
            "thresholds": [
                float(t) for t in compute_thresholds(df, spec)[0][first]
            ],
        }
        for name, spec in _parity_cases().items()
    ]
    years = (2021, 2025)
    cpi = load_inflation_indices()["cpi_u"]
    hipm = load_hipm_benchmarks()["years"]
    ref_data = {
        "spm_base_thresholds": {
            y: load_spm_base_thresholds()[y] for y in years
        },
        "opm_thresholds": {
            y: {
                f"{n}|{k}|{int(e)}": value
                for (n, k, e), value in load_opm_threshold_matrices()[
                    y
                ].items()
            }
            for y in years
        },
        "fpl_guidelines": {y: load_fpl_guidelines()[y] for y in years},
        "ce_components": {
            "years": {y: load_ce_components()["years"][str(y)] for y in years}
        },
        "hipm_benchmarks": {
            "years": {
                y: {
                    "aca_silver_40_monthly": hipm[str(y)][
                        "aca_silver_40_monthly"
                    ]
                }
                for y in years
            }
        },
        "inflation_indices": {
            "cpi_u": {"values": {y: cpi["values"][str(y)] for y in years}}
        },
        "pe_parameters": load_pe_parameters(),
        "methods": load_methods(),
        "ce_choice_ratios": document,
    }
    data = {"bundle": bundle, "refData": ref_data, "cases": cases}
    path.write_text(
        json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8"
    )


def test_ce_browser_fixture_is_current(tmp_path, monkeypatch):
    fresh = tmp_path / FIXTURE.name
    _write_ce_fixture(fresh, monkeypatch)
    assert fresh.read_bytes() == FIXTURE.read_bytes()


# The paper section, which shows only once the option is live.

PAPER = ROOT / "paper" / "us-poverty-measurement.qmd"
RENDERED = ROOT / "paper" / "us-poverty-measurement.html"
APP = ROOT / "web" / "src" / "App.jsx"
GATE = '::: {.content-visible when-meta="ce_choices_live"}'


def _importer():
    path = ROOT / "scripts" / "import_ce_choice_ratios.py"
    spec = importlib.util.spec_from_file_location(
        "import_ce_choice_ratios", path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _gated_block() -> str:
    qmd = PAPER.read_text(encoding="utf-8")
    start = qmd.index(GATE)
    return qmd[start : qmd.index("\n:::\n", start)]


def test_paper_section_goes_live_with_the_app():
    qmd = PAPER.read_text(encoding="utf-8")
    front = qmd.split("---", 2)[1]
    live = "const CE_CHOICES_LIVE = true;" in APP.read_text(encoding="utf-8")
    assert live or "const CE_CHOICES_LIVE = false;" in APP.read_text(
        encoding="utf-8"
    )
    # The front matter sets the gate exactly when the app shows the option,
    # and the committed render shows the section exactly then too. (The PDF
    # is compressed; it is rendered from the same source.)
    assert ("ce_choices_live: true" in front) == live
    quarto = (ROOT / "paper" / "_quarto.yml").read_text(encoding="utf-8")
    assert "ce_choices_live" not in quarto
    html = RENDERED.read_text(encoding="utf-8")
    assert ("tbl-ce-choices" in html) == live
    # Every mention of the section sits inside the gate.
    block = _gated_block()
    assert qmd.count("tbl-ce-choices") == block.count("tbl-ce-choices")
    assert "PLACEHOLDER" not in qmd


def test_paper_table_matches_the_ratio_file():
    data = json.loads(DATA.read_text())
    rows = _importer().paper_table(data, 2025)
    block = _gated_block()
    table = [line for line in block.splitlines() if line.startswith("|")]
    assert table == rows
    assert f"commit `{data['source']['commit'][:7]}`" in " ".join(
        block.split()
    )
