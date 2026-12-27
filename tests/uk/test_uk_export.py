"""UK exports: snippets, Stata refusal, web reference, summary, disclosure,
and the artefact build's publication guard.

Summary and disclosure tests run through stub evaluators (see
``test_uk_decompose``); snippet tests use the grammar with a synthetic
methods table. Real-engine tests skip when the engine is missing.
"""

from __future__ import annotations

import io
import json
import tokenize
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from test_uk_decompose import (
    make_bundle,
    stub_evaluate,
    stub_presets,
    stub_ref,
)

from povcalc.uk import export as ex

ROOT = Path(__file__).resolve().parents[2]

ROOT = Path(__file__).resolve().parents[2]
REGIONS = ["NORTH", "MIDDLE", "SOUTH", "ISLAND"]

# Synthetic methods table in the A2.3 shape: test values, not policy values.
METHODS = {
    "headline_median_share": {"value": 0.61, "source": "test"},
    "deep_median_share_40": {"value": 0.41, "source": "test"},
    "deep_median_share_50": {"value": 0.51, "source": "test"},
    "broad_median_share_70": {"value": 0.71, "source": "test"},
    "smc_median_share": {"value": 0.56, "source": "test"},
    "smc_smoothing_years": {"value": 3, "source": "test"},
    "mis_below_75_budget_share": {"value": 0.76, "source": "test"},
    "energy_burden_share": {"value": 0.11, "source": "test"},
    "weeks_per_year": {"value": 52, "source": "test"},
}


def grammar_ref() -> dict:
    return {
        "synthetic": True,
        "methods": METHODS,
        "medians_and_lines": {
            "published_median_week": {
                "bhc": {"2024": 700.5},
                "ahc": {"2024": 600.5},
            },
            "absolute_line_week": {
                "fye2025": {"bhc": {"2024": 401.5}, "ahc": {"2024": 351.5}},
                "fye2011": {"bhc": {"2024": 301.5}, "ahc": {"2024": 251.5}},
            },
        },
    }


@pytest.fixture(scope="module")
def grammar():
    spec_mod = pytest.importorskip("povcalc.uk.spec")
    presets = spec_mod.build_uk_presets(METHODS)
    return spec_mod, presets


def _numbers(source: str) -> list[str]:
    toks = tokenize.generate_tokens(io.StringIO(source).readline)
    return [t.string for t in toks if t.type == tokenize.NUMBER]


# ---------------------------------------------------------------- Python


def test_every_preset_snippet_compiles_without_policy_literals(grammar):
    _, presets = grammar
    for key, spec in presets.items():
        text = ex.generate_uk_python_snippet(
            spec, 2024, ref=grammar_ref(), presets=presets
        )
        compile(text, f"<{key}>", "exec")
        assert _numbers(text) == ["2024"], (key, _numbers(text))
        assert f"from_preset({key!r}, ref=ref)" in text
        for name in ex.non_default_fields(spec):
            assert name in text, (key, name)


def test_custom_snippet_names_overrides_and_reads_method_values(grammar):
    spec_mod, presets = grammar
    spec = spec_mod.UKPovertyMeasure.from_preset(
        "hbai_relative_ahc",
        ref={"methods": METHODS},
        median_share=METHODS["deep_median_share_50"]["value"],
        deduct_childcare=True,
        threshold_multiplier=1.25,
    )
    text = ex.generate_uk_python_snippet(
        spec, 2025, ref=grammar_ref(), presets=presets
    )
    compile(text, "<custom>", "exec")
    assert 'median_share=methods["deep_median_share_50"]["value"]' in text
    assert "deduct_childcare=True" in text
    assert "threshold_multiplier=1.25" in text
    # A table other than the packaged one is evaluated against too.
    assert 'ref = bundle["fixture_ref"]' in text
    assert "evaluate_uk_measure(bundle, spec, ref=ref)" in text
    assert "load_uk_reference" not in text
    comment = next(line for line in text.splitlines() if "differ" in line)
    for name in ("housing_costs", "median_share", "deduct_childcare"):
        assert name in comment
    assert "0.51" not in text


def test_snippet_for_unlisted_spec_and_fixed_line(grammar):
    spec_mod, presets = grammar
    spec = replace(
        presets["hbai_relative_bhc"],
        name="mine",
        label="Mine",
        unit="benefit_unit",
    )
    text = ex.generate_uk_python_snippet(
        spec, 2024, ref=grammar_ref(), presets=presets
    )
    compile(text, "<mine>", "exec")
    assert "UKPovertyMeasure(name='mine'" in text
    assert "unit='benefit_unit'" in text
    pre = ex.generate_uk_python_snippet(
        presets["pre_tax_benefit"], 2024, ref=grammar_ref(), presets=presets
    )
    assert "at the line of hbai_relative_bhc" in pre
    floats = ex.generate_uk_python_snippet(
        replace(presets["pre_tax_benefit"], include_child_benefit=True),
        2024,
        ref=grammar_ref(),
        presets=presets,
    )
    assert "at the line of" not in floats
    smc = ex.generate_uk_python_snippet(
        presets["smc_style"], 2026, ref=grammar_ref(), presets=presets
    )
    assert "bundles_by_year=bundles" in smc


