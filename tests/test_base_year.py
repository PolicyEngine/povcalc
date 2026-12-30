from dataclasses import replace

import numpy as np
from test_engine_invariants import browser, cps_arrays
from test_povcalc import _synthetic_asec

from povcalc import (
    PRESETS,
    REFERENCE_YEARS,
    build_web_unit_bundle,
    compute_resources,
    inflation_factor,
    load_hipm_benchmarks,
)
from povcalc.export import build_web_reference


def test_only_gross_health_benefits_move_with_a_base_year():
    for year in REFERENCE_YEARS:
        frame = _synthetic_asec(year).assign(SPM_CAPHOUSESUB=12000)
        for spec in PRESETS.values():
            plain = compute_resources(frame, replace(spec, anchor_year=None))
            for base in REFERENCE_YEARS:
                expected = plain
                if spec.include_health_insurance_benefit:
                    index = load_hipm_benchmarks()["years"]
                    ratio = (
                        index[str(base)]["aca_silver_40_monthly"]
                        / index[str(year)]["aca_silver_40_monthly"]
                    )
                    scale = ratio * inflation_factor(
                        spec.inflation_index, base, year
                    )
                    benefit = np.round(frame.hipm_unit_hib)
                    expected = plain - benefit + np.round(benefit * scale)
                np.testing.assert_array_equal(
                    compute_resources(frame, replace(spec, anchor_year=base)),
                    expected,
                    err_msg=f"{year} {spec.name} from {base}",
                )


def test_current_base_keeps_resources_thresholds_and_status():
    for year in REFERENCE_YEARS:
        frame = _synthetic_asec(year).assign(SPM_CAPHOUSESUB=12000)
        for spec in PRESETS.values():
            plain = cps_arrays(frame, replace(spec, anchor_year=None))
            same = cps_arrays(frame, replace(spec, anchor_year=year))
            np.testing.assert_array_equal(
                same, plain, err_msg=f"{year} {spec.name}"
            )


def test_fully_insured_margin_is_identical_in_both_engines_for_every_base():
    frame = _synthetic_asec().query("SPM_NUMPER == 1").iloc[:1].copy()
    assert len(frame) == 1
    frame = frame.assign(
        hipm_unit_hin=8001.5,
        hipm_unit_hib=8001.5,
        hipm_unit_prem=0,
        hipm_unit_nonprem_moop=0,
    )
    bundle = build_web_unit_bundle(frame, overlays={})
    cases = []
    for year in REFERENCE_YEARS:
        insured = replace(PRESETS["hipm"], anchor_year=year)
        plain = replace(
            insured,
            include_health_insurance_need=False,
            include_health_insurance_benefit=False,
        )
        cases.extend([(bundle, plain), (bundle, insured)])
    pages = browser(build_web_reference(), cases)
    margins = []
    for (_, spec), page in zip(cases, pages, strict=True):
        resources, line, _ = cps_arrays(frame, spec)
        unit = page["unit_results"][0]
        assert unit["threshold"] == line[0]
        assert unit["resources"] == resources[0]
        margins.append(resources[0] - line[0])
    assert margins[::2] == margins[1::2]
