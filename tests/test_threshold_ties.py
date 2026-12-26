"""Half-dollar threshold ties: the browser rounds as Python does.

Each tie case builds CPS units, some of whose Python thresholds, before
their last rounding, sit on an exact half dollar with an even floor,
where rounding half up and half to even disagree. Cash is shifted so
that resources equal Python's threshold, so a browser that rounds such a
tie the wrong way also reports the unit as poor. The control cases
check the anchored steps, where both engines round half up.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from dataclasses import asdict, replace
from functools import cache, partial

import numpy as np
import pandas as pd
import pytest
import test_engine_invariants as invariants
from test_povcalc import _synthetic_households

from povcalc import (
    PRESETS,
    build_web_unit_bundle,
    compute_resources,
    compute_thresholds,
    inflation_factor,
    load_ce_components,
    load_fpl_guidelines,
    load_opm_threshold_matrices,
    load_spm_base_thresholds,
)
from povcalc.engine import (
    TENURE_CODE_TO_KEY,
    _nas_two_parameter_scale,
    _round_half_up,
)
from povcalc.household import _betson_three_parameter_scale

YEAR = 2025
# The tree that holds test_engine_invariants supplies the browser engine.
ROOT = invariants.ROOT
references = invariants.references
GEO10K = range(2500, 25001)
POOL = dict(
    pool_cohabiting_partners=True,
    pool_foster_children=True,
    pool_unrelated_children_under_15=True,
    exclude_unrelated_children_under_15=False,
)
NAS = dict(
    equivalence_scale="nas_two_parameter",
    nas_child_weight=1.0,
    nas_economy_scale=1.0,
)
SIZES = ((1, 0), (1, 1), (2, 1), (2, 2), (3, 0), (1, 3))
# Pooled households first, then single-unit ones.
HOUSEHOLDS = (
    ((1, 1), (1, 1)),
    ((1, 0), (2, 0)),
    ((2, 0), (1, 0)),
    ((1, 1), (2, 1)),
    ((1, 0),),
    ((1, 1),),
    ((2, 2),),
)
VARIANT_NODE = """
import { readFileSync } from "node:fs";
import { defaultSpecForPreset } from "./web/src/engine/povEngine.js";
import { VARIANT_PRESETS } from "./web/src/lib/variantPresets.js";

const refData = JSON.parse(readFileSync(0, "utf8"));
console.log(JSON.stringify({
  variants: Object.fromEntries(
    Object.entries(VARIANT_PRESETS).map(([key, v]) => [key, v.apply(refData)]),
  ),
  top: Object.fromEntries(
    ["opm", "spm", "fpl", "hipm"].map((p) => [p, defaultSpecForPreset(p, refData)]),
  ),
}));
"""


@cache
def _family():
    """Return the synthetic SPM unit of an adult aged 34 and a child of 8."""
    households = _synthetic_households()
    return households[households["SPM_ID"] == 2001]


def _unit(
    adults, kids, *, tenure=3, geo10k=10000, scale=1.0, threshold=30000, hin=0
):
    return dict(
        adults=adults,
        kids=kids,
        tenure=tenure,
        geo10k=geo10k,
        scale=scale,
        threshold=threshold,
        hin=hin,
    )


def _frame(households):
    """Return CPS rows for households, each a list of SPM units."""
    matrix = load_opm_threshold_matrices()[YEAR]
    frames = []
    for household, units in enumerate(households, 1):
        person = 1
        for index, unit in enumerate(units):
            adults, kids = unit["adults"], unit["kids"]
            n = adults + kids
            spm_id = len(frames) + 1
            rows = _family().iloc[[0] * adults + [1] * kids]
            frames.append(
                rows.assign(
                    PH_SEQ=household,
                    PF_SEQ=1,
                    P_SEQ=np.arange(person, person + n),
                    A_AGE=[34] * adults + [8] * kids,
                    SPM_ID=spm_id,
                    opm_unit_id=spm_id,
                    split_unit_id=spm_id,
                    GESTFIPS=6,
                    HRHTYPE=6,
                    PERRP=[48 if index else 40] + [48] * (n - 1),
                    POV_UNIV=1,
                    weight=100,
                    SPM_HAGE=34,
                    SPM_NUMPER=n,
                    SPM_NUMKIDS=kids,
                    SPM_NUMADULTS=adults,
                    SPM_EQUIVSCALE=unit["scale"],
                    SPM_GEOADJ=unit["geo10k"] / 10000,
                    SPM_TENMORTSTATUS=unit["tenure"],
                    SPM_POVTHRESHOLD=float(unit["threshold"]),
                    rec_spm_totval=0.0,
                    rec_opm_raw21_sum=0.0,
                    rec_opm_nper=n,
                    rec_opm_relu18=kids,
                    rec_opm_relu18_raw=kids,
                    rec_opm_head_age=34,
                    rec_opm_threshold=matrix[n, kids, False],
                    raw21_income=0.0,
                    hipm_unit_hin=float(unit["hin"]),
                    opm_unit_hin=float(unit["hin"]),
                )
            )
            person += n
    frame = pd.concat(frames, ignore_index=True)
    # The bundle stores these unit amounts in whole dollars.
    for column in frame.filter(regex=r"^(opm|hipm)_unit_").columns:
        frame[column] = frame[column].round()
    return frame


def _python(frame, spec):
    """Return Python's resources and thresholds, one per unit."""
    key = "PH_SEQ" if spec.pool_household else "SPM_ID"
    first = ~frame[key].duplicated().to_numpy()
    resources = compute_resources(frame, spec, overlays={})
    return resources[first], compute_thresholds(frame, spec)[0][first]