def test_snippet_needs_to_know_where_an_unknown_reference_is(grammar):
    _, presets = grammar
    ref = {**grammar_ref(), "synthetic": False}
    spec = presets["hbai_relative_bhc"]
    with pytest.raises(ValueError, match="ref_source"):
        ex.generate_uk_python_snippet(spec, 2024, ref=ref, presets=presets)
    text = ex.generate_uk_python_snippet(
        spec, 2024, ref=ref, presets=presets, ref_source="my_tables()"
    )
    assert "ref = my_tables()" in text


def test_snippets_run_and_agree_with_the_engine(monkeypatch, capsys):
    """Each snippet prints what the engine gives for the same spec."""
    from povcalc import uk
    from povcalc.uk import bundle as ukb
    from povcalc.uk.engine import evaluate_uk_measure

    monkeypatch.setattr(ukb, "CACHE_DIR", ROOT / "no-such-folder")
    monkeypatch.setattr(uk, "verify_uk_bundle_identities", lambda b: "ok")
    bundle = ukb.load_uk_bundle(2024)
    fixture_ref = bundle["fixture_ref"]
    for ref in (None, fixture_ref):
        presets = ex._presets(None, ref)
        for spec in (
            presets["lilee_low_income_leg"],
            replace(
                presets["pre_tax_benefit"],
                name="pre_tax_benefit_custom",
                include_child_benefit=True,
            ),
            replace(presets["pre_tax_benefit"], universe="children"),
        ):
            capsys.readouterr()
            exec(ex.generate_uk_python_snippet(spec, 2024, ref=ref), {})
            printed = capsys.readouterr().out
            want = evaluate_uk_measure(bundle, spec, ref=ref)
            assert f"'line_annual': {want['line_annual']!r}" in printed
            assert f"'all_pct': {want['all_pct']!r}" in printed


def test_snippet_refuses_years_without_a_bundle(grammar):
    _, presets = grammar
    with pytest.raises(ValueError, match="No UK bundle"):
        ex.generate_uk_python_snippet(
            presets["hbai_relative_bhc"],
            2019,
            ref=grammar_ref(),
            presets=presets,
        )


# ----------------------------------------------------------------- Stata


def test_stata_for_official_presets(grammar):
    _, presets = grammar
    rel = ex.generate_uk_stata_do(
        presets["hbai_relative_ahc"], 2024, ref=grammar_ref(), presets=presets
    )
    assert "local inc S_OE_AHC" in rel
    assert "scalar share = 0.61" in rel
    assert "2 * _cw >= r(sum)" in rel
    ab = ex.generate_uk_stata_do(
        presets["hbai_absolute_fye2011_bhc"],
        2024,
        ref=grammar_ref(),
        presets=presets,
    )
    assert "scalar line_week = 301.5" in ab
    assert "S_OE_BHC" in ab
    with pytest.raises(ValueError, match="No HBAI data year"):
        ex.generate_uk_stata_do(
            presets["hbai_relative_ahc"],
            2025,
            ref=grammar_ref(),
            presets=presets,
        )


@pytest.mark.parametrize(
    "key", ["smc_style", "mis_below", "cpa2010_relative", "pre_tax_benefit"]
)
def test_stata_refuses_non_official_presets(grammar, key):
    _, presets = grammar
    with pytest.raises(ValueError, match="only for the official HBAI"):
        ex.generate_uk_stata_do(
            presets[key], 2024, ref=grammar_ref(), presets=presets
        )


def test_stata_refuses_changed_official_presets(grammar):
    _, presets = grammar
    spec = replace(presets["hbai_relative_bhc"], deduct_childcare=True)
    with pytest.raises(ValueError, match="only for the official HBAI"):
        ex.generate_uk_stata_do(spec, 2024, ref=grammar_ref(), presets=presets)
    renamed = replace(
        presets["hbai_relative_bhc"], name="hbai_relative_bhc_custom"
    )
    with pytest.raises(ValueError, match="only for the official HBAI"):
        ex.generate_uk_stata_do(
            renamed, 2024, ref=grammar_ref(), presets=presets
        )


# --------------------------------------------------------- web reference


def test_web_reference_shape(grammar):
    _, presets = grammar
    ref = {**grammar_ref(), "component_groups": {"emp": {"flag": "x"}}}
    out = ex.build_uk_web_reference(ref=ref, presets=presets)
    assert out["schema"] == ex.REFERENCE_SCHEMA
    assert out["synthetic"] is True
    assert out["published_bundles"] == []
    assert out["methods"] == METHODS
    assert set(out["presets"]) == set(presets)
    assert out["preset_fixed_line_from"] == {
        "pre_tax_benefit": "hbai_relative_bhc"
    }
    json.dumps(out, allow_nan=False)
    listed = ex.build_uk_web_reference(
        ref=ref,
        presets=presets,
        synthetic=False,
        published_bundles=[{"year": 2024, "kind": "local"}],
    )
    assert listed["published_bundles"][0]["year"] == 2024


