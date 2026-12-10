"""Precompute PolicyEngine US tax and transfer overlays on CPS ASEC.

PolicyEngine US's vectorized ``Microsimulation`` runs directly on CPS ASEC
public-use microdata, keeping its ``TAX_ID`` tax units, ``SPM_ID`` SPM units
and ``PH_SEQ`` households. ``povcalc/pe_inputs.py`` maps CPS columns to
PolicyEngine US inputs; this script reads the IRS SOI income splits from the
raw YAML files of the pinned PolicyEngine US package (observed years only,
never the uprated parameter tree), checks every input name against the
pinned system, simulates, and writes person-level overlays:

- ``policyengine_tax_<year>.csv.gz``: ``fedtax_bc``, ``eitc``, ``actc``,
  ``other_credits``, ``sttax``, ``fica`` (2021-2025).
- ``policyengine_transfer_<year>.csv.gz``: ``ssi``, ``tanf``, ``snap``,
  ``school_lunch``, ``wic`` from PolicyEngine US with take-up and receipt
  set from what CPS ASEC reports; ``housing``, ``liheap`` and ``broadband``
  stay CPS values (2024-2025).
- ``policyengine_transfer_full_takeup_<year>.csv.gz``: the same with
  PolicyEngine US's default full take-up, a labelled sensitivity that no
  published preset reads.

The transfer overlays' ``tanf`` column replaces only the TANF part of CPS
public assistance (PAW_VAL). It is PolicyEngine US's TANF (on the SPM
unit's first member) plus the person's CPS PAW_VAL when PAW_TYP is 2
(other assistance only: general, emergency or refugee cash assistance and
the like), so that assistance stays in SPM resources when a measure swaps
CPS PAW_VAL for the overlay. A PAW_TYP 3 amount (TANF and other assistance)
cannot be split, so it counts wholly as TANF and PolicyEngine US's TANF
replaces it. The diagnostic columns ``pe_tanf_only`` and
``cps_other_assistance`` hold the two parts; no measure reads them.

School lunch. Census's SPM_SCHLUNCH values school lunch only, while
PolicyEngine US's free and reduced-price school meals add breakfast (the
School Breakfast Program) to lunch (the National School Lunch Program).
So the transfer simulation runs under a reform that sets every leaf under
``gov.usda.school_meals.amount.sbp`` to 0 for all time, enumerated from
the loaded parameter tree, and checks after building the simulation that
every breakfast rate reads 0 and every lunch rate is unchanged. The
``school_lunch`` column is then PolicyEngine US's lunch-only value. Census
still differs: it adds the value of USDA Foods (commodities) and imputes
Summer EBT, while PolicyEngine US values each free or reduced-price lunch
at the federal reimbursement rate for its tier less the paid-meal rate.
The tax overlay does not read school meals, so it comes from a simulation
without the reform.

Other assistance in SNAP. CPS other assistance only (PAW_VAL with PAW_TYP
2) enters PolicyEngine US as reported ``general_assistance``, which
PolicyEngine US documents as amounts separate from the state and county
cash grants it computes itself. PolicyEngine US counts those grants in full
as SNAP unearned income through
``gov.usda.snap.income.sources.unearned_spm_unit``. So each transfer run,
in both take-up modes, reads that list from the loaded system for every
month of the year (``snap_unit_sources``), leaves out ``tanf``
(PolicyEngine US computes it with the run's TANF take-up: reported TANF
receipt in reported mode, its default full take-up in full mode) and
``snap_reported_unit_cash_assistance`` (a pass-through of unit-level CAPI
and AABD inputs, which the overlay never gives), and sets every remaining
program that PolicyEngine US computes (a formula, or ``adds`` or
``subtracts``) to 0 as an input for all twelve
months, or for the year if the program is annual (``snap_unit_grants``).
Programs it takes only as inputs, such as ``ny_safety_net_assistance``,
need nothing. Each zeroed program passes the same input name and period
check as every other input, and after the simulation
``check_snap_unit_grants_zero`` stops the run unless each reads 0 in
every period. No offline test can show that an input overrides a formula
in policyengine-core 3.43.0, so that runtime check is the gate: preflight
must reach it and pass before a full rerun. The overlay's resources keep
the CPS amount, and the tax runs get no such inputs.

Participation diagnostics. Each transfer run records, for SNAP, TANF, WIC
and school lunch (by SPM unit) and SSI (by person), the weighted and
unweighted count with CPS-reported receipt > 0, with a PolicyEngine US
amount > 0, the 2x2 cross-tab and weighted dollars both ways
(``povcalc.pe_diagnostics``). The overlay is joined to CPS persons by
(PH_SEQ, P_SEQ), never by position. Person amounts use MARSUPWT / 100. An
SPM unit counts once, with its head's MARSUPWT / 100: engine.py has no
unit weight of its own, so this follows povcalc's program-dollar audit.
Counts and cells are by unit; dollars keep each amount's own weight, so a
person amount summed within a unit (PolicyEngine US's WIC, CPS PAW_VAL)
weights each member with that member's MARSUPWT / 100 and matches the
program totals. TANF compares CPS PAW_VAL with PAW_TYP 1 or 3 against
``pe_tanf_only``. ``merge`` adds the chunks' diagnostics into the year's,
and ``publish`` copies them into the manifest's ``participation``.

Input diagnostics. Every run records the input mapping's counts and
dollars (``povcalc.pe_inputs.input_diagnostics``): the early withdrawals
(DST_VAL1_YNG, DST_VAL2_YNG) left out, retirement distributions by DST_SC
code, Census's DBTN_VAL against DST_VAL1 + DST_VAL2 on the source integers
(``dbtn_val_mismatch``: persons and dollars that differ, which do not stop
the run) and public assistance by PAW_TYP. ``merge`` adds them over the
chunks into the year's ``input_diagnostics``, ``publish`` needs them on
every run, copies them into the manifest's ``input_diagnostics`` and adds
each year's DBTN_VAL result to the manifest's disclosures
(``retirement_source_totals_by_year``), and ``check`` and ``preflight``
report them for the whole year. The mapping of DST_VAL1 and DST_VAL2 to
inputs must conserve their sum exactly, and a run stops otherwise.

Disclosures (``povcalc.pe_diagnostics.DISCLOSURES``, recorded in every
transfer run's diagnostics and in the manifest's ``disclosures``):

- SSI is federal only: PolicyEngine US's ``ssi`` leaves out state
  supplementary payments until it adds an aggregate of SSI with state
  supplements.
- CPS ASEC has no rent or utility amounts and the overlay maps no housing
  cost or utility expense, so PolicyEngine US's SNAP excess shelter
  deduction is zero except for the standard utility allowance in states
  that always grant it; from July 4, 2025 those states grant it only to
  units with an elderly or disabled member.
- School meals are lunch only (breakfast rates set to 0 by reform); Census
  also adds USDA Foods and imputes Summer EBT.
- A PAW_TYP 3 amount (TANF and other assistance) counts wholly as TANF,
  and PolicyEngine US's TANF replaces it.
- Other assistance only (PAW_TYP 2) stays in SPM resources and enters
  PolicyEngine US as ``general_assistance``. The transfer runs set the
  state and county cash grants that PolicyEngine US computes and counts
  in SNAP (``gov.usda.snap.income.sources.unearned_spm_unit``, less
  ``tanf`` and ``snap_reported_unit_cash_assistance``) to 0 as inputs
  and check that each reads 0, so SNAP counts reported other assistance
  once.
- CPS reports WIC receipt only for adult women; a child under the WIC
  child age limit in an SPM unit with SPM_WICVAL > 0 is assumed enrolled.
- CPS does not identify designated Roth 401(k) or 403(b) accounts, so
  their distributions count as taxable.
- Census's DBTN_VAL should equal DST_VAL1 + DST_VAL2; the runs compare
  them on the source integers and record any difference, and ``publish``
  adds each year's result to the manifest's disclosures.

Each run simulates one year (optionally one household chunk) in its own
process, so peak memory stays bounded; run it under
``~/reviews/uk-hub/tools/run_capped.py --rss-gb <cap>``. ``check``,
``run`` and ``preflight`` first check the source structure
(``check_source_structure``): household chunks are independent only if
every unit stays within one household. ``preflight`` runs one reference
year's household chunk 0 of 64 whole and as chunks 0 and 1 of 128, with
both kinds (tax and transfer) in both take-up modes, and writes a JSON
verdict that fails unless the outputs match person by person.

Publication is bound to a complete, verified run:

- One writer. Each cache has an exclusive writer lock while a run, merge,
  publish, preflight or TAXSIM build writes to it. Publish locks staging,
  the destination cache and the build record's directory as needed.
  Preflight locks the verdict's parent directory. A writer stops and
  names the holder if its directory or an ancestor is locked.
  If a crash leaves a stale lock, remove it by hand only after confirming
  that its holder has stopped.
- Checkout. The script puts its own checkout first on sys.path
  (``put_checkout_first``) before importing povcalc, and ``check``,
  ``run`` and ``preflight`` stop unless every povcalc module it imported
  resolves under that checkout (``require_povcalc_origin``), so the input
  mappings that run are the ones the recorded commit holds.
- Pins. ``check``, ``run`` and ``preflight`` stop before simulating
  unless the installed policyengine-us and policyengine-core are
  ``PE_US_PIN`` and ``PE_CORE_PIN``, installed from a package index
  rather than a local or editable checkout (``require_pins``), and,
  right after the import, unless both packages were imported from those
  installs rather than from another copy on sys.path, such as a checkout
  on PYTHONPATH (``require_imported_pins``).
- Binding. Each run of one kind (tax or transfer) has a binding: the
  reference year, take-up mode, kind, the CPS ASEC zip's SHA-256, the
  povcalc commit (``run`` stops if povcalc/ or scripts/ has uncommitted
  changes, unless ``--allow-dirty``, which the binding records with a
  SHA-256 of the uncommitted diff and untracked files there, so runs from
  different uncommitted code get different run ids), the povcalc folder
  the run imported, the PolicyEngine US and Core versions, the SOI shares
  and the school meal scope. Its run id is the first 16 hex digits of the
  SHA-256 of the binding's canonical JSON.
- Staging. ``run`` writes each chunk under ``<out-dir>/staging/<run
  id>/`` as one write attempt: a CSV file named for the chunk and a fresh
  attempt id, which no other attempt writes, hashed from the bytes in
  memory, then the chunk's sidecar JSON (binding, chunk i/K, persons in
  the year, households and persons in the chunk, rows, the attempt's CSV
  name and SHA-256, columns, diagnostics). A retry writes a new attempt
  file and replaces the sidecar. A run without ``--chunk`` is chunk 0/1.
  Nothing reaches the published cache from ``run``.
- ``merge`` checks that all K sidecars exist and share one binding, reads
  the attempt file each sidecar names once, checks the SHA-256 of those
  bytes and parses the same bytes, so a file replaced after its attempt
  hashed it fails and no other attempt's file is read. It checks that the
  chunks agree on persons in the year, that every key is a whole number
  before any key is cast, that the keys equal the year's CPS person keys
  (PH_SEQ, P_SEQ) exactly with one row per person, that the required
  columns are present and that every value is finite. It then writes the
  merged CSV and a merged sidecar into the same staging folder.
- ``publish`` needs a merged sidecar for every expected overlay (tax
  2021-2025, transfer 2024-2025 in both take-up modes), all from the same
  PolicyEngine US, Core, povcalc commit, povcalc folder and uncommitted
  state, each read from the CPS ASEC zip that
  ``povcalc.asec.ASEC_RELEASES`` names now, and each with its input
  diagnostics. Each merge must match the chunks' currently selected
  attempts; retrying a chunk requires merging again. It copies the
  merged overlays into a fresh ``<cache>/sets/<set id>/``
  with ``policyengine_overlay_manifest.json`` (each file's SHA-256, rows,
  binding and take-up mode, each transfer overlay's participation
  diagnostics, each run's input diagnostics, the disclosures and the
  runs' diagnostics) and checks the set as consumers will
  (``povcalc.engine.check_published_set``). It then writes
  ``povcalc/data/policyengine_us_build.json`` and replaces
  ``<cache>/CURRENT``, which names the set, last, in one atomic step, so
  an interrupted publish leaves CURRENT on the previous set.
  ``povcalc.engine.load_cached_overlays`` reads PolicyEngine US overlays
  through that pointer, after the same check.
- A publish of runs from uncommitted code (``publish --allow-dirty``)
  writes its set but never moves CURRENT or the build record: it points
  ``<cache>/CURRENT-dirty`` at the set. Only a caller that asks for it
  reads that set (``load_cached_overlays(dirty=True)``, or
  ``POVCALC_USE_DIRTY_OVERLAYS=1`` in scripts/build_all_artifacts.py,
  which then writes under build/unpublished/).

TAXSIM overlays (``taxsim_<year>.csv.gz``) keep their flat files in the
cache; none of this applies to them.

Usage (in a virtual environment holding the pinned policyengine-us):
    python scripts/build_policyengine_overlays.py check --year 2024
    python scripts/build_policyengine_overlays.py preflight --year 2024 \\
        --out FILE.json
    python scripts/build_policyengine_overlays.py run --year 2024 \\
        --part all --out-dir DIR [--chunk 0/16]
    python scripts/build_policyengine_overlays.py run --year 2024 \\
        --part transfer --takeup full --out-dir DIR
    python scripts/build_policyengine_overlays.py merge --year 2024 \\
        --part all --chunks 16 --out-dir DIR
    python scripts/build_policyengine_overlays.py publish --out-dir DIR \\
        [--cache-dir CACHE]
"""

from __future__ import annotations

import argparse
import datetime
import gc
import hashlib
import importlib.metadata
import io
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import ExitStack
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent


def put_checkout_first(path: List[str], repo: Path = REPO) -> List[str]:
    """Make ``repo`` the first entry of ``path`` (sys.path).

    Inserts it at 0 even when it appears later in ``path``, so ``import
    povcalc`` finds this checkout before any other copy on sys.path.
    ``require_povcalc_origin`` then checks where povcalc came from, which
    also catches a povcalc imported before this script ran.
    """
    if not path or path[0] != str(repo):
        path.insert(0, str(repo))
    return path


put_checkout_first(sys.path)