def _at_threshold(frame, spec):
    """Shift each unit's cash so that its resources equal its threshold."""
    # Isolate rounding. Shifting cash also changes the tenant payment
    # when a unit receives housing assistance.
    frame = frame.assign(SPM_CAPHOUSESUB=0)
    key = "PH_SEQ" if spec.pool_household else "SPM_ID"
    resources, thresholds = _python(frame, spec)
    gap = dict(zip(frame[key].unique(), thresholds - resources))
    # A household's first SPM unit and that unit's first person take it.
    lead = frame["SPM_ID"] == frame.groupby(key)["SPM_ID"].transform("first")
    shift = frame[key].map(gap).to_numpy() * lead.to_numpy()
    head = ~frame["SPM_ID"].duplicated().to_numpy()
    return frame.assign(
        rec_spm_totval=frame["rec_spm_totval"] + shift,
        rec_opm_raw21_sum=frame["rec_opm_raw21_sum"] + shift,
        raw21_income=frame["raw21_income"] + shift * head,
    )


def _tie(value):
    """Classify a value as an even- or odd-floor half dollar, or neither."""
    floor = np.floor(value)
    if value - floor != 0.5:
        return "none"
    return "odd" if floor % 2 else "even"


def _rows(candidates, household, even=2, odd=1, none=1):
    """Return (household, value) rows for the first inputs of each class.

    ``candidates`` yields (input, pre-rounding value) pairs; ``household``
    turns an input into a list of SPM units.
    """
    wanted = {"even": even, "odd": odd, "none": none}
    found = {kind: [] for kind in wanted}
    for item, value in candidates:
        kind = _tie(value)
        if len(found[kind]) < wanted[kind]:
            found[kind].append((household(item), value))
        if all(len(found[k]) == wanted[k] for k in wanted):
            break
    return [row for kind in wanted for row in found[kind]]


def _nas(adults, kids):
    return _nas_two_parameter_scale(
        np.array([adults]), np.array([kids]), 1.0, 1.0
    )[0]


def _guideline(size):
    """Return the unrounded HHS guideline for ``size`` people."""
    guideline = load_fpl_guidelines()[YEAR]["contiguous_48_dc"]
    increment = float(guideline["increment"])
    return float(guideline["base_1"]) + increment * (size - 1)


def opm_geography(pool):
    """Unanchored OPM times the rent index: py engine.py:867, js :995."""
    spec = replace(
        PRESETS["opm"], geographic_adjustment="acs_rent_index", **pool
    )
    matrix = load_opm_threshold_matrices()[YEAR]
    rows = []
    for a, k in SIZES:
        base = float(matrix[a + k, k, False])
        rows += _rows(
            ((g, base * (g / 10000)) for g in GEO10K),
            lambda g: [_unit(a, k, geo10k=g)],
        )
    return dict(spec=spec, rows=rows)