# ------------------------------------------------------------ disclosure


def region_bundle(seed=3, n=80, year=2024, sizes=(40, 30, 8, 2)):
    b = make_bundle(seed=seed, n=n, year=year)
    region = np.repeat(np.arange(len(sizes)), sizes)[:n]
    b["household"]["region"] = region
    b["codes"] = {"region": REGIONS}
    b["synthetic"] = True
    return b


def region_evaluate(bundle, spec, *, return_units=False, **kw):
    """Stub evaluator with a by_region table and unit results."""
    res = stub_evaluate(bundle, spec, return_units=True, **kw)
    poor = res["unit_results"]["poor"]
    hh = bundle["household"]
    table = {}
    for code, label in enumerate(bundle["codes"]["region"]):
        m = np.asarray(hh["region"]) == code
        w = hh["w_all"][m].astype(float)
        table[label] = {
            "pct": float(w[poor[m]].sum() / w.sum() * 100)
            if w.sum()
            else None,
            "n_units": int(m.sum()),
        }
    res["by_region"] = table
    if not return_units:
        del res["unit_results"]
    return res


def count_rule(minimum):
    def rule(weights, poor, sources):
        sides = [int(((poor != 0) & (weights > 0)).sum())]
        sides.append(int(((poor == 0) & (weights > 0)).sum()))
        bad = any(0 < s < minimum for s in sides)
        return ("withheld" if bad else "reported", None, "band")

    rule.description = f"count rule {minimum}"
    return rule


def test_small_cells_are_withheld_with_a_secondary():
    b = region_bundle()
    spec = stub_presets()["hbai_relative_bhc"]
    res = region_evaluate(b, spec, return_units=True)
    # Make each region's poor and non-poor sides known.
    poor = res["unit_results"]["poor"]
    ex.suppress_breakdowns(res, b, spec, count_rule(5))
    cells = res["disclosure"]["tables"]["by_region"]
    assert cells["ISLAND"]["tier"] == "withheld"
    assert res["by_region"]["ISLAND"]["pct"] is None
    assert "n_units" not in res["by_region"]["NORTH"]
    withheld = [k for k, c in cells.items() if c["tier"] == "withheld"]
    assert len(withheld) >= 2  # never a lone withheld cell
    for k in withheld:
        assert res["by_region"][k]["pct"] is None
        # Only the public reason and no band are published.
        assert cells[k] == {
            "tier": "withheld",
            "reason": "disclosure_control",
            "band": None,
        }
    shown = [k for k, c in cells.items() if c["tier"] != "withheld"]
    for k in shown:
        assert res["by_region"][k]["pct"] is not None
        assert res["by_region"][k]["support_band"] == "band"
    assert poor.shape == (80,)


def test_geography_restricted_headline_is_checked():
    b = region_bundle()
    spec = replace(stub_presets()["hbai_relative_bhc"])
    object.__setattr__(spec, "name", "regional")
    res = region_evaluate(b, spec, return_units=True)
    res["unit_results"]["in_universe"] = (
        np.asarray(b["household"]["region"]) == 3
    )

    class Geo:
        unit = "household"
        universe = "all"
        geography = "ISLAND"

    ex.suppress_breakdowns(res, b, Geo(), count_rule(5))
    assert res["disclosure"]["headline"]["tier"] == "withheld"
    assert res["all_pct"] is None and res["child_pct"] is None


def test_without_unit_results_every_cell_is_withheld():
    b = region_bundle()
    spec = stub_presets()["hbai_relative_bhc"]
    res = region_evaluate(b, spec, return_units=False)
    ex.suppress_breakdowns(res, b, spec, count_rule(1))
    assert all(v["pct"] is None for v in res["by_region"].values())


def test_policyengine_disclosure_rule_floor():
    try:
        rule = ex.policyengine_disclosure_rule()
    except ImportError:
        pytest.skip("policyengine is not installed")
    n = 200
    w = np.full(n, 100.0)
    poor = (np.arange(n) % 4 == 0).astype(float)
    tier, _, band = rule(w, poor, np.arange(n))
    assert tier in ("reported", "approximate") and band
    tier, reason, _ = rule(w[:5], poor[:5], np.arange(5))
    assert tier == "withheld"
    # Clones of one source household count once.
    tier, _, _ = rule(w, poor, np.zeros(n, dtype=int))
    assert tier == "withheld"


# --------------------------------------------------------------- summary


def summary_presets():
    p = stub_presets()
    p["hbai_absolute_ahc"] = replace(
        p["hbai_relative_ahc"], name="hbai_absolute_ahc", anchor="fye2025"
    )
    return p


def _walk(obj):
    yield obj
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