from povcalc.asec import (  # noqa: E402
    ASEC_RELEASES,
    ensure_asec_zip,
    find_zip_member,
)
from povcalc.engine import (  # noqa: E402
    PE_CORE_PIN,
    PE_OVERLAY_DIRTY_POINTER,
    PE_OVERLAY_MANIFEST,
    PE_OVERLAY_POINTER,
    PE_OVERLAY_SETS_DIR,
    PE_TAX_OVERLAY_YEARS,
    PE_TRANSFER_OVERLAY_YEARS,
    PE_US_PIN,
    check_published_set,
    expected_pe_overlays,
    pe_overlay_filename,
)
from povcalc.overlay_lock import (  # noqa: E402
    cache_writer_lock,
    require_cache_write,
)
from povcalc.pe_diagnostics import (  # noqa: E402
    DISCLOSURES,
    PERSON_WEIGHT_RULE,
    SNAP_KEPT_TANF_REASON,
    SPM_UNIT_WEIGHT_RULE,
    TRANSFER_PERSON_COLUMNS,
    TRANSFER_UNIT_COLUMNS,
    overlay_billions,
    participation_diagnostics,
    person_weights,
    sum_chunks,
)
from povcalc.pe_inputs import (  # noqa: E402
    DBTN_VAL_DIAGNOSTIC,
    DBTN_VAL_WEIGHTED_FIELD,
    DBTN_VAL_WHOLE_DOLLAR_FIELDS,
    HOUSEHOLD_COLS,
    INPUT_DIAGNOSTIC_KEYS,
    INPUT_NOTES,
    MONTHLY_INPUTS,
    OPTIONAL_PERSON_COLS,
    PERSON_COLS,
    SOI_YAML_DIR,
    TAKEUP_MODES,
    build_input_arrays,
    check_source_structure,
    cps_other_assistance,
    cps_tanf_assistance,
    household_chunk,
    input_diagnostics,
    person_takeup_flags,
    read_soi_series,
    soi_shares,
)

OVERLAY_CACHE_DIR = Path(
    os.environ.get(
        "POVCALC_OVERLAY_CACHE",
        str(Path.home() / ".cache" / "povcalc" / "overlays"),
    )
)
PE_BUILD_OUT = REPO / "povcalc" / "data" / "policyengine_us_build.json"
MANIFEST_NAME = PE_OVERLAY_MANIFEST
# The PolicyEngine builds a publishable run must use (module docstring):
# ``PE_US_PIN`` and ``PE_CORE_PIN``, from povcalc.engine, whose
# ``check_published_set`` holds every consumer to the same pins.
PE_DISTRIBUTIONS = {
    "policyengine_us": ("policyengine-us", PE_US_PIN),
    "policyengine_core": ("policyengine-core", PE_CORE_PIN),
}
STAGING_DIR = "staging"
SIDECAR_SCHEMA = 2
MANIFEST_SCHEMA = 2
# The povcalc folders whose uncommitted changes would make a run's code
# differ from its recorded commit.
POVCALC_CODE_DIRS = ("povcalc", "scripts")
# The povcalc modules this script imports; each must come from this
# checkout (``require_povcalc_origin``).
POVCALC_MODULES = (
    "povcalc",
    "povcalc.asec",
    "povcalc.engine",
    "povcalc.overlay_lock",
    "povcalc.pe_diagnostics",
    "povcalc.pe_inputs",
)
# Take-up mode labels; the manifest carries them so build_all_artifacts.py
# reads each overlay's mode instead of assuming one.
TAKEUP_LABELS: Dict[str, str] = {
    "reported": "reported receipt (CPS ASEC)",
    "full": "full take-up (PolicyEngine US default)",
}
PARTS = ("tax", "transfer", "all")
TAX_COLUMNS = ("fedtax_bc", "eitc", "actc", "other_credits", "sttax", "fica")
# ``tanf`` = ``pe_tanf_only`` + ``cps_other_assistance`` (see the module
# docstring); the last two are diagnostics that no measure reads.
TRANSFER_COLUMNS = (
    "ssi",
    "tanf",
    "snap",
    "housing",
    "school_lunch",
    "liheap",
    "wic",
    "broadband",
    "pe_tanf_only",
    "cps_other_assistance",
)
WIC_CHILD_AGE_PARAMETER = "gov.usda.wic.age_limit.child"
SS_RETIREMENT_AGE_PARAMETER = "gov.ssa.social_security.minimum_retirement_age"
SSI_AGED_THRESHOLD_PARAMETER = "gov.ssa.ssi.eligibility.aged_threshold"
# School meal reimbursement rates: breakfast (School Breakfast Program) and
# lunch (National School Lunch Program). The transfer reform zeroes every
# breakfast leaf (module docstring).
SCHOOL_BREAKFAST_PARAMETER = "gov.usda.school_meals.amount.sbp"
SCHOOL_LUNCH_PARAMETER = "gov.usda.school_meals.amount.nslp"
SCHOOL_MEALS_REFORM_NAME = "povcalc school lunch only"
SCHOOL_MEALS_SCOPE = "NSLP lunch only (SBP rates set to 0 by reform)"
# The tax overlay comes from current law and reads no school meals.
TAX_SCHOOL_MEALS_SCOPE = "not read (current-law tax simulation)"
SCHOOL_MEALS_NOTES: Dict[str, str] = {
    "scope": (
        "school_lunch is PolicyEngine US's free plus reduced-price school "
        "meals with every School Breakfast Program rate "
        f"({SCHOOL_BREAKFAST_PARAMETER}) set to 0 by reform, so it values "
        "lunch only, the scope of Census's SPM_SCHLUNCH."
    ),
    "census_differences": (
        "Census also adds the value of USDA Foods (commodities) and imputes "
        "Summer EBT; PolicyEngine US values each free or reduced-price "
        "lunch at the federal reimbursement rate for its tier less the "
        "paid-meal rate."
    ),
}
# SPM unit income that SNAP counts in full as unearned income
# (snap_unearned_income). Transfer runs set every program on this list that
# PolicyEngine US computes to 0 as an input, except the ones kept here
# (module docstring).
SNAP_UNIT_SOURCES_PARAMETER = "gov.usda.snap.income.sources.unearned_spm_unit"
SNAP_UNIT_SOURCES_KEPT: Dict[str, str] = {
    "tanf": SNAP_KEPT_TANF_REASON,
    "snap_reported_unit_cash_assistance": (
        "passes through unit-level CAPI and AABD inputs, which the overlay "
        "never gives"
    ),
}
# Entity and definition periods a zeroed program may have: one value per
# SPM unit, written for each month or for the year.
SNAP_UNIT_GRANT_ENTITY = "spm_unit"
SNAP_UNIT_GRANT_PERIODS = ("month", "year")
# The manifest's disclosure of each year's DBTN_VAL comparison.
RETIREMENT_SOURCE_DISCLOSURE = "retirement_source_totals_by_year"
# Preflight: chunk 0 of PREFLIGHT_CHUNKS whole, then as chunks 0 and 1 of
# twice as many. Dollar outputs are rounded to cents, so whole and chunked
# runs may differ by at most one cent.
PREFLIGHT_CHUNKS = 64
PREFLIGHT_DOLLAR_TOLERANCE = 0.01
# Preflight compares both kinds in both take-up modes (D5).
PREFLIGHT_KINDS = ("tax", "transfer")
FILESTAT_TO_PE = {
    1: "JOINT",
    2: "JOINT",
    3: "JOINT",
    4: "HEAD_OF_HOUSEHOLD",
    5: "SINGLE",
}


# --- provenance -------------------------------------------------------------


def policyengine_us_provenance() -> dict:
    """Describe the installed policyengine-us build (version, install, commit).

    An editable install reports its checkout's pyproject version string, which
    does not reflect commits made after that version bump, so record the source
    checkout's commit as well, abbreviated to 7 characters (longer only if git
    needs more to stay unique) to match the hand-recorded build file.
    """
    dist = importlib.metadata.distribution("policyengine-us")
    info = {
        "version": dist.version,
        "policyengine_core_version": importlib.metadata.version(
            "policyengine-core"
        ),
        "editable": False,
        "local_checkout": False,
        "commit": None,
        "recorded_on": datetime.date.today().isoformat(),
    }
    direct_url = dist.read_text("direct_url.json")
    if direct_url:
        meta = json.loads(direct_url)
        info["editable"] = bool(meta.get("dir_info", {}).get("editable"))
        url = meta.get("url") or ""
        if url.startswith("file://"):
            info["local_checkout"] = True
            src = url[len("file://") :]
            try:
                info["commit"] = subprocess.run(
                    ["git", "-C", src, "rev-parse", "--short=7", "HEAD"],
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout.strip()
            except (OSError, subprocess.CalledProcessError):
                pass
    else:
        info["installed_from"] = "PyPI wheel"
    return info


def same_commit(a: str | None, b: str | None) -> bool:
    """Whether two commit ids name the same commit, allowing abbreviations.

    Git abbreviates to different lengths in different repositories, so treat
    the ids as equal when the longer starts with the shorter and the shorter
    has at least 7 characters.
    """
    if not a or not b:
        return False
    short, full = sorted((a.lower(), b.lower()), key=len)
    return len(short) >= 7 and full.startswith(short)


def merge_recorded_build(prov: dict, path: Path = PE_BUILD_OUT) -> dict:
    """Keep the parameter pin and any fields for the same overlay build.

    ``policyengine_us_build.json`` also holds fields this script cannot detect
    (base release, upstream commits, PyPI publish record and listing check,
    note). They describe one version and commit, so drop them when either
    changes. Commits match by abbreviation prefix (``same_commit``); two
    PyPI installs of the same version count as the same build.
    ``parameter_pin`` describes the packaged parameter snapshot and survives
    changes to the overlay build.
    """
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return prov
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"Cannot read build record {path}: {exc}") from exc
    if not isinstance(old, dict):
        raise ValueError(f"Build record {path} must contain a JSON object")
    old_commit, new_commit = old.get("commit"), prov.get("commit")
    merged = dict(prov)
    if old.get("version") == prov.get("version") and (
        not (old_commit or new_commit) or same_commit(old_commit, new_commit)
    ):
        merged = {**old, **prov}
    if "parameter_pin" in old:
        merged["parameter_pin"] = old["parameter_pin"]
    return merged


def installed_pe_versions() -> Dict[str, Optional[str]]:
    """Installed policyengine-us and policyengine-core versions.

    Reads package metadata only; nothing imports PolicyEngine. A package
    that is not installed reads None.
    """
    out: Dict[str, Optional[str]] = {}
    for key, (dist, _) in PE_DISTRIBUTIONS.items():
        try:
            out[key] = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            out[key] = None
    return out


def _direct_url(dist: str) -> Optional[str]:
    """The URL a distribution was installed from, if not a package index."""
    try:
        meta = importlib.metadata.distribution(dist)
    except importlib.metadata.PackageNotFoundError:
        return None
    text = meta.read_text("direct_url.json")
    if not text:
        return None
    return json.loads(text).get("url") or "an unnamed direct URL"


def require_pins(
    versions: Optional[Mapping[str, str]] = None,
    direct_url_of: Optional[Callable] = None,
) -> Dict[str, str]:
    """Stop unless PolicyEngine US and Core are the pinned releases.

    A local, editable or direct-URL install fails too, because its version
    string does not identify the code. Returns the versions. Reads
    package metadata only, so it can run before any PolicyEngine import.
    """
    versions = dict(versions or installed_pe_versions())
    direct_url_of = direct_url_of or _direct_url
    problems = []
    for key, (dist, pin) in PE_DISTRIBUTIONS.items():
        if versions.get(key) != pin:
            problems.append(
                f"{dist} {versions.get(key)} is installed; the pin is {pin}"
            )
        url = direct_url_of(dist)
        if url:
            problems.append(
                f"{dist} is installed from {url}, not a package index"
            )
    if problems:
        raise SystemExit("PolicyEngine pins not met: " + "; ".join(problems))
    return versions


def _distribution(name: str):
    """The installed distribution ``name`` (tests swap in stand-ins)."""
    return importlib.metadata.distribution(name)


def require_imported_pins(
    modules: Optional[Mapping] = None,
    distribution_of: Optional[Callable] = None,
) -> Dict[str, str]:
    """Stop unless the imported PolicyEngine packages are the pinned installs.

    ``require_pins`` reads package metadata, but ``import`` follows
    sys.path, so a checkout on PYTHONPATH could run other code (and
    ``soi_series`` read other YAML) under the pinned version. Call this
    right after importing PolicyEngine US: each package's ``__init__.py``
    must be the file its distribution's RECORD lists, at that
    distribution's location. Returns each package's resolved folder for
    the caller to print; nothing records it, so run ids stay the same on
    every machine.
    """
    modules = sys.modules if modules is None else modules
    distribution_of = distribution_of or _distribution
    problems: List[str] = []
    folders: Dict[str, str] = {}
    for package, (dist_name, _) in PE_DISTRIBUTIONS.items():
        module = modules.get(package)
        loaded = getattr(module, "__file__", None)
        if not loaded:
            problems.append(f"{package} is not imported from a file")
            continue
        loaded_path = Path(loaded).resolve()
        folders[package] = str(loaded_path.parent)
        try:
            dist = distribution_of(dist_name)
        except importlib.metadata.PackageNotFoundError:
            problems.append(f"{dist_name} is not installed")
            continue
        init = f"{package}/__init__.py"
        listed = {str(f).replace("\\", "/") for f in (dist.files or ())}
        if init not in listed:
            problems.append(f"{dist_name}'s RECORD does not list {init}")
            continue
        installed = Path(dist.locate_file(init)).resolve()
        if loaded_path != installed:
            problems.append(
                f"{package} was imported from {loaded_path.parent}, not "
                f"from {dist_name}'s install at {installed.parent}"
            )
    if problems:
        raise SystemExit(
            "PolicyEngine imports are not the pinned installs: "
            + "; ".join(problems)
        )
    return folders


