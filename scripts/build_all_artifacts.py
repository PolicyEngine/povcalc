"""Build all verified 5-year receipts and compact browser unit bundles.

Runs across CPS ASEC reference years 2021-2025 (survey years 2022-2026):
- Verifies diff == 0 on every core OPM and SPM microdata identity
- Computes 10-step OPM -> SPM bridges, 64-coalition Shapley decompositions,
  2021->2025 and 2022->2025 trend divergences, and Table 5 marginal effects
- Evaluates all built-in presets (OPM, OPM+, SPM, Census experimental
  variants, HHS FPL, Pilot PPM) and 24-index inflation sweeps
- Writes ``povcalc/data/receipt_2021_2025.json``
- Writes ``web/public/data/summary.json``, ``web/public/data/reference.json``,
  and compact gzipped unit bundles ``web/public/data/units_YYYY.json.gz``

Usage:
    python scripts/build_all_artifacts.py
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path

from povcalc import (
    ASEC_RELEASES,
    PRESETS,
    REFERENCE_YEARS,
    PovertyMeasure,
    compute_marginal_element_effects,
    compute_opm_to_spm_bridge,
    compute_shapley_opm_to_spm,
    compute_trend_divergence,
    evaluate_inflation_index_sweep,
    evaluate_measure,
    load_asec_microdata,
    load_ce_components,
    load_fpl_guidelines,
    load_inflation_indices,
    load_opm_threshold_matrices,
    load_ppm_benchmarks,
    load_spm_base_thresholds,
    verify_microdata_identities,
    write_web_unit_bundle,
)
from povcalc.engine import load_cached_overlays

REPO = Path(__file__).resolve().parent.parent
RECEIPT_OUT = REPO / "povcalc" / "data" / "receipt_2021_2025.json"
WEB_DATA_DIR = REPO / "web" / "public" / "data"


def main() -> None:
    audits = {}
    bridges = {}
    shapleys = {}
    marginals = {}
    presets_by_year = {}
    model_comparisons = {}
    opm_sweeps_19 = {}
    spm_sweeps_19 = {}
    opm_sweeps = {}
    spm_sweeps = {}
    bundle_sizes = {}

    for ry in REFERENCE_YEARS:
        df = load_asec_microdata(ry)
        audit = verify_microdata_identities(df)
        if not audit.all_core_zero:
            raise AssertionError(
                f"RY{ry} failed diff == 0 microdata audit: {audit.to_dict()}"
            )
        audits[str(ry)] = audit.to_dict()
        bridges[str(ry)] = compute_opm_to_spm_bridge(df)
        shapleys[str(ry)] = compute_shapley_opm_to_spm(df)
        marginals[str(ry)] = compute_marginal_element_effects(df)
        presets_by_year[str(ry)] = {
            name: evaluate_measure(df, spec)
            for name, spec in PRESETS.items()
        }
        ov = load_cached_overlays(ry)
        mc: dict[str, object] = {}
        if "taxsim" in ov:
            mc["spm_taxsim"] = evaluate_measure(
                df,
                PovertyMeasure.from_preset("spm", tax_model="taxsim"),
                overlays={"tax": ov["taxsim"]},
            )
        if "policyengine_tax" in ov:
            mc["spm_policyengine_tax"] = evaluate_measure(
                df,
                PovertyMeasure.from_preset("spm", tax_model="policyengine"),
                overlays={"tax": ov["policyengine_tax"]},
            )
        if "policyengine_transfer" in ov:
            mc["spm_policyengine_transfers"] = evaluate_measure(
                df,
                PovertyMeasure.from_preset("spm", transfer_source="policyengine"),
                overlays={"transfer": ov["policyengine_transfer"]},
            )
        if "policyengine_tax" in ov and "policyengine_transfer" in ov:
            mc["spm_policyengine_all"] = evaluate_measure(
                df,
                PovertyMeasure.from_preset(
                    "spm",
                    tax_model="policyengine",
                    transfer_source="policyengine",
                ),
                overlays={
                    "tax": ov["policyengine_tax"],
                    "transfer": ov["policyengine_transfer"],
                },
            )
        model_comparisons[str(ry)] = mc
        opm_sweeps_19[str(ry)] = evaluate_inflation_index_sweep(
            df, preset="opm", anchor_year=2019
        )
        spm_sweeps_19[str(ry)] = evaluate_inflation_index_sweep(
            df, preset="spm", anchor_year=2019
        )
        opm_sweeps[str(ry)] = evaluate_inflation_index_sweep(
            df, preset="opm", anchor_year=2021
        )
        spm_sweeps[str(ry)] = evaluate_inflation_index_sweep(
            df, preset="spm", anchor_year=2021
        )

        # Write compact gzipped browser unit bundle
        b_path = WEB_DATA_DIR / f"units_{ry}.json.gz"
        b_bytes = write_web_unit_bundle(df, b_path)
        bundle_sizes[str(ry)] = b_bytes

        p = presets_by_year[str(ry)]
        ppm = p["ppm_pilot"]
        hipm = p["hipm"]
        print(
            f"RY{ry} (n={audit.n_persons:,}, 0-diff=OK, bundle={b_bytes/1e6:.2f} MB): "
            f"OPM={p['opm']['all_pct']:.2f}%, SPM={p['spm']['all_pct']:.2f}%, "
            f"HIPM={hipm['all_pct']:.2f}%, PPM={ppm['all_pct']:.2f}% "
            f"(unins: SPM={p['spm']['uninsured_pct']:.2f}%, "
            f"HIPM={hipm['uninsured_pct']:.2f}%, PPM={ppm['uninsured_pct']:.2f}%)"
        )

    trend_19_25 = compute_trend_divergence(shapleys["2019"], shapleys["2025"])
    trend_21_25 = compute_trend_divergence(shapleys["2021"], shapleys["2025"])
    trend_22_25 = compute_trend_divergence(shapleys["2022"], shapleys["2025"])

    total_persons = sum(audits[str(ry)]["n_persons"] for ry in REFERENCE_YEARS)
    payload = {
        "generated_by": "scripts/build_all_artifacts.py",
        "generated_on": datetime.date.today().isoformat(),
        "versions": {
            "povcalc": "0.1.0",
            "policyengine_us": "1.822.5",
            "microcosm_release": "microcosm-us-2024-national",
            "microcosm_build": "populace-us-2024-spm-20260915",
        },
        "reference_years": list(REFERENCE_YEARS),
        "total_person_rows_verified": total_persons,
        "all_years_core_zero": all(
            audits[str(ry)]["all_core_zero"] for ry in REFERENCE_YEARS
        ),
        "inputs": {str(ry): ASEC_RELEASES[ry] for ry in REFERENCE_YEARS},
        "web_bundle_bytes": bundle_sizes,
        "microdata_audits": audits,
        "opm_to_spm_bridges": bridges,
        "shapley_opm_to_spm": shapleys,
        "trend_divergence": {
            "2019_to_2025": trend_19_25,
            "2021_to_2025": trend_21_25,
            "2022_to_2025": trend_22_25,
        },
        "marginal_element_effects": marginals,
        "presets": presets_by_year,
        "model_comparisons": model_comparisons,
        "inflation_sweeps_from_2019": {
            "opm": opm_sweeps_19,
            "spm_anchored": spm_sweeps_19,
        },
        "inflation_sweeps_from_2021": {
            "opm": opm_sweeps,
            "spm_anchored": spm_sweeps,
        },
    }

    mc_cache = Path.home() / ".cache" / "povcalc" / "microcosm" / "microcosm_summary.json"
    if mc_cache.exists():
        payload["microcosm"] = json.loads(mc_cache.read_text(encoding="utf-8"))
    elif (WEB_DATA_DIR / "summary.json").exists():
        prev = json.loads((WEB_DATA_DIR / "summary.json").read_text(encoding="utf-8"))
        if "microcosm" in prev:
            payload["microcosm"] = prev["microcosm"]

    RECEIPT_OUT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT_OUT.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")

    # Write compact web summary & reference tables
    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    (WEB_DATA_DIR / "summary.json").write_text(
        json.dumps(payload, separators=(",", ":")), encoding="utf-8"
    )
    opm_mats = {
        str(yr): {
            f"{n}|{k}|{int(e)}": v for (n, k, e), v in mat.items()
        }
        for yr, mat in load_opm_threshold_matrices().items()
    }
    web_ref = {
        "reference_years": list(REFERENCE_YEARS),
        "inflation_indices": load_inflation_indices(),
        "opm_thresholds": opm_mats,
        "fpl_guidelines": {
            str(yr): v for yr, v in load_fpl_guidelines().items()
        },
        "spm_base_thresholds": {
            str(yr): {str(k): v for k, v in d.items()}
            for yr, d in load_spm_base_thresholds().items()
        },
        "ppm_benchmarks": load_ppm_benchmarks(),
        "ce_components": load_ce_components(),
    }
    (WEB_DATA_DIR / "reference.json").write_text(
        json.dumps(web_ref, separators=(",", ":")), encoding="utf-8"
    )
    print(
        f"Verified {total_persons:,} rows across {len(REFERENCE_YEARS)} years (0 core mismatches). "
        f"Total gzipped unit bundles: {sum(bundle_sizes.values())/1e6:.2f} MB."
    )


if __name__ == "__main__":
    main()