@pytest.fixture(scope="module")
def summary():
    bundles = {y: region_bundle(year=y) for y in (2024, 2025)}
    return ex.build_uk_summary(
        bundles,
        ref=stub_ref(),
        presets=summary_presets(),
        evaluate=region_evaluate,
        sweep=lambda bundle, preset, **kw: [
            {"inflation_index": "x", "all_pct": 1.0, "by_region": {"A": 1}}
        ],
        disclosure=count_rule(5),
        generated_on="2026-01-01",
    ), bundles


def test_summary_schema(summary):
    s, bundles = summary
    for key in (
        "schema",
        "country",
        "synthetic",
        "generated_by",
        "generated_on",
        "bundle_years",
        "bundles",
        "versions",
        "bundle_audits",
        "disclosure",
        "presets",
        "bhc_to_ahc_bridges",
        "shapley_hbai_to_smc",
        "tax_benefit_waterfalls",
        "marginal_element_effects",
        "trend_divergence",
        "inflation_sweeps",
    ):
        assert key in s, key
    assert s["schema"] == ex.SUMMARY_SCHEMA
    assert s["synthetic"] is True
    assert s["bundle_years"] == [2024, 2025]
    assert set(s["presets"]) == {"2024", "2025"}
    assert set(s["presets"]["2024"]) == set(summary_presets())
    assert s["disclosure"]["rule"] == "count rule 5"
    assert "2024_to_2025" in s["trend_divergence"]
    trend = s["trend_divergence"]["2024_to_2025"]
    assert "divergence_pp" in trend["bhc"] and "divergence_pp" in trend["ahc"]
    assert set(s["marginal_element_effects"]["2024"]) == {"bhc", "ahc"}
    for year in ("2024", "2025"):
        assert "end_diff_pp" in s["bhc_to_ahc_bridges"][year]
        assert all(
            v == 0
            for v in s["tax_benefit_waterfalls"][year]["end_diff_pp"].values()
        )
    json.dumps(s, allow_nan=False)


def test_summary_holds_no_unit_rows(summary):
    s, bundles = summary
    n = len(bundles[2024]["household"]["w_all"])
    for node in _walk(s):
        if isinstance(node, dict):
            assert "unit_results" not in node
            assert "household" not in node
            assert "n_units" not in node or not isinstance(
                node["n_units"], list
            )
        if isinstance(node, list):
            assert len(node) < n
    assert (
        s["presets"]["2024"]["hbai_relative_bhc"]["by_region"]["ISLAND"]["pct"]
        is None
    )


def test_summary_refuses_real_bundles_without_source_households():
    bundle = {**region_bundle(year=2024), "synthetic": False}
    bundle["household"] = {
        k: v for k, v in bundle["household"].items() if k != "src"
    }
    with pytest.raises(ValueError, match="survey household"):
        ex.build_uk_summary(
            {2024: bundle},
            ref=stub_ref(),
            presets=summary_presets(),
            evaluate=region_evaluate,
            disclosure=count_rule(1),
        )


def test_copies_of_one_household_count_once():
    from povcalc.uk import bundle as ukb

    bundle = json.loads(
        (ROOT / "tests/fixtures/uk/units_uk_fixture.json").read_text("utf-8")
    )
    ids, basis = ex._source_ids(bundle)
    ties = bundle["edge_cases"]["median_tie"]
    assert basis == "src"
    assert len(set(ids[ties])) == 1
    assert len(set(ids)) == len(ids) - len(ties)
    assert ukb.source_index([70, 12, 70, 31]).tolist() == [2, 0, 2, 1]


def test_summary_refuses_mixed_or_mislabelled_data():
    a = region_bundle(year=2024)
    b = region_bundle(year=2025)
    b["synthetic"] = False
    kw = {
        "ref": stub_ref(),
        "presets": summary_presets(),
        "evaluate": region_evaluate,
        "disclosure": count_rule(1),
    }
    with pytest.raises(ValueError, match="mix"):
        ex.build_uk_summary({2024: a, 2025: b}, **kw)
    with pytest.raises(ValueError, match="synthetic"):
        ex.build_uk_summary({2024: a}, synthetic=False, **kw)
    with pytest.raises(ValueError):
        ex.build_uk_summary({}, **kw)


# ------------------------------------------------------------ benchmarks


def test_benchmark_comparison_flags_and_explains():
    s = {
        "synthetic": True,
        "presets": {
            "2024": {
                "hbai_relative_bhc": {
                    "all_pct": 20.0,
                    "child_pct": 30.0,
                    "working_age_pct": 15.0,
                    "pensioner_pct": 18.0,
                    "median_week": 700.0,
                }
            }
        },
    }
    ref = {
        "methods": {
            "benchmark_review_overall_pp": {"value": 2.0, "source": "t"},
            "benchmark_review_group_pp": {"value": 3.0, "source": "t"},
            "benchmark_review_median_share": {"value": 0.05, "source": "t"},
        },
        "benchmarks": {
            "headline_rates": [
                {
                    "measure": "hbai_relative_bhc",
                    "group": "all",
                    "year": 2024,
                    "value": 17.0,
                    "unit": "percent",
                    "source_title": "t",
                    "source_url": "u",
                },
                {
                    "measure": "hbai_relative_bhc",
                    "group": "children",
                    "year": 2024,
                    "value": 29.0,
                    "unit": "percent",
                    "source_title": "t",
                    "source_url": "u",
                },
            ]
        },
    }
    out = ex.build_uk_benchmark_comparison(
        s,
        ref=ref,
        explanations={"hbai_relative_bhc|all|2024": "Take-up differs."},
    )
    cells = {c["id"]: c for c in out["cells"]}
    allc = cells["hbai_relative_bhc|all|2024"]
    assert allc["gap_pp"] == pytest.approx(3.0)
    assert allc["flagged"] is True
    assert allc["explanation"] == "Take-up differs."
    child = cells["hbai_relative_bhc|children|2024"]
    assert child["flagged"] is False
    assert out["synthetic"] is True