def require_povcalc_origin(
    modules: Optional[Mapping] = None, repo: Path = REPO
) -> str:
    """Stop unless the povcalc this script imported is this checkout's.

    ``povcalc_commit`` records this checkout's commit, so the input
    mappings that run must be this checkout's too: each module in
    ``POVCALC_MODULES`` must resolve under ``<repo>/povcalc``. A povcalc
    that another sys.path entry, an installed copy or an earlier import
    supplied fails. Returns that folder, which the binding records as
    ``povcalc_origin``. Reads module paths only.
    """
    modules = sys.modules if modules is None else modules
    want = (Path(repo) / "povcalc").resolve()
    problems: List[str] = []
    for name in POVCALC_MODULES:
        loaded = getattr(modules.get(name), "__file__", None)
        if not loaded:
            problems.append(f"{name} is not imported from a file")
            continue
        path = Path(loaded).resolve()
        if want not in path.parents:
            problems.append(f"{name} was imported from {path}")
    if problems:
        raise SystemExit(
            f"povcalc is not imported from this checkout ({want}): "
            + "; ".join(problems)
        )
    return str(want)


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(REPO), *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _git_bytes(*args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(REPO), *args],
        capture_output=True,
        check=True,
    ).stdout


def dirty_state_sha256(
    git: Callable, git_bytes: Callable, root: Path = REPO
) -> str:
    """SHA-256 of the uncommitted code in povcalc/ and scripts/.

    Hashes ``git diff --binary HEAD`` of those folders, then each untracked
    file there (path and bytes, in path order), so two different dirty
    states of one commit never share a run id.
    """
    h = hashlib.sha256()
    h.update(git_bytes("diff", "--binary", "HEAD", "--", *POVCALC_CODE_DIRS))
    listed = git(
        "ls-files",
        "--others",
        "--exclude-standard",
        "-z",
        "--",
        *POVCALC_CODE_DIRS,
    )
    for rel in sorted(p for p in listed.split("\0") if p):
        h.update(b"\0" + rel.encode("utf-8") + b"\0")
        with (Path(root) / rel).open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
    return h.hexdigest()


def povcalc_commit(
    allow_dirty: bool = False,
    git: Optional[Callable] = None,
    git_bytes: Optional[Callable] = None,
    root: Path = REPO,
) -> dict:
    """This checkout's HEAD commit and whether its code folders are dirty.

    Stops when povcalc/ or scripts/ has uncommitted or untracked changes,
    unless ``allow_dirty``; the binding then records ``povcalc_dirty`` and
    ``povcalc_dirty_sha256`` (``dirty_state_sha256``).
    """
    git = git or _git
    git_bytes = git_bytes or _git_bytes
    commit = git("rev-parse", "HEAD").strip()
    if len(commit) != 40:
        raise SystemExit(f"git rev-parse HEAD gave {commit!r}")
    dirty = git("status", "--porcelain", "--", *POVCALC_CODE_DIRS).strip()
    if dirty and not allow_dirty:
        raise SystemExit(
            "povcalc/ or scripts/ has uncommitted changes; commit them or "
            f"pass --allow-dirty:\n{dirty}"
        )
    return {
        "povcalc_commit": commit,
        "povcalc_dirty": bool(dirty),
        "povcalc_dirty_sha256": (
            dirty_state_sha256(git, git_bytes, root) if dirty else None
        ),
    }


def run_binding(
    reference_year: int,
    mode: str,
    kind: str,
    asec_zip_sha256: str,
    commit: Mapping,
    versions: Mapping[str, str],
    shares: Mapping,
    povcalc_origin: str,
) -> dict:
    """Everything that fixes what one run of one overlay kind produces.

    ``povcalc_origin`` is the povcalc folder the run imported
    (``require_povcalc_origin``), so runs from two checkouts of one commit
    get different run ids.
    """
    if mode not in TAKEUP_MODES:
        raise ValueError(f"mode must be one of {TAKEUP_MODES}")
    if kind not in ("tax", "transfer"):
        raise ValueError("kind must be tax or transfer")
    dirty = bool(commit["povcalc_dirty"])
    dirty_sha = commit.get("povcalc_dirty_sha256")
    if dirty != bool(dirty_sha):
        raise ValueError(
            "A dirty run needs povcalc_dirty_sha256, and a clean run has none"
        )
    return {
        "reference_year": int(reference_year),
        "mode": mode,
        "kind": kind,
        "asec_zip_sha256": str(asec_zip_sha256),
        "povcalc_commit": commit["povcalc_commit"],
        "povcalc_dirty": dirty,
        "povcalc_dirty_sha256": dirty_sha,
        "povcalc_origin": str(povcalc_origin),
        "policyengine_us": versions["policyengine_us"],
        "policyengine_core": versions["policyengine_core"],
        "soi_shares": json.loads(json.dumps(dict(shares))),
        "school_meals_scope": (
            SCHOOL_MEALS_SCOPE
            if kind == "transfer"
            else TAX_SCHOOL_MEALS_SCOPE
        ),
    }


def canonical_json(obj) -> str:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def run_id(binding: Mapping) -> str:
    """First 16 hex digits of the SHA-256 of the binding's canonical JSON."""
    digest = hashlib.sha256(canonical_json(binding).encode("utf-8"))
    return digest.hexdigest()[:16]


# --- inputs -----------------------------------------------------------------