def ce_else_path():
    """OPM-unit CE basket, NAS scale: py engine.py:984, js :1050."""
    spec = replace(
        PRESETS["opm"],
        threshold_structure="component_basket",
        housing_tenure_split=True,
        geographic_adjustment="acs_rent_index",
        **NAS,
    )
    bases = load_spm_base_thresholds()[YEAR]
    rows = []
    for t in (1, 2, 3):
        for a, k in ((1, 0), (1, 1), (2, 2), (3, 0)):
            # Unanchored, so the inflation factor is 1.0.
            base = bases[t] * 1.0 * _nas(a, k)
            rows += _rows(
                ((g, base * (g / 10000)) for g in GEO10K),
                lambda g: [_unit(a, k, tenure=t, geo10k=g)],
                even=1,
            )
    return dict(spec=spec, rows=rows)


def ce_harmonized():
    """Harmonized CE basket of whole dollars: py engine.py:938, js :1030.

    With every component zero but food, shelter and utilities, and a
    share and multiplier of 1.0, the 2A2C bases are 31001, 26002 and
    29004, so NAS scales in quarters land some units on half dollars.
    """
    components = copy.deepcopy(load_ce_components())
    year = components["years"][str(YEAR)]
    year["pooled"] = dict.fromkeys(year["pooled"], 0.0)
    year["pooled"].update(food=10001.0, shelter=17000.0, utilities=3000.0)
    housing = {
        "owner_with_mortgage": (20000.0, 1000.0),
        "owner_without_mortgage": (15000.0, 1001.0),
        "renter": (18000.0, 1003.0),
    }
    bases = {}
    for t, (key, (shelter, utilities)) in enumerate(housing.items(), 1):
        year["by_tenure"][key] = dict.fromkeys(year["by_tenure"][key], 0.0)
        year["by_tenure"][key].update(shelter=shelter, utilities=utilities)
        bases[t] = year["pooled"]["food"] + (shelter + utilities)
    spec = replace(
        PRESETS["spm"],
        harmonize_ce_methodology=True,
        geographic_adjustment="none",
        ce_reference_share=1.0,
        other_needs_multiplier=1.0,
        **NAS,
    )
    sizes = ((1, 0), (1, 1), (2, 1), (2, 2), (1, 4), (3, 3))
    rows = [
        # Base, inflation factor, scale and geography, in Python's order.
        ([_unit(a, k, tenure=t)], bases[t] * 1.0 * _nas(a, k) * 1.0)
        for t in (1, 2, 3)
        for a, k in sizes
    ]
    return dict(spec=spec, rows=rows, ce_components=components)


def spm_path_without_geography():
    """Census threshold over the rent index: py engine.py:978, js :1048."""
    spec = replace(PRESETS["spm"], geographic_adjustment="none")
    rows = []
    for c in (30001, 30002, 30003, 30005, 30006, 30007):
        # Unanchored, so the tenure base ratio is 1.0.
        rows += _rows(
            ((g, c * 1.0 / (g / 10000)) for g in range(4000, 25001)),
            lambda g: [_unit(2, 2, threshold=c, geo10k=g)],
            even=1,
        )
    return dict(spec=spec, rows=rows)


def spm_path_nas_scale():
    """Census threshold rescaled to NAS: py engine.py:978, js :1048."""
    spec = replace(PRESETS["spm"], **NAS)
    rows = []
    for a, k in ((1, 0), (1, 1), (2, 1), (2, 2)):
        for scale in (1.0, 0.5):
            ratio = _nas(a, k) / scale
            rows += _rows(
                ((c, c * 1.0 * ratio) for c in range(30000, 30100)),
                lambda c: [_unit(a, k, scale=scale, threshold=c)],
                even=1,
            )
    return dict(spec=spec, rows=rows)


def health_need():
    """HHS guideline, rent index, plus need: py engine.py:1002, js :1057."""
    spec = replace(
        PRESETS["fpl_100pct"],
        geographic_adjustment="acs_rent_index",
        include_health_insurance_need=True,
    )
    rows = []
    for a, k in ((1, 0), (1, 1), (2, 2)):
        base = _guideline(a + k)
        for hin in (1000, 1001, 2500, 2503):
            rows += _rows(
                ((g, base * (g / 10000) + hin * 1.0) for g in GEO10K),
                lambda g: [_unit(a, k, geo10k=g, hin=hin)],
                even=1,
            )
    return dict(spec=spec, rows=rows)