# The review thresholds below are test values, not the packaged ones.
THRESHOLDS = {
    "benchmark_review_overall_pp": {"value": 2.0, "source": "t"},
    "benchmark_review_group_pp": {"value": 3.0, "source": "t"},
    "benchmark_review_breakdown_pp": {"value": 4.0, "source": "t"},
    "benchmark_review_median_share": {"value": 0.05, "source": "t"},
}


def _rec(measure, group, value, **kw):
    return {
        "measure": measure,
        "group": group,
        "year": 2024,
        "value": value,
        "unit": "percent",
        "source_title": "t",
        "source_url": "u",
        **kw,
    }


def test_packaged_methods_record_the_review_thresholds():
    from povcalc.uk.reference import load_uk_reference

    ref = load_uk_reference()
    limits, source = ex._thresholds(ref, None)
    assert source == "methods.json"
    assert set(limits) == set(ex.REVIEW_THRESHOLD_KEYS)
    for short, key in ex.REVIEW_THRESHOLD_KEYS.items():
        entry = ref["methods"][key]
        # A method choice with its rationale, not a published statistic.
        assert entry["status"] == "povcalc_choice", key
        assert entry["source"] and entry["source_url"], key
        assert limits[short] > 0, key
    out = ex.build_uk_benchmark_comparison(
        {"presets": {}}, ref=ref, presets={}
    )
    assert out["review_threshold_source"] == "methods.json"
    assert out["note"] is None


def test_breakdown_and_median_cells_use_their_own_thresholds():
    s = {
        "presets": {
            "2024": {
                "hbai_relative_bhc": {
                    "all_pct": 20.0,
                    "median_week": 734.0,
                    "by_region": {"LONDON": {"pct": 30.0}},
                    "by_country": {"WALES": {"pct": 10.0}},
                    "by_tenure": {
                        "RENT_FROM_COUNCIL": {
                            "pct": 40.0,
                            "poor_thousands": 400.0,
                            "universe_thousands": 1000.0,
                        },
                        "RENT_FROM_HA": {
                            "pct": 20.0,
                            "poor_thousands": 600.0,
                            "universe_thousands": 3000.0,
                        },
                        # Withheld under disclosure control: blanked.
                        "RENT_PRIVATELY": {
                            "pct": None,
                            "poor_thousands": None,
                            "universe_thousands": None,
                        },
                    },
                }
            }
        }
    }
    ref = {
        "methods": THRESHOLDS,
        "medians_and_lines": {
            "published_median_week": {"bhc": {"2024": 700.0}},
        },
        "benchmarks": [
            _rec(
                "hbai_relative_bhc",
                "all",
                26.5,
                breakdown="region",
                code="LONDON",
                category="London",
                three_year_average=True,
            ),
            # Nations appear in HBAI's regional table: found in by_country.
            _rec(
                "hbai_relative_bhc",
                "all",
                13.5,
                breakdown="region",
                code="WALES",
                category="Wales",
            ),
            _rec(
                "hbai_relative_bhc",
                "all",
                25.0,
                breakdown="tenure",
                code="SOCIAL_RENTED",
                category="Social rented",
            ),
            _rec(
                "hbai_relative_bhc",
                "all",
                15.0,
                breakdown="tenure",
                code="RENT_PRIVATELY",
                category="Private rented",
            ),
        ],
    }
    out = ex.build_uk_benchmark_comparison(s, ref=ref, presets={})
    cells = {c["id"]: c for c in out["cells"]}
    # One model year against a three-year average: context, never a gap.
    london = cells["hbai_relative_bhc|all|2024|region:LONDON"]
    assert london["comparable"] is False and london["model"] is None
    assert london["gap_pp"] is None and london["flagged"] is None
    assert "three-year average" in london["context_label"]
    wales = cells["hbai_relative_bhc|all|2024|region:WALES"]
    assert wales["model"] == pytest.approx(10.0)
    assert wales["flagged"] is False
    social = cells["hbai_relative_bhc|all|2024|tenure:SOCIAL_RENTED"]
    # Council and housing association pooled: 1000 / 4000 people.
    assert social["model"] == pytest.approx(25.0)
    assert social["gap_pp"] == pytest.approx(0.0)
    # A withheld category has no model value, so no cell at all.
    assert "hbai_relative_bhc|all|2024|tenure:RENT_PRIVATELY" not in cells
    median = cells["hbai_relative_bhc|median|2024"]
    assert median["gap_share"] == pytest.approx(34 / 700)
    assert median["review_threshold"] == 0.05
    assert median["flagged"] is False  # within 5%
    s["presets"]["2024"]["hbai_relative_bhc"]["median_week"] = 736.0
    out = ex.build_uk_benchmark_comparison(s, ref=ref, presets={})
    median = {c["id"]: c for c in out["cells"]}[
        "hbai_relative_bhc|median|2024"
    ]
    assert median["flagged"] is True
    assert out["n_flagged"] == 1 and out["n_flagged_unexplained"] == 1