def load_asec_tables(
    reference_year: int,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Read the person and household columns the overlay needs."""
    path = ensure_asec_zip(reference_year)
    sy = int(ASEC_RELEASES[reference_year]["survey_year"])
    yy = f"{sy % 100:02d}"
    want_p, want_h = set(PERSON_COLS), set(HOUSEHOLD_COLS)
    with zipfile.ZipFile(path) as archive:
        with archive.open(find_zip_member(archive, f"pppub{yy}.csv")) as f:
            pp = pd.read_csv(f, usecols=lambda c: c in want_p)
        with archive.open(find_zip_member(archive, f"hhpub{yy}.csv")) as f:
            hh = pd.read_csv(f, usecols=lambda c: c in want_h)
    for opt in OPTIONAL_PERSON_COLS:
        if opt not in pp.columns:
            pp[opt] = 0
    missing = [c for c in PERSON_COLS if c not in pp.columns]
    missing += [c for c in HOUSEHOLD_COLS if c not in hh.columns]
    if missing:
        raise KeyError(f"RY{reference_year} CPS ASEC lacks {missing}")
    return pp, hh


def soi_series(root=None) -> Dict[str, Dict[int, float]]:
    """Each SOI split series' observed values by tax year.

    Reads the raw YAML files in the installed policyengine-us package
    (``SOI_YAML_DIR``), never the processed parameter tree: PolicyEngine US
    uprates these series, which appends projected years to the tree. Pass
    ``root`` to read another folder (tests use fixtures).
    """
    if root is None:
        from importlib.resources import files

        root = files("policyengine_us").joinpath(*SOI_YAML_DIR.split("/"))
    return read_soi_series(root)


def soi_source() -> str:
    """Where ``soi_series`` read the SOI values, for the shares' record."""
    version = importlib.metadata.version("policyengine-us")
    return f"raw YAML at policyengine-us {version}"


def _age_parameter(parameters, path: str, year: int) -> float:
    """Read a positive, finite age from the live PolicyEngine US tree."""
    node = parameters
    for part in path.split("."):
        node = getattr(node, part)
    value = float(node(f"{year}-01-01"))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{path} is {value} in {year}")
    return value


def wic_child_age_limit(parameters, year: int) -> float:
    """PolicyEngine US's WIC child age limit for ``year``."""
    return _age_parameter(parameters, WIC_CHILD_AGE_PARAMETER, year)


def social_security_ages(parameters, year: int) -> Tuple[float, float]:
    """Read the Social Security retirement age and SSI aged threshold."""
    return (
        _age_parameter(parameters, SS_RETIREMENT_AGE_PARAMETER, year),
        _age_parameter(parameters, SSI_AGED_THRESHOLD_PARAMETER, year),
    )


def _social_security_age_checks(
    ss_retirement_age: float, ssi_aged_threshold: float
) -> dict:
    return {
        "ss_retirement_age": {
            "value": ss_retirement_age,
            "parameter": SS_RETIREMENT_AGE_PARAMETER,
        },
        "ssi_aged_threshold": {
            "value": ssi_aged_threshold,
            "parameter": SSI_AGED_THRESHOLD_PARAMETER,
        },
    }


def parameter_leaves(parameters, path: str) -> List[str]:
    """Dotted paths of every leaf parameter under ``path``.

    Reads the loaded tree (``ParameterNode.children`` down to parameters,
    which hold ``values_list``), so leaves added or renamed upstream are
    never missed. A node that is neither, such as a scale, fails.
    """
    leaves: List[str] = []

    def walk(node, where: str) -> None:
        children = getattr(node, "children", None)
        if children is not None:
            for name in sorted(children):
                walk(children[name], f"{where}.{name}")
        elif hasattr(node, "values_list"):
            leaves.append(where)
        else:
            raise TypeError(f"{where} is neither a node nor a parameter")

    walk(parameters.get_child(path), path)
    return leaves


def school_breakfast_reform_values(parameters) -> Dict[str, Dict[str, float]]:
    """Reform values that set every breakfast rate to 0 for all time.

    The zero is a float: ``school_meal_daily_rate`` divides into a copy of
    the rate array, which must stay a float array.
    """
    leaves = parameter_leaves(parameters, SCHOOL_BREAKFAST_PARAMETER)
    if not leaves:
        raise ValueError(f"{SCHOOL_BREAKFAST_PARAMETER} has no leaves")
    return {leaf: {"ETERNITY": 0.0} for leaf in leaves}


def school_breakfast_reform(parameters):
    """A PolicyEngine Core reform that zeroes every breakfast rate.

    ``Reform.from_dict`` (policyengine-core 3.43.0) maps "ETERNITY" to
    ``Parameter.update(value=...)``, which replaces every dated value.
    """
    from policyengine_core.reforms import Reform

    return Reform.from_dict(
        school_breakfast_reform_values(parameters),
        country_id="us",
        name=SCHOOL_MEALS_REFORM_NAME,
    )


def reformed_system(system, reform):
    """The system a Microsimulation built with ``reform`` uses.

    PolicyEngine US 2.184.2 derives it from the default system when it can
    (``derive_reform_system``), as ``Microsimulation`` does, and otherwise
    builds ``CountryTaxBenefitSystem(reform=...)``. Nothing is simulated.
    """
    can_derive = getattr(system, "can_derive_reform_systems", None)
    if can_derive is not None and can_derive():
        return system.derive_reform_system(reform)
    return type(system)(reform=reform)


def _dated_values(parameter) -> List[Tuple[str, object]]:
    return [(v.instant_str, v.value) for v in parameter.values_list]


def check_school_breakfast_reform(
    system, baseline_parameters, year: int
) -> dict:
    """Fail unless ``system`` runs with breakfast at 0 and lunch unchanged.

    Every breakfast leaf (the same set as the baseline tree's) must hold
    only zeros and read 0 at January 1 of ``year`` through
    ``get_parameters_at_instant``, the call formulas use; every lunch leaf
    must hold the baseline's dated values.
    """
    tree = system.parameters
    leaves = parameter_leaves(tree, SCHOOL_BREAKFAST_PARAMETER)
    baseline_leaves = parameter_leaves(
        baseline_parameters, SCHOOL_BREAKFAST_PARAMETER
    )
    if leaves != baseline_leaves:
        raise AssertionError(
            f"{SCHOOL_BREAKFAST_PARAMETER} leaves differ from the baseline"
        )
    instant = f"{year}-01-01"
    at_instant = system.get_parameters_at_instant(instant)
    for path in leaves:
        stored = [value for _, value in _dated_values(tree.get_child(path))]
        node = at_instant
        for part in path.split("."):
            node = node[part]
        if any(value != 0 for value in stored) or node != 0:
            raise AssertionError(f"The reform did not zero {path}")
    lunch = parameter_leaves(baseline_parameters, SCHOOL_LUNCH_PARAMETER)
    if parameter_leaves(tree, SCHOOL_LUNCH_PARAMETER) != lunch:
        raise AssertionError(f"{SCHOOL_LUNCH_PARAMETER} leaves changed")
    for path in lunch:
        if _dated_values(tree.get_child(path)) != _dated_values(
            baseline_parameters.get_child(path)
        ):
            raise AssertionError(f"The reform changed {path}")
    return {
        "school_meals_scope": SCHOOL_MEALS_SCOPE,
        "breakfast_leaves_zeroed": len(leaves),
        "lunch_leaves_unchanged": len(lunch),
        "checked_at": instant,
    }


def snap_unit_sources(parameters, year: int) -> List[str]:
    """The programs SNAP counts as SPM unit unearned income in ``year``.

    Reads ``SNAP_UNIT_SOURCES_PARAMETER`` from the loaded parameter tree
    at the start of every month of ``year``, the instants at which
    ``snap_unearned_income`` reads it, and returns each name once, in list
    order. Fails unless every value is a list of names and the year has
    at least one.
    """
    node = parameters.get_child(SNAP_UNIT_SOURCES_PARAMETER)
    names: List[str] = []
    for month in range(1, 13):
        value = node(f"{year}-{month:02d}-01")
        if not isinstance(value, (list, tuple)) or not all(
            isinstance(name, str) for name in value
        ):
            raise TypeError(
                f"{SNAP_UNIT_SOURCES_PARAMETER} is not a list of names in "
                f"{year}-{month:02d}: {value!r}"
            )
        for name in value:
            if name not in names:
                names.append(name)
    if not names:
        raise ValueError(f"{SNAP_UNIT_SOURCES_PARAMETER} is empty in {year}")
    return names


def computed_by(variable) -> Optional[str]:
    """How PolicyEngine Core computes ``variable``, or None for an input.

    "formula" when the variable has a formula, "adds/subtracts" when it
    declares ``adds`` or ``subtracts``; None otherwise, the variables
    policyengine-core 3.43.0's ``Variable.is_input_variable`` calls input
    variables.
    """
    if getattr(variable, "formulas", None):
        return "formula"
    if (
        getattr(variable, "adds", None) is not None
        or getattr(variable, "subtracts", None) is not None
    ):
        return "adds/subtracts"
    return None


def snap_unit_grants(sources: Iterable[str], variables: Mapping) -> List[dict]:
    """What the transfer runs do with each SNAP unit income source.

    ``sources`` comes from ``snap_unit_sources`` and ``variables`` from the
    loaded system. Each record holds the name, how PolicyEngine US
    computes it (``computed_by``), its entity and definition period, and
    the action: "kept" for ``SNAP_UNIT_SOURCES_KEPT`` (with the reason),
    "input only" for a variable with no formula (it gets no input), and
    "zeroed" for every other program, which the run sets to 0. Fails on a
    name PolicyEngine US does not define, and on a zeroed program that is
    not one value per SPM unit defined by month or year.
    """
    records = []
    for name in sources:
        if name not in variables:
            raise KeyError(
                f"{SNAP_UNIT_SOURCES_PARAMETER} names {name}, which "
                "PolicyEngine US does not define"
            )
        variable = variables[name]
        entity = getattr(getattr(variable, "entity", None), "key", None)
        record = {
            "name": name,
            "computed_by": computed_by(variable),
            "entity": entity,
            "definition_period": str(variable.definition_period),
        }
        if name in SNAP_UNIT_SOURCES_KEPT:
            record["action"] = "kept"
            record["reason"] = SNAP_UNIT_SOURCES_KEPT[name]
        elif record["computed_by"] is None:
            record["action"] = "input only"
        else:
            record["action"] = "zeroed"
            if (
                entity != SNAP_UNIT_GRANT_ENTITY
                or record["definition_period"] not in SNAP_UNIT_GRANT_PERIODS
            ):
                raise ValueError(
                    f"{name} is a {entity} variable defined by "
                    f"{record['definition_period']}; a zeroed program must "
                    f"be a {SNAP_UNIT_GRANT_ENTITY} variable defined by "
                    f"{' or '.join(SNAP_UNIT_GRANT_PERIODS)}"
                )
        records.append(record)
    return records


def zeroed_snap_unit_grants(records: Iterable[Mapping]) -> List[str]:
    """Names of the programs ``snap_unit_grants`` sets to 0."""
    return [r["name"] for r in records if r["action"] == "zeroed"]


def snap_unit_grant_inputs(
    records: Iterable[Mapping], spm_units: int
) -> Tuple[Dict[str, np.ndarray], frozenset]:
    """The 0 inputs for each zeroed program, and which are monthly.

    Each zeroed program gets one 0 per SPM unit. ``write_h5`` writes the
    monthly ones for all twelve months, so none relies on a ``set_input``
    to spread a yearly value.
    """
    records = [r for r in records if r["action"] == "zeroed"]
    inputs = {
        r["name"]: np.zeros(spm_units, dtype=np.float32) for r in records
    }
    monthly = frozenset(
        r["name"] for r in records if r["definition_period"] == "month"
    )
    return inputs, monthly


def with_snap_unit_grant_inputs(
    arrays: Mapping[str, np.ndarray], records: Iterable[Mapping]
) -> Tuple[Dict[str, np.ndarray], frozenset]:
    """``arrays`` plus the 0 inputs of ``snap_unit_grant_inputs``, and the
    monthly input names (``MONTHLY_INPUTS`` and the monthly programs).

    Fails if a zeroed program is already an input.
    """
    inputs, monthly = snap_unit_grant_inputs(
        records, len(arrays["spm_unit_id"])
    )
    clash = sorted(set(inputs) & set(arrays))
    if clash:
        raise ValueError(f"The overlay already sets {clash}")
    return {**arrays, **inputs}, MONTHLY_INPUTS | monthly


def check_snap_unit_grants_zero(
    sim, records: Iterable[Mapping], year: int, spm_units: int
) -> dict:
    """Fail unless every zeroed SNAP unit grant reads 0 in ``sim``.

    Runs after the transfer overlay is computed. Reads each zeroed program
    for every month of ``year`` (or for the year, if it is annual), the
    periods SNAP reads it for, and fails if any SPM unit's amount is not
    0 or the number of amounts is not ``spm_units``. Returns the record
    the run's diagnostics keep.
    """
    records = [dict(r) for r in records]
    zeroed = [r for r in records if r["action"] == "zeroed"]
    months = [f"{year}-{m:02d}" for m in range(1, 13)]
    for r in zeroed:
        periods = months if r["definition_period"] == "month" else [str(year)]
        for period in periods:
            values = np.asarray(
                sim.calculate(r["name"], period).values, dtype=np.float64
            )
            if values.shape != (spm_units,):
                raise AssertionError(
                    f"{r['name']} {period}: {values.size} amounts for "
                    f"{spm_units} SPM units"
                )
            nonzero = int((values != 0).sum())
            if nonzero:
                raise AssertionError(
                    f"{r['name']} reads a nonzero amount for {nonzero} SPM "
                    f"units in {period}; its 0 input did not hold"
                )
    return {
        "parameter": SNAP_UNIT_SOURCES_PARAMETER,
        "sources": records,
        "zeroed": [r["name"] for r in zeroed],
        "all_zero": True,
        "checked_periods": {
            r["name"]: (12 if r["definition_period"] == "month" else 1)
            for r in zeroed
        },
        "spm_units": spm_units,
    }


def check_input_names(
    variables: Mapping,
    names: Iterable[str],
    monthly: Iterable[str] = MONTHLY_INPUTS,
) -> None:
    """Fail unless PolicyEngine US defines every input the overlay writes.

    PolicyEngine Core drops unknown dataset variables without a warning, so
    a renamed or removed variable would silently leave an input unset.
    ``write_h5`` writes the ``monthly`` inputs (``MONTHLY_INPUTS``, plus
    the monthly zeroed SNAP unit grants in a transfer run) for each month
    and every other input for the year, so each variable's definition
    period must match: month for the monthly inputs, year or eternity for
    the rest.
    """
    names = list(names)
    monthly = frozenset(monthly)
    unknown = sorted(n for n in names if n not in variables)
    if unknown:
        raise KeyError(f"PolicyEngine US does not define {unknown}")
    period = {n: str(variables[n].definition_period) for n in names}
    wrong_period = sorted(
        n for n in names if n in monthly and period[n] != "month"
    )
    if wrong_period:
        raise ValueError(f"Expected monthly variables: {wrong_period}")
    not_annual = sorted(
        n
        for n in names
        if n not in monthly and period[n] not in ("year", "eternity")
    )
    if not_annual:
        raise ValueError(f"Expected annual variables: {not_annual}")


def write_h5(
    arrays: Mapping[str, np.ndarray],
    year: int,
    path: Path,
    monthly: Iterable[str] = MONTHLY_INPUTS,
) -> None:
    """Write inputs in PolicyEngine Core's TIME_PERIOD_ARRAYS layout.

    The ``monthly`` inputs get one dataset per month of ``year``; every
    other input gets one for the year.
    """
    import h5py

    monthly = frozenset(monthly)
    with h5py.File(path, "w") as f:
        for name, arr in arrays.items():
            grp = f.create_group(name)
            if name in monthly:
                for m in range(1, 13):
                    grp.create_dataset(f"{year}-{m:02d}", data=arr)
            else:
                grp.create_dataset(str(year), data=arr)


# --- simulation -------------------------------------------------------------


def first_member_rows(ids: np.ndarray) -> pd.Series:
    """Row of the first person in each unit, indexed by unit id."""
    return pd.Series(np.arange(len(ids), dtype=np.int64)).groupby(ids).first()


def _by_id(sim, entity_id: str, var: str, year: int) -> pd.Series:
    ids = np.asarray(sim.calculate(entity_id, year).values, dtype=np.int64)
    vals = np.asarray(sim.calculate(var, year).values, dtype=np.float64)
    return pd.Series(vals, index=ids)


def simulate(
    pp: pd.DataFrame,
    hh: pd.DataFrame,
    year: int,
    shares: Mapping,
    takeup: str,
    kinds: List[str],
    wic_child_age: Optional[float] = None,
    *,
    ss_retirement_age: float,
    ssi_aged_threshold: float,
) -> Tuple[Optional[pd.DataFrame], Optional[pd.DataFrame], dict]:
    """Run PolicyEngine US on these persons; return overlays and checks.

    The tax overlay comes from a simulation of current law on the mapped
    inputs. The transfer overlay comes from a simulation under
    ``school_breakfast_reform``, checked by
    ``check_school_breakfast_reform`` before any output is read, whose
    inputs also set every SNAP unit grant PolicyEngine US computes to 0
    (``snap_unit_grants``); ``check_snap_unit_grants_zero`` then checks
    that each reads 0. The two run one after the other, and each is freed
    before the next.
    """
    from policyengine_core.data import Dataset
    from policyengine_us import Microsimulation
    from policyengine_us.system import system

    class _H5(Dataset):
        data_format = Dataset.TIME_PERIOD_ARRAYS

        def __init__(self, file_path: Path) -> None:
            self.file_path = file_path
            self.time_period = year
            self.name = f"povcalc_cps_{year}"
            self.label = f"CPS ASEC {year}"

        def generate(self) -> None:
            pass

    arrays = build_input_arrays(
        pp,
        hh,
        shares,
        takeup=takeup,
        wic_child_age_limit=wic_child_age,
        ss_retirement_age=ss_retirement_age,
        ssi_aged_threshold=ssi_aged_threshold,
    )
    tax_df = tr_df = None
    checks: dict = {
        "persons": len(pp),
        "takeup": takeup,
        "wic_child_age_limit": {
            "value": wic_child_age,
            "parameter": WIC_CHILD_AGE_PARAMETER,
        },
        **_social_security_age_checks(ss_retirement_age, ssi_aged_threshold),
        "retirement_inputs_conserved": True,
        **input_diagnostics(pp),
    }
    n = len(pp)
    key = {
        "PH_SEQ": pp["PH_SEQ"].to_numpy(dtype=np.int64),
        "P_SEQ": pp["P_SEQ"].to_numpy(dtype=np.int64),
    }

    def build_sim(h5: Path, inputs, monthly, reform=None):
        sim = Microsimulation(dataset=_H5(h5), reform=reform)
        check_input_names(sim.tax_benefit_system.variables, inputs, monthly)
        person_ids = np.asarray(sim.calculate("person_id", year).values)
        if not np.array_equal(person_ids, arrays["person_id"]):
            raise AssertionError("PolicyEngine US reordered persons")
        return sim

    with tempfile.TemporaryDirectory() as tmp:
        if "tax" in kinds:
            h5 = Path(tmp) / f"cps_{year}_tax.h5"
            write_h5(arrays, year, h5, MONTHLY_INPUTS)
            sim = build_sim(h5, arrays, MONTHLY_INPUTS)
            tax_df = tax_overlay(sim, pp, year, key, n)
            checks.update(tax_checks(sim, pp, year))
            del sim
            gc.collect()
        if "transfer" in kinds:
            sources = snap_unit_sources(system.parameters, year)
            grants = snap_unit_grants(sources, system.variables)
            tr_inputs, monthly = with_snap_unit_grant_inputs(arrays, grants)
            h5 = Path(tmp) / f"cps_{year}_transfer.h5"
            write_h5(tr_inputs, year, h5, monthly)
            sim = build_sim(
                h5,
                tr_inputs,
                monthly,
                school_breakfast_reform(system.parameters),
            )
            checks["school_meals_reform"] = check_school_breakfast_reform(
                sim.tax_benefit_system, system.parameters, year
            )
            checks["school_meals_scope"] = SCHOOL_MEALS_SCOPE
            checks["school_meals_notes"] = dict(SCHOOL_MEALS_NOTES)
            if snap_unit_sources(sim.tax_benefit_system.parameters, year) != (
                sources
            ):
                raise AssertionError(
                    f"The transfer simulation's {SNAP_UNIT_SOURCES_PARAMETER}"
                    " differs from the loaded system's"
                )
            tr_df = transfer_overlay(sim, pp, year, key, n)
            checks["snap_unit_grants"] = check_snap_unit_grants_zero(
                sim, grants, year, len(arrays["spm_unit_id"])
            )
            checks.update(transfer_checks(pp, tr_df))
            del sim, tr_inputs
            gc.collect()
    return tax_df, tr_df, checks


def tax_overlay(sim, pp, year: int, key: dict, n: int) -> pd.DataFrame:
    tu = {
        v: _by_id(sim, "tax_unit_id", v, year)
        for v in (
            "income_tax",
            "income_tax_before_refundable_credits",
            "eitc",
            "refundable_ctc",
            "state_income_tax",
            "employee_payroll_tax",
        )
    }
    fed_net = tu["income_tax"]
    fed_bc = tu["income_tax_before_refundable_credits"]
    other = (fed_bc - fed_net) - tu["eitc"] - tu["refundable_ctc"]
    # Keep fedtax_bc - eitc - actc - other_credits == income_tax.
    neg = other < 0
    fed_bc = fed_bc.where(~neg, fed_net + tu["eitc"] + tu["refundable_ctc"])
    other = other.where(~neg, 0.0)
    se = np.asarray(
        sim.calculate("self_employment_tax", year).values, dtype=np.float64
    )
    df = pd.DataFrame({**key, **{c: np.zeros(n) for c in TAX_COLUMNS}})
    df["fica"] = np.round(se, 2)
    first = first_member_rows(pp["TAX_ID"].to_numpy(dtype=np.int64))
    rows, ids = first.to_numpy(), first.index.to_numpy()
    for col, series in (
        ("fedtax_bc", fed_bc),
        ("eitc", tu["eitc"]),
        ("actc", tu["refundable_ctc"]),
        ("other_credits", other),
        ("sttax", tu["state_income_tax"]),
    ):
        df.loc[rows, col] = np.round(series.loc[ids].to_numpy(), 2)
    df.loc[rows, "fica"] += np.round(
        tu["employee_payroll_tax"].loc[ids].to_numpy(), 2
    )
    return df


def transfer_overlay(sim, pp, year: int, key: dict, n: int) -> pd.DataFrame:
    spm = {
        v: _by_id(sim, "spm_unit_id", v, year)
        for v in (
            "snap",
            "tanf",
            "free_school_meals",
            "reduced_price_school_meals",
        )
    }
    df = pd.DataFrame({**key, **{c: np.zeros(n) for c in TRANSFER_COLUMNS}})
    for col in ("ssi", "wic"):
        df[col] = np.round(
            np.asarray(sim.calculate(col, year).values, dtype=np.float64), 2
        )
    first = first_member_rows(pp["SPM_ID"].to_numpy(dtype=np.int64))
    rows, ids = first.to_numpy(), first.index.to_numpy()
    # Lunch only: the transfer simulation zeroes breakfast rates (module
    # docstring).
    lunch = spm["free_school_meals"] + spm["reduced_price_school_meals"]
    for col, series in (
        ("snap", spm["snap"]),
        ("pe_tanf_only", spm["tanf"]),
        ("school_lunch", lunch),
    ):
        df.loc[rows, col] = np.round(series.loc[ids].to_numpy(), 2)
    # PolicyEngine US's TANF replaces only CPS's TANF; other assistance
    # (PAW_TYP 2) stays (module docstring).
    df["cps_other_assistance"] = np.round(cps_other_assistance(pp), 2)
    df["tanf"] = np.round(df["pe_tanf_only"] + df["cps_other_assistance"], 2)
    # PolicyEngine US does not model these here; keep CPS ASEC values.
    for col, cps in (
        ("housing", "SPM_CAPHOUSESUB"),
        ("liheap", "SPM_ENGVAL"),
        ("broadband", "SPM_BBSUBVAL"),
    ):
        df.loc[rows, col] = pp[cps].to_numpy(dtype=np.float64)[rows]
    return df


def tax_checks(sim, pp: pd.DataFrame, year: int) -> dict:
    """Counts that show the inputs reached PolicyEngine US as intended."""
    ss_out = float(np.sum(sim.calculate("social_security", year).values))
    fs = pd.Series(
        np.asarray(sim.calculate("filing_status", year).values).astype(str),
        index=np.asarray(sim.calculate("tax_unit_id", year).values),
    )
    head = first_member_rows(pp["TAX_ID"].to_numpy(dtype=np.int64))
    cps = pd.Series(
        pp["FILESTAT"].to_numpy()[head.to_numpy()], index=head.index
    ).map(FILESTAT_TO_PE)
    filers = cps.dropna()
    agree = int((fs.loc[filers.index].to_numpy() == filers.to_numpy()).sum())
    county = np.asarray(sim.calculate("county_fips", year).values).astype(str)
    return {
        "social_security_input_sum": float(pp["SS_VAL"].sum()),
        "social_security_pe_sum": ss_out,
        "cps_filer_tax_units": int(len(filers)),
        "filing_status_agrees_with_filestat": agree,
        "households_with_county": int((county != "").sum()),
        "households": int(len(county)),
    }


def transfer_checks(pp: pd.DataFrame, tr_df: pd.DataFrame) -> dict:
    """Program totals, participation diagnostics and disclosures.

    The overlay is joined to ``pp`` by (PH_SEQ, P_SEQ). SPM unit amounts
    count once per unit with the unit weight and person amounts with
    MARSUPWT / 100 (``povcalc.pe_diagnostics``); ``tanf`` adds the two
    parts. ``participation`` holds the per-program cross-tabs, which
    ``merge`` adds over chunks.
    """
    billions = overlay_billions(
        pp, tr_df, TRANSFER_UNIT_COLUMNS, TRANSFER_PERSON_COLUMNS
    )
    billions["tanf"] = (
        billions["pe_tanf_only"] + billions["cps_other_assistance"]
    )
    out: dict = {}
    for col in (
        "ssi",
        "tanf",
        "pe_tanf_only",
        "cps_other_assistance",
        "snap",
        "school_lunch",
        "wic",
    ):
        v = tr_df[col].to_numpy(dtype=np.float64)
        out[f"{col}_positive_rows"] = int((v > 0).sum())
        out[f"{col}_weighted_billions"] = billions[col]
    out["cps_tanf_replaced_weighted_billions"] = float(
        np.dot(cps_tanf_assistance(pp), person_weights(pp)) / 1e9
    )
    out["tanf_column"] = (
        "PolicyEngine US TANF plus CPS PAW_VAL of persons with PAW_TYP 2 "
        "(other assistance only). " + INPUT_NOTES["tanf_receipt"]
    )
    out["weights"] = {
        "person": PERSON_WEIGHT_RULE,
        "spm_unit": SPM_UNIT_WEIGHT_RULE,
    }
    out["participation"] = participation_diagnostics(pp, tr_df)
    out["disclosures"] = dict(DISCLOSURES)
    return out


# --- file handling ----------------------------------------------------------


def overlay_stem(kind: str, year: int, takeup: str = "reported") -> str:
    """Overlay file name without ``.csv.gz`` (``povcalc.engine`` names it)."""
    return pe_overlay_filename(kind, year, takeup)[: -len(".csv.gz")]


def csv_gz_bytes(df: pd.DataFrame) -> bytes:
    """``df`` as gzipped CSV bytes, with gzip mtime 0 so equal frames give
    equal bytes."""
    buf = io.BytesIO()
    df.to_csv(buf, index=False, compression={"method": "gzip", "mtime": 0})
    return buf.getvalue()


def _tmp_beside(path: Path) -> Path:
    """A temporary file name beside ``path`` that no other writer uses."""
    tag = f"{os.getpid()}.{secrets.token_hex(4)}"
    return path.with_name(f".{path.name}.{tag}.tmp")


def atomic_bytes(data: bytes, path: Path) -> str:
    """Write ``data`` to ``path`` through a temporary file of its own.

    Returns the SHA-256 of ``data``, the bytes this call wrote; it never
    re-reads ``path``, which another writer could replace.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_beside(path)
    try:
        with tmp.open("xb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return hashlib.sha256(data).hexdigest()


def atomic_csv(df: pd.DataFrame, path: Path) -> str:
    """Write ``df`` as gzipped CSV; return the SHA-256 of the bytes."""
    return atomic_bytes(csv_gz_bytes(df), path)


def atomic_json(obj, path: Path) -> None:
    atomic_bytes((json.dumps(obj, indent=1) + "\n").encode("utf-8"), path)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def parse_chunk(text: Optional[str]) -> Optional[Tuple[int, int]]:
    if not text:
        return None
    i, k = (int(x) for x in text.split("/"))
    if not 0 <= i < k:
        raise ValueError("--chunk must be i/K with 0 <= i < K")
    return i, k


def kinds_for(part: str, year: int, takeup: str = "reported") -> List[str]:
    """Overlays a run produces: no tax overlay under full take-up."""
    kinds = []
    if (
        part in ("tax", "all")
        and year in PE_TAX_OVERLAY_YEARS
        and takeup == "reported"
    ):
        kinds.append("tax")
    if part in ("transfer", "all") and year in PE_TRANSFER_OVERLAY_YEARS:
        kinds.append("transfer")
    return kinds


# --- staging, merge and publish ---------------------------------------------


OVERLAY_KEY = ("PH_SEQ", "P_SEQ")


def overlay_columns(kind: str) -> Tuple[str, ...]:
    """Every column an overlay of ``kind`` must hold, keys first."""
    return OVERLAY_KEY + (TAX_COLUMNS if kind == "tax" else TRANSFER_COLUMNS)


def stage_dir(out: Path, rid: str) -> Path:
    return Path(out) / STAGING_DIR / rid


def chunk_stem(stem: str, chunk: Tuple[int, int]) -> str:
    return f"{stem}.chunk{chunk[0]}of{chunk[1]}"


# Each chunk write attempt has its own id, and its CSV its own file.
ATTEMPT_ID = re.compile(r"[0-9a-f]{16}")


def new_attempt_id() -> str:
    """A fresh id for one chunk write attempt (16 hex digits)."""
    return secrets.token_hex(8)


def attempt_csv_name(chunk_name: str, attempt: str) -> str:
    """The CSV file one write attempt of chunk ``chunk_name`` writes."""
    return f"{chunk_name}.{attempt}.csv.gz"


def write_chunk(
    out: Path,
    binding: Mapping,
    df: pd.DataFrame,
    chunk: Tuple[int, int],
    persons_in_year: int,
    diagnostics: Optional[Mapping] = None,
    build: Optional[Mapping] = None,
    attempt: Optional[str] = None,
) -> Path:
    """Write one attempt of one chunk into the run's staging folder.

    Each call is a write attempt with its own id. Its CSV goes to a new
    file, ``<stem>.chunk<i>of<K>.<attempt id>.csv.gz``, that no other
    attempt writes, and its SHA-256 is of the bytes this attempt wrote,
    hashed in memory before the file is put in place. Then the chunk's
    sidecar, ``<stem>.chunk<i>of<K>.json``, records that file name and
    SHA-256 beside the chunk's diagnostics. A retry writes a new attempt
    file and replaces the sidecar, so the sidecar always pairs one
    attempt's file, hash and diagnostics; ``merge_chunks`` reads only the
    file the sidecar names. Returns the sidecar's path.
    """
    rid = run_id(binding)
    folder = stage_dir(out, rid)
    stem = overlay_stem(
        binding["kind"], binding["reference_year"], binding["mode"]
    )
    name = chunk_stem(stem, chunk)
    attempt = attempt or new_attempt_id()
    if not ATTEMPT_ID.fullmatch(attempt):
        raise ValueError(f"attempt id {attempt!r} is not 16 hex digits")
    csv = folder / attempt_csv_name(name, attempt)
    cache = Path(out).resolve()
    require_cache_write(csv, cache)
    if csv.exists():
        raise FileExistsError(f"{csv} exists; each attempt needs a new id")
    digest = atomic_csv(df, csv)
    sidecar = {
        "schema": SIDECAR_SCHEMA,
        "run_id": rid,
        "binding": dict(binding),
        "stem": stem,
        "chunk": [int(chunk[0]), int(chunk[1])],
        "persons_in_year": int(persons_in_year),
        "households_in_chunk": int(df["PH_SEQ"].nunique()),
        "persons_in_chunk": int(len(df)),
        "rows": int(len(df)),
        "attempt": attempt,
        "csv": csv.name,
        "csv_sha256": digest,
        "columns": [str(c) for c in df.columns],
        "policyengine_us_build": dict(build or {}),
        "diagnostics": dict(diagnostics or {}),
    }
    path = folder / f"{name}.json"
    require_cache_write(path, cache)
    atomic_json(sidecar, path)
    return path


def _whole_number_problems(keys: pd.DataFrame, where: str) -> List[str]:
    """Key columns that are not numeric whole numbers, as problems."""
    problems = []
    for col in OVERLAY_KEY:
        values = keys[col]
        if not pd.api.types.is_numeric_dtype(
            values
        ) or pd.api.types.is_bool_dtype(values):
            problems.append(f"{where} key {col} is not numeric")
            continue
        arr = values.to_numpy(np.float64)
        bad = ~np.isfinite(arr) | (arr != np.floor(arr))
        if bad.any():
            problems.append(
                f"{int(bad.sum())} {where} {col} keys are not whole numbers "
                f"(first: {arr[bad][:3].tolist()})"
            )
    return problems


def check_overlay_frame(
    frame: pd.DataFrame,
    columns: Iterable[str],
    cps_keys: pd.DataFrame,
    label: str,
) -> None:
    """Fail unless ``frame`` holds ``columns``, finite values and the
    year's CPS person keys exactly: none missing, none extra, none twice.

    Before any key is cast to an integer, every key (the frame's and the
    CPS's) must be a whole number, so a fractional key such as (1, 1.5)
    never stands in for (1, 1). Then the key sets must be equal and the
    frame must have one row per CPS person.
    """
    problems = []
    absent = [c for c in columns if c not in frame.columns]
    if absent:
        problems.append(f"missing columns {absent}")
    for col in frame.columns:
        if not pd.api.types.is_numeric_dtype(frame[col]):
            problems.append(f"column {col} is not numeric")
            continue
        bad = int((~np.isfinite(frame[col].to_numpy(np.float64))).sum())
        if bad:
            problems.append(f"column {col} has {bad} non-finite values")
    key = list(OVERLAY_KEY)
    if set(key) <= set(frame.columns):
        if len(frame) != len(cps_keys):
            problems.append(
                f"{len(frame)} rows for {len(cps_keys)} CPS persons"
            )
        not_whole = _whole_number_problems(
            frame, "overlay"
        ) + _whole_number_problems(cps_keys, "CPS")
        problems += not_whole
        if not not_whole:
            got = pd.MultiIndex.from_frame(frame[key].astype(np.int64))
            want = pd.MultiIndex.from_frame(cps_keys[key].astype(np.int64))
            dup = int(got.duplicated().sum())
            if dup:
                problems.append(f"{dup} duplicate person keys")
            if want.duplicated().any():
                problems.append("the CPS person keys are not unique")
            missing, extra = want.difference(got), got.difference(want)
            if len(missing):
                problems.append(
                    f"{len(missing)} CPS persons missing (first: "
                    f"{list(missing[:3])})"
                )
            if len(extra):
                problems.append(
                    f"{len(extra)} persons not in CPS (first: "
                    f"{list(extra[:3])})"
                )
    if problems:
        raise ValueError(f"{label}: " + "; ".join(problems))


def chunk_input_diagnostics(
    diagnostics: Optional[Mapping], where: str
) -> Optional[dict]:
    """A chunk's input diagnostics (``INPUT_DIAGNOSTIC_KEYS``), or None.

    None when the chunk recorded none of them; fails when it recorded only
    some.
    """
    diagnostics = diagnostics or {}
    have = [k for k in INPUT_DIAGNOSTIC_KEYS if k in diagnostics]
    if not have:
        return None
    if len(have) != len(INPUT_DIAGNOSTIC_KEYS):
        missing = sorted(set(INPUT_DIAGNOSTIC_KEYS) - set(have))
        raise ValueError(f"{where}: a chunk lacks input diagnostics {missing}")
    return {k: diagnostics[k] for k in INPUT_DIAGNOSTIC_KEYS}


def merge_chunks(
    folder: Path, stem: str, chunks: int, cps_keys: pd.DataFrame
) -> Tuple[pd.DataFrame, dict]:
    """Validate one run's K chunks in its staging folder and concatenate.

    Every sidecar must exist and hold the binding whose run id names the
    folder. Each sidecar names one write attempt's CSV
    (``attempt_csv_name``); merge reads that file's bytes once, checks
    their SHA-256 against the sidecar and parses those same bytes, so a
    file replaced at any point after its attempt hashed it fails, and
    other attempts' files are never read. Each chunk must match its row
    count and columns; the chunks must agree on persons in the year,
    which must equal the CPS person count; and the merged frame must hold
    the CPS person keys exactly (``check_overlay_frame``). Returns the
    merged frame and the merged sidecar (written by ``write_merged``).
    """
    folder = Path(folder)
    rid = folder.name
    sidecars = []
    for i in range(chunks):
        name = chunk_stem(stem, (i, chunks))
        path = folder / f"{name}.json"
        if not path.is_file():
            raise FileNotFoundError(
                f"{stem}: chunk {i}/{chunks} has no {path}"
            )
        raw = path.read_bytes()
        sidecar = json.loads(raw.decode("utf-8"))
        sidecar["_sidecar_sha256"] = hashlib.sha256(raw).hexdigest()
        sidecars.append(sidecar)
    binding = sidecars[0]["binding"]
    if run_id(binding) != rid:
        raise ValueError(f"{stem}: the binding's run id is not {rid}")
    if (
        overlay_stem(
            binding["kind"], binding["reference_year"], binding["mode"]
        )
        != stem
    ):
        raise ValueError(f"{stem}: the binding is for another overlay")
    frames = []
    for i, sidecar in enumerate(sidecars):
        name = chunk_stem(stem, (i, chunks))
        where = f"{stem} chunk {i}/{chunks}"
        if sidecar.get("binding") != binding or sidecar.get("run_id") != rid:
            raise ValueError(f"{where}: its binding differs from chunk 0's")
        if sidecar.get("chunk") != [i, chunks] or sidecar.get("stem") != stem:
            raise ValueError(f"{where}: its sidecar names another chunk")
        attempt = sidecar.get("attempt")
        if not (
            isinstance(attempt, str) and ATTEMPT_ID.fullmatch(attempt)
        ) or sidecar.get("csv") != attempt_csv_name(name, attempt):
            raise ValueError(
                f"{where}: its sidecar names {sidecar.get('csv')}, not a "
                "write attempt of this chunk"
            )
        csv = folder / sidecar["csv"]
        if not csv.is_file():
            raise FileNotFoundError(f"{where}: {csv} is missing")
        raw = csv.read_bytes()
        if hashlib.sha256(raw).hexdigest() != sidecar.get("csv_sha256"):
            raise ValueError(f"{where}: {csv.name} does not match its SHA-256")
        frame = pd.read_csv(io.BytesIO(raw), compression="gzip")
        if len(frame) != sidecar.get("rows"):
            raise ValueError(
                f"{where}: {len(frame)} rows, sidecar says "
                f"{sidecar.get('rows')}"
            )
        if list(frame.columns) != sidecar.get("columns"):
            raise ValueError(f"{where}: its columns differ from its sidecar")
        frames.append(frame)
    builds = {
        canonical_json(_build_without_date(s.get("policyengine_us_build")))
        for s in sidecars
    }
    if len(builds) != 1:
        raise ValueError(f"{stem}: chunks recorded different PE builds")
    persons = {int(s["persons_in_year"]) for s in sidecars}
    if len(persons) != 1:
        raise ValueError(
            f"{stem}: chunks disagree on persons in the year {sorted(persons)}"
        )
    persons_in_year = persons.pop()
    if persons_in_year != len(cps_keys):
        raise ValueError(
            f"{stem}: chunks count {persons_in_year} persons in the year; "
            f"CPS ASEC has {len(cps_keys)}"
        )
    merged = pd.concat(frames, ignore_index=True)
    check_overlay_frame(
        merged, overlay_columns(binding["kind"]), cps_keys, stem
    )
    merged_sidecar = {
        "schema": SIDECAR_SCHEMA,
        "merged": True,
        "run_id": rid,
        "binding": binding,
        "stem": stem,
        "chunks": chunks,
        "persons_in_year": persons_in_year,
        "rows": int(len(merged)),
        "columns": [str(c) for c in merged.columns],
        "chunk_sidecar_sha256": {
            chunk_stem(stem, (i, chunks)): s["_sidecar_sha256"]
            for i, s in enumerate(sidecars)
        },
        "chunk_csv": {
            chunk_stem(stem, (i, chunks)): {
                "csv": s["csv"],
                "sha256": s["csv_sha256"],
            }
            for i, s in enumerate(sidecars)
        },
        "policyengine_us_build": sidecars[0].get("policyengine_us_build"),
        "diagnostics": {
            f"{i}/{chunks}": s.get("diagnostics")
            for i, s in enumerate(sidecars)
        },
    }
    # Household chunks partition the year's persons, so the input
    # mapping's counts and dollars (the excluded early withdrawals among
    # them) add up to the year's.
    merged_sidecar["input_diagnostics"] = sum_chunks(
        [
            chunk_input_diagnostics(s.get("diagnostics"), stem)
            for s in sidecars
        ],
        f"{stem} input_diagnostics",
    )
    if binding["kind"] == "transfer":
        # Whole SPM units sit in one chunk, so the year's participation
        # counts and dollars are the chunks' sums.
        for field in ("participation", "disclosures"):
            merged_sidecar[field] = sum_chunks(
                [(s.get("diagnostics") or {}).get(field) for s in sidecars],
                f"{stem} {field}",
            )
    return merged, merged_sidecar


def write_merged(
    folder: Path,
    merged: pd.DataFrame,
    merged_sidecar: Mapping,
    *,
    locked_cache: Path | None = None,
) -> Path:
    """Write the merged CSV, then its sidecar with the SHA-256 of the
    bytes written (hashed in memory, never re-read from the path)."""
    stem = merged_sidecar["stem"]
    if len(merged) != merged_sidecar["rows"]:
        raise ValueError(f"{stem}: the merged frame is not the one checked")
    cache = Path(folder).resolve() if locked_cache is None else locked_cache
    csv = Path(folder) / f"{stem}.csv.gz"
    require_cache_write(csv, cache)
    digest = atomic_csv(merged, csv)
    sidecar = {
        **merged_sidecar,
        "csv": csv.name,
        "csv_sha256": digest,
    }
    path = Path(folder) / f"{stem}.json"
    require_cache_write(path, cache)
    atomic_json(sidecar, path)
    return path


def find_stage(
    out: Path,
    stem: str,
    marker: str,
    run_ids: Optional[Iterable[str]] = None,
) -> Path:
    """The one staging folder holding ``marker`` files for ``stem``.

    ``marker`` is a glob relative to the folder, such as
    ``<stem>.chunk*of*.json`` or ``<stem>.json``. When given,
    ``run_ids`` must name exactly one of the qualifying folders.
    """
    root = Path(out) / STAGING_DIR
    found = sorted(
        d
        for d in (root.iterdir() if root.is_dir() else [])
        if d.is_dir() and not d.name.startswith(".") and any(d.glob(marker))
    )
    requested = set(run_ids or ())
    if requested:
        found = [d for d in found if d.name in requested]
        if not found:
            raise SystemExit(
                f"{stem}: no staging run matches --run-id "
                f"{sorted(requested)} under {root}"
            )
    if len(found) != 1:
        names = [d.name for d in found]
        raise SystemExit(
            f"{stem}: expected one staging run under {root}, found {names}; "
            "pass --run-id to choose"
        )
    return found[0]


def load_cps_keys(year: int) -> pd.DataFrame:
    """The year's CPS ASEC person keys, from the SHA-256-checked zip."""
    path = ensure_asec_zip(year)
    sy = int(ASEC_RELEASES[year]["survey_year"])
    with zipfile.ZipFile(path) as archive:
        member = find_zip_member(archive, f"pppub{sy % 100:02d}.csv")
        with archive.open(member) as f:
            return pd.read_csv(f, usecols=list(OVERLAY_KEY))


def expected_publication(
    years: Optional[Iterable[int]] = None,
) -> List[Tuple[int, str, str]]:
    """(year, kind, mode) of every overlay a published set must hold
    (``povcalc.engine.expected_pe_overlays``, which consumers check)."""
    return expected_pe_overlays(None if years is None else list(years))


def expected_overlays(years: Iterable[int]) -> List[str]:
    return [
        pe_overlay_filename(kind, y, mode)
        for y, kind, mode in expected_publication(years)
    ]


def check_selected_chunks(folder: Path, stem: str, merged: Mapping) -> None:
    """Require the merge to match the chunks' selected attempts now.

    A retry replaces the chunk's sidecar, even if its CSV has identical
    bytes. Compare the attempt's CSV name (which includes its id) and
    SHA-256, as well as the sidecar's own hash, which binds its
    diagnostics and other metadata.
    """
    for i in range(merged["chunks"]):
        name = chunk_stem(stem, (i, merged["chunks"]))
        path = folder / f"{name}.json"
        if not path.is_file():
            raise ValueError(
                f"{name}: the selected chunk sidecar is missing; merge again"
            )
        raw = path.read_bytes()
        selected = json.loads(raw)
        if merged.get("chunk_sidecar_sha256", {}).get(name) != hashlib.sha256(
            raw
        ).hexdigest() or merged.get("chunk_csv", {}).get(name) != {
            "csv": selected.get("csv"),
            "sha256": selected.get("csv_sha256"),
        }:
            raise ValueError(
                f"{name}: the selected chunk attempt changed since merge; "
                "merge again"
            )


def collect_merged(
    out: Path,
    expected: Iterable[Tuple[int, str, str]],
    run_ids: Optional[Iterable[str]] = None,
) -> Dict[str, Tuple[Path, dict]]:
    """Each expected overlay's staging folder and merged sidecar, by file.

    Each merged sidecar must describe the overlay it is filed under, its
    binding must hash to its folder's run id, and its CSV must still match
    its SHA-256. The merge must also match the currently selected chunks.
    """
    found: Dict[str, Tuple[Path, dict]] = {}
    run_ids = tuple(run_ids or ())
    for year, kind, mode in expected:
        stem = overlay_stem(kind, year, mode)
        folder = find_stage(out, stem, f"{stem}.json", run_ids)
        sidecar = json.loads((folder / f"{stem}.json").read_text("utf-8"))
        binding = sidecar.get("binding") or {}
        if not sidecar.get("merged") or (
            binding.get("reference_year"),
            binding.get("kind"),
            binding.get("mode"),
        ) != (year, kind, mode):
            raise ValueError(f"{folder / stem}.json is not {stem}'s merge")
        if (
            run_id(binding) != folder.name
            or sidecar.get("run_id") != folder.name
        ):
            raise ValueError(f"{stem}: binding does not match {folder.name}")
        csv = folder / f"{stem}.csv.gz"
        if sidecar.get("csv") != csv.name or sha256(csv) != sidecar.get(
            "csv_sha256"
        ):
            raise ValueError(f"{stem}: {csv} does not match its SHA-256")
        check_selected_chunks(folder, stem, sidecar)
        found[csv.name] = (folder, sidecar)
    unused = set(run_ids) - {folder.name for folder, _ in found.values()}
    if unused:
        raise SystemExit(
            f"No expected merged staging runs match --run-id {sorted(unused)}"
        )
    return found


def _one_value(merged: Mapping[str, Tuple[Path, dict]], field: str):
    values = {
        json.dumps(s["binding"].get(field), sort_keys=True)
        for _, s in merged.values()
    }
    if len(values) != 1:
        raise ValueError(f"The runs differ in {field}: {sorted(values)}")
    return json.loads(values.pop())


def _build_without_date(build: Optional[Mapping]) -> dict:
    return {k: v for k, v in (build or {}).items() if k != "recorded_on"}


def transfer_diagnostics(
    merged: Mapping[str, Tuple[Path, dict]],
) -> Tuple[Dict[str, dict], dict]:
    """Each transfer overlay's participation, and the runs' disclosures.

    Every merged transfer run must carry both, and the runs' disclosures
    must agree, so a published set always states them.
    """
    participation: Dict[str, dict] = {}
    disclosures = set()
    for name, (_, s) in sorted(merged.items()):
        if s["binding"]["kind"] != "transfer":
            continue
        if not s.get("participation") or not s.get("disclosures"):
            raise ValueError(
                f"{name}: the run has no participation diagnostics or "
                "disclosures"
            )
        participation[name] = s["participation"]
        disclosures.add(canonical_json(s["disclosures"]))
    if len(disclosures) > 1:
        raise ValueError("The transfer runs state different disclosures")
    return participation, json.loads(disclosures.pop()) if disclosures else {}


def _dollars(amount: int) -> str:
    """Whole dollars with thousands separators and the sign first."""
    return f"-${-amount:,}" if amount < 0 else f"${amount:,}"


def retirement_source_totals(
    merged: Mapping[str, Tuple[Path, dict]],
) -> Tuple[Dict[str, dict], str]:
    """Each year's DBTN_VAL comparison, and the disclosure that states it.

    Reads ``DBTN_VAL_DIAGNOSTIC`` from every merged run's input
    diagnostics (``povcalc.pe_inputs.dbtn_val_comparison``, summed over
    chunks). Every run of a year reads the same CPS ASEC file, so the runs
    of a year must agree on the whole-dollar fields (and, to float
    rounding, on the weighted one). A difference is disclosed, not a
    failure.
    """
    by_year: Dict[str, dict] = {}
    for name, (_, s) in sorted(merged.items()):
        year = str(s["binding"]["reference_year"])
        got = (s.get("input_diagnostics") or {}).get(DBTN_VAL_DIAGNOSTIC)
        if not isinstance(got, Mapping) or set(got) != {
            *DBTN_VAL_WHOLE_DOLLAR_FIELDS,
            DBTN_VAL_WEIGHTED_FIELD,
        }:
            raise ValueError(
                f"{name}: the run has no {DBTN_VAL_DIAGNOSTIC} input "
                "diagnostic"
            )
        seen = by_year.setdefault(year, dict(got))
        if any(
            seen[k] != got[k] for k in DBTN_VAL_WHOLE_DOLLAR_FIELDS
        ) or not math.isclose(
            seen[DBTN_VAL_WEIGHTED_FIELD], got[DBTN_VAL_WEIGHTED_FIELD]
        ):
            raise ValueError(
                f"RY{year} runs disagree on {DBTN_VAL_DIAGNOSTIC}"
            )
    parts = []
    for year, got in sorted(by_year.items()):
        if not got["persons"]:
            parts.append(f"RY{year} equal for every person")
            continue
        parts.append(
            f"RY{year} different for {got['persons']:,} persons, by "
            f"{_dollars(got['absolute_dollars'])} in absolute value and "
            f"{_dollars(got['net_dollars'])} net (DST_VAL1 + DST_VAL2 - "
            f"DBTN_VAL, unweighted; ${got[DBTN_VAL_WEIGHTED_FIELD]:.6g} "
            "billion absolute, weighted)"
        )
    text = (
        "Census's DBTN_VAL compared with DST_VAL1 + DST_VAL2 on the source "
        "integers: " + "; ".join(parts) + ". The retirement inputs follow "
        "DST_VAL1 and DST_VAL2 by DST_SC code either way."
    )
    return by_year, text


def write_pointer(
    cache: Path, set_id: str, name: str = PE_OVERLAY_POINTER
) -> None:
    """Point ``<cache>/<name>`` (CURRENT by default) at ``set_id`` in one
    atomic replace."""
    pointer = Path(cache) / name
    require_cache_write(pointer, Path(cache).resolve())
    tmp = _tmp_beside(pointer)
    try:
        with tmp.open("x", encoding="utf-8") as f:
            f.write(set_id + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, pointer)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def publish_set(
    out: Path,
    cache: Path,
    expected: Optional[Iterable[Tuple[int, str, str]]] = None,
    run_ids: Optional[Iterable[str]] = None,
    allow_dirty: bool = False,
    build_path: Path = PE_BUILD_OUT,
    now: Optional[datetime.datetime] = None,
) -> Path:
    """Lock the staging and published roots through the pointer update."""
    # Deduplicate roots (including aliases) when staging and publishing
    # use the same cache. ExitStack releases any earlier locks even when
    # acquisition of a later one fails. Lock a child before its parent
    # when the same publish needs both.
    out, cache = Path(out).resolve(), Path(cache).resolve()
    with ExitStack() as locks:
        for root in sorted({out, cache}, reverse=True):
            locks.enter_context(cache_writer_lock(root, "publish"))
        return _publish_set(
            out, cache, expected, run_ids, allow_dirty, build_path, now, locks
        )


def _publish_set(
    out: Path,
    cache: Path,
    expected: Optional[Iterable[Tuple[int, str, str]]],
    run_ids: Optional[Iterable[str]],
    allow_dirty: bool,
    build_path: Path,
    now: Optional[datetime.datetime],
    locks: ExitStack,
) -> Path:
    """Publish the merged overlays as a fresh set and point CURRENT at it.

    Every expected overlay needs a merged sidecar, all from the same
    PolicyEngine US and Core (the pins), povcalc commit and povcalc
    folder; a run from a dirty checkout needs ``allow_dirty``. Files are
    copied into ``<cache>/sets/.incoming-<set id>/`` and checked, the
    manifest is written beside them, and the folder is renamed to
    ``<cache>/sets/<set id>/``. The set then must pass the check every
    consumer runs (``povcalc.engine.check_published_set``) with the build
    record about to be written. ``build_path`` (policyengine_us_build.json)
    is written next, and ``<cache>/CURRENT`` is replaced last, in one
    step, so an interrupted publish leaves CURRENT on the previous set.
    A set from dirty runs never moves CURRENT or the build record: it is
    pointed to by ``<cache>/CURRENT-dirty``, which only a caller that asks
    for it reads, and whatever is built from it is unpublished. The
    manifest's disclosures are the transfer runs' plus each year's
    DBTN_VAL comparison (``retirement_source_totals``). Returns the set's
    folder.
    """
    expected = list(expected or expected_publication())
    merged = collect_merged(out, expected, run_ids)
    us = _one_value(merged, "policyengine_us")
    core = _one_value(merged, "policyengine_core")
    commit = _one_value(merged, "povcalc_commit")
    dirty = _one_value(merged, "povcalc_dirty")
    dirty_sha = _one_value(merged, "povcalc_dirty_sha256")
    origin = _one_value(merged, "povcalc_origin")
    for name, (_, s) in sorted(merged.items()):
        year = s["binding"]["reference_year"]
        want = str(ASEC_RELEASES[year]["sha256"])
        if s["binding"].get("asec_zip_sha256") != want:
            raise ValueError(
                f"{name}: its run read CPS ASEC zip "
                f"{s['binding'].get('asec_zip_sha256')}, but ASEC_RELEASES "
                f"names {want} for {year}"
            )
        if not s.get("input_diagnostics"):
            raise ValueError(f"{name}: the run has no input diagnostics")
    if (us, core) != (PE_US_PIN, PE_CORE_PIN):
        raise ValueError(
            f"The runs used policyengine-us {us} and policyengine-core "
            f"{core}; the pins are {PE_US_PIN} and {PE_CORE_PIN}"
        )
    if dirty and not allow_dirty:
        raise ValueError(
            "The runs came from a dirty povcalc checkout; pass --allow-dirty"
        )
    builds = {
        canonical_json(_build_without_date(s.get("policyengine_us_build")))
        for _, s in merged.values()
    }
    if len(builds) != 1:
        raise ValueError("The runs recorded different PolicyEngine US builds")
    build = json.loads(builds.pop())
    if build.get("version") != us:
        raise ValueError(
            f"The runs' recorded build is {build.get('version')}, not {us}"
        )
    scopes = sorted(
        {
            s["binding"]["school_meals_scope"]
            for _, s in merged.values()
            if s["binding"]["kind"] == "transfer"
        }
    )
    if len(scopes) > 1:
        raise ValueError(f"The transfer runs differ in school meals {scopes}")
    shares_by_year: Dict[str, dict] = {}
    for _, s in merged.values():
        year = str(s["binding"]["reference_year"])
        shares = s["binding"]["soi_shares"]
        if shares_by_year.setdefault(year, shares) != shares:
            raise ValueError(f"RY{year} runs read different SOI shares")
    participation, disclosures = transfer_diagnostics(merged)
    _, source_totals = retirement_source_totals(merged)
    disclosures = {
        **disclosures,
        RETIREMENT_SOURCE_DISCLOSURE: source_totals,
    }
    files = {
        name: {
            "sha256": s["csv_sha256"],
            "rows": s["rows"],
            "columns": s["columns"],
            "reference_year": s["binding"]["reference_year"],
            "kind": s["binding"]["kind"],
            "mode": s["binding"]["mode"],
            "takeup": TAKEUP_LABELS[s["binding"]["mode"]],
            "school_meals_scope": s["binding"]["school_meals_scope"],
            "run_id": s["run_id"],
            "chunks": s["chunks"],
            "binding": s["binding"],
        }
        for name, (_, s) in sorted(merged.items())
    }
    now = now or datetime.datetime.now(datetime.timezone.utc)
    content = canonical_json({n: f["sha256"] for n, f in files.items()})
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]
    set_id = f"{now.strftime('%Y%m%dT%H%M%SZ')}-{digest}"
    pointer = PE_OVERLAY_DIRTY_POINTER if dirty else PE_OVERLAY_POINTER
    require_cache_write(cache / pointer, cache)
    record = None
    if not dirty:
        build_dir = build_path.parent.resolve()
        build_root = next(
            (root for root in (cache, out) if build_dir.is_relative_to(root)),
            None,
        )
        if build_root is None:
            build_root = locks.enter_context(
                cache_writer_lock(build_dir, "publish")
            )
        require_cache_write(build_path, build_root)
        record = merge_recorded_build(
            {
                **build,
                "recorded_on": now.date().isoformat(),
                "overlay_set": set_id,
                "povcalc_commit": commit,
                "povcalc_dirty": dirty,
                "povcalc_dirty_sha256": dirty_sha,
            },
            build_path,
        )
    sets = cache / PE_OVERLAY_SETS_DIR
    final, incoming = sets / set_id, sets / f".incoming-{set_id}"
    require_cache_write(final, cache)
    require_cache_write(incoming, cache)
    if final.exists() or incoming.exists():
        raise FileExistsError(f"{final} or {incoming} already exists")
    incoming.mkdir(parents=True)
    try:
        for name, (folder, _) in sorted(merged.items()):
            target = incoming / name
            require_cache_write(target, cache)
            shutil.copyfile(folder / name, target)
            if sha256(target) != files[name]["sha256"]:
                raise ValueError(f"{name} changed while it was copied")
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "set_id": set_id,
            "published_at": now.isoformat(timespec="seconds"),
            "policyengine_us": us,
            "policyengine_core": core,
            "pins": {
                "policyengine_us": PE_US_PIN,
                "policyengine_core": PE_CORE_PIN,
            },
            "policyengine_us_build": build,
            "povcalc_commit": commit,
            "povcalc_dirty": dirty,
            "povcalc_dirty_sha256": dirty_sha,
            "povcalc_origin": origin,
            "years": sorted({f["reference_year"] for f in files.values()}),
            "takeup_labels": dict(TAKEUP_LABELS),
            "school_meals_scope": scopes[0] if scopes else None,
            "soi_shares_by_year": shares_by_year,
            "files": files,
            "participation": participation,
            "input_diagnostics": {
                name: s["input_diagnostics"]
                for name, (_, s) in sorted(merged.items())
            },
            "disclosures": disclosures,
            "diagnostics": {
                name: s.get("diagnostics")
                for name, (_, s) in sorted(merged.items())
            },
        }
        manifest_path = incoming / MANIFEST_NAME
        require_cache_write(manifest_path, cache)
        atomic_json(manifest, manifest_path)
        os.rename(incoming, final)
    except BaseException:
        shutil.rmtree(incoming, ignore_errors=True)
        raise
    published = {"set_id": set_id, "set_dir": str(final), "manifest": manifest}
    if dirty:
        check_published_set(published, None, expected=expected, dirty=True)
        write_pointer(cache, set_id, PE_OVERLAY_DIRTY_POINTER)
        return final
    check_published_set(published, record, expected=expected)
    # Record first, pointer last: a failure between them leaves CURRENT on
    # the previous set, which consumers then refuse because the record no
    # longer names it, until a publish finishes.
    require_cache_write(build_path, build_root)
    atomic_json(record, build_path)
    write_pointer(cache, set_id)
    return final


