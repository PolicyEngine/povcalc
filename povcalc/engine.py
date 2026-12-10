"""Vectorized measure-agnostic poverty evaluator.

Evaluates any :class:`povcalc.spec.PovertyMeasure` across atomic sharing-unit
rules, composable resources, tax/transfer model overlays, and modular threshold
components (including OPM, OPM+, SPM, Consistent 2026-Methodology SPM,
Anchored SPM, Census NGA, No-MOOP, HHS FPL, HIPM, and arbitrary custom
combinations).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .asec import ASEC_RELEASES
from .household import (
    _betson_three_parameter_scale,
    build_household_frame,
)
from .reference import (
    CE_OTHER_NEEDS_MULTIPLIER,
    CE_REFERENCE_SHARE,
    alaska_hawaii_factors,
    inflation_factor,
    linear_per_person_scale,
    load_ce_components,
    load_fpl_guidelines,
    load_hipm_benchmarks,
    load_inflation_indices,
    load_spm_base_thresholds,
    lookup_fpl_guidelines,
    lookup_opm_thresholds,
    recover_acs_rent_index,
)
from .spec import PovertyMeasure

TENURE_CODE_TO_KEY: Dict[int, str] = {
    1: "owner_with_mortgage",
    2: "owner_without_mortgage",
    3: "renter",
}

TAX_OVERLAY_COLUMNS: Tuple[str, ...] = (
    "fedtax_bc",
    "eitc",
    "actc",
    "other_credits",
    "sttax",
    "fica",
)

# Person-level transfer overlay columns summed into resources. With
# transfer_source="policyengine" an overlay column replaces the CPS amount
# it names, so "tanf" replaces all of PAW_VAL. PolicyEngine US overlays
# (scripts/build_policyengine_overlays.py) therefore set "tanf" to
# PolicyEngine US's TANF plus the person's CPS PAW_VAL when PAW_TYP is 2
# (other assistance only), which keeps non-TANF assistance in resources;
# a PAW_TYP 3 amount counts wholly as TANF. Their "pe_tanf_only" and
# "cps_other_assistance" columns are diagnostics and stay out of this list.
TRANSFER_OVERLAY_COLUMNS: Tuple[str, ...] = (
    "ss",
    "ssi",
    "tanf",
    "ui",
    "wc",
    "csp_rec",
    "snap",
    "housing",
    "school_lunch",
    "liheap",
    "wic",
    "broadband",
)


def default_overlay_cache_dir() -> Path:
    env = os.environ.get("POVCALC_OVERLAY_CACHE")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "povcalc" / "overlays"


PE_TAX_OVERLAY_YEARS: Tuple[int, ...] = (2021, 2022, 2023, 2024, 2025)
PE_TRANSFER_OVERLAY_YEARS: Tuple[int, ...] = (2024, 2025)

# Published PolicyEngine US overlay sets. ``publish`` in
# scripts/build_policyengine_overlays.py writes each set into a fresh
# <cache>/sets/<set_id>/ folder with its manifest, writes
# policyengine_us_build.json, then replaces <cache>/CURRENT, a one-line
# file naming the set, in one atomic step (record first, pointer last).
# A set published from uncommitted povcalc code (``publish --allow-dirty``)
# never moves CURRENT: its pointer is <cache>/CURRENT-dirty, which only a
# caller that asks for it reads (``load_cached_overlays(dirty=True)``).
# TAXSIM overlays stay flat files in <cache>.
PE_OVERLAY_POINTER = "CURRENT"
PE_OVERLAY_DIRTY_POINTER = "CURRENT-dirty"
PE_OVERLAY_SETS_DIR = "sets"
PE_OVERLAY_MANIFEST = "policyengine_overlay_manifest.json"
PE_BUILD_RECORD = (
    Path(__file__).resolve().parent / "data" / "policyengine_us_build.json"
)
# The PolicyEngine builds every published overlay must come from. The
# overlay script stops before simulating with any other build.
PE_US_PIN = "2.184.2"
PE_CORE_PIN = "3.43.0"
# Flat PolicyEngine US overlays from before the first publish. The overlay
# script on main before PR 4 gave full take-up and valued school breakfast
# and lunch. policyengine_us_build.json records the build that made them,
# and the SHA-256 of each file it made (``legacy_overlays.sha256``), until
# ``publish`` rewrites it, after which it names an ``overlay_set``.
LEGACY_TRANSFER_TAKEUP = "full take-up"
LEGACY_TRANSFER_MODE = "full"
LEGACY_SCHOOL_MEALS_SCOPE = "school breakfast and lunch"

# Overlay key -> (kind, take-up mode) of the PolicyEngine US overlays.
PE_OVERLAY_KINDS: Dict[str, Tuple[str, str]] = {
    "policyengine_tax": ("tax", "reported"),
    "policyengine_transfer": ("transfer", "reported"),
    "policyengine_transfer_full_takeup": ("transfer", "full"),
}


def pe_overlay_filename(
    kind: str, reference_year: int, takeup: str = "reported"
) -> str:
    """File name of a PolicyEngine US overlay (the tax kind has one mode)."""
    if kind == "tax":
        return f"policyengine_tax_{reference_year}.csv.gz"
    if kind != "transfer":
        raise ValueError(f"Unknown overlay kind {kind!r}")
    if takeup == "full":
        return f"policyengine_transfer_full_takeup_{reference_year}.csv.gz"
    return f"policyengine_transfer_{reference_year}.csv.gz"


def pe_overlay_names(reference_year: int) -> Dict[str, str]:
    """The PolicyEngine US overlay files a reference year can have, by key."""
    out: Dict[str, str] = {}
    for key, (kind, takeup) in PE_OVERLAY_KINDS.items():
        years = (
            PE_TAX_OVERLAY_YEARS
            if kind == "tax"
            else PE_TRANSFER_OVERLAY_YEARS
        )
        if reference_year in years:
            out[key] = pe_overlay_filename(kind, reference_year, takeup)
    return out


def expected_pe_overlays(
    years: Optional[Sequence[int]] = None,
) -> List[Tuple[int, str, str]]:
    """(year, kind, mode) of every overlay a published set must hold.

    Tax 2021-2025 (reported mode only) and transfer 2024-2025 in both
    take-up modes; pass ``years`` to keep only some years.
    """
    if years is None:
        years = sorted(
            set(PE_TAX_OVERLAY_YEARS) | set(PE_TRANSFER_OVERLAY_YEARS)
        )
    out: List[Tuple[int, str, str]] = []
    for year in years:
        if year in PE_TAX_OVERLAY_YEARS:
            out.append((year, "tax", "reported"))
        if year in PE_TRANSFER_OVERLAY_YEARS:
            out.append((year, "transfer", "reported"))
            out.append((year, "transfer", "full"))
    return out


def read_build_record(path: Optional[Path] = None) -> Optional[dict]:
    """policyengine_us_build.json as a dict, or None if it cannot be read."""
    path = PE_BUILD_RECORD if path is None else Path(path)
    try:
        record = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def published_set_problems(
    published: Mapping,
    build_record: Optional[Mapping],
    expected: Optional[Sequence[Tuple[int, str, str]]] = None,
    dirty: bool = False,
) -> List[str]:
    """What keeps a published overlay set from use, as a list of problems.

    ``published`` is what ``published_overlay_set`` returns. The set must
    list, and hold, every overlay in ``expected`` (``expected_pe_overlays``
    by default), each from a run at the pinned PolicyEngine US and Core
    (``PE_US_PIN``, ``PE_CORE_PIN``) that read the CPS ASEC zip
    ``ASEC_RELEASES`` names now, and from committed povcalc code.
    ``build_record`` (policyengine_us_build.json) must name the set, its
    PolicyEngine US version and its povcalc commit: ``publish`` writes it
    before it moves CURRENT, so a record that names another set means
    publish did not finish, or that the record belongs to another checkout
    than the one that published (each checkout has its own record, and
    the cache is shared). With ``dirty`` (a caller that asked for the
    CURRENT-dirty set) uncommitted code is allowed and the record is not
    read, because a dirty publish never writes it. Reads the manifest and
    lists files; the bytes of each file are checked when it is read.
    """
    manifest = published.get("manifest") or {}
    set_id = published.get("set_id")
    set_dir = Path(published.get("set_dir") or ".")
    files = manifest.get("files") or {}
    problems: List[str] = []
    pins = {"policyengine_us": PE_US_PIN, "policyengine_core": PE_CORE_PIN}
    for field, pin in pins.items():
        if manifest.get(field) != pin:
            problems.append(
                f"the set records {field} {manifest.get(field)}; the pin is "
                f"{pin}"
            )
    if not dirty and manifest.get("povcalc_dirty") is not False:
        problems.append(
            "the set came from uncommitted povcalc code (or does not say)"
        )
    if expected is None:
        expected = expected_pe_overlays()
    for year, kind, mode in expected:
        name = pe_overlay_filename(kind, year, mode)
        entry = files.get(name)
        if not isinstance(entry, Mapping):
            problems.append(f"{name} is not in the set")
            continue
        if (
            entry.get("reference_year"),
            entry.get("kind"),
            entry.get("mode"),
        ) != (year, kind, mode):
            problems.append(f"{name}'s manifest entry is for another run")
        bound = entry.get("binding") or {}
        for field, pin in pins.items():
            if bound.get(field) != pin:
                problems.append(
                    f"{name}'s run used {field} {bound.get(field)}, not {pin}"
                )
        if not dirty and bound.get("povcalc_dirty") is not False:
            problems.append(f"{name}'s run used uncommitted povcalc code")
        release = ASEC_RELEASES.get(year) or {}
        if bound.get("asec_zip_sha256") != release.get("sha256"):
            problems.append(
                f"{name}'s run read CPS ASEC zip "
                f"{bound.get('asec_zip_sha256')}; povcalc reads "
                f"{release.get('sha256')} for {year}"
            )
        if not (set_dir / name).is_file():
            problems.append(f"{set_dir / name} is missing")
    if dirty:
        return problems
    record = build_record or {}
    if (
        record.get("overlay_set") != set_id
        or record.get("version") != manifest.get("policyengine_us")
        or record.get("povcalc_commit") != manifest.get("povcalc_commit")
        or record.get("povcalc_dirty") is not False
    ):
        problems.append(
            f"policyengine_us_build.json does not describe published set "
            f"{set_id} (it names {record.get('overlay_set')!r}): publish "
            "did not finish, or this checkout's record is not the one that "
            "publish wrote (commit or merge it here, or point "
            "POVCALC_OVERLAY_CACHE at another cache)"
        )
    return problems


def check_published_set(
    published: Mapping,
    build_record: Optional[Mapping],
    expected: Optional[Sequence[Tuple[int, str, str]]] = None,
    dirty: bool = False,
) -> None:
    """Fail unless ``published_set_problems`` finds nothing.

    ``load_cached_overlays`` (and so every caller that reads PolicyEngine
    US overlays from the cache without naming a folder:
    ``evaluate_measure`` and ``build_web_unit_bundle`` with no overlays)
    and scripts/build_all_artifacts.py all run this check. A caller that
    uses only TAXSIM overlays reads no PolicyEngine US set, so it skips
    the check (``implicit_cached_overlays``).
    """
    problems = published_set_problems(
        published, build_record, expected=expected, dirty=dirty
    )
    if problems:
        raise ValueError(
            f"PolicyEngine US overlay set {published.get('set_id')} in "
            f"{published.get('set_dir')} cannot be used: "
            + "; ".join(problems)
        )


class CachedOverlays(dict):
    """Overlay frames by key, with where the PolicyEngine US ones came from.

    ``policyengine["status"]`` is "published" (read through the cache's
    CURRENT pointer, with ``set_id``, ``set_dir``, ``manifest`` and
    ``pointer``, after ``check_published_set``; ``pointer`` is
    "CURRENT-dirty" and ``dirty`` True only for a caller that asked for the
    dirty set, and ``problems`` only for a caller that passed
    ``allow_problems``), "legacy" (flat files from before the first
    publish, with ``label``
    and ``build`` while policyengine_us_build.json still describes them
    and lists each file's SHA-256, and ``recognized`` False otherwise),
    "explicit" (flat files in
    a ``cache_dir`` the caller named), "not read" (a caller that passed
    ``policyengine=False``: no pointer, set or PolicyEngine US file was
    read) or "none" (no PolicyEngine US
    overlay). ``policyengine["sha256"]`` maps each PolicyEngine US key to
    the SHA-256 of the bytes read, so a caller can check them against the
    manifest.
    """

    def __init__(self, frames=(), policyengine: Optional[dict] = None):
        super().__init__(frames)
        self.policyengine: dict = dict(policyengine or {"status": "none"})


def legacy_overlay_label(build: Mapping) -> str:
    """The exact label of the flat overlays ``build`` made before publish."""
    built = f"policyengine-us {build.get('version')}"
    if build.get("commit"):
        built += f" + {build['commit']}"
    return (
        f"legacy overlays (no published set): {built}, "
        f"{LEGACY_TRANSFER_TAKEUP}, {LEGACY_SCHOOL_MEALS_SCOPE}"
    )


def legacy_overlay_provenance(
    build_path: Optional[Path] = None,
    files: Optional[Mapping[str, str]] = None,
) -> dict:
    """Describe flat PolicyEngine US overlays found with no published set.

    ``files`` maps each flat file name read to the SHA-256 of its bytes.
    ``policyengine_us_build.json`` describes them only while it names no
    ``overlay_set`` (the first ``publish`` rewrites it) and lists every one
    of them under ``legacy_overlays.sha256`` with that SHA-256. Otherwise,
    or if the record cannot be read, their build is unknown and
    ``recognized`` is False.
    """
    path = PE_BUILD_RECORD if build_path is None else Path(build_path)
    try:
        build = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        build = None

    def unknown(why: str) -> dict:
        return {
            "status": "legacy",
            "recognized": False,
            "label": None,
            "build": build,
            "note": f"{why}, so their build is unknown",
        }

    if not isinstance(build, dict) or build.get("overlay_set"):
        return unknown(
            f"{path.name} does not describe flat overlays (it is "
            "unreadable or names a published set)"
        )
    recorded = (build.get("legacy_overlays") or {}).get("sha256") or {}
    differ = sorted(
        name
        for name, digest in (files or {}).items()
        if recorded.get(name) != digest
    )
    if differ:
        return unknown(
            f"{differ} do not match the legacy overlays' SHA-256 in "
            f"{path.name}"
        )
    return {
        "status": "legacy",
        "recognized": True,
        "label": legacy_overlay_label(build),
        "build": build,
        "transfer_takeup": LEGACY_TRANSFER_TAKEUP,
        "transfer_mode": LEGACY_TRANSFER_MODE,
        "school_meals_scope": LEGACY_SCHOOL_MEALS_SCOPE,
    }


def published_overlay_set(
    base: Path, pointer_name: str = PE_OVERLAY_POINTER
) -> Optional[dict]:
    """The set that ``base``'s CURRENT pointer names, or None.

    ``pointer_name`` names another pointer (``PE_OVERLAY_DIRTY_POINTER``).
    A pointer that names a missing set or manifest fails; it never falls
    back to flat files. The manifest is parsed from the bytes it hashes.
    """
    pointer = Path(base) / pointer_name
    if not pointer.exists():
        return None
    set_id = pointer.read_text(encoding="utf-8").strip()
    if not set_id or "/" in set_id or "\\" in set_id or set_id[0] == ".":
        raise ValueError(f"{pointer} holds no valid set id: {set_id!r}")
    set_dir = Path(base) / PE_OVERLAY_SETS_DIR / set_id
    manifest_path = set_dir / PE_OVERLAY_MANIFEST
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"{pointer} names set {set_id}, but {manifest_path} is missing"
        )
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw.decode("utf-8"))
    if manifest.get("set_id") != set_id:
        raise ValueError(
            f"{manifest_path} is for set {manifest.get('set_id')!r}, "
            f"not {set_id!r}"
        )
    return {
        "status": "published",
        "pointer": pointer_name,
        "set_id": set_id,
        "set_dir": str(set_dir),
        "manifest": manifest,
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
    }


def _read_overlay_csv(path: Path) -> Tuple[pd.DataFrame, str]:
    """Read a gzipped overlay CSV and the SHA-256 of the bytes read."""
    raw = Path(path).read_bytes()
    frame = pd.read_csv(io.BytesIO(raw), compression="gzip")
    return frame, hashlib.sha256(raw).hexdigest()


def load_cached_overlays(
    reference_year: int,
    cache_dir: Optional[Path] = None,
    dirty: bool = False,
    allow_problems: bool = False,
    policyengine: bool = True,
) -> CachedOverlays:
    """Load supported precomputed TAXSIM / PolicyEngine overlays for ``reference_year``.

    TAXSIM 35 covers 2018-2025, PolicyEngine US tax overlays are gated to
    2021-2025 (50-state tax coverage verified via policyengine-taxsim), and
    PolicyEngine US transfer overlays are gated to 2024-2025.

    TAXSIM overlays are flat files in the cache. With no ``cache_dir``,
    PolicyEngine US overlays come from the published set that the cache's
    CURRENT pointer names, and only the files its manifest lists. The
    whole set must first pass ``check_published_set`` against
    policyengine_us_build.json (every year and kind present, the pins,
    committed code, a build record that names the set), and a file whose
    SHA-256 differs from its manifest entry fails. With no pointer they
    come from flat files, labelled legacy (see ``CachedOverlays``).
    ``dirty`` reads the set that CURRENT-dirty names instead (a set
    published from uncommitted code), for a local caller that asks for
    it; nothing reads it otherwise. A ``cache_dir`` the caller names is
    read as flat files only, so an old set kept there stays readable.

    ``allow_problems`` is for a local run whose outputs are labelled
    unpublished (scripts/build_all_artifacts.py under
    POVCALC_ALLOW_MISSING_OVERLAYS=1): a set that fails
    ``check_published_set`` is read anyway, its problems go into the
    provenance as ``problems``, and listed files absent from the set
    folder are skipped. A file whose SHA-256 differs from its manifest
    entry still fails. ``implicit_cached_overlays`` never passes it.

    ``policyengine=False`` reads the TAXSIM overlay alone, for a caller
    that uses no PolicyEngine US frame (``implicit_cached_overlays`` with
    only TAXSIM keys, or in a year with no PolicyEngine US overlays). It
    reads no pointer, set or PolicyEngine US file and runs no set check,
    so a set that fails ``check_published_set`` never stops a TAXSIM
    read; TAXSIM overlays keep their flat-file loading. The provenance
    status is then "not read".
    """
    explicit = cache_dir is not None
    if dirty and explicit:
        raise ValueError(
            "dirty=True reads the cache's CURRENT-dirty pointer; pass no "
            "cache_dir"
        )
    if dirty and not policyengine:
        raise ValueError(
            "dirty=True reads PolicyEngine US overlays; pass policyengine=True"
        )
    base = Path(cache_dir) if explicit else default_overlay_cache_dir()
    frames: Dict[str, pd.DataFrame] = {}
    taxsim = base / f"taxsim_{reference_year}.csv.gz"
    if taxsim.exists():
        frames["taxsim"] = pd.read_csv(taxsim)
    if not policyengine:
        return CachedOverlays(frames, {"status": "not read", "sha256": {}})
    names = pe_overlay_names(reference_year)
    pointer = PE_OVERLAY_DIRTY_POINTER if dirty else PE_OVERLAY_POINTER
    published = None if explicit else published_overlay_set(base, pointer)
    if dirty and published is None:
        raise FileNotFoundError(f"{base / pointer} does not exist")
    sha: Dict[str, str] = {}
    if published is not None:
        record = None if dirty else read_build_record()
        problems: List[str] = []
        if allow_problems:
            problems = published_set_problems(published, record, dirty=dirty)
        else:
            check_published_set(published, record, dirty=dirty)
        listed = published["manifest"].get("files") or {}
        folder = Path(published["set_dir"])
        for key, name in names.items():
            if allow_problems and not (folder / name).is_file():
                continue
            if name in listed:
                frames[key], sha[key] = _read_overlay_csv(folder / name)
                want = (listed[name] or {}).get("sha256")
                if sha[key] != want:
                    raise ValueError(
                        f"{folder / name} does not match its manifest "
                        f"SHA-256 (read {sha[key]}, manifest {want})"
                    )
        prov = {**published, "dirty": dirty, "sha256": sha}
        if allow_problems:
            prov["problems"] = problems
        return CachedOverlays(frames, prov)
    for key, name in names.items():
        if (base / name).exists():
            frames[key], sha[key] = _read_overlay_csv(base / name)
    if explicit:
        prov = {"status": "explicit", "cache_dir": str(base)}
    elif sha:
        prov = legacy_overlay_provenance(
            files={names[key]: digest for key, digest in sha.items()}
        )
    else:
        prov = {"status": "none"}
    return CachedOverlays(frames, {**prov, "sha256": sha})


def implicit_cached_overlays(
    reference_year: int,
    n_persons: int,
    keys: Optional[Sequence[str]] = None,
) -> Dict[str, pd.DataFrame]:
    """The cached overlays a caller that passed none may use.

    ``evaluate_measure`` and ``build_web_unit_bundle`` read the cache when
    they get no ``overlays``. They keep only frames with one row per
    person (``n_persons``). A kept PolicyEngine US frame among ``keys``
    (every kept frame when ``keys`` is None) must come from the published
    set (``load_cached_overlays`` runs ``check_published_set`` on the whole
    set, then checks each file's SHA-256) or from legacy flat files that
    policyengine_us_build.json describes. A set that fails the check,
    and flat files of unknown build, fail here; a caller can still pass
    frames as ``overlays`` itself. This never reads the CURRENT-dirty set.

    A caller that can use no PolicyEngine US overlay (``keys`` names only
    TAXSIM, or the year has no PolicyEngine US overlays) reads the TAXSIM
    overlay alone (``load_cached_overlays(policyengine=False)``): no
    PolicyEngine US frame comes back, so the set check does not apply,
    and a set that fails it does not stop the TAXSIM read.
    """
    names = pe_overlay_names(reference_year)
    pe_wanted = [k for k in (names if keys is None else keys) if k in names]
    cached = load_cached_overlays(reference_year, policyengine=bool(pe_wanted))
    kept = {k: v for k, v in cached.items() if len(v) == n_persons}
    pe = cached.policyengine
    known = pe.get("status") == "published" or (
        pe.get("status") == "legacy" and bool(pe.get("recognized"))
    )
    wanted = kept if keys is None else keys
    used = sorted(k for k in wanted if k in kept and k in PE_OVERLAY_KINDS)
    if used and not known:
        why = pe.get("note") or f"their status is {pe.get('status')!r}"
        raise ValueError(
            f"RY{reference_year} cached PolicyEngine US overlays {used} in "
            f"{default_overlay_cache_dir()} have no known build ({why}). "
            "Pass them as overlays= to use them anyway."
        )
    return kept


def _weighted_rate(poor: np.ndarray, weights: np.ndarray) -> float:
    total = float(weights.sum())
    if total == 0.0:
        return 0.0
    return float(np.dot(poor, weights) / total) * 100.0


def _nas_two_parameter_scale(
    adults: np.ndarray, kids: np.ndarray, p: float, f: float
) -> np.ndarray:
    """1995 NAS 2-parameter scale (A + p*K)^f normalized to 2A + 2K."""
    a = np.maximum(np.asarray(adults, dtype=np.float64), 0.0)
    k = np.maximum(np.asarray(kids, dtype=np.float64), 0.0)
    a = np.where((a == 0) & (k > 0), 1.0, a)
    ref = (2.0 + 2.0 * p) ** f
    return ((a + p * k) ** f) / ref


def _resolve_custom_unit_ids(
    df: pd.DataFrame, spec: PovertyMeasure
) -> pd.Series:
    """Construct exact sharing-unit IDs for arbitrary atomic pooling flags."""
    if spec.pool_related_subfamilies:
        base_id = df["opm_unit_id"].to_numpy(dtype=np.int64)
    elif "split_unit_id" in df.columns:
        base_id = df["split_unit_id"].to_numpy(dtype=np.int64)
    else:
        base_id = df["PH_SEQ"].to_numpy(dtype=np.int64) * 100 + df[
            "PF_SEQ"
        ].to_numpy(dtype=np.int64)
    merge_mask = np.zeros(len(df), dtype=bool)
    if spec.pool_cohabiting_partners:
        merge_mask |= df["SPM_WCOHABIT"].to_numpy() == 1
    if spec.pool_foster_children:
        merge_mask |= df["SPM_WFOSTER22"].to_numpy() == 1
    if spec.pool_unrelated_children_under_15:
        merge_mask |= df["SPM_WUI_LT15"].to_numpy() == 1
    spm_key = df["SPM_ID"].to_numpy(dtype=np.int64) + 10_000_000_000
    return pd.Series(np.where(merge_mask, spm_key, base_id), index=df.index)


def _frame_for_spec(df: pd.DataFrame, spec: PovertyMeasure) -> pd.DataFrame:
    if spec.is_household_unit:
        return build_household_frame(df)
    if df.attrs.get("povcalc_unit") == "household":
        raise ValueError(
            "A household frame requires a household specification."
        )
    return df


def _unit_mode(spec: PovertyMeasure) -> str:
    if spec.is_household_unit:
        return "household"
    if spec.is_full_cohabiting_unit:
        return "cohabiting"
    if spec.is_related_family_unit:
        return "related"
    return "custom"


def _unit_context(df: pd.DataFrame, spec: PovertyMeasure) -> Dict[str, object]:
    """Return unit-aggregated demographics and resource columns for ``spec``."""
    df = _frame_for_spec(df, spec)
    mode = _unit_mode(spec)
    if mode in ("household", "cohabiting"):
        return {
            "mode": mode,
            "unit_id": df["SPM_ID"],
            "nper": df["SPM_NUMPER"].to_numpy(dtype=np.int64),
            "kids": df["SPM_NUMKIDS"].to_numpy(dtype=np.int64),
            "adults": df["SPM_NUMADULTS"].to_numpy(dtype=np.int64),
            "hage": df["SPM_HAGE"].to_numpy(dtype=np.int64),
            "cash": df["rec_spm_totval"].to_numpy(dtype=np.float64),
            "ss": df["spm_ss"].to_numpy(dtype=np.float64),
            "ssi": df["spm_ssi"].to_numpy(dtype=np.float64),
            "tanf": df["spm_tanf"].to_numpy(dtype=np.float64),
            "ui": df["spm_ui"].to_numpy(dtype=np.float64),
            "wc": df["spm_wc"].to_numpy(dtype=np.float64),
            "csp_rec": df["spm_csp_rec"].to_numpy(dtype=np.float64),
            "reported_snap": df["spm_reported_snap"].to_numpy(
                dtype=np.float64
            ),
            "reported_liheap": df["spm_reported_liheap"].to_numpy(
                dtype=np.float64
            ),
            "fedtax_bc": df["SPM_FEDTAXBC"].to_numpy(dtype=np.float64),
            "eitc": df["SPM_EITC"].to_numpy(dtype=np.float64),
            "actc": df["SPM_ACTC"].to_numpy(dtype=np.float64),
            "other_credits": df["spm_other_credits"].to_numpy(
                dtype=np.float64
            ),
            "sttax": df["rec_spm_sttax"].to_numpy(dtype=np.float64),
            "fica": df["rec_spm_fica"].to_numpy(dtype=np.float64),
            "moop": df["SPM_MEDXPNS"].to_numpy(dtype=np.float64),
            "hin": df["hipm_unit_hin"].to_numpy(dtype=np.float64),
            "hib": df["hipm_unit_hib"].to_numpy(dtype=np.float64),
            "prem": df["hipm_unit_prem"].to_numpy(dtype=np.float64),
            "nonprem_moop": df["hipm_unit_nonprem_moop"].to_numpy(
                dtype=np.float64
            ),
            "three_param_eq": df["SPM_EQUIVSCALE"].to_numpy(dtype=np.float64),
        }

    if mode == "related":
        nper = df["rec_opm_nper"].to_numpy(dtype=np.int64)
        kids = df["rec_opm_relu18"].to_numpy(dtype=np.int64)
        kids_raw = df["rec_opm_relu18_raw"].to_numpy(dtype=np.int64)
        adults = np.maximum(nper - kids_raw, 1)
        return {
            "mode": mode,
            "unit_id": df["opm_unit_id"],
            "nper": nper,
            "kids": kids,
            "adults": adults,
            "hage": df["rec_opm_head_age"].to_numpy(dtype=np.int64),
            "cash": df["rec_opm_raw21_sum"].to_numpy(dtype=np.float64),
            "ss": df["opm_ss"].to_numpy(dtype=np.float64),
            "ssi": df["opm_ssi"].to_numpy(dtype=np.float64),
            "tanf": df["opm_tanf"].to_numpy(dtype=np.float64),
            "ui": df["opm_ui"].to_numpy(dtype=np.float64),
            "wc": df["opm_wc"].to_numpy(dtype=np.float64),
            "csp_rec": df["opm_csp_rec"].to_numpy(dtype=np.float64),
            "reported_snap": df["opm_reported_snap"].to_numpy(
                dtype=np.float64
            ),
            "reported_liheap": df["opm_reported_liheap"].to_numpy(
                dtype=np.float64
            ),
            "fedtax_bc": df["opm_fedtax_bc"].to_numpy(dtype=np.float64),
            "eitc": df["opm_eitc"].to_numpy(dtype=np.float64),
            "actc": df["opm_actc"].to_numpy(dtype=np.float64),
            "other_credits": df["opm_other_credits"].to_numpy(
                dtype=np.float64
            ),
            "sttax": df["opm_sttax"].to_numpy(dtype=np.float64),
            "fica": df["opm_fica"].to_numpy(dtype=np.float64),
            "moop": df["opm_moop"].to_numpy(dtype=np.float64),
            "hin": df["opm_unit_hin"].to_numpy(dtype=np.float64),
            "hib": df["opm_unit_hib"].to_numpy(dtype=np.float64),
            "prem": df["opm_unit_prem"].to_numpy(dtype=np.float64),
            "nonprem_moop": df["opm_unit_nonprem_moop"].to_numpy(
                dtype=np.float64
            ),
            "three_param_eq": _betson_three_parameter_scale(adults, kids_raw),
        }

    # Dynamic atomic unit aggregation for arbitrary partial pooling flags
    uid = _resolve_custom_unit_ids(df, spec)
    grp = df.groupby(uid, sort=False)
    nper = grp["P_SEQ"].transform("count").to_numpy(dtype=np.int64)
    if "A_FAMREL" in df.columns and (df["A_FAMTYP"] == 3).any():
        is_kid = (
            (df["A_AGE"].to_numpy() < 18) & (df["A_FAMREL"].to_numpy() == 3)
        ).astype(np.int64)
        is_head = df["A_FAMREL"].isin([0, 1])
        hage = (
            df["A_AGE"]
            .where(is_head, -1)
            .groupby(uid)
            .transform("max")
            .to_numpy(dtype=np.int64)
        )
    else:
        is_kid = (df["A_AGE"].to_numpy() < 18).astype(np.int64)
        hage = grp["A_AGE"].transform("max").to_numpy(dtype=np.int64)
    kids_raw = (
        pd.Series(is_kid, index=df.index)
        .groupby(uid)
        .transform("sum")
        .to_numpy(dtype=np.int64)
    )
    kids = np.minimum(kids_raw, np.maximum(nper - 1, 0))
    adults = np.maximum(nper - kids_raw, 1)
    fed_ac = grp["FEDTAX_AC"].transform("sum").to_numpy(dtype=np.float64)
    fed_bc = grp["FEDTAX_BC"].transform("sum").to_numpy(dtype=np.float64)
    eitc = grp["EIT_CRED"].transform("sum").to_numpy(dtype=np.float64)
    actc = grp["ACTC_CRD"].transform("sum").to_numpy(dtype=np.float64)
    hh_nper = (
        df.groupby("PH_SEQ")["P_SEQ"]
        .transform("count")
        .to_numpy(dtype=np.float64)
    )
    u_share = nper.astype(np.float64) / np.where(hh_nper > 0, hh_nper, 1.0)
    rep_snap = np.round(df["HFDVAL"].to_numpy(dtype=np.float64) * u_share)
    rep_liheap = np.round(df["HENGVAL"].to_numpy(dtype=np.float64) * u_share)
    return {
        "mode": mode,
        "unit_id": uid,
        "nper": nper,
        "kids": np.minimum(kids, 9),
        "adults": adults,
        "hage": hage,
        "cash": grp["raw21_income"]
        .transform("sum")
        .to_numpy(dtype=np.float64),
        "ss": grp["SS_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "ssi": grp["SSI_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "tanf": grp["PAW_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "ui": grp["UC_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "wc": grp["WC_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "csp_rec": grp["CSP_VAL"].transform("sum").to_numpy(dtype=np.float64),
        "reported_snap": rep_snap,
        "reported_liheap": rep_liheap,
        "fedtax_bc": fed_bc,
        "eitc": eitc,
        "actc": actc,
        "other_credits": (fed_bc - fed_ac) - eitc - actc,
        "sttax": grp["STATETAX_A"].transform("sum").to_numpy(dtype=np.float64),
        "fica": grp["FICA"].transform("sum").to_numpy(dtype=np.float64),
        "moop": grp["person_moop_total"]
        .transform("sum")
        .to_numpy(dtype=np.float64),
        "hin": grp["hipm_person_hin"]
        .transform("sum")
        .to_numpy(dtype=np.float64),
        "hib": grp["hipm_person_hib"]
        .transform("sum")
        .to_numpy(dtype=np.float64),
        "prem": grp["hipm_person_prem"]
        .transform("sum")
        .to_numpy(dtype=np.float64),
        "nonprem_moop": grp["hipm_person_nonprem_moop"]
        .transform("sum")
        .to_numpy(dtype=np.float64),
        "three_param_eq": _betson_three_parameter_scale(adults, kids_raw),
    }


def _context_for_spec(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, object]],
) -> Dict[str, object]:
    if ctx is None:
        return _unit_context(df, spec)
    mode = _unit_mode(spec)
    if "mode" not in ctx and mode != "household":
        # A hand-built context without a mode keeps its earlier meaning:
        # the frame's own units. Household specs always need a household
        # context.
        return ctx
    if ctx.get("mode") != mode:
        raise ValueError(
            f"Unit context mode {ctx.get('mode')!r} does not match "
            f"spec mode {mode!r}."
        )
    return ctx


def _align_and_sum_overlay(
    df: pd.DataFrame,
    overlay: pd.DataFrame,
    unit_id: pd.Series,
    columns: Sequence[str],
) -> Dict[str, np.ndarray]:
    """Align a person-level overlay DataFrame to ``df`` and sum by ``unit_id``.

    An overlay keyed by (PH_SEQ, P_SEQ) must hold every person in ``df``:
    a missing person fails rather than count as zero. Extra overlay rows
    are allowed, because callers pass part of a year with a full-year
    overlay (export.py packs POV_UNIV persons only). An overlay without
    keys must match ``df`` row for row; only in-memory callers pass one.
    A requested column with a missing or non-finite value fails.
    """
    key = ["PH_SEQ", "P_SEQ"]
    if set(key).issubset(overlay.columns):
        merged = df[key].merge(
            overlay,
            on=key,
            how="left",
            validate="one_to_one",
            indicator="_povcalc_overlay_row",
        )
        missing = (merged["_povcalc_overlay_row"] != "both").to_numpy()
        if missing.any():
            first = merged.loc[missing, key].head(3).to_dict("records")
            raise ValueError(
                f"The overlay has no row for {int(missing.sum())} of "
                f"{len(df)} persons (first: {first})."
            )
    elif len(overlay) == len(df):
        merged = overlay.reset_index(drop=True)
    else:
        raise ValueError(
            "Overlay DataFrame must either match len(df) row-for-row or include "
            "('PH_SEQ', 'P_SEQ') person join keys."
        )
    out: Dict[str, np.ndarray] = {}
    for col in columns:
        if col in merged.columns:
            vals = merged[col].to_numpy(dtype=np.float64)
            bad = ~np.isfinite(vals)
            if bad.any():
                raise ValueError(
                    f"Overlay column {col!r} has {int(bad.sum())} missing or "
                    "non-finite values."
                )
            out[col] = (
                pd.Series(vals, index=df.index)
                .groupby(unit_id)
                .transform("sum")
                .to_numpy(dtype=np.float64)
            )
    return out


def _resolve_tax_vectors(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Dict[str, object],
    overlays: Optional[Mapping[str, pd.DataFrame]],
) -> Dict[str, np.ndarray]:
    """Return unit-level tax vectors respecting ``tax_model``."""
    if not spec.uses_any_tax:
        return {}
    if spec.tax_model == "census_tax_model":
        return {k: ctx[k] for k in TAX_OVERLAY_COLUMNS}
    if spec.tax_model not in ("taxsim", "policyengine"):
        raise ValueError(
            f"Unknown tax_model {spec.tax_model!r}; expected "
            "'census_tax_model', 'taxsim', or 'policyengine'."
        )

    ov_df = None
    if overlays is not None:
        ov_df = overlays.get("tax")
        if ov_df is None:
            ov_df = overlays.get(f"{spec.tax_model}_tax")
        if ov_df is None:
            ov_df = overlays.get(spec.tax_model)
    else:
        cached = implicit_cached_overlays(
            int(df["reference_year"].iloc[0]),
            len(df),
            keys=(f"{spec.tax_model}_tax", spec.tax_model),
        )
        ov_df = cached.get(f"{spec.tax_model}_tax")
        if ov_df is None:
            ov_df = cached.get(spec.tax_model)
    if ov_df is None:
        raise ValueError(
            f"tax_model={spec.tax_model!r} is not bundled in CPS ASEC public-use files. "
            f"Pass overlays={{'tax': df_tax}} (or overlays={{{spec.tax_model!r}: df_tax}}) "
            f"with person-level columns {TAX_OVERLAY_COLUMNS}, or use tax_model='census_tax_model'."
        )
    aligned = _align_and_sum_overlay(
        df, ov_df, ctx["unit_id"], TAX_OVERLAY_COLUMNS
    )
    zeros = np.zeros(len(df), dtype=np.float64)
    return {k: aligned.get(k, zeros) for k in TAX_OVERLAY_COLUMNS}


def _resolve_transfer_vectors(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Dict[str, object],
    overlays: Optional[Mapping[str, pd.DataFrame]],
) -> Tuple[Dict[str, np.ndarray], Dict[str, np.ndarray]]:
    """Return (cash_vectors, inkind_vectors) respecting ``transfer_source``."""
    zeros = np.zeros(len(df), dtype=np.float64)
    reported_cash = {
        k: ctx[k] for k in ("ss", "ssi", "tanf", "ui", "wc", "csp_rec")
    }

    if spec.transfer_source == "reported_dollars_only":
        # Strictly survey-reported dollar amounts: cash + HFDVAL SNAP + HENGVAL LIHEAP;
        # $0 for yes/no-only programs (housing, school lunch, WIC, broadband)
        inkind = {
            "snap": ctx["reported_snap"],
            "housing": zeros,
            "school_lunch": zeros,
            "liheap": ctx["reported_liheap"],
            "wic": zeros,
            "broadband": zeros,
        }
        return reported_cash, inkind

    if spec.transfer_source == "reported_receipt":
        # Standard CPS ASEC reported receipt + Census dollar valuation of yes/no in-kind
        if spec.uses_any_inkind_transfer and not spec.uses_spm_unit_columns:
            raise ValueError(
                "Census ASEC valuation of reported in-kind receipt is published only "
                "at the full cohabiting-unit level; enable all cohabiting pooling flags "
                "or switch transfer_source='reported_dollars_only'."
            )
        inkind = {
            "snap": df["SPM_SNAPSUB"].to_numpy(dtype=np.float64),
            "housing": df["SPM_CAPHOUSESUB"].to_numpy(dtype=np.float64),
            "school_lunch": df["SPM_SCHLUNCH"].to_numpy(dtype=np.float64),
            "liheap": df["SPM_ENGVAL"].to_numpy(dtype=np.float64),
            "wic": df["SPM_WICVAL"].to_numpy(dtype=np.float64),
            "broadband": df["SPM_BBSUBVAL"].to_numpy(dtype=np.float64),
        }
        return reported_cash, inkind

    if spec.transfer_source != "policyengine":
        raise ValueError(
            f"Unknown transfer_source {spec.transfer_source!r}; expected "
            "'reported_receipt', 'reported_dollars_only', or 'policyengine'."
        )

    ov_df = None
    if overlays is not None:
        ov_df = overlays.get("transfer")
        if ov_df is None:
            ov_df = overlays.get("policyengine_transfer")
        if ov_df is None:
            ov_df = overlays.get("policyengine")
    else:
        cached = implicit_cached_overlays(
            int(df["reference_year"].iloc[0]),
            len(df),
            keys=("policyengine_transfer",),
        )
        ov_df = cached.get("policyengine_transfer")
    if ov_df is None:
        raise ValueError(
            "transfer_source='policyengine' is not bundled in CPS ASEC public-use files. "
            "Pass overlays={'transfer': df_transfers} (or overlays={'policyengine': df_transfers}) "
            f"with columns {TRANSFER_OVERLAY_COLUMNS}, or use "
            "transfer_source='reported_receipt' / 'reported_dollars_only'."
        )
    aligned = _align_and_sum_overlay(
        df, ov_df, ctx["unit_id"], TRANSFER_OVERLAY_COLUMNS
    )
    cash_out = {
        k: aligned.get(k, reported_cash[k])
        for k in ("ss", "ssi", "tanf", "ui", "wc", "csp_rec")
    }
    inkind_out = {
        k: aligned.get(k, zeros)
        for k in (
            "snap",
            "housing",
            "school_lunch",
            "liheap",
            "wic",
            "broadband",
        )
    }
    return cash_out, inkind_out


def compute_resources(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, object]] = None,
    overlays: Optional[Mapping[str, pd.DataFrame]] = None,
) -> np.ndarray:
    """Compute unit-level resources for every person under ``spec``."""
    df = _frame_for_spec(df, spec)
    ctx = _context_for_spec(df, spec, ctx)

    if (
        spec.deduct_work_and_childcare or spec.deduct_child_support_paid
    ) and not spec.uses_spm_unit_columns:
        raise ValueError(
            "Work/childcare expenses and child support paid are published only "
            "at the full cohabiting-unit level in CPS ASEC; enable "
            "pool_cohabiting_partners, pool_foster_children, and "
            "pool_unrelated_children_under_15."
        )

    cash_vecs, inkind_vecs = _resolve_transfer_vectors(df, spec, ctx, overlays)
    tax_vecs = _resolve_tax_vectors(df, spec, ctx, overlays)

    total = ctx["cash"].copy()

    # Cash transfer sub-toggles (also swaps in modeled cash transfers if provided)
    for flag, key in (
        (spec.include_social_security, "ss"),
        (spec.include_ssi, "ssi"),
        (spec.include_tanf, "tanf"),
        (spec.include_unemployment_insurance, "ui"),
        (spec.include_workers_comp, "wc"),
        (spec.include_child_support_received, "csp_rec"),
    ):
        if flag:
            if cash_vecs[key] is not ctx[key]:
                total += cash_vecs[key] - ctx[key]
        else:
            total -= ctx[key]

    # Taxes & refundable credits (work on ANY sharing unit!)
    if spec.include_federal_income_tax:
        total -= tax_vecs["fedtax_bc"]
    if spec.include_eitc:
        total += tax_vecs["eitc"]
    if spec.include_refundable_ctc:
        total += tax_vecs["actc"]
    if spec.include_other_refundable_credits:
        total += tax_vecs["other_credits"]
    if spec.include_state_income_tax:
        total -= tax_vecs["sttax"]
    if spec.include_payroll_tax:
        total -= tax_vecs["fica"]
    if spec.deduct_medical_oop:
        total -= ctx["moop"]

    # In-kind transfers (reported, Census ASEC modeled, or external overlay)
    if spec.include_snap:
        total += inkind_vecs["snap"]
    if spec.include_housing_subsidies:
        total += inkind_vecs["housing"]
    if spec.include_school_lunch:
        total += inkind_vecs["school_lunch"]
    if spec.include_liheap:
        total += inkind_vecs["liheap"]
    if spec.include_wic:
        total += inkind_vecs["wic"]
    if spec.include_broadband_subsidies:
        total += inkind_vecs["broadband"]

    # Work/childcare and child support paid (cohabiting-unit ASEC columns)
    if spec.deduct_work_and_childcare:
        if spec.cap_work_and_childcare:
            total -= df["SPM_CAPWKCCXPNS"].to_numpy(dtype=np.float64)
        else:
            total -= df["SPM_WKXPNS"].to_numpy(dtype=np.float64) + df[
                "SPM_CHILDCAREXPNS"
            ].to_numpy(dtype=np.float64)
    if spec.deduct_child_support_paid:
        total -= df["SPM_CHILDSUPPD"].to_numpy(dtype=np.float64)

    # Health-insurance benefit (HIPM approximation: benchmark HIB minus actual premiums PHIP_VAL+PEMCPREM and capped non-premium MOOP)
    if spec.include_health_insurance_benefit:
        total += (ctx["hib"] - ctx["prem"]) - ctx["nonprem_moop"]

    return total


def _apply_geo_factor(
    df: pd.DataFrame, geographic_adjustment: str, base_year: int
) -> np.ndarray:
    """Return the geographic factor; AK/HI ratios come from ``base_year``."""
    if geographic_adjustment == "none":
        return np.ones(len(df), dtype=np.float64)
    if geographic_adjustment == "acs_rent_index":
        return df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
    if geographic_adjustment == "alaska_hawaii":
        fips = df["GESTFIPS"].to_numpy(dtype=np.int64)
        return alaska_hawaii_factors(fips, base_year)
    raise ValueError(
        f"Unknown geographic_adjustment {geographic_adjustment!r}."
    )


def _equivalence_scale_for_unit(
    ctx: Dict[str, object], spec: PovertyMeasure
) -> np.ndarray:
    scale = spec.effective_equivalence_scale
    if scale == "three_parameter":
        return ctx["three_param_eq"]
    if scale == "nas_two_parameter":
        return _nas_two_parameter_scale(
            ctx["adults"],
            ctx["kids"],
            spec.nas_child_weight,
            spec.nas_economy_scale,
        )
    if scale == "linear_per_person":
        return linear_per_person_scale(ctx["nper"])
    return ctx["three_param_eq"]


def _component_basket_2a2c(
    year: int, spec: PovertyMeasure
) -> Dict[str, object]:
    """Assemble exact 2-adult, 2-child BLS CE component-basket dollar pieces for ``year``."""
    ce_all = load_ce_components()
    ce_yr = ce_all["years"][str(year)]
    p = ce_yr["pooled"]
    bt = ce_yr["by_tenure"]

    share = float(spec.ce_reference_share)
    mult = float(spec.other_needs_multiplier)
    inc_ik = bool(spec.ce_include_inkind)

    food_4p = share * (p["food"] + ((p["nslp"] + p["wic"]) if inc_ik else 0.0))
    clothing_4p = share * p["clothing"] if spec.ce_include_clothing else 0.0
    telephone_4p = share * p["telephone"] if spec.ce_include_telephone else 0.0
    internet_4p = (
        share * (p["internet"] + (p["broadband"] if inc_ik else 0.0))
        if spec.ce_include_internet
        else 0.0
    )

    housing_pooled_4p = share * (
        p["shelter"]
        + p["utilities"]
        + ((p["liheap"] + p["rental_assistance"]) if inc_ik else 0.0)
    )
    housing_by_tenure = {}
    for t_code, t_key in TENURE_CODE_TO_KEY.items():
        if spec.housing_tenure_split:
            housing_by_tenure[t_code] = share * (
                bt[t_key]["shelter"]
                + bt[t_key]["utilities"]
                + (
                    (bt[t_key]["liheap"] + bt[t_key]["rental_assistance"])
                    if inc_ik
                    else 0.0
                )
            )
        else:
            housing_by_tenure[t_code] = housing_pooled_4p

    core_pooled = (
        food_4p + clothing_4p + telephone_4p + internet_4p + housing_pooled_4p
    )
    other_4p = (mult - 1.0) * core_pooled
    non_food_non_housing_4p = (
        clothing_4p + telephone_4p + internet_4p + other_4p
    )
    non_housing_4p = food_4p + non_food_non_housing_4p

    total_by_tenure = {
        t_code: non_housing_4p + housing_by_tenure[t_code]
        for t_code in (1, 2, 3)
    }
    housing_share_by_tenure = {
        t_code: (
            housing_by_tenure[t_code] / total_by_tenure[t_code]
            if total_by_tenure[t_code] > 0.0
            else 0.0
        )
        for t_code in (1, 2, 3)
    }
    pub_082 = ce_yr["published_bls_thresholds_082"]
    default_bls_by_tenure = {
        t_code: float(pub_082[t_key])
        for t_code, t_key in TENURE_CODE_TO_KEY.items()
    }
    mix = ce_yr["tenure_mix"]
    default_bls_pooled = sum(
        float(mix[t_key]) * float(pub_082[t_key])
        for t_key in TENURE_CODE_TO_KEY.values()
    )
    return {
        "food_4p": food_4p,
        "non_food_non_housing_4p": non_food_non_housing_4p,
        "non_housing_4p": non_housing_4p,
        "housing_pooled_4p": housing_pooled_4p,
        "housing_by_tenure": housing_by_tenure,
        "housing_share_by_tenure": housing_share_by_tenure,
        "total_by_tenure": total_by_tenure,
        "default_bls_by_tenure": default_bls_by_tenure,
        "default_bls_pooled": default_bls_pooled,
        "tenure_mix": mix,
    }


def _is_default_bls_ce_basket(spec: PovertyMeasure) -> bool:
    return (
        spec.ce_include_clothing
        and spec.ce_include_telephone
        and spec.ce_include_internet
        and spec.ce_include_inkind
        and abs(float(spec.ce_reference_share) - CE_REFERENCE_SHARE) < 1e-9
        and abs(float(spec.other_needs_multiplier) - CE_OTHER_NEEDS_MULTIPLIER)
        < 1e-9
    )


def compute_thresholds(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    ctx: Optional[Dict[str, object]] = None,
) -> Tuple[np.ndarray, Dict[str, object]]:
    """Compute modular unit-level thresholds and provenance metadata."""
    df = _frame_for_spec(df, spec)
    ctx = _context_for_spec(df, spec, ctx)
    ref_year = int(df["reference_year"].iloc[0])
    meta: Dict[str, object] = {}
    anc_yr = spec.anchor_year
    factor = (
        1.0
        if anc_yr is None
        else inflation_factor(spec.inflation_index, anc_yr, ref_year)
    )
    if anc_yr is not None:
        meta["anchor_year"] = anc_yr
        meta["inflation_index"] = spec.inflation_index
        meta["inflation_factor"] = round(factor, 6)
    # The base threshold, and the AK/HI ratio applied to a non-HHS one,
    # come from the anchor year when anchored, otherwise the reference year.
    base_yr = ref_year if anc_yr is None else anc_yr
    scale = spec.effective_equivalence_scale

    # --- Base non-health threshold ---
    if spec.threshold_structure == "orshansky_food_multiplier":
        if anc_yr is None:
            base = lookup_opm_thresholds(
                ctx["nper"], ctx["kids"], ctx["hage"], ref_year
            )
        else:
            anc_base = lookup_opm_thresholds(
                ctx["nper"], ctx["kids"], ctx["hage"], anc_yr
            )
            base = np.round(anc_base * factor)
        if spec.geographic_adjustment != "none":
            base = np.round(
                base
                * _apply_geo_factor(df, spec.geographic_adjustment, base_yr)
            )

    elif spec.threshold_structure == "administrative_guideline":
        if spec.geographic_adjustment == "alaska_hawaii":
            base = lookup_fpl_guidelines(
                ctx["nper"], df["GESTFIPS"].to_numpy(), base_yr, multiplier=1.0
            )
        else:
            g = load_fpl_guidelines()[base_yr]["contiguous_48_dc"]
            size = np.maximum(ctx["nper"], 1)
            base = float(g["base_1"]) + float(g["increment"]) * (size - 1)
            if spec.geographic_adjustment == "acs_rent_index":
                base = base * df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
        if anc_yr is not None and anc_yr != ref_year:
            base = np.round(base * factor)

    elif spec.threshold_structure == "component_basket":
        comp = _component_basket_2a2c(base_yr, spec)
        tenure = df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64)

        def _custom_basket_geo(
            housing_share_map: Dict[int, float],
        ) -> np.ndarray:
            if spec.geographic_adjustment in ("none", "alaska_hawaii"):
                return _apply_geo_factor(
                    df, spec.geographic_adjustment, base_yr
                )
            mgi = recover_acs_rent_index(
                df["SPM_GEOADJ"].to_numpy(dtype=np.float64), tenure, ref_year
            )
            sh = np.empty(len(df), dtype=np.float64)
            for tc in (1, 2, 3):
                sh[tenure == tc] = float(housing_share_map[tc])
            return sh * mgi + (1.0 - sh)

        use_harmonized = spec.harmonize_ce_methodology or (
            not _is_default_bls_ce_basket(spec)
        )
        exact_census_ce = (
            not use_harmonized
            and spec.uses_spm_unit_columns
            and spec.geographic_adjustment == "acs_rent_index"
            and spec.housing_tenure_split
            and scale == "three_parameter"
            and anc_yr is None
        )
        if exact_census_ce:
            base = df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64)
        elif use_harmonized:
            # Build directly from harmonized BLS CE component means (2019R-2025),
            # avoiding any 0.83/0.82 double-counting or 2019 pre-ITWG distortion.
            ref_base = np.empty(len(df), dtype=np.float64)
            for t_code in (1, 2, 3):
                ref_base[tenure == t_code] = comp["total_by_tenure"][t_code]
            eq = _equivalence_scale_for_unit(ctx, spec)
            geo = _custom_basket_geo(comp["housing_share_by_tenure"])
            base = np.round(ref_base * factor * eq * geo)
        else:
            bases = load_spm_base_thresholds()
            mix = comp["tenure_mix"]
            asec_pooled = sum(
                float(mix[t_key]) * bases[base_yr][t_code]
                for t_code, t_key in TENURE_CODE_TO_KEY.items()
            )
            ref_base = np.empty(len(df), dtype=np.float64)
            for t_code in (1, 2, 3):
                val = (
                    bases[base_yr][t_code]
                    if spec.housing_tenure_split
                    else asec_pooled
                )
                ref_base[tenure == t_code] = val
            ref_base = ref_base * factor

            if spec.uses_spm_unit_columns and spec.geographic_adjustment in (
                "acs_rent_index",
                "none",
            ):
                cur_base = np.empty(len(df), dtype=np.float64)
                for t_code in (1, 2, 3):
                    cur_base[tenure == t_code] = bases[ref_year][t_code]
                t = df["SPM_POVTHRESHOLD"].to_numpy(dtype=np.float64) * (
                    ref_base / cur_base
                )
                if spec.geographic_adjustment == "none":
                    g = df["SPM_GEOADJ"].to_numpy(dtype=np.float64)
                    t = t / np.where(g > 0, g, 1.0)
                if scale != "three_parameter":
                    alt_eq = _equivalence_scale_for_unit(ctx, spec)
                    spm_eq = df["SPM_EQUIVSCALE"].to_numpy(dtype=np.float64)
                    t = t * (alt_eq / np.where(spm_eq > 0, spm_eq, 1.0))
                base = np.round(t)
            else:
                eq = _equivalence_scale_for_unit(ctx, spec)
                geo = _apply_geo_factor(
                    df, spec.geographic_adjustment, base_yr
                )
                base = np.round(ref_base * eq * geo)
    else:
        raise ValueError(
            f"Unknown threshold_structure {spec.threshold_structure!r}."
        )

    # --- Optional orthogonal Health Insurance Need (HIPM) ---
    if spec.include_health_insurance_need:
        cfg = load_hipm_benchmarks()
        yr_cfg = cfg["years"][str(ref_year)]
        if anc_yr is None:
            h_scale = 1.0
        else:
            anc_cfg = cfg["years"][str(anc_yr)]
            h_scale = (
                float(anc_cfg["aca_silver_40_monthly"])
                / float(yr_cfg["aca_silver_40_monthly"])
            ) * factor
        base = np.round(base + ctx["hin"] * h_scale)

    return base * float(spec.threshold_multiplier), meta


def summarize_poverty_flags(
    df: pd.DataFrame,
    poor_flag: np.ndarray,
    universe_mask: Optional[np.ndarray] = None,
) -> Dict[str, float]:
    """Return weighted poverty rates (%) overall, by age, tenure, and insurance."""
    mask = (
        np.ones(len(df), dtype=bool)
        if universe_mask is None
        else np.asarray(universe_mask, dtype=bool)
    )
    p = np.asarray(poor_flag, dtype=np.float64)[mask]
    w = df["weight"].to_numpy(dtype=np.float64)[mask]
    age = df["A_AGE"].to_numpy(dtype=np.int64)[mask]
    ten = df["SPM_TENMORTSTATUS"].to_numpy(dtype=np.int64)[mask]
    ins = df["is_insured"].to_numpy(dtype=np.int64)[mask]

    child = age < 18
    working = (age >= 18) & (age < 65)
    older = age >= 65
    owner_mort = ten == 1
    owner_nomort = ten == 2
    renter = ten == 3
    insured = ins == 1
    uninsured = ins == 0

    def _col_rate(col: str) -> float:
        if col not in df.columns:
            return 0.0
        rm = df[col].to_numpy(dtype=np.int64)[mask] == 1
        return round(_weighted_rate(p[rm], w[rm]), 4)

    return {
        "all_pct": round(_weighted_rate(p, w), 4),
        "child_pct": round(_weighted_rate(p[child], w[child]), 4),
        "working_age_pct": round(_weighted_rate(p[working], w[working]), 4),
        "older_adult_pct": round(_weighted_rate(p[older], w[older]), 4),
        "white_pct": _col_rate("is_white_nh"),
        "black_pct": _col_rate("is_black_nh"),
        "hispanic_pct": _col_rate("is_hispanic"),
        "asian_pct": _col_rate("is_asian_nh"),
        "other_race_pct": _col_rate("is_other_nh"),
        "metro_pct": _col_rate("is_metro"),
        "nonmetro_pct": _col_rate("is_nonmetro"),
        "owner_with_mortgage_pct": round(
            _weighted_rate(p[owner_mort], w[owner_mort]), 4
        ),
        "owner_without_mortgage_pct": round(
            _weighted_rate(p[owner_nomort], w[owner_nomort]), 4
        ),
        "renter_pct": round(_weighted_rate(p[renter], w[renter]), 4),
        "insured_pct": round(_weighted_rate(p[insured], w[insured]), 4),
        "uninsured_pct": round(_weighted_rate(p[uninsured], w[uninsured]), 4),
        "poor_thousands": round(float(np.dot(p, w)) / 1000.0, 2),
        "universe_thousands": round(float(w.sum()) / 1000.0, 2),
    }


def evaluate_measure(
    df: pd.DataFrame,
    spec: PovertyMeasure,
    overlays: Optional[Mapping[str, pd.DataFrame]] = None,
) -> Dict[str, object]:
    """Evaluate any :class:`PovertyMeasure` on assembled ASEC microdata."""
    df = _frame_for_spec(df, spec)
    mask = (
        (df["POV_UNIV"] == 1).to_numpy()
        if spec.exclude_unrelated_children_under_15
        else np.ones(len(df), dtype=bool)
    )
    ctx = _unit_context(df, spec)
    resources = compute_resources(df, spec, ctx=ctx, overlays=overlays)
    thresholds, meta = compute_thresholds(df, spec, ctx=ctx)
    poor = (resources < thresholds).astype(np.int64)
    stats = summarize_poverty_flags(df, poor, mask)
    w_m = df["weight"].to_numpy(dtype=np.float64)[mask]
    r_m = resources[mask]
    t_m = thresholds[mask]
    deep_50 = (r_m < 0.5 * t_m).astype(np.float64)
    near_200 = (r_m < 2.0 * t_m).astype(np.float64)
    gap_norm = np.where(
        (t_m > 0.0) & (r_m < t_m),
        np.clip(
            (t_m - np.maximum(r_m, 0.0)) / np.where(t_m > 0.0, t_m, 1.0),
            0.0,
            1.0,
        ),
        0.0,
    )
    stats["deep_50_pct"] = round(_weighted_rate(deep_50, w_m), 4)
    stats["near_200_pct"] = round(_weighted_rate(near_200, w_m), 4)
    stats["fgt1_pct"] = round(_weighted_rate(gap_norm, w_m), 4)
    return {
        "name": spec.name,
        "label": spec.label,
        "reference_year": int(df["reference_year"].iloc[0]),
        "threshold_structure": spec.threshold_structure,
        "tax_model": spec.tax_model,
        "transfer_source": spec.transfer_source,
        "threshold_multiplier": spec.threshold_multiplier,
        **meta,
        **stats,
    }


def evaluate_inflation_index_sweep(
    df: pd.DataFrame,
    preset: str | PovertyMeasure = "opm",
    anchor_year: int = 2021,
    index_names: Optional[Sequence[str]] = None,
) -> List[Dict[str, object]]:
    """Evaluate a preset or specification across the selected indices."""
    if isinstance(preset, PovertyMeasure):
        base, label = preset, preset.label
    else:
        base, label = PovertyMeasure.from_preset(preset), preset.upper()
    df = _frame_for_spec(df, base)
    indices = load_inflation_indices()
    selected = list(index_names) if index_names is not None else list(indices)
    rows = []
    for idx_name in selected:
        info = indices[idx_name]
        spec = replace(
            base,
            name=f"{base.name}_{idx_name}_from_{anchor_year}",
            label=f"{label} ({anchor_year} base) uprated by {info['label']}",
            anchor_year=anchor_year,
            inflation_index=idx_name,
        )
        res = evaluate_measure(df, spec)
        res["official_id"] = info["official_id"]
        res["category"] = info["category"]
        rows.append(res)
    return rows