def test_regions_compare_the_average_of_three_yearly_rates():
    """HBAI Stat-Xplore guide, section 15.4: average the three rates."""
    s = {
        "presets": {
            str(y): {"hbai_relative_bhc": {"by_region": {"LONDON": cell}}}
            for y, cell in (
                (2022, {"pct": 30.0}),
                (2023, {"pct": 24.0}),
                (2024, {"pct": 27.0}),
            )
        }
    }
    record = _rec(
        "hbai_relative_bhc",
        "all",
        26.5,
        breakdown="region",
        code="LONDON",
        category="London",
        three_year_average=True,
    )
    ref = {"methods": THRESHOLDS, "benchmarks": [record]}
    out = ex.build_uk_benchmark_comparison(s, ref=ref, presets={})
    (cell,) = out["cells"]
    assert cell["model"] == pytest.approx(27.0)
    assert cell["gap_pp"] == pytest.approx(0.5)
    assert cell["flagged"] is False
    # A withheld year leaves no average.
    s["presets"]["2023"]["hbai_relative_bhc"]["by_region"]["LONDON"] = {
        "pct": None
    }
    out = ex.build_uk_benchmark_comparison(s, ref=ref, presets={})
    assert out["cells"][0]["comparable"] is False


def test_absolute_gap_splits_into_relative_gap_and_median_level():
    s = {
        "presets": {
            "2024": {
                "hbai_relative_bhc": {"all_pct": 18.0},
                "hbai_absolute_bhc": {"all_pct": 15.0},
            }
        }
    }
    ref = {
        "methods": THRESHOLDS,
        "medians_and_lines": {"anchor_year": {"fye2025": 2024}},
        "benchmarks": [
            _rec("hbai_relative_bhc", "all", 17.0),
            _rec("hbai_absolute_bhc", "all", 17.0),
        ],
    }
    out = ex.build_uk_benchmark_comparison(s, ref=ref, presets={})
    cells = {c["measure"]: c for c in out["cells"]}
    absolute = cells["hbai_absolute_bhc"]
    assert absolute["gap_pp"] == pytest.approx(-2.0)
    assert absolute["relative_gap_pp"] == pytest.approx(1.0)
    assert absolute["median_level_effect_pp"] == pytest.approx(-3.0)
    assert "relative_gap_pp" not in cells["hbai_relative_bhc"]


def test_thin_support_is_carried_to_the_comparison():
    cell = {"pct": 40.0, "tier": "approximate"}
    s = {
        "presets": {
            "2024": {
                "hbai_relative_bhc": {"by_family_type": {"LONE_PARENT": cell}}
            }
        }
    }
    record = _rec(
        "hbai_relative_bhc",
        "all",
        30.0,
        breakdown="family_type",
        code="LONE_PARENT",
        category="Lone parent",
    )
    ref = {"methods": THRESHOLDS, "benchmarks": [record]}
    out = ex.build_uk_benchmark_comparison(s, ref=ref, presets={})
    assert out["cells"][0]["model_support"] == "approximate"


def test_combined_measure_is_context_only_and_its_leg_is_compared():
    from types import SimpleNamespace

    combined = "cpa2010_combined_low_income"
    s = {
        "presets": {
            "2024": {
                combined: {"all_pct": 22.0, "child_pct": 29.4},
                "hbai_relative_bhc_70": {"all_pct": 24.0, "child_pct": 29.4},
                "scotland2017_combined_low_income": {"child_pct": 30.0},
            }
        }
    }
    ref = {
        "methods": THRESHOLDS,
        "benchmarks": [
            # Published combined low income and material deprivation rate.
            _rec(combined, "children", 13.7, preset=combined),
            # Published low-income series at 70% of median, BHC.
            _rec("hbai_relative_bhc_70", "children", 31.0),
            _rec("hbai_relative_bhc_70", "all", 23.9),
        ],
    }
    presets = {
        combined: SimpleNamespace(universe="children"),
        "hbai_relative_bhc_70": SimpleNamespace(universe="all"),
    }
    out = ex.build_uk_benchmark_comparison(s, ref=ref, presets=presets)
    cells = {c["id"]: c for c in out["cells"]}
    context = cells[f"{combined}|children|2024|published_measure"]
    assert context["comparable"] is False
    assert context["published"] == 13.7
    assert context["model"] is None and context["gap_pp"] is None
    assert context["flagged"] is None
    assert context["context_label"] == (
        "Not comparable: Microcosm UK has no material deprivation items"
    )
    leg = cells[f"{combined}|children|2024|low_income_leg"]
    assert leg["comparable"] is True
    assert leg["comparator_preset"] == "hbai_relative_bhc_70"
    assert leg["model"] == pytest.approx(29.4)
    assert leg["published"] == pytest.approx(31.0)
    assert leg["gap_pp"] == pytest.approx(-1.6)
    assert leg["flagged"] is False
    # The leg is the children's rate only, never the all-people series.
    assert f"{combined}|all|2024|low_income_leg" not in cells
    # No cell anywhere pairs the model with the combined rate as a gap.
    for c in out["cells"]:
        if c["published"] == 13.7:
            assert c["gap_pp"] is None and not c["comparable"]
    assert out["n_context"] == 1