# --- commands ---------------------------------------------------------------


def cmd_check(args) -> None:
    """Check the source, input names and school meal reform; no simulation.

    Checks the year's source structure, checks input names on household
    chunk 0 of 64 (also with the transfer runs' zeroed SNAP unit grants,
    ``snap_unit_grants``), builds the reformed parameter tree to confirm
    breakfast rates read 0 and lunch rates are unchanged, and prints the
    SOI splits, what the transfer runs do with each SNAP unit income
    source and the whole year's input diagnostics.
    Stops first unless povcalc comes from this checkout and the
    PolicyEngine pins hold.
    """
    origin = require_povcalc_origin()
    versions = require_pins()
    from policyengine_us.system import system

    imported_from = require_imported_pins()
    shares = soi_shares(soi_series(), args.year, source=soi_source())
    wic_age = wic_child_age_limit(system.parameters, args.year)
    ss_age, ssi_age = social_security_ages(system.parameters, args.year)
    school_meals = check_school_breakfast_reform(
        reformed_system(system, school_breakfast_reform(system.parameters)),
        system.parameters,
        args.year,
    )
    grants = snap_unit_grants(
        snap_unit_sources(system.parameters, args.year), system.variables
    )
    pp, hh = load_asec_tables(args.year)
    structure = check_source_structure(pp, hh)
    mask = household_chunk(pp["PH_SEQ"].to_numpy(), 0, 64)
    arrays = build_input_arrays(
        pp[mask],
        hh,
        shares,
        takeup="reported",
        wic_child_age_limit=wic_age,
        ss_retirement_age=ss_age,
        ssi_aged_threshold=ssi_age,
    )
    check_input_names(system.variables, arrays)
    # The transfer runs' inputs: the same plus the zeroed SNAP unit grants.
    tr_inputs, monthly = with_snap_unit_grant_inputs(arrays, grants)
    check_input_names(system.variables, tr_inputs, monthly)
    print(
        json.dumps(
            {
                "year": args.year,
                "pins": versions,
                "povcalc_origin": origin,
                "imported_from": imported_from,
                "soi_shares": shares,
                "wic_child_age_limit": wic_age,
                **_social_security_age_checks(ss_age, ssi_age),
                "school_meals_reform": school_meals,
                "snap_unit_grants": grants,
                "source_structure": structure,
                "year_inputs": input_diagnostics(pp),
                "chunk_inputs": input_diagnostics(pp[mask]),
            },
            indent=1,
        )
    )
    print(
        f"{len(tr_inputs)} input names exist in PolicyEngine US "
        f"({len(tr_inputs) - len(arrays)} zeroed SNAP unit grants)"
    )