def household_opm_geography():
    """Household OPM times the rent index: py engine.py:867, js :995.

    Before #26 the browser rounded pooled households half to even but
    single-unit households half up.
    """
    spec = replace(
        PRESETS["opm"],
        geographic_adjustment="acs_rent_index",
        pool_household=True,
        **POOL,
    )
    matrix = load_opm_threshold_matrices()[YEAR]
    rows = []
    for parts in HOUSEHOLDS:
        kids = sum(k for _, k in parts)
        base = float(matrix[sum(map(sum, parts)), kids, False])
        rows += _rows(
            ((g, base * (g / 10000)) for g in GEO10K),
            lambda g: [_unit(a, k, geo10k=g) for a, k in parts],
        )
    return dict(spec=spec, rows=rows)


def household_health_need():
    """Household HHS guideline plus need: py engine.py:1002, js :1057."""
    spec = replace(
        PRESETS["fpl_100pct"],
        geographic_adjustment="acs_rent_index",
        include_health_insurance_need=True,
        pool_household=True,
        **POOL,
    )
    households = (
        (((1, 1), (1, 0)), (1000, 1)),
        (((2, 0), (1, 1)), (1250, 1251)),
        (((1, 0),), (1000,)),
        (((2, 2),), (1001,)),
    )
    rows = []
    for parts, needs in households:
        base = _guideline(sum(map(sum, parts)))
        # Python rounds each SPM unit's need, then sums them.
        need = float(sum(needs))
        rows += _rows(
            ((g, base * (g / 10000) + need) for g in GEO10K),
            lambda g: [
                _unit(a, k, geo10k=g, hin=h) for (a, k), h in zip(parts, needs)
            ],
        )
    return dict(spec=spec, rows=rows)


def household_census_ce():
    """Pooled Census CE threshold: py household.py:132, js :594.

    The browser rounded this half to even before #26 too. Both pooled
    compositions have a Betson scale of exactly 1.0.
    """
    spec = replace(PRESETS["spm"], pool_household=True)
    bases = load_spm_base_thresholds()[YEAR]
    rows = []
    for parts in HOUSEHOLDS[:2]:
        adults = sum(a for a, _ in parts)
        kids = sum(k for _, k in parts)
        scale = _betson_three_parameter_scale(
            np.array([adults]), np.array([kids])
        )[0]
        for t in (1, 2, 3):
            base = bases[t] * scale
            rows += _rows(
                ((g, base * (g / 10000)) for g in GEO10K),
                lambda g: [_unit(a, k, tenure=t, geo10k=g) for a, k in parts],
                even=1,
            )
    return dict(spec=spec, rows=rows)


def anchored_opm_plus_geography():
    """Control: anchored OPM+ geography rounds half up in both engines.

    Pins py engine.py:869 against js :995. The uprated 2021 cells hold no
    tie here; the next case pins the inflation step.
    """
    spec = replace(PRESETS["opm_plus"], geographic_adjustment="acs_rent_index")
    matrix = load_opm_threshold_matrices()[spec.anchor_year]
    factor = inflation_factor(spec.inflation_index, spec.anchor_year, YEAR)
    rows = []
    for a, k in SIZES:
        uprated = np.array([matrix[a + k, k, False] * factor])
        base = float(_round_half_up(uprated)[0])
        rows += _rows(
            ((g, base * (g / 10000)) for g in GEO10K),
            lambda g: [_unit(a, k, geo10k=g)],
        )
    return dict(spec=spec, rows=rows, half_up=True)