def test_packaged_comparison_never_gaps_the_combined_measures():
    from povcalc.uk.reference import load_uk_reference

    summary = json.loads(
        (ROOT / "web" / "public" / "data" / "uk" / "summary.json").read_text()
    )
    out = ex.build_uk_benchmark_comparison(summary, ref=load_uk_reference())
    combined = {
        "cpa2010_combined_low_income",
        "scotland2017_combined_low_income",
    }
    context = [c for c in out["cells"] if not c["comparable"]]
    assert context and all(
        c["measure"] in combined or c.get("three_year_average")
        for c in context
    )
    assert all(c["gap_pp"] is None and c["model"] is None for c in context)
    legs = [c for c in out["cells"] if c["id"].endswith("|low_income_leg")]
    assert [c["comparator_preset"] for c in legs] == ["hbai_relative_bhc_70"]
    assert legs[0]["group"] == "children" and legs[0]["year"] == 2024
    for c in out["cells"]:
        if c["comparable"]:
            assert c["review_threshold"] is not None, c["id"]
            assert c["flagged"] is not None or c["model"] is None, c["id"]


def test_web_reference_ships_the_published_comparison_map():
    from povcalc.uk.spec import UK_PRESET_PUBLISHED_COMPARISON

    web = ex.build_uk_web_reference()
    assert web["preset_published_comparison"] == {
        k: dict(v) for k, v in UK_PRESET_PUBLISHED_COMPARISON.items()
    }


def test_compatibility_gate_summary():
    gate = {
        "year": 2024,
        "passed": True,
        "failures": [],
        "variables_missing": [],
        "hbai_adds": [f"v{i}" for i in range(40)],
        "dataset_tables": {"household": 40, "person": 60},
        "enums": {"region": ["A", "B"]},
        "aggregates": {
            "a": {"relative_gap": 0.01, "within_tolerance": True},
            "b": {"relative_gap": -0.03, "within_tolerance": False},
        },
    }
    out = ex.summarise_compatibility_gate(gate)
    assert out["passed"] is True and out["failures"] == []
    assert out["hbai_adds_count"] == 40 and "hbai_adds" not in out
    assert out["dataset_tables"] == {"household": 40, "person": 60}
    assert out["enums_count"] == 1
    assert out["aggregates_checked"] == 2
    assert out["aggregates_within_tolerance"] == 1
    assert out["aggregates_max_abs_relative_gap"] == pytest.approx(0.03)
    assert ex.summarise_compatibility_gate(None) is None


def test_summary_sweeps_are_keyed_by_anchor_basis_and_year(summary):
    s, _ = summary
    sweeps = s["inflation_sweeps"]
    assert set(sweeps) <= set(ex.SWEEP_PRESETS)
    assert sweeps["fye2025"]["ahc"]["2024"][0]["inflation_index"] == "x"
    for anchor, by_basis in sweeps.items():
        for basis, by_year in by_basis.items():
            assert basis in ("bhc", "ahc")
            assert set(by_year) <= {"2024", "2025"}


# ------------------------------------------------------ build script guard


@pytest.fixture(scope="module")
def build():
    import importlib

    return importlib.import_module("scripts.uk.build_uk_artifacts")


def test_real_build_never_targets_committed_paths(build, tmp_path):
    for local in (False, True):
        paths = build.output_paths(
            synthetic=False, local_demo=local, cache=tmp_path
        )
        for group in paths.values():
            for path in group:
                assert not build._is_committed(path), path
    synth = build.output_paths(synthetic=True)
    assert all(build._is_committed(p) for g in synth.values() for p in g)
    with pytest.raises(ValueError):
        build.output_paths(synthetic=True, local_demo=True)


def test_guard_refuses_real_payload_on_committed_path(build, tmp_path):
    with pytest.raises(build.PublicationGuardError):
        build.check_publication(
            {"synthetic": False}, build.WEB_UK / "summary.json"
        )
    with pytest.raises(build.PublicationGuardError):
        build.check_publication({}, build.RECEIPT_COMMITTED)
    build.check_publication({"synthetic": False}, build.LOCAL_DEMO / "s.json")
    build.check_publication({"synthetic": False}, tmp_path / "s.json")
    build.check_publication({"synthetic": True}, build.WEB_UK / "summary.json")


