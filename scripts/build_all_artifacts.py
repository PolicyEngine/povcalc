"""Build all verified 5-year receipts and compact browser unit bundles.

Runs across CPS ASEC reference years 2021-2025 (survey years 2022-2026):
- Verifies diff == 0 on every core OPM and SPM microdata identity
- Computes 10-step OPM -> SPM bridges, 64-coalition Shapley decompositions,
  2021->2025 and 2022->2025 trend divergences, and Table 5 marginal effects
- Evaluates all built-in presets (OPM, OPM+, SPM, Consistent 2026-Methodology
  SPM, Census experimental variants, HHS FPL, HIPM) and 24-index inflation sweeps
- Writes ``povcalc/data/receipt_2021_2025.json``
- Writes ``web/public/data/summary.json``, ``web/public/data/reference.json``,
  and compact gzipped unit bundles ``web/public/data/units_YYYY.json.gz``

PolicyEngine US overlays come from the published set that the overlay
cache's CURRENT pointer names (``scripts/build_policyengine_overlays.py
publish``). Every year's overlays are loaded and checked before anything
is written: each file must have a manifest entry whose SHA-256 and row
count match the bytes read, hold its required columns with finite values,
and cover every CPS person. The take-up mode in summary.json comes from
the manifest. Before the first publish there is no pointer; the legacy
flat files are then accepted only while policyengine_us_build.json still
describes them, and summary.json labels them exactly as legacy.
``POVCALC_ALLOW_MISSING_OVERLAYS=1`` lets a local run go ahead without
some overlays and labels its outputs unpublished.

Usage:
    python scripts/build_all_artifacts.py
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Dict, List, Mapping

import numpy as np
import pandas as pd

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
    load_hipm_benchmarks,
    load_inflation_indices,
    load_opm_threshold_matrices,
    load_spm_base_thresholds,
    verify_microdata_identities,
    write_web_unit_bundle,
)
from povcalc.engine import (
    PE_OVERLAY_KINDS,
    PE_TAX_OVERLAY_YEARS,
    PE_TRANSFER_OVERLAY_YEARS,
    TAX_OVERLAY_COLUMNS,
    CachedOverlays,
    _unit_context,
    compute_resources,
    compute_thresholds,
    default_overlay_cache_dir,
    legacy_overlay_label,
    load_cached_overlays,
    pe_overlay_names,
)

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
PE_BUILD_IN = REPO / "povcalc" / "data" / "policyengine_us_build.json"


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
ALLOW_MISSING_ENV = "POVCALC_ALLOW_MISSING_OVERLAYS"
UNPUBLISHED_NOTE = (
    "POVCALC_ALLOW_MISSING_OVERLAYS=1: a local run; do not publish these "
    "outputs"
)
OVERLAY_KEY = ("PH_SEQ", "P_SEQ")
# Columns each PolicyEngine US overlay must hold for the measures and the
# web bundle (scripts/build_policyengine_overlays.py writes more).
PE_TRANSFER_REQUIRED = (
    "ssi",
    "tanf",
    "snap",
    "housing",
    "school_lunch",
    "liheap",
    "wic",
    "broadband",
)
PE_REQUIRED_COLUMNS: Dict[str, tuple] = {
    "policyengine_tax": OVERLAY_KEY + TAX_OVERLAY_COLUMNS,
    "policyengine_transfer": OVERLAY_KEY + PE_TRANSFER_REQUIRED,
    "policyengine_transfer_full_takeup": OVERLAY_KEY + PE_TRANSFER_REQUIRED,
}


def allow_missing_overlays() -> bool:
    """Whether this is a local run that may lack overlays (unpublished)."""
    return os.environ.get(ALLOW_MISSING_ENV) == "1"


def needed_overlays(ry: int, status: str | None) -> List[str]:
    """Overlays the published tables need for ``ry``.

    A published set also holds the full take-up transfer overlay.
    """
    need = ["taxsim"]
    if ry in PE_TAX_OVERLAY_YEARS:
        need.append("policyengine_tax")
    if ry in PE_TRANSFER_OVERLAY_YEARS:
        need.append("policyengine_transfer")
        if status == "published":
            need.append("policyengine_transfer_full_takeup")
    return need


def validate_year_overlays(
    ov: CachedOverlays, ry: int, allow_missing: bool = False
) -> List[str]:
    """Check one year's overlays before anything is written.

    A file read from a published set must have a manifest entry for this
    year, kind and mode whose SHA-256 and row count match what was read.
    Every PolicyEngine US overlay must hold its required columns with
    finite values. A missing overlay, or legacy flat files whose build
    policyengine_us_build.json no longer describes, fails unless
    ``allow_missing``; those problems are returned so the run can list
    them. Anything else always fails.
    """
    pe = ov.policyengine
    status = pe.get("status")
    names = pe_overlay_names(ry)
    pe_keys = [key for key in names if key in ov]
    fatal: List[str] = []
    excusable: List[str] = []
    missing = [k for k in needed_overlays(ry, status) if k not in ov]
    if missing:
        excusable.append(f"missing {missing}")
    if status == "published":
        listed = pe["manifest"].get("files") or {}
        for key in pe_keys:
            name = names[key]
            entry = listed.get(name)
            if entry is None:
                fatal.append(f"{name} has no manifest entry")
                continue
            if entry.get("sha256") != pe["sha256"].get(key):
                fatal.append(f"{name} does not match its manifest SHA-256")
            if entry.get("rows") != len(ov[key]):
                fatal.append(
                    f"{name} has {len(ov[key])} rows; the manifest says "
                    f"{entry.get('rows')}"
                )
            kind, mode = PE_OVERLAY_KINDS[key]
            if (
                entry.get("reference_year"),
                entry.get("kind"),
                entry.get("mode"),
            ) != (ry, kind, mode):
                fatal.append(f"{name}'s manifest entry is for another run")
    elif status == "legacy" and not pe.get("recognized"):
        excusable.append(
            f"flat PolicyEngine US overlays {sorted(pe['sha256'])}: "
            f"{pe.get('note')}"
        )
    elif status not in ("legacy", "none"):
        fatal.append(f"PolicyEngine US overlays have status {status!r}")
    for key in pe_keys:
        frame = ov[key]
        absent = [c for c in PE_REQUIRED_COLUMNS[key] if c not in frame]
        if absent:
            fatal.append(f"{names[key]} lacks columns {absent}")
        for col in PE_REQUIRED_COLUMNS[key]:
            if col not in frame:
                continue
            if not pd.api.types.is_numeric_dtype(frame[col]):
                fatal.append(f"{names[key]} column {col} is not numeric")
            elif not np.isfinite(frame[col].to_numpy(np.float64)).all():
                fatal.append(f"{names[key]} column {col} has missing values")
    if fatal or (excusable and not allow_missing):
        raise ValueError(
            f"RY{ry} overlays in {default_overlay_cache_dir()}: "
            + "; ".join(fatal + excusable)
        )
    return excusable


def check_overlay_persons(df: pd.DataFrame, ov: Mapping, ry: int) -> None:
    """Fail unless every keyed overlay holds every person in ``df``."""
    want = pd.MultiIndex.from_frame(df[list(OVERLAY_KEY)].astype(np.int64))
    for key, frame in ov.items():
        if not set(OVERLAY_KEY) <= set(frame.columns):
            continue
        got = pd.MultiIndex.from_frame(
            frame[list(OVERLAY_KEY)].astype(np.int64)
        )
        absent = want.difference(got)
        if len(absent):
            raise ValueError(
                f"RY{ry} {key} overlay lacks {len(absent)} CPS persons "
                f"(first: {list(absent[:3])})"
            )


def overlay_publication(
    overlays: Mapping[int, CachedOverlays],
    pe_build: Mapping,
    allow_missing: bool = False,
) -> dict:
    """Where the PolicyEngine US overlays came from, for summary.json.

    A published set gives its id, files and take-up modes from its
    manifest, and policyengine_us_build.json must describe that set.
    Recognized legacy flat files carry their exact legacy label. Years may
    not mix sets or statuses. With ``allow_missing`` the record is
    labelled unpublished and wraps what was read; otherwise any problem
    fails.
    """
    with_pe = {
        ry: ov.policyengine
        for ry, ov in overlays.items()
        if ov.policyengine.get("sha256")
    }
    statuses = sorted({pe.get("status") for pe in with_pe.values()})
    problems: List[str] = []
    if len(statuses) > 1:
        problems.append(f"years mix PolicyEngine US overlays {statuses}")
    status = statuses[0] if len(statuses) == 1 else "none"
    first = next(iter(with_pe.values()), {})
    record: dict = {"status": status if len(statuses) <= 1 else "mixed"}
    files: Dict[str, dict] = {}
    if status == "published" and len(statuses) == 1:
        set_ids = sorted({pe["set_id"] for pe in with_pe.values()})
        if len(set_ids) > 1:
            problems.append(f"years read different published sets {set_ids}")
        man = first["manifest"]
        takeup: Dict[str, str] = {}
        for ry, pe in with_pe.items():
            names = pe_overlay_names(ry)
            for key in pe["sha256"]:
                entry = pe["manifest"]["files"].get(names[key]) or {}
                files[names[key]] = {
                    k: entry.get(k)
                    for k in ("sha256", "rows", "mode", "takeup", "run_id")
                }
                if takeup.setdefault(key, entry.get("takeup")) != entry.get(
                    "takeup"
                ):
                    problems.append(f"{key} take-up modes differ by year")
        if pe_build.get("overlay_set") != first["set_id"] or pe_build.get(
            "version"
        ) != man.get("policyengine_us"):
            problems.append(
                "policyengine_us_build.json does not describe published set "
                f"{first['set_id']}; publish did not finish"
            )
        record.update(
            {
                "set_id": first["set_id"],
                "published_at": man.get("published_at"),
                "manifest_sha256": first.get("manifest_sha256"),
                "policyengine_us": man.get("policyengine_us"),
                "policyengine_core": man.get("policyengine_core"),
                "povcalc_commit": man.get("povcalc_commit"),
                "transfer_takeup": takeup.get("policyengine_transfer"),
                "transfer_takeup_by_overlay": {
                    k: v for k, v in takeup.items() if k != "policyengine_tax"
                },
                "school_meals_scope": man.get("school_meals_scope"),
                "soi_shares_by_year": man.get("soi_shares_by_year"),
                "files": files,
            }
        )
    elif status == "legacy" and len(statuses) == 1:
        for ry, pe in with_pe.items():
            names = pe_overlay_names(ry)
            for key, digest in pe["sha256"].items():
                files[names[key]] = {
                    "sha256": digest,
                    "rows": len(overlays[ry][key]),
                }
        if first.get("recognized") and first.get(
            "label"
        ) != legacy_overlay_label(pe_build):
            problems.append(
                "the legacy label differs from policyengine_us_build.json"
            )
        record.update(
            {
                "label": first.get("label"),
                "recognized": bool(first.get("recognized")),
                "transfer_takeup": first.get("transfer_takeup"),
                "school_meals_scope": first.get("school_meals_scope"),
                "files": files,
            }
        )
    if allow_missing:
        return {
            "status": "unpublished",
            "note": UNPUBLISHED_NOTE,
            "problems": problems,
            "overlays_read": record,
        }
    if problems:
        raise ValueError("PolicyEngine US overlays: " + "; ".join(problems))
    return record


def main() -> None:
    """Load and check every year's overlays, then build all artifacts.

    Unit bundles go to a temporary folder and move into place only after
    every year has been computed, so a failure writes nothing.
    """
    allow_missing = allow_missing_overlays()
    overlays = {ry: load_cached_overlays(ry) for ry in REFERENCE_YEARS}
    excused = {
        str(ry): validate_year_overlays(overlays[ry], ry, allow_missing)
        for ry in REFERENCE_YEARS
    }
    pe_build = json.loads(PE_BUILD_IN.read_text(encoding="utf-8"))
    publication = overlay_publication(overlays, pe_build, allow_missing)
    if allow_missing:
        publication["excused"] = {ry: p for ry, p in excused.items() if p}
    with tempfile.TemporaryDirectory(prefix="povcalc-units-") as tmp:
        build_artifacts(overlays, pe_build, publication, Path(tmp))


def build_artifacts(
    overlays: Mapping[int, CachedOverlays],
    pe_build: dict,
    publication: dict,
    bundle_dir: Path,
) -> None:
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
        ov = overlays[ry]
        check_overlay_persons(df, ov, ry)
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
                PovertyMeasure.from_preset(
                    "spm", transfer_source="policyengine"
                ),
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

        # 3-year pooled state poverty accumulator (2023-2025)
        if ry in (2023, 2024, 2025):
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
        if ry in (2024, 2025):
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
            pe_b: dict[str, float] = {}
            if "policyengine_transfer" in ov and "policyengine_tax" in ov:
                tr_ov = ov["policyengine_transfer"]
                tx_ov = ov["policyengine_tax"]
                pe_b = {
                    "snap": round(float(np.dot(tr_ov["snap"], pw)) / 1e9, 2),
                    "housing": round(
                        float(np.dot(tr_ov["housing"], pw)) / 1e9, 2
                    ),
                    "school_lunch": round(
                        float(np.dot(tr_ov["school_lunch"], pw)) / 1e9, 2
                    ),
                    "liheap": round(
                        float(np.dot(tr_ov["liheap"], pw)) / 1e9, 2
                    ),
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

        # Compact gzipped browser unit bundle, moved into place once every
        # year is done. Pass the checked overlays, keeping only frames with
        # one row per person as build_web_unit_bundle does for cached ones.
        b_path = bundle_dir / f"units_{ry}.json.gz"
        b_bytes = write_web_unit_bundle(
            df,
            b_path,
            overlays={k: v for k, v in ov.items() if len(v) == len(df)},
        )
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
            "policyengine_overlays": publication,
            "taxsim_repo": "PolicyEngine/taxsim",
            "taxsim_commit": "550e194",
            "taxsim_compile_date": "2026120313",
            "taxsim_law_through": 2025,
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

    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    for ry in REFERENCE_YEARS:
        name = f"units_{ry}.json.gz"
        shutil.move(str(bundle_dir / name), str(WEB_DATA_DIR / name))
    RECEIPT_OUT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT_OUT.write_text(
        json.dumps(payload, indent=1) + "\n", encoding="utf-8"
    )

    # Write compact web summary & reference tables
    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    (WEB_DATA_DIR / "summary.json").write_text(
        json.dumps(payload, separators=(",", ":")), encoding="utf-8"
    )
    opm_mats = {
        str(yr): {f"{n}|{k}|{int(e)}": v for (n, k, e), v in mat.items()}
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
        "hipm_benchmarks": load_hipm_benchmarks(),
        "ce_components": load_ce_components(),
    }
    (WEB_DATA_DIR / "reference.json").write_text(
        json.dumps(web_ref, separators=(",", ":")), encoding="utf-8"
    )
    print(
        f"Verified {total_persons:,} rows across {len(REFERENCE_YEARS)} years (0 core mismatches). "
        f"Total gzipped unit bundles: {sum(bundle_sizes.values()) / 1e6:.2f} MB."
    )


if __name__ == "__main__":
    main()