def anchored_opm_plus_inflation():
    """Control: anchored OPM+ inflation rounds half up in both engines.

    Pins py engine.py:861 against js :992. Real CPI-U factors never put a
    2021 cell times the factor on a half, so the case swaps in indices
    with a 2021-to-2025 factor of exactly 1.5: a cell of 3 mod 4 then
    lands on an even-floor half, and 1 mod 4 on an odd-floor one.
    """
    spec = PRESETS["opm_plus"]
    indices = copy.deepcopy(invariants.load_inflation_indices())
    values = indices[spec.inflation_index]["values"]
    values[str(spec.anchor_year)], values[str(YEAR)] = 200.0, 300.0
    matrix = load_opm_threshold_matrices()[spec.anchor_year]
    sizes = [(a, k) for a in range(1, 5) for k in range(0, 5)]
    rows = _rows(
        ((size, matrix[sum(size), size[1], False] * 1.5) for size in sizes),
        lambda size: [_unit(*size)],
    )
    return dict(spec=spec, rows=rows, half_up=True, inflation_indices=indices)


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(partial(opm_geography, {}), id="a-opm-geo-related"),
        pytest.param(partial(opm_geography, POOL), id="a-opm-geo-cohabiting"),
        pytest.param(ce_else_path, id="b-ce-else-opm-unit"),
        pytest.param(ce_harmonized, id="c-ce-harmonized-integer"),
        pytest.param(spm_path_without_geography, id="d-spm-path-no-geo"),
        pytest.param(spm_path_nas_scale, id="d-spm-path-nas-scale"),
        pytest.param(health_need, id="e-hin-hhs-geo"),
        pytest.param(household_opm_geography, id="f-household-opm-geo"),
        pytest.param(household_health_need, id="f-household-hin"),
        pytest.param(household_census_ce, id="f-household-census-ce"),
        pytest.param(anchored_opm_plus_geography, id="g-control-opm-plus"),
        pytest.param(
            anchored_opm_plus_inflation, id="g-control-opm-plus-inflation"
        ),
    ],
)
def test_threshold_ties_round_alike(build, references, monkeypatch):
    """Both engines give tied units the same threshold and status."""
    case = build()
    spec, rows = case["spec"], case["rows"]
    refs = references
    if "ce_components" in case:
        components = case["ce_components"]
        monkeypatch.setattr(
            "povcalc.engine.load_ce_components", lambda: components
        )
        refs = copy.deepcopy(references)
        # Keep the survey's geographic shares when substituting the basket.
        refs["ce_components"]["years"][str(YEAR)].update(
            components["years"][str(YEAR)]
        )
    if "inflation_indices" in case:
        indices = case["inflation_indices"]
        for module in ("povcalc.reference", "povcalc.engine"):
            monkeypatch.setattr(
                f"{module}.load_inflation_indices", lambda: indices
            )
        refs = copy.deepcopy(references)
        refs["inflation_indices"] = indices
    frame = _at_threshold(_frame([units for units, _ in rows]), spec)
    resources, thresholds = _python(frame, spec)
    np.testing.assert_array_equal(resources, thresholds)

    # The case's arithmetic gives Python's last rounding, and units sit on
    # both even- and odd-floor half dollars there.
    values = np.array([value for _, value in rows])
    floor = np.floor(values)
    rounded = (
        floor + (values - floor >= 0.5)
        if case.get("half_up")
        else np.round(values)
    )
    np.testing.assert_array_equal(thresholds, rounded)
    assert any(_tie(value) == "even" for value in values)
    assert any(_tie(value) == "odd" for value in values)

    bundle = build_web_unit_bundle(frame, overlays={})
    (result,) = invariants.browser(refs, [(bundle, spec)])
    units = result["unit_results"]
    assert [row["threshold"] for row in units] == thresholds.tolist()
    assert [row["poor"] for row in units] == (resources < thresholds).tolist()
    assert [row["resources"] for row in units] == resources.tolist()


def test_nas_median_shares_match_browser(references, browser_variants):
    """Both engines apply each share once to the full reference basket."""
    spm = PRESETS["spm"]
    assert spm.ce_reference_share == 0.82
    assert browser_variants["top"]["spm"]["ce_reference_share"] == 0.82
    published = load_ce_components()["years"][str(YEAR)][
        "published_bls_thresholds_082"
    ]
    frame = _frame(
        [
            [_unit(2, 2, tenure=t, threshold=round(published[key]))]
            for t, key in TENURE_CODE_TO_KEY.items()
        ]
    )
    bundle = build_web_unit_bundle(frame, overlays={})
    specs = [replace(spm, ce_reference_share=p / 100) for p in range(78, 84)]
    results = invariants.browser(references, [(bundle, s) for s in specs])
    for spec, result in zip(specs, results, strict=True):
        factor = spec.ce_reference_share / spm.ce_reference_share
        expected = [
            round(published[key] * factor)
            for key in TENURE_CODE_TO_KEY.values()
        ]
        assert _python(frame, spec)[1].tolist() == expected
        assert [u["threshold"] for u in result["unit_results"]] == expected


def _summary_keys():
    """Return App.jsx's VARIANT_TO_SUMMARY_KEY as {variant: (section, key)}.

    App.jsx shows Python's result for a variant under this key, so a
    ``presets`` key names the Python preset the variant stands for.
    """
    source = (ROOT / "web" / "src" / "App.jsx").read_text()
    block = re.search(
        r"const VARIANT_TO_SUMMARY_KEY = \{\n(.*?)\n\};", source, re.S
    )[1]
    entries = re.findall(r'^ +(\w+): \["(\w+)", "(\w+)"\],$', block, re.M)
    assert len(entries) == len(block.splitlines())
    return {variant: (section, key) for variant, section, key in entries}