def test_guard_covers_the_repository_however_it_is_spelled(build, tmp_path):
    real = {"synthetic": False}
    for path in (
        build.REPO / "summary.json",
        build.REPO / "paper" / "s.json",
        build.WEB_UK / "local" / ".." / "s.json",
    ):
        with pytest.raises(build.PublicationGuardError):
            build.check_publication(real, path)
    shouted = Path(str(build.REPO).upper()) / "web" / "s.json"
    if shouted.parent.exists():  # a case-insensitive disk
        with pytest.raises(build.PublicationGuardError):
            build.check_publication(real, shouted)
    link = tmp_path / "link"
    link.symlink_to(build.WEB_UK, target_is_directory=True)
    with pytest.raises(build.PublicationGuardError):
        build.check_publication(real, link / "s.json")


def test_committed_files_check(build, tmp_path):
    (tmp_path / "ok.json").write_text('{"synthetic": true}')
    (tmp_path / "none.json").write_text('{"a": 1}')
    assert build.committed_files_problems(tmp_path) == []
    (tmp_path / "bad.json").write_text('{"synthetic": false}')
    # A unit bundle with no flag at all is not known to be synthetic.
    (tmp_path / "units.json").write_text('{"household": {}}')
    problems = build.committed_files_problems(tmp_path)
    assert len(problems) == 2
    assert "bad.json" in problems[0] and "units.json" in problems[1]


def test_committed_uk_outputs_are_synthetic(build):
    assert build.committed_files_problems() == []
    receipt = build.RECEIPT_COMMITTED
    if receipt.is_file():
        assert json.loads(receipt.read_text())["synthetic"] is True


def test_missing_real_bundles_fail_clearly(build, tmp_path):
    with pytest.raises(SystemExit, match="Missing UK bundles"):
        build.load_bundles([2024], synthetic=False, cache=tmp_path)


def test_real_bundles_must_match_a_passing_build_record(build, tmp_path):
    import hashlib

    name = "units_uk_2024.json.gz"
    (tmp_path / name).write_bytes(b"bundle")
    digest = hashlib.sha256(b"bundle").hexdigest()

    def refuses(match):
        with pytest.raises(SystemExit, match=match):
            build.check_build_record([2024], tmp_path)

    refuses("No build record")
    audit = {
        "float": {
            "identity_bhc_mismatches": 0,
            "reset_mismatches": 0,
            "ahc_mismatches": 0,
            "child_count_mismatches": 0,
            "adult_type_mismatches": 0,
            "adult_child_type_sum_mismatches": 0,
            "equivalisation_mismatches": {},
            "absolute_flag_mismatches_float": {},
            "relative_flag_mismatches_float": {},
            "person_weight_total_relative_gap": 0.0,
            "median_engine_vs_model_relative_gap": {"bhc": 0.0, "ahc": 0.0},
        },
        "integer": {"ok": True},
    }
    record = {"audits": {"2024": audit}, "bundles": {name: digest}}
    path = tmp_path / build.LOCAL_BUILD_RECORD_NAME
    path.write_text(json.dumps(record))
    refuses("tier 1 did not pass")
    record["policyengine_crosscheck"] = {"2024": {"x": {"abs_diff": 0.0}}}
    path.write_text(json.dumps(record))
    build.check_build_record([2024], tmp_path)
    (tmp_path / name).write_bytes(b"another build")
    refuses("not the file")


# ------------------------------------------- real engine end to end


def test_real_engine_summary_on_inline_bundles():
    try:
        from test_uk_engine import make_bundle as engine_bundle
        from test_uk_engine import make_ref

        from povcalc.uk.spec import build_uk_presets
    except Exception as exc:
        pytest.skip(f"engine test helpers unavailable: {exc}")
    ref = make_ref()
    bundles = {y: engine_bundle(year=y) for y in (2024, 2025)}
    s = ex.build_uk_summary(
        bundles,
        ref=ref,
        presets=build_uk_presets(ref["methods"]),
        disclosure=count_rule(1),
    )
    p = s["presets"]["2024"]
    assert p["hbai_relative_bhc"]["all_pct"] is not None
    assert (
        p["pre_tax_benefit"]["line_week"]
        == p["hbai_relative_bhc"]["line_week"]
    )
    shapley = s["shapley_hbai_to_smc"]["2024"]
    assert shapley["median_years"] == [2024]
    assert any("1 of 3 years" in n for n in shapley["notices"])
    assert all(
        v == 0 for v in s["bhc_to_ahc_bridges"]["2024"]["end_diff_pp"].values()
    )
    for mode_out in (s["tax_benefit_waterfalls"]["2024"],):
        assert all(v == 0 for v in mode_out["end_diff_pp"].values())
    resid = s["shapley_hbai_to_smc"]["2024"]["efficiency_residual_pp"]
    assert all(abs(v) < 1e-9 for v in resid.values())
    json.dumps(s, allow_nan=False)
