"""Build verified receipts and compact browser unit bundles.

Runs across CPS ASEC reference years 2018-2025 (survey years 2019-2026):
- Verifies diff == 0 on every core OPM and SPM microdata identity
- Computes 10-step OPM -> SPM bridges, 64-coalition Shapley decompositions,
  2021->2025 and 2022->2025 trend divergences, and Table 5 marginal effects
- Evaluates all built-in presets (OPM, OPM+, SPM, Consistent 2026-Methodology
  SPM, Census experimental variants, HHS FPL, HIPM) and 25-index inflation sweeps
- Writes ``povcalc/data/receipt_2021_2025.json``
- Writes ``web/public/data/summary.json``, ``web/public/data/reference.json``,
  and compact gzipped unit bundles ``web/public/data/units_YYYY.json.gz``
- Adds the 2009-2017 rates to ``summary.json`` under ``historical_series``,
  from ``povcalc/data/historical_receipt_2009_2017.json`` (which
  ``scripts/build_historical_2009_2017.py`` writes) and
  ``povcalc/data/trend_comparability.json``

Usage:
    python scripts/build_all_artifacts.py

For changes confined to preset evaluation or reference tables, use
--presets-only to refresh the receipt, summary and reference from the
same verified inputs without rebuilding units, overlays or decompositions.

After a new historical receipt or comparability note, use --historical-only.
After correcting KNOWN_LIMITS in build_policyengine_overlays.py, use
--limits-only. Either one rewrites the receipt and summary with today's
``historical_series`` and limits. Neither reads microdata, changes a
2018-2025 figure or touches ``reference.json``.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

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
    verify_microdata_identities,
    write_web_unit_bundle,
)
from povcalc.asec import CORRECTED_SPM_EXTRACTS, require_corrected_spm
from povcalc.engine import (
    PE_TAX_OVERLAY_YEARS,
    PE_TRANSFER_OVERLAY_YEARS,
    _unit_context,
    compute_resources,
    compute_thresholds,
    default_overlay_cache_dir,
    load_cached_overlays,
)
from povcalc.export import build_web_reference
from povcalc.historical import HISTORICAL_YEARS
from povcalc.reference import load_trend_comparability
from scripts.build_policyengine_overlays import KNOWN_LIMITS

FIPS_TO_STATE = {
    1: ("AL", "Alabama"),
    2: ("AK", "Alaska"),
    4: ("AZ", "Arizona"),
    5: ("AR", "Arkansas"),
    6: ("CA", "California"),
    8: ("CO", "Colorado"),
    9: ("CT", "Connecticut"),
    10: ("DE", "Delaware"),
    11: ("DC", "District of Columbia"),
    12: ("FL", "Florida"),
    13: ("GA", "Georgia"),
    15: ("HI", "Hawaii"),
    16: ("ID", "Idaho"),
    17: ("IL", "Illinois"),
    18: ("IN", "Indiana"),
    19: ("IA", "Iowa"),
    20: ("KS", "Kansas"),
    21: ("KY", "Kentucky"),
    22: ("LA", "Louisiana"),
    23: ("ME", "Maine"),
    24: ("MD", "Maryland"),
    25: ("MA", "Massachusetts"),
    26: ("MI", "Michigan"),
    27: ("MN", "Minnesota"),
    28: ("MS", "Mississippi"),
    29: ("MO", "Missouri"),
    30: ("MT", "Montana"),
    31: ("NE", "Nebraska"),
    32: ("NV", "Nevada"),
    33: ("NH", "New Hampshire"),
    34: ("NJ", "New Jersey"),
    35: ("NM", "New Mexico"),
    36: ("NY", "New York"),
    37: ("NC", "North Carolina"),
    38: ("ND", "North Dakota"),
    39: ("OH", "Ohio"),
    40: ("OK", "Oklahoma"),
    41: ("OR", "Oregon"),
    42: ("PA", "Pennsylvania"),
    44: ("RI", "Rhode Island"),
    45: ("SC", "South Carolina"),
    46: ("SD", "South Dakota"),
    47: ("TN", "Tennessee"),
    48: ("TX", "Texas"),
    49: ("UT", "Utah"),
    50: ("VT", "Vermont"),
    51: ("VA", "Virginia"),
    53: ("WA", "Washington"),
    54: ("WV", "West Virginia"),
    55: ("WI", "Wisconsin"),
    56: ("WY", "Wyoming"),
}

REPO = Path(__file__).resolve().parent.parent
RECEIPT_OUT = REPO / "povcalc" / "data" / "receipt_2021_2025.json"
HISTORICAL_IN = REPO / "povcalc" / "data" / "historical_receipt_2009_2017.json"
HISTORICAL_KEY = "historical_series"
# Receipt rate names, and the names the 2018-2025 presets use for them.
HISTORICAL_RATES = {
    "all_pct": "all_pct",
    "child_pct": "child_pct",
    "working_age_pct": "working_age_pct",
    "senior_pct": "older_adult_pct",
    "poor_thousands": "poor_thousands",
}
# What the receipt also holds for each year and the site leaves out.
UNPUBLISHED_HISTORICAL = {"official_plus_file_flag", "tax_aggregates_billions"}
PE_BUILD_IN = REPO / "povcalc" / "data" / "policyengine_us_build.json"
TAXSIM_BUILD_IN = REPO / "povcalc" / "data" / "taxsim_build.json"


def policyengine_us_label(build: dict) -> str:
    """Short policyengine-us label for the site and summary.json.

    A release plus later upstream commits reads
    ``"<base_release> + <n> <short_label> commits (<upstream_commit>)"``, e.g.
    ``"1.822.5 + 2 MD CCS commits (a03e82e)"``; any other editable or local
    checkout reads ``"<version> (editable checkout <commit>)"``.
    """
    version = build.get("base_release") or build["version"]
    extra = build.get("extra_commits") or {}
    upstream = build.get("upstream_commit")
    if upstream and extra.get("count"):
        n = int(extra["count"])
        short = extra.get("short_label") or "upstream"
        noun = "commit" if n == 1 else "commits"
        return f"{version} + {n} {short} {noun} ({upstream})"
    if build.get("editable") or build.get("local_checkout"):
        commit = build.get("commit") or "commit not recorded"
        return f"{version} (editable checkout {commit})"
    return version


WEB_DATA_DIR = REPO / "web" / "public" / "data"


def check_overlays(
    folder: Path, build: dict, taxsim_build: dict | None = None
) -> None:
    """Require every published comparison and the recorded overlay files."""
    pe_hashes = build.get("overlays", {})
    ts_hashes = (taxsim_build or {}).get("overlays", {})
    problems = []
    if build.get("failed_checks"):
        problems.append("PolicyEngine overlay checks failed")
    for model, years in (
        ("taxsim", REFERENCE_YEARS),
        ("policyengine_tax", PE_TAX_OVERLAY_YEARS),
        ("policyengine_transfer", PE_TRANSFER_OVERLAY_YEARS),
    ):
        for year in years:
            path = folder / f"{model}_{year}.csv.gz"
            if not path.is_file():
                problems.append(f"Missing {path.name}")
                continue
            hashes = ts_hashes if model == "taxsim" else pe_hashes
            if model == "taxsim" and taxsim_build is None:
                continue
            if path.name not in hashes:
                problems.append(f"No recorded SHA-256 for {path.name}")
                continue
            with path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            if digest != hashes[path.name]:
                problems.append(f"SHA-256 mismatch for {path.name}")
    if problems:
        raise ValueError("\n".join(problems))


def _is_finite_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def check_historical_numbers(receipt: dict, measures: dict) -> None:
    """Stop unless the receipt holds every number the site shows, and no more.

    The chart joins the years on either side of a missing rate, so a gap here
    would reach readers as a drawn line.
    """
    years = [str(year) for year in HISTORICAL_YEARS]
    shown = {measure["receipt_key"] for measure in measures.values()}
    series, audits = receipt["series"], receipt["microdata_audits"]
    problems = [
        f"unknown year {year}"
        for year in dict.fromkeys([*series, *audits])
        if year not in years
    ]
    for year in years:
        rates = series.get(year, {})
        problems += [
            f"unknown measure {key} in {year}"
            for key in rates
            if key not in shown | UNPUBLISHED_HISTORICAL
        ]
        numbers = {
            f"{key} {field}": rates.get(key, {}).get(field)
            for key in sorted(shown)
            for field in HISTORICAL_RATES
        }
        numbers["n_persons"] = audits.get(year, {}).get("n_persons")
        problems += [
            f"{name} in {year} is {value!r}"
            for name, value in numbers.items()
            if not _is_finite_number(value)
        ]
    if problems:
        raise ValueError(
            "The historical receipt has missing or unexpected values: "
            + "; ".join(problems)
        )


def historical_series() -> dict:
    """Return the 2009-2017 rates and comparability notes for the site.

    Each year's rates use the 2018-2025 presets' field names, so the site
    reads both spans the same way.
    """
    raw = HISTORICAL_IN.read_bytes()
    receipt = json.loads(raw)
    notes = load_trend_comparability()
    if not receipt["all_years_core_zero"]:
        raise ValueError("The historical receipt has identity mismatches")
    if receipt["reference_years"] != list(HISTORICAL_YEARS):
        raise ValueError("The historical receipt covers other years")
    check_historical_numbers(receipt, notes["measures"])
    return {
        "generated_by": receipt["generated_by"],
        "generated_on": receipt["generated_on"],
        "receipt": HISTORICAL_IN.relative_to(REPO).as_posix(),
        "receipt_sha256": hashlib.sha256(raw).hexdigest(),
        "versions": receipt["versions"],
        "reference_years": receipt["reference_years"],
        "person_records": {
            year: audit["n_persons"]
            for year, audit in receipt["microdata_audits"].items()
        },
        "measures": notes["measures"],
        "series": {
            year: {
                key: {
                    name: rates[measure["receipt_key"]][field]
                    for field, name in HISTORICAL_RATES.items()
                }
                for key, measure in notes["measures"].items()
            }
            for year, rates in receipt["series"].items()
        },
        "comparability": {
            key: value for key, value in notes.items() if key != "measures"
        },
    }


def publish_limits(versions: dict) -> dict:
    """Publish today's known limits in place of the build record's copy.

    A build record keeps the limits as its run wrote them, so a correction
    made since then would otherwise appear beside the text it corrects.
    """
    build = dict(versions["policyengine_us_build"])
    build.pop("known_limits", None)
    return {
        **versions,
        "policyengine_us_build": build,
        "policyengine_us_known_limits": KNOWN_LIMITS,
    }


def write_summary(payload: dict) -> None:
    """Write the receipt and summary.json, the two files with the limits.

    The summary also carries the 2009-2017 series, which has its own receipt.
    """
    # Check the historical receipt before replacing either file.
    history = historical_series()
    payload = {**payload, "versions": publish_limits(payload["versions"])}
    RECEIPT_OUT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT_OUT.write_text(
        json.dumps(payload, indent=1) + "\n", encoding="utf-8"
    )

    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    (WEB_DATA_DIR / "summary.json").write_text(
        json.dumps(
            {**payload, HISTORICAL_KEY: history}, separators=(",", ":")
        ),
        encoding="utf-8",
    )


def write_aggregates(payload: dict) -> None:
    write_summary(payload)
    write_reference(build_web_reference())


def write_reference(reference: dict) -> None:
    (WEB_DATA_DIR / "reference.json").write_text(
        json.dumps(reference, separators=(",", ":")),
        encoding="utf-8",
    )


def read_aggregates() -> dict:
    """Return the receipt, or stop if the summary holds other values."""
    payload = json.loads(RECEIPT_OUT.read_text(encoding="utf-8"))
    summary = json.loads(
        (WEB_DATA_DIR / "summary.json").read_text(encoding="utf-8")
    )
    summary.pop(HISTORICAL_KEY, None)
    if payload != summary:
        raise ValueError("Receipt and summary differ. Run the full build.")
    return payload


def asec_inputs(year):
    inputs = dict(ASEC_RELEASES[year])
    if year in CORRECTED_SPM_EXTRACTS:
        inputs["corrected_extract"] = CORRECTED_SPM_EXTRACTS[year]
    return inputs


def refresh_presets() -> None:
    """Recompute presets while retaining the original full build metadata."""
    payload = read_aggregates()
    for year in REFERENCE_YEARS:
        key = str(year)
        df = load_asec_microdata(year)
        audit = verify_microdata_identities(df)
        if (
            payload["inputs"][key] != asec_inputs(year)
            or not audit.all_core_zero
            or audit.to_dict() != payload["microdata_audits"][key]
        ):
            raise ValueError(
                f"CPS inputs or audit changed for {year}. Run the full build."
            )
        presets = payload["presets"][key]
        for name, spec in PRESETS.items():
            result = evaluate_measure(df, spec)
            if result != presets[name]:
                print(
                    f"{year} {name}: {presets[name]['all_pct']} -> {result['all_pct']}",
                    flush=True,
                )
                presets[name] = result
        del df
    write_aggregates(payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    only = parser.add_mutually_exclusive_group()
    only.add_argument("--presets-only", action="store_true")
    only.add_argument("--historical-only", action="store_true")
    only.add_argument("--limits-only", action="store_true")
    args = parser.parse_args()
    if args.presets_only:
        refresh_presets()
        return
    if args.historical_only or args.limits_only:
        write_summary(read_aggregates())
        return
    pe_build = json.loads(PE_BUILD_IN.read_text(encoding="utf-8"))
    taxsim_build = json.loads(TAXSIM_BUILD_IN.read_text(encoding="utf-8"))
    cache = default_overlay_cache_dir()
    check_overlays(cache, pe_build, taxsim_build)
    historical_series()  # Stop now if the historical receipt is unusable.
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
    # Accumulators for 3-year pooled state poverty (2023-2025) and 2024-2025 transfer calibration ($B)
    state_acc: dict[str, dict[int, list[float]]] = {
        m: {f: [0.0, 0.0] for f in FIPS_TO_STATE}
        for m in ("opm", "spm", "hipm")
    }
    cps_transfer_billions: dict[str, dict[str, dict[str, float]]] = {}

    for ry in REFERENCE_YEARS:
        df = load_asec_microdata(ry)
        require_corrected_spm(df, ry)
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
            name: evaluate_measure(df, spec) for name, spec in PRESETS.items()
        }
        ov = load_cached_overlays(ry, cache)
        mc: dict[str, object] = {}
        mc["spm_taxsim"] = evaluate_measure(
            df,
            PovertyMeasure.from_preset("spm", tax_model="taxsim"),
            overlays={"tax": ov["taxsim"]},
        )
        if ry in PE_TAX_OVERLAY_YEARS:
            mc["spm_policyengine_tax"] = evaluate_measure(
                df,
                PovertyMeasure.from_preset("spm", tax_model="policyengine"),
                overlays={"tax": ov["policyengine_tax"]},
            )
        if ry in PE_TRANSFER_OVERLAY_YEARS:
            mc["spm_policyengine_transfers"] = evaluate_measure(
                df,
                PovertyMeasure.from_preset(
                    "spm", transfer_source="policyengine"
                ),
                overlays={"transfer": ov["policyengine_transfer"]},
            )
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

        # 3-year pooled state poverty accumulator (2023-2025)
        if ry in (2023, 2024, 2025):
            import numpy as np

            w_arr = df["weight"].to_numpy(dtype=np.float64)
            fips_arr = df["GESTFIPS"].to_numpy(dtype=np.int64)
            for m_key in ("opm", "spm", "hipm"):
                sp = PRESETS[m_key]
                msk = (
                    (df["POV_UNIV"] == 1).to_numpy()
                    if sp.exclude_unrelated_children_under_15
                    else np.ones(len(df), dtype=bool)
                )
                ctx = _unit_context(df, sp)
                res_v = compute_resources(df, sp, ctx=ctx)
                thr_v, _ = compute_thresholds(df, sp, ctx=ctx)
                poor_v = (res_v < thr_v).astype(np.float64)
                for f_code in FIPS_TO_STATE:
                    fm = msk & (fips_arr == f_code)
                    if fm.any():
                        state_acc[m_key][f_code][0] += float(
                            np.dot(poor_v[fm], w_arr[fm])
                        )
                        state_acc[m_key][f_code][1] += float(w_arr[fm].sum())

        # Aggregate weighted transfer dollars ($B) for 2024-2025 calibration audit
        if ry in PE_TRANSFER_OVERLAY_YEARS:
            import numpy as np

            u_first = ~df["SPM_ID"].duplicated(keep="first")
            u_df = df.loc[u_first]
            # Census uses SPM unit head weight (MARSUPWT/100 of SPM_HEAD==1, fallback first person)
            head_mask = df["SPM_HEAD"] == 1
            if head_mask.sum() == len(u_df):
                u_head = df.loc[head_mask]
            else:
                u_head = u_df
            uw = u_head["weight"].to_numpy(dtype=np.float64)
            pw = df["weight"].to_numpy(dtype=np.float64)
            rep_b = {
                "snap": round(
                    float(np.dot(u_head["SPM_SNAPSUB"], uw)) / 1e9, 2
                ),
                "housing": round(
                    float(np.dot(u_head["SPM_CAPHOUSESUB"], uw)) / 1e9, 2
                ),
                "school_lunch": round(
                    float(np.dot(u_head["SPM_SCHLUNCH"], uw)) / 1e9, 2
                ),
                "liheap": round(
                    float(np.dot(u_head["SPM_ENGVAL"], uw)) / 1e9, 2
                ),
                "wic": round(float(np.dot(u_head["SPM_WICVAL"], uw)) / 1e9, 2),
                "ssi": round(float(np.dot(df["SSI_VAL"], pw)) / 1e9, 2),
                "tanf": round(float(np.dot(df["PAW_VAL"], pw)) / 1e9, 2),
                "eitc": round(float(np.dot(u_head["SPM_EITC"], uw)) / 1e9, 2),
                "actc": round(float(np.dot(u_head["SPM_ACTC"], uw)) / 1e9, 2),
                "social_security": round(
                    float(np.dot(df["SS_VAL"], pw)) / 1e9, 2
                ),
            }
            tr_ov = ov["policyengine_transfer"]
            tx_ov = ov["policyengine_tax"]
            pe_b = {
                "snap": round(float(np.dot(tr_ov["snap"], pw)) / 1e9, 2),
                "housing": round(float(np.dot(tr_ov["housing"], pw)) / 1e9, 2),
                "school_lunch": round(
                    float(np.dot(tr_ov["school_lunch"], pw)) / 1e9, 2
                ),
                "liheap": round(float(np.dot(tr_ov["liheap"], pw)) / 1e9, 2),
                "wic": round(float(np.dot(tr_ov["wic"], pw)) / 1e9, 2),
                "ssi": round(float(np.dot(tr_ov["ssi"], pw)) / 1e9, 2),
                "tanf": round(float(np.dot(tr_ov["tanf"], pw)) / 1e9, 2),
                "eitc": round(float(np.dot(tx_ov["eitc"], pw)) / 1e9, 2),
                "actc": round(float(np.dot(tx_ov["actc"], pw)) / 1e9, 2),
                "social_security": rep_b["social_security"],
            }
            cps_transfer_billions[str(ry)] = {
                "cps_reported": rep_b,
                "pe_statutory": pe_b,
            }

        # Write compact gzipped browser unit bundle
        b_path = WEB_DATA_DIR / f"units_{ry}.json.gz"
        b_bytes = write_web_unit_bundle(df, b_path, overlays=ov)
        bundle_sizes[str(ry)] = b_bytes

        p = presets_by_year[str(ry)]
        hipm = p["hipm"]
        print(
            f"RY{ry} (n={audit.n_persons:,}, 0-diff=OK, bundle={b_bytes / 1e6:.2f} MB): "
            f"OPM={p['opm']['all_pct']:.2f}%, SPM={p['spm']['all_pct']:.2f}%, "
            f"HIPM={hipm['all_pct']:.2f}% "
            f"(unins: SPM={p['spm']['uninsured_pct']:.2f}%, "
            f"HIPM={hipm['uninsured_pct']:.2f}%)"
        )

    trend_18_25 = compute_trend_divergence(shapleys["2018"], shapleys["2025"])
    trend_19_25 = compute_trend_divergence(shapleys["2019"], shapleys["2025"])
    trend_21_25 = compute_trend_divergence(shapleys["2021"], shapleys["2025"])
    trend_22_25 = compute_trend_divergence(shapleys["2022"], shapleys["2025"])

    total_persons = sum(audits[str(ry)]["n_persons"] for ry in REFERENCE_YEARS)
    payload = {
        "generated_by": "scripts/build_all_artifacts.py",
        "generated_on": datetime.date.today().isoformat(),
        "versions": {
            "povcalc": "0.1.0",
            "policyengine_us": policyengine_us_label(pe_build),
            "policyengine_us_build": pe_build,
            "taxsim_repo": taxsim_build.get(
                "taxsim_repo", "PolicyEngine/taxsim"
            ),
            "taxsim_commit": taxsim_build["taxsim_commit"][:7],
            "taxsim_compile_date": taxsim_build.get(
                "taxsim_compile_date", "2026120313"
            ),
            "taxsim_law_through": taxsim_build.get("taxsim_law_through", 2025),
            "taxsim_build": taxsim_build,
        },
        "reference_years": list(REFERENCE_YEARS),
        "total_person_rows_verified": total_persons,
        "all_years_core_zero": all(
            audits[str(ry)]["all_core_zero"] for ry in REFERENCE_YEARS
        ),
        "inputs": {str(ry): asec_inputs(ry) for ry in REFERENCE_YEARS},
        "web_bundle_bytes": bundle_sizes,
        "microdata_audits": audits,
        "opm_to_spm_bridges": bridges,
        "shapley_opm_to_spm": shapleys,
        "trend_divergence": {
            "2018_to_2025": trend_18_25,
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
        "state_3yr_2023_2025": [
            {
                "fips": f_code,
                "abbr": abbr,
                "name": name,
                **{
                    f"{m_key}_pct": round(
                        (
                            state_acc[m_key][f_code][0]
                            / state_acc[m_key][f_code][1]
                        )
                        * 100.0,
                        2,
                    )
                    if state_acc[m_key][f_code][1] > 0
                    else 0.0
                    for m_key in ("opm", "spm", "hipm")
                },
            }
            for f_code, (abbr, name) in sorted(
                FIPS_TO_STATE.items(), key=lambda x: x[1][1]
            )
        ],
        "transfer_aggregates_billions": cps_transfer_billions,
    }

    write_aggregates(payload)
    print(
        f"Verified {total_persons:,} rows across {len(REFERENCE_YEARS)} years (0 core mismatches). "
        f"Total gzipped unit bundles: {sum(bundle_sizes.values()) / 1e6:.2f} MB."
    )


if __name__ == "__main__":
    main()