def _top_summary_keys():
    """Return App.jsx's TOP_TO_SUMMARY_KEY as {preset: summary key}."""
    source = (ROOT / "web" / "src" / "App.jsx").read_text()
    block = re.search(
        r"const TOP_TO_SUMMARY_KEY = \{\n(.*?)\n\};", source, re.S
    )[1]
    entries = re.findall(r'^ +(\w+): "(\w+)",$', block, re.M)
    assert len(entries) == len(block.splitlines())
    return dict(entries)


SUMMARY_KEYS = _summary_keys()
TOP_SUMMARY_KEYS = _top_summary_keys()


@pytest.fixture(scope="module")
def browser_variants(references):
    if shutil.which("node") is None:
        pytest.skip("Node is required to evaluate the browser engine")
    process = subprocess.run(
        ["node", "--input-type=module", "-e", VARIANT_NODE],
        input=json.dumps(references),
        capture_output=True,
        check=True,
        cwd=ROOT,
        text=True,
    )
    return json.loads(process.stdout)


def test_every_variant_has_a_summary_key(browser_variants):
    assert set(SUMMARY_KEYS) == set(browser_variants["variants"])
    assert set(TOP_SUMMARY_KEYS) == set(browser_variants["top"])
    # Only the tax and transfer model comparisons lack a Python preset.
    assert {
        variant
        for variant, (section, key) in SUMMARY_KEYS.items()
        if key not in PRESETS
    } == {
        variant
        for variant, (section, _) in SUMMARY_KEYS.items()
        if section == "model_comparisons"
    }


@pytest.mark.parametrize(
    ("group", "variant", "preset"),
    [
        pytest.param("variants", variant, key, id=variant)
        for variant, (_, key) in SUMMARY_KEYS.items()
        if key in PRESETS
    ]
    + [
        pytest.param("top", top, key, id=f"top-{top}")
        for top, key in TOP_SUMMARY_KEYS.items()
    ],
)
def test_variant_spec_matches_python_preset(
    group, variant, preset, browser_variants
):
    """The browser's spec for a preset or variant is Python's (#23)."""
    spec = browser_variants[group][variant]
    python = asdict(PRESETS[preset])
    assert python.pop("ce_include_clothing") is True
    assert python.pop("ce_include_telephone") is True
    # Only Python's measures carry a name and a label.
    assert set(python) - set(spec) == {"name", "label"}
    assert set(spec) <= set(python)
    del python["name"], python["label"]
    assert spec == python


@pytest.mark.parametrize("year", range(2018, 2026))
def test_ce_share_methods_by_tenure(year):
    from povcalc.export import build_web_reference

    refs = build_web_reference()
    bases = load_spm_base_thresholds()[year]
    frame = _frame(
        [
            [_unit(2, 2, tenure=t, threshold=bases[t])]
            for t in TENURE_CODE_TO_KEY
        ]
    )
    frame["reference_year"] = year
    from povcalc import load_ce_components

    corrected = load_ce_components()["years"][str(year)][
        "published_bls_thresholds_082"
    ]
    frame["corrected_spm_threshold"] = frame.SPM_TENMORTSTATUS.map(
        {t: round(corrected[k]) for t, k in TENURE_CODE_TO_KEY.items()}
    )
    bundle = build_web_unit_bundle(frame, overlays={})
    specs = [
        replace(
            PRESETS["spm"],
            ce_reference_share=p / 100,
            harmonize_ce_methodology=flag,
        )
        for p in range(78, 84)
        for flag in (False, True)
    ]
    results = invariants.browser(refs, [(bundle, s) for s in specs])
    previous = None
    for spec, result in zip(specs, results, strict=True):
        thresholds = _python(frame, spec)[1]
        assert [
            u["threshold"] for u in result["unit_results"]
        ] == thresholds.tolist()
        if not spec.harmonize_ce_methodology:
            original = thresholds
            continue
        if spec.ce_reference_share != 0.82:
            np.testing.assert_array_equal(original, thresholds)
        if year >= 2019 and previous is not None:
            assert (thresholds > previous).all()
        previous = thresholds