def cmd_run(args) -> None:
    """Hold the cache lock throughout a whole run or retry."""
    with cache_writer_lock(Path(args.out_dir), "run") as cache:
        _run(args, cache)


def _run(args, cache: Path) -> None:
    """Simulate one year (or chunk) and stage each kind under its run id.

    Stops before simulating unless povcalc comes from this checkout
    (``require_povcalc_origin``, recorded in the binding), the PolicyEngine
    pins hold and the povcalc checkout is clean (or ``--allow-dirty``).
    """
    origin = require_povcalc_origin()
    versions = require_pins()
    commit = povcalc_commit(allow_dirty=args.allow_dirty)
    from policyengine_us.system import system

    require_imported_pins()
    year, part, takeup = args.year, args.part, args.takeup
    kinds = kinds_for(part, year, takeup)
    if not kinds:
        raise SystemExit(f"No {part} {takeup} overlay is published for {year}")
    chunk = parse_chunk(args.chunk) or (0, 1)
    shares = soi_shares(soi_series(), year, source=soi_source())
    wic_age = (
        wic_child_age_limit(system.parameters, year)
        if takeup == "reported"
        else None
    )
    ss_age, ssi_age = social_security_ages(system.parameters, year)
    t0 = time.time()
    # load_asec_tables checks the zip against its recorded SHA-256.
    pp, hh = load_asec_tables(year)
    zip_sha = str(ASEC_RELEASES[year]["sha256"])
    bindings = {
        kind: run_binding(
            year, takeup, kind, zip_sha, commit, versions, shares, origin
        )
        for kind in kinds
    }
    for kind, binding in bindings.items():
        print(f"RY{year} {kind} {takeup}: run id {run_id(binding)}")
    structure = check_source_structure(pp, hh)
    persons_in_year = len(pp)
    pp = pp[household_chunk(pp["PH_SEQ"].to_numpy(), *chunk)]
    pp = pp.reset_index(drop=True)
    tax_df, tr_df, checks = simulate(
        pp,
        hh,
        year,
        shares,
        takeup,
        kinds,
        wic_child_age=wic_age,
        ss_retirement_age=ss_age,
        ssi_aged_threshold=ssi_age,
    )
    if "transfer" in kinds and (
        checks.get("school_meals_scope")
        != bindings["transfer"]["school_meals_scope"]
    ):
        raise AssertionError("The transfer run's school meal scope changed")
    diagnostics = {
        **checks,
        "year": year,
        "part": part,
        "kinds": kinds,
        "chunk": list(chunk),
        "persons_in_year": persons_in_year,
        "source_structure": structure,
        "seconds": round(time.time() - t0, 1),
    }
    build = policyengine_us_provenance()
    for kind, df in (("tax", tax_df), ("transfer", tr_df)):
        if kind not in kinds:
            continue
        if df is None:
            raise AssertionError(f"RY{year} {kind}: the run gave no output")
        path = write_chunk(
            cache,
            bindings[kind],
            df,
            chunk,
            persons_in_year,
            diagnostics,
            build,
        )
        print(
            f"RY{year} {kind} {takeup} chunk {chunk[0]}/{chunk[1]}: "
            f"{len(df):,} persons staged at {path}"
        )


def cmd_merge(args) -> None:
    """Hold the cache lock from chunk selection through the merged write."""
    with cache_writer_lock(Path(args.out_dir), "merge") as cache:
        _merge(args, cache)


def _merge(args, cache: Path) -> None:
    """Validate a staged run's chunks and write the merged overlay.

    Stops, as ``run`` does, when the year and take-up mode have no overlay
    of the part, and when ``--chunks`` is below 1.
    """
    k = args.chunks
    if k < 1:
        raise SystemExit(f"--chunks must be at least 1, not {k}")
    kinds = kinds_for(args.part, args.year, args.takeup)
    if not kinds:
        raise SystemExit(
            f"No {args.part} {args.takeup} overlay is published for "
            f"{args.year}"
        )
    cps_keys = load_cps_keys(args.year)
    for kind in kinds:
        stem = overlay_stem(kind, args.year, args.takeup)
        pattern = f"{stem}.chunk*of*.json"
        folder = find_stage(cache, stem, pattern, args.run_id)
        merged, sidecar = merge_chunks(folder, stem, k, cps_keys)
        zip_sha = str(ASEC_RELEASES[args.year]["sha256"])
        if sidecar["binding"]["asec_zip_sha256"] != zip_sha:
            raise ValueError(f"{stem}: its run read another CPS ASEC zip")
        path = write_merged(folder, merged, sidecar, locked_cache=cache)
        print(f"merged {k} chunks into {path} ({len(merged):,} rows)")


def cmd_publish(args) -> None:
    """Publish every expected merged overlay as one set (``publish_set``)."""
    final = publish_set(
        Path(args.out_dir),
        Path(args.cache_dir),
        run_ids=args.run_id,
        allow_dirty=args.allow_dirty,
    )
    manifest = json.loads((final / MANIFEST_NAME).read_text("utf-8"))
    if manifest.get("povcalc_dirty"):
        print(
            f"published {final} from uncommitted code; "
            f"{PE_OVERLAY_DIRTY_POINTER} names it and {PE_OVERLAY_POINTER} "
            "is unchanged"
        )
        return
    print(f"wrote {PE_BUILD_OUT}")
    print(f"published {final}; {PE_OVERLAY_POINTER} names {final.name}")


# --- preflight ----------------------------------------------------------------


def compare_by_key(
    whole: pd.DataFrame,
    chunked: pd.DataFrame,
    tolerance: float = PREFLIGHT_DOLLAR_TOLERANCE,
) -> dict:
    """Compare two person-keyed outputs row by row on (PH_SEQ, P_SEQ).

    Float columns are dollars: each absolute difference, rounded to cents,
    must be at most ``tolerance``. Every other column is a flag (or code)
    and must match exactly. Both frames must have the same columns and the
    same keys, each once. A missing value never matches.
    """
    key = list(OVERLAY_KEY)
    out: dict = {
        "rows_whole": int(len(whole)),
        "rows_chunked": int(len(chunked)),
        "columns_match": list(whole.columns) == list(chunked.columns),
        "duplicate_keys": int(
            whole.duplicated(key).sum() + chunked.duplicated(key).sum()
        ),
    }
    a = whole.drop_duplicates(key).set_index(key)
    b = chunked.drop_duplicates(key).set_index(key)
    out["missing_keys"] = int((~a.index.isin(b.index)).sum())
    out["extra_keys"] = int((~b.index.isin(a.index)).sum())
    common = a.index[a.index.isin(b.index)]
    a, b = a.loc[common], b.loc[common]
    flags, dollars, over = {}, {}, {}
    for col in [c for c in a.columns if c in b.columns]:
        x, y = a[col].to_numpy(), b[col].to_numpy()
        if pd.api.types.is_float_dtype(a[col]) and pd.api.types.is_float_dtype(
            b[col]
        ):
            diff = np.abs(x - y)
            finite = np.isfinite(diff)
            cents = np.round(np.where(finite, diff, 0), 2)
            dollars[col] = float(cents.max()) if len(cents) else 0.0
            over[col] = int((~finite | (cents > tolerance)).sum())
        else:
            flags[col] = int((x != y).sum())
    out["flag_mismatches"] = flags
    out["dollar_max_abs_diff"] = dollars
    out["dollars_over_tolerance"] = over
    out["identical"] = bool(
        out["columns_match"]
        and not out["duplicate_keys"]
        and not out["missing_keys"]
        and not out["extra_keys"]
        and not any(flags.values())
        and not any(over.values())
    )
    return out


def run_preflight(
    pp: pd.DataFrame,
    hh: pd.DataFrame,
    year: int,
    shares: Mapping,
    wic_child_age: float,
    simulate_fn=None,
    chunks: int = PREFLIGHT_CHUNKS,
    *,
    ss_retirement_age: float,
    ssi_aged_threshold: float,
) -> dict:
    """Simulate one household chunk whole and in two halves; compare.

    Runs household chunk 0 of ``chunks`` whole, then chunks 0 and 1 of
    ``2 * chunks`` (which together hold the same households), in each
    take-up mode with both overlay kinds, tax and transfer. ``run`` never
    publishes a full take-up tax overlay, but the full take-up inputs
    reach the tax simulation too, so preflight compares it as well.
    Compares each overlay, and in reported mode each person's take-up and
    receipt inputs, by (PH_SEQ, P_SEQ) with ``compare_by_key``. Every
    transfer simulation must also pass ``check_snap_unit_grants_zero``,
    the gate for the zeroed SNAP unit grants: ``simulate`` stops when a
    grant reads nonzero, and the verdict fails when a transfer run did
    not record the check.
    """
    simulate_fn = simulate_fn or simulate
    kinds = list(PREFLIGHT_KINDS)
    ph = pp["PH_SEQ"].to_numpy()
    whole = household_chunk(ph, 0, chunks)
    halves = [household_chunk(ph, i, 2 * chunks) for i in (0, 1)]
    if (halves[0] & halves[1]).any() or not np.array_equal(
        halves[0] | halves[1], whole
    ):
        raise AssertionError("Chunks 0 and 1 of 2K do not split chunk 0 of K")
    runs = {"whole": whole, "half_0": halves[0], "half_1": halves[1]}
    comparisons, school_meals, snap_grants = [], [], []
    for takeup in TAKEUP_MODES:
        age = wic_child_age if takeup == "reported" else None
        frames: Dict[str, Dict[str, pd.DataFrame]] = {}
        for label, mask in runs.items():
            sub = pp[mask].reset_index(drop=True)
            tax_df, tr_df, checks = simulate_fn(
                sub,
                hh,
                year,
                shares,
                takeup,
                kinds,
                wic_child_age=age,
                ss_retirement_age=ss_retirement_age,
                ssi_aged_threshold=ssi_aged_threshold,
            )
            frames[label] = {"tax": tax_df, "transfer": tr_df}
            if takeup == "reported":
                arrays = build_input_arrays(
                    sub,
                    hh,
                    shares,
                    takeup=takeup,
                    wic_child_age_limit=age,
                    ss_retirement_age=ss_retirement_age,
                    ssi_aged_threshold=ssi_aged_threshold,
                )
                frames[label]["takeup_flags"] = person_takeup_flags(
                    sub, arrays
                )
            if "school_meals_reform" in checks:
                school_meals.append(
                    {
                        "takeup": takeup,
                        "run": label,
                        **checks["school_meals_reform"],
                    }
                )
            if "transfer" in kinds:
                # simulate stops unless every zeroed grant reads 0; a run
                # without the check's record fails the preflight.
                grants = checks.get("snap_unit_grants") or {}
                snap_grants.append(
                    {
                        "takeup": takeup,
                        "run": label,
                        "zeroed": grants.get("zeroed"),
                        "all_zero": grants.get("all_zero") is True,
                    }
                )
        compared = list(kinds)
        if takeup == "reported":
            compared.append("takeup_flags")
        for kind in compared:
            if any(frames[label][kind] is None for label in runs):
                raise AssertionError(f"{takeup} {kind}: a run gave no output")
            chunked = pd.concat(
                [frames["half_0"][kind], frames["half_1"][kind]],
                ignore_index=True,
            )
            comparisons.append(
                {
                    "takeup": takeup,
                    "kind": kind,
                    **compare_by_key(frames["whole"][kind], chunked),
                }
            )
    passed = (
        bool(comparisons)
        and all(c["identical"] for c in comparisons)
        and bool(snap_grants)
        and all(g["all_zero"] for g in snap_grants)
    )
    return {
        "verdict": "pass" if passed else "fail",
        "chunks": {
            "whole": f"0/{chunks}",
            "halves": [f"0/{2 * chunks}", f"1/{2 * chunks}"],
        },
        "persons": {label: int(mask.sum()) for label, mask in runs.items()},
        "households": {
            label: int(len(np.unique(ph[mask])))
            for label, mask in runs.items()
        },
        "dollar_tolerance": PREFLIGHT_DOLLAR_TOLERANCE,
        "comparisons": comparisons,
        "school_meals_reform": school_meals,
        "snap_unit_grants": snap_grants,
    }


def cmd_preflight(args) -> None:
    """Lock the directory where preflight writes its verdict."""
    out = (
        OVERLAY_CACHE_DIR / "preflight.json"
        if args.out is None
        else Path(args.out)
    )
    with cache_writer_lock(out.parent, "preflight") as cache:
        _preflight(args, cache / out.name, cache)


def _preflight(args, out: Path, cache: Path) -> None:
    """Gate a full rerun on chunked runs matching a whole run.

    Needs PolicyEngine US. Runs twelve small simulations (a tax and a
    transfer simulation for each of the three runs in each take-up mode)
    one after the other in this one process, freeing each before the
    next, so run_capped can cap its memory. Writes the JSON verdict, with
    the whole year's input diagnostics (the DBTN_VAL comparison among
    them), to ``--out`` and exits 1 unless every comparison and every
    zeroed SNAP unit grant check passes. Stops first
    unless povcalc comes from this checkout and the PolicyEngine pins
    hold.
    """
    year = args.year
    if kinds_for("all", year, "reported") != list(PREFLIGHT_KINDS) or (
        "transfer" not in kinds_for("all", year, "full")
    ):
        raise SystemExit(
            f"Preflight needs a year with tax and transfer overlays, not {year}"
        )
    origin = require_povcalc_origin()
    require_pins()
    from policyengine_us.system import system

    require_imported_pins()
    t0 = time.time()
    shares = soi_shares(soi_series(), year, source=soi_source())
    wic_age = wic_child_age_limit(system.parameters, year)
    ss_age, ssi_age = social_security_ages(system.parameters, year)
    pp, hh = load_asec_tables(year)
    structure = check_source_structure(pp, hh)
    # The whole year's input diagnostics, so the verdict shows the
    # real-data DBTN_VAL comparison before a full rerun.
    year_inputs = input_diagnostics(pp)
    report = run_preflight(
        pp,
        hh,
        year,
        shares,
        wic_age,
        ss_retirement_age=ss_age,
        ssi_aged_threshold=ssi_age,
    )
    verdict = {
        "year": year,
        **report,
        "year_inputs": year_inputs,
        "source_structure": structure,
        "povcalc_origin": origin,
        "policyengine_us": importlib.metadata.version("policyengine-us"),
        "policyengine_core": importlib.metadata.version("policyengine-core"),
        "seconds": round(time.time() - t0, 1),
        "recorded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(
            timespec="seconds"
        ),
    }
    require_cache_write(out, cache)
    atomic_json(verdict, out)
    print(f"RY{year} preflight: {report['verdict']} ({out})", flush=True)
    if report["verdict"] != "pass":
        raise SystemExit(1)


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--year", type=int, required=True)
    pf = sub.add_parser("preflight")
    pf.add_argument("--year", type=int, required=True)
    pf.add_argument(
        "--out", help="JSON verdict path (default: cache/preflight.json)"
    )
    run_id_help = "staging run ids to use (one per overlay when supplied)"
    for name in ("run", "merge"):
        r = sub.add_parser(name)
        r.add_argument("--year", type=int, required=True)
        r.add_argument("--part", choices=PARTS, default="all")
        r.add_argument("--takeup", choices=TAKEUP_MODES, default="reported")
        r.add_argument(
            "--out-dir",
            default=str(OVERLAY_CACHE_DIR),
            help="work folder; runs are staged under <out-dir>/staging/",
        )
        if name == "run":
            r.add_argument("--chunk", help="household chunk i/K")
            r.add_argument(
                "--allow-dirty",
                action="store_true",
                help="run from uncommitted povcalc code (recorded)",
            )
        else:
            r.add_argument("--chunks", type=int, required=True)
            r.add_argument("--run-id", nargs="*", help=run_id_help)
    p = sub.add_parser("publish")
    p.add_argument("--out-dir", default=str(OVERLAY_CACHE_DIR))
    p.add_argument("--cache-dir", default=str(OVERLAY_CACHE_DIR))
    p.add_argument("--run-id", nargs="*", help=run_id_help)
    p.add_argument(
        "--allow-dirty",
        action="store_true",
        help="publish runs made from uncommitted povcalc code",
    )
    args = ap.parse_args(argv)
    {
        "check": cmd_check,
        "preflight": cmd_preflight,
        "run": cmd_run,
        "merge": cmd_merge,
        "publish": cmd_publish,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
