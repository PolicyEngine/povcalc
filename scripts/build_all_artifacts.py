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
publish``). The whole set must pass ``povcalc.engine.check_published_set``,
the check every consumer runs: every year and kind present, the pinned
PolicyEngine US and Core, committed povcalc code, and a
policyengine_us_build.json that names the set. Every year's overlays are
loaded and checked before anything is written: each file must have a
manifest entry whose SHA-256 and row count match the bytes read and whose
run read the CPS ASEC zip that ``ASEC_RELEASES`` names now, hold its
required columns with finite values, and cover every CPS person. The
take-up mode in summary.json comes from the manifest. Before the first
publish there is no pointer; the legacy flat files are then accepted only
while policyengine_us_build.json still describes them and lists each
file's SHA-256, and summary.json labels them exactly as legacy.
``POVCALC_ALLOW_MISSING_OVERLAYS=1`` lets a local run go ahead without
some overlays (or with overlays it cannot verify), labels its outputs
unpublished and writes them under build/unpublished/ (ignored by git),
never into web/public/data or povcalc/data. That includes a CURRENT set
that fails the shared check, for example in a checkout whose
policyengine_us_build.json predates the publish: the run reads it
anyway and records the problems in summary.json. A file whose bytes
differ from its manifest entry still stops the run.
``POVCALC_USE_DIRTY_OVERLAYS=1`` reads the set that CURRENT-dirty names
(published from uncommitted povcalc code) and does the same.

Outputs are all-or-nothing as far as files allow: every JSON payload is
serialized and every output is written to a temporary file in its target
folder before any target changes; then each replaces its target in turn,
with summary.json last.

Web data versions. The browser fetches summary.json, reference.json and
each unit bundle separately, each with ``?v=<DATA_VERSION>`` from
web/src/App.jsx. summary.json and the receipt record, under
``web_data_files``, that DATA_VERSION and the SHA-256 of every unit bundle
and of reference.json as written, so a test can check that the committed
files are the ones the summary describes. A published run stops before
writing if any of those files' bytes differ from what the committed tree
(git HEAD) holds while DATA_VERSION is the committed one: a browser could
otherwise pair a cached old bundle with a fresh summary. Bump DATA_VERSION
in web/src/App.jsx and rerun. A committed bundle written before the
writer fixed its gzip header is compared by content (rewritten through
``povcalc.export.web_bundle_bytes``), so an unchanged rebuild needs no
bump. A DATA_VERSION other than the committed one must be new: if
web/src/App.jsx ever held it on a local branch, remote-tracking branch or
tag (another branch's release, or a release later reverted), browsers may
hold other files under it, so the run stops before computing anything.
That check reads local refs only and stops in a shallow checkout; fetch
first so they are current.

The program-dollar audit (``transfer_aggregates_billions``) joins each
overlay to CPS persons by (PH_SEQ, P_SEQ). SPM unit and tax unit payments
are summed over each SPM unit and weighted once per unit with the unit
head's MARSUPWT / 100; person payments use each person's MARSUPWT / 100
(``povcalc.pe_diagnostics``). When the published manifest lists the full
take-up transfer overlay, ``sensitivities`` gives the SPM's overall and
child rates with it, labelled as a sensitivity; no preset, model
comparison or web view reads it. ``policyengine_diagnostics`` copies the
manifest's participation diagnostics and disclosures.

Usage:
    python scripts/build_all_artifacts.py
"""

from __future__ import annotations

import datetime
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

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
    published_set_problems,
)
from povcalc.export import web_bundle_bytes
from povcalc.pe_diagnostics import (
    JOIN_RULE,
    PERSON_WEIGHT_RULE,
    SPM_UNIT_WEIGHT_RULE,
    cps_unit_values,
    overlay_billions,
    person_weights,
    spm_unit_rows,
    unit_weights,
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
APP_JSX = REPO / "web" / "src" / "App.jsx"
# summary.json's record of the web data files and DATA_VERSION.
WEB_DATA_KEY = "web_data_files"
DATA_VERSION_LINE = re.compile(
    r'^const DATA_VERSION = "([^"\n]+)";$', re.MULTILINE
)
# A DATA_VERSION line added or removed in ``git log -p`` output; older
# commits declared it inside a function, indented.
DATA_VERSION_DIFF_LINE = re.compile(
    r'^[+-]\s*const DATA_VERSION = "([^"\n]+)";\s*$'
)
ALLOW_MISSING_ENV = "POVCALC_ALLOW_MISSING_OVERLAYS"
# Read the CURRENT-dirty set; the run is then unpublished.
USE_DIRTY_ENV = "POVCALC_USE_DIRTY_OVERLAYS"
# Where a POVCALC_ALLOW_MISSING_OVERLAYS=1 run writes (build/ is ignored by
# git), so unverified overlays never reach the tracked, published files.
UNPUBLISHED_OUT = REPO / "build" / "unpublished"
UNPUBLISHED_NOTE = (
    "POVCALC_ALLOW_MISSING_OVERLAYS=1: a local run, written under "
    "build/unpublished/; do not publish these outputs"
)
DIRTY_NOTE = (
    "POVCALC_USE_DIRTY_OVERLAYS=1: a local run from the CURRENT-dirty "
    "set (uncommitted povcalc code), written under build/unpublished/; do "
    "not publish these outputs"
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
FULL_TAKEUP_KEY = "policyengine_transfer_full_takeup"
PE_REQUIRED_COLUMNS: Dict[str, tuple] = {
    "policyengine_tax": OVERLAY_KEY + TAX_OVERLAY_COLUMNS,
    "policyengine_transfer": OVERLAY_KEY + PE_TRANSFER_REQUIRED,
    FULL_TAKEUP_KEY: OVERLAY_KEY + PE_TRANSFER_REQUIRED,
}
# The full take-up sensitivity: in summary.json's ``sensitivities`` only.
FULL_TAKEUP_SENSITIVITY = "spm_policyengine_transfers_full_takeup"
FULL_TAKEUP_LABEL = (
    "Sensitivity, not a headline estimate: the SPM with PolicyEngine US "
    "transfers at full take-up (every unit PolicyEngine US finds eligible "
    "takes up). No preset, model comparison or web view reads it."
)
# Program-dollar audit: CPS SPM unit columns (read once per unit) and
# person columns, in summary.json's order.
AUDIT_PROGRAMS = (
    "snap",
    "housing",
    "school_lunch",
    "liheap",
    "wic",
    "ssi",
    "tanf",
    "eitc",
    "actc",
    "social_security",
)
CPS_UNIT_AUDIT = {
    "snap": "SPM_SNAPSUB",
    "housing": "SPM_CAPHOUSESUB",
    "school_lunch": "SPM_SCHLUNCH",
    "liheap": "SPM_ENGVAL",
    "wic": "SPM_WICVAL",
    "eitc": "SPM_EITC",
    "actc": "SPM_ACTC",
}
CPS_PERSON_AUDIT = {
    "ssi": "SSI_VAL",
    "tanf": "PAW_VAL",
    "social_security": "SS_VAL",
}


def allow_missing_overlays() -> bool:
    """Whether this is a local run that may lack overlays (unpublished)."""
    return os.environ.get(ALLOW_MISSING_ENV) == "1"


def use_dirty_overlays() -> bool:
    """Whether this local run reads the CURRENT-dirty set (unpublished)."""
    return os.environ.get(USE_DIRTY_ENV) == "1"


def output_paths(allow_missing: bool) -> Dict[str, Path]:
    """Where a run writes: the published paths, or build/unpublished/.

    A POVCALC_ALLOW_MISSING_OVERLAYS=1 run may read unverified overlays,
    so it never writes web/public/data or povcalc/data.
    """
    if allow_missing:
        return {
            "web_data": UNPUBLISHED_OUT / "web" / "public" / "data",
            "receipt": UNPUBLISHED_OUT / RECEIPT_OUT.relative_to(REPO),
        }
    return {"web_data": WEB_DATA_DIR, "receipt": RECEIPT_OUT}


def install_outputs(
    moves: List[tuple], texts: List[tuple], tag: Optional[str] = None
) -> None:
    """Put every output in place: all staged first, then replaced in order.

    ``moves`` are (source file, target) pairs and ``texts`` are (target,
    serialized text) pairs, each already complete. Every output first goes
    to a temporary file in its target's folder; if any of that fails, the
    temporary files are removed and no target changes. Then each temporary
    file replaces its target with ``os.replace``: moves first, then texts
    in the order given, so a caller lists summary.json last.
    """
    tag = tag or str(os.getpid())
    staged: List[tuple] = []
    try:
        for src, dst in moves:
            dst = Path(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(f".{dst.name}.{tag}.tmp")
            shutil.move(str(src), str(tmp))
            staged.append((tmp, dst))
        for dst, text in texts:
            dst = Path(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(f".{dst.name}.{tag}.tmp")
            staged.append((tmp, dst))
            tmp.write_text(text, encoding="utf-8")
    except BaseException:
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
        raise
    for tmp, dst in staged:
        os.replace(tmp, dst)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_data_version(text: Optional[str] = None) -> str:
    """DATA_VERSION from web/src/App.jsx (or from its ``text``)."""
    if text is None:
        text = APP_JSX.read_text(encoding="utf-8")
    found = DATA_VERSION_LINE.findall(text)
    if len(found) != 1:
        raise ValueError(
            f"App.jsx must hold one DATA_VERSION line; found {len(found)}"
        )
    return found[0]


def web_data_names(years: Sequence[int] = REFERENCE_YEARS) -> List[str]:
    """The web data files summary.json describes, besides itself."""
    return [f"units_{ry}.json.gz" for ry in years] + ["reference.json"]


def run_git(*args: str) -> subprocess.CompletedProcess:
    """Run a read-only git command in this checkout; output as bytes."""
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True)


def git_head_bytes(rel: str) -> Optional[bytes]:
    """The bytes of ``rel`` (relative to the checkout) at git HEAD.

    None when HEAD has no such file; stops when git cannot read HEAD.
    """
    if run_git("rev-parse", "--verify", "-q", "HEAD").returncode:
        raise SystemExit(
            f"git cannot read HEAD in {REPO}, so the committed DATA_VERSION "
            "and web data are unknown"
        )
    if run_git("cat-file", "-e", f"HEAD:{rel}").returncode:
        return None
    done = run_git("cat-file", "blob", f"HEAD:{rel}")
    if done.returncode:
        raise SystemExit(f"git cannot read HEAD:{rel}")
    return done.stdout


def committed_web_data(
    names: Sequence[str],
    read_committed: Callable[[str], Optional[bytes]] = git_head_bytes,
) -> Optional[dict]:
    """DATA_VERSION and each web data file's SHA-256 in the committed tree.

    The committed summary.json's ``web_data_files`` record when it has
    one. A summary.json written before that record has none; then each
    committed file in ``names`` is hashed, and DATA_VERSION comes from the
    committed App.jsx, which shipped in the same commit. Those committed
    unit bundles carry a file name and write time in their gzip headers,
    so each is hashed as the writer writes its content today
    (``web_bundle_bytes``): a rebuild of the same content then matches.
    None when the committed tree has no App.jsx.
    """
    rel = WEB_DATA_DIR.relative_to(REPO).as_posix()
    summary = read_committed(f"{rel}/summary.json")
    if summary is not None:
        record = json.loads(summary.decode("utf-8")).get(WEB_DATA_KEY)
        if record:
            return record
    app = read_committed(APP_JSX.relative_to(REPO).as_posix())
    if app is None:
        return None
    digests = {}
    for name in names:
        data = read_committed(f"{rel}/{name}")
        if data is None:
            continue
        if name.endswith(".gz"):
            try:
                data = web_bundle_bytes(gzip.decompress(data))
            except (OSError, EOFError, ValueError):
                pass  # unreadable: its raw bytes count as changed
        digests[name] = hashlib.sha256(data).hexdigest()
    return {
        "data_version": read_data_version(app.decode("utf-8")),
        "sha256": digests,
    }


def data_versions_in_log(text: str) -> Dict[str, List[str]]:
    """Each DATA_VERSION in ``git log -p`` output, with its commits.

    ``text`` comes from ``git_data_version_history``'s command: a
    ``commit <id>`` line per commit, then its App.jsx diff. A version
    counts when a commit adds or removes its line.
    """
    used: Dict[str, List[str]] = {}
    commit = "unknown commit"
    for line in text.splitlines():
        if line.startswith("commit "):
            commit = line.split()[1][:12]
            continue
        found = DATA_VERSION_DIFF_LINE.match(line)
        if found:
            commits = used.setdefault(found.group(1), [])
            if commit not in commits:
                commits.append(commit)
    return used


def git_data_version_history() -> Dict[str, List[str]]:
    """Every DATA_VERSION web/src/App.jsx has held on a local ref.

    Reads ``git log -p`` of App.jsx over every local branch,
    remote-tracking branch and tag, and HEAD (merges against each parent),
    without the network: fetch first so origin's branches are current.
    Stops in a shallow checkout, whose history is incomplete, and when git
    cannot read the history.
    """
    shallow = run_git("rev-parse", "--is-shallow-repository")
    if shallow.returncode or shallow.stdout.strip() != b"false":
        raise SystemExit(
            f"{REPO} is a shallow checkout (or git cannot tell), so the "
            "DATA_VERSION history is incomplete; fetch the full history "
            "and rerun"
        )
    done = run_git(
        "log",
        "--branches",
        "--remotes",
        "--tags",
        "HEAD",
        "-m",
        "-p",
        "-U0",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--format=commit %H",
        '-Gconst DATA_VERSION = "',
        "--",
        APP_JSX.relative_to(REPO).as_posix(),
    )
    if done.returncode:
        raise SystemExit(
            "git cannot read the DATA_VERSION history of "
            f"{APP_JSX.relative_to(REPO).as_posix()}"
        )
    return data_versions_in_log(done.stdout.decode("utf-8", "replace"))


def require_new_data_version(
    version: str,
    committed: Optional[Mapping],
    history: Optional[Mapping[str, Sequence[str]]],
) -> None:
    """Stop when a DATA_VERSION other than the committed one is not new.

    ``committed`` is the committed tree's record (``committed_web_data``)
    and ``history`` maps each DATA_VERSION App.jsx has held on a local ref
    to its commits (``git_data_version_history``). Under the committed
    DATA_VERSION the files are compared by bytes
    (``require_data_version_bump``). Any other DATA_VERSION names new
    files, so it must never have named others: another branch, or a
    release later reverted, may already have used it, and browsers may
    still hold those files under it.
    """
    if committed is not None and version == committed.get("data_version"):
        return
    seen = (history or {}).get(version)
    if seen:
        raise SystemExit(
            f"DATA_VERSION {version!r} is not the committed one "
            f"({(committed or {}).get('data_version')!r}), but "
            f"web/src/App.jsx already held it at {list(seen)}, so browsers "
            "may hold other files under it. Choose a DATA_VERSION that no "
            "local branch, remote-tracking branch or tag has used (fetch "
            "first) and rerun."
        )


def require_data_version_bump(
    new: Mapping,
    committed: Optional[Mapping],
    history: Optional[Mapping[str, Sequence[str]]] = None,
) -> None:
    """Stop when web data changed but DATA_VERSION did not, or when a new
    DATA_VERSION was already used.

    ``new`` is this run's ``web_data_files`` record, ``committed`` the
    committed tree's (``committed_web_data``) and ``history`` the
    DATA_VERSIONs App.jsx has held (``require_new_data_version``). The
    browser fetches every file with ``?v=<DATA_VERSION>``, so if any file's
    SHA-256 differs from the committed one (or the committed tree lacks the
    file) under the same DATA_VERSION, a cached old file could sit beside
    the new summary.json.
    """
    require_new_data_version(new.get("data_version"), committed, history)
    if committed is None:
        return
    old = committed.get("sha256") or {}
    changed = sorted(
        name
        for name, digest in (new.get("sha256") or {}).items()
        if old.get(name) != digest
    )
    if changed and new.get("data_version") == committed.get("data_version"):
        raise SystemExit(
            f"{changed} differ from the committed files, but DATA_VERSION "
            f"is still {new.get('data_version')!r}. Bump DATA_VERSION in "
            "web/src/App.jsx and rerun, so browsers fetch the new files."
        )


def stage_outputs(
    payload: Mapping,
    web_ref: Mapping,
    bundle_dir: Path,
    web_data_dir: Path,
    receipt_out: Path,
    data_version: str,
    years: Sequence[int] = REFERENCE_YEARS,
) -> Tuple[List[tuple], List[tuple], dict]:
    """Serialize every output and list what ``install_outputs`` installs.

    Adds to the payload (summary.json and the receipt) the
    ``web_data_files`` record: ``data_version`` and the SHA-256 of each
    unit bundle as written in ``bundle_dir`` and of reference.json's text.
    Returns the bundle moves, the texts (summary.json last) and the
    record.
    """
    reference_text = json.dumps(web_ref, separators=(",", ":"))
    bundles = [
        (f"units_{ry}.json.gz", Path(bundle_dir) / f"units_{ry}.json.gz")
        for ry in years
    ]
    digests = {name: file_sha256(path) for name, path in bundles}
    digests["reference.json"] = hashlib.sha256(
        reference_text.encode("utf-8")
    ).hexdigest()
    record = {
        "data_version": data_version,
        "data_version_source": APP_JSX.relative_to(REPO).as_posix(),
        "sha256": digests,
    }
    full = {**payload, WEB_DATA_KEY: record}
    receipt_text = json.dumps(full, indent=1) + "\n"
    summary_text = json.dumps(full, separators=(",", ":"))
    web_data_dir = Path(web_data_dir)
    moves = [(path, web_data_dir / name) for name, path in bundles]
    texts = [
        (Path(receipt_out), receipt_text),
        (web_data_dir / "reference.json", reference_text),
        # Last: summary.json labels the overlays the rest came from.
        (web_data_dir / "summary.json", summary_text),
    ]
    return moves, texts, record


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
            need.append(FULL_TAKEUP_KEY)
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
            # The overlays join to the CPS ASEC rows load_asec_microdata
            # reads, so their run must have read the same zip.
            want_zip = str(ASEC_RELEASES[ry]["sha256"])
            got_zip = (entry.get("binding") or {}).get("asec_zip_sha256")
            if got_zip != want_zip:
                fatal.append(
                    f"{name}'s run read CPS ASEC zip {got_zip}; povcalc "
                    f"reads {want_zip} for {ry}"
                )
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
    manifest, and must pass ``povcalc.engine.published_set_problems``
    with ``pe_build``: every year and kind present, the pins, committed
    povcalc code (so a CURRENT-dirty set is always a problem) and a build
    record that names the set. Legacy flat files
    carry their exact legacy label only when every year's files are
    recognized, and their transfer take-up and school meal scope come from
    the years with a transfer overlay. Years may not mix sets or statuses.
    With ``allow_missing`` the record is labelled unpublished and wraps
    what was read; otherwise any problem fails.

    Each year reads the cache's CURRENT pointer on its own, so a year with
    no PolicyEngine US files (2018-2020) still names the published set it
    read. Those years count in the set and status checks too: a publish or
    rollback between two years' reads would otherwise leave
    ``policyengine_diagnostics``, which reads the first published year,
    describing another set than this record.
    """
    with_pe = {
        ry: ov.policyengine
        for ry, ov in overlays.items()
        if ov.policyengine.get("sha256")
        or ov.policyengine.get("status") == "published"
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
        modes: Dict[str, str] = {}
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
                ) or modes.setdefault(key, entry.get("mode")) != entry.get(
                    "mode"
                ):
                    problems.append(f"{key} take-up modes differ by year")
        # The check every consumer runs, against the build record this
        # run embeds in summary.json; a CURRENT-dirty set always fails it.
        problems += [
            f"published set {first['set_id']}: {problem}"
            for problem in published_set_problems(first, pe_build)
        ]
        record.update(
            {
                "set_id": first["set_id"],
                "published_at": man.get("published_at"),
                "manifest_sha256": first.get("manifest_sha256"),
                "policyengine_us": man.get("policyengine_us"),
                "policyengine_core": man.get("policyengine_core"),
                "povcalc_commit": man.get("povcalc_commit"),
                "povcalc_dirty": man.get("povcalc_dirty"),
                "povcalc_dirty_sha256": man.get("povcalc_dirty_sha256"),
                "transfer_takeup": takeup.get("policyengine_transfer"),
                "transfer_mode": modes.get("policyengine_transfer"),
                "transfer_takeup_by_overlay": {
                    k: v for k, v in takeup.items() if k != "policyengine_tax"
                },
                "school_meals_scope": man.get("school_meals_scope"),
                "soi_shares_by_year": man.get("soi_shares_by_year"),
                "files": files,
            }
        )
    elif status == "legacy" and len(statuses) == 1:
        unrecognized: List[int] = []
        transfer_years: List[int] = []
        for ry, pe in with_pe.items():
            names = pe_overlay_names(ry)
            for key, digest in pe["sha256"].items():
                files[names[key]] = {
                    "sha256": digest,
                    "rows": len(overlays[ry][key]),
                }
            if not pe.get("recognized"):
                unrecognized.append(ry)
            if any(PE_OVERLAY_KINDS[k][0] == "transfer" for k in pe["sha256"]):
                transfer_years.append(ry)
        # Each year's flat files are recognized on their own, so the set is
        # recognized only when every year is.
        recognized = not unrecognized
        if unrecognized:
            problems.append(
                f"flat PolicyEngine US overlays for {unrecognized} do not "
                "match policyengine_us_build.json, so their build is unknown"
            )
        labels = {pe.get("label") for pe in with_pe.values()}
        if recognized and labels != {legacy_overlay_label(pe_build)}:
            problems.append(
                "the legacy label differs from policyengine_us_build.json"
            )
        # Take-up and school meals describe the transfer overlays, so they
        # come from the years that have one, and are None (not recorded)
        # when there is none or any of those years is unrecognized.
        transfer = [with_pe[ry] for ry in transfer_years]
        if any(not pe.get("recognized") for pe in transfer):
            transfer = []

        def transfer_field(field: str) -> Optional[str]:
            values = {pe.get(field) for pe in transfer}
            if len(values) > 1:
                problems.append(f"legacy {field} differs by year {values}")
                return None
            return values.pop() if values else None

        record.update(
            {
                "label": first.get("label") if recognized else None,
                "recognized": recognized,
                "unrecognized_years": unrecognized,
                "transfer_takeup": transfer_field("transfer_takeup"),
                "transfer_mode": transfer_field("transfer_mode"),
                "school_meals_scope": transfer_field("school_meals_scope"),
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


def model_comparisons_for(df: pd.DataFrame, ov: Mapping) -> dict:
    """The SPM with TAXSIM or PolicyEngine US taxes and transfers.

    Reads the reported-receipt transfer overlay only, never the full
    take-up one (``full_takeup_sensitivity``).
    """
    spm = PovertyMeasure.from_preset
    mc: dict[str, object] = {}
    if "taxsim" in ov:
        mc["spm_taxsim"] = evaluate_measure(
            df,
            spm("spm", tax_model="taxsim"),
            overlays={"tax": ov["taxsim"]},
        )
    if "policyengine_tax" in ov:
        mc["spm_policyengine_tax"] = evaluate_measure(
            df,
            spm("spm", tax_model="policyengine"),
            overlays={"tax": ov["policyengine_tax"]},
        )
    if "policyengine_transfer" in ov:
        mc["spm_policyengine_transfers"] = evaluate_measure(
            df,
            spm("spm", transfer_source="policyengine"),
            overlays={"transfer": ov["policyengine_transfer"]},
        )
    if "policyengine_tax" in ov and "policyengine_transfer" in ov:
        mc["spm_policyengine_all"] = evaluate_measure(
            df,
            spm(
                "spm", tax_model="policyengine", transfer_source="policyengine"
            ),
            overlays={
                "tax": ov["policyengine_tax"],
                "transfer": ov["policyengine_transfer"],
            },
        )
    return mc


def full_takeup_sensitivity(
    df: pd.DataFrame, ov: Mapping, ry: int
) -> Optional[dict]:
    """The SPM's overall and child rates with full take-up transfers.

    Only when the overlays come from a published set whose manifest lists
    the year's full take-up overlay; otherwise None. The result is
    labelled a sensitivity and goes only into summary.json's
    ``sensitivities``.
    """
    pe = getattr(ov, "policyengine", None) or {}
    if FULL_TAKEUP_KEY not in ov or pe.get("status") != "published":
        return None
    name = pe_overlay_names(ry).get(FULL_TAKEUP_KEY)
    entry = ((pe.get("manifest") or {}).get("files") or {}).get(name)
    if not entry:
        return None
    result = evaluate_measure(
        df,
        PovertyMeasure.from_preset("spm", transfer_source="policyengine"),
        overlays={"transfer": ov[FULL_TAKEUP_KEY]},
    )
    return {
        "label": FULL_TAKEUP_LABEL,
        "overlay": name,
        "sha256": entry.get("sha256"),
        "transfer_takeup": entry.get("takeup"),
        "all_pct": result["all_pct"],
        "child_pct": result["child_pct"],
    }


def program_dollar_audit(df: pd.DataFrame, ov: Mapping) -> dict:
    """Weighted CPS and PolicyEngine US program dollars ($ billions).

    Overlays are joined to ``df`` by (PH_SEQ, P_SEQ). SPM unit columns
    (CPS) and SPM or tax unit payments (PolicyEngine US) count once per
    SPM unit with the unit weight; person amounts use MARSUPWT / 100. The
    overlay's ``tanf`` is PolicyEngine US's TANF (a unit payment) plus CPS
    other assistance (a person amount), against all CPS PAW_VAL.
    """
    rows, _ = spm_unit_rows(df)
    uw, pw = unit_weights(df, rows), person_weights(df)
    rep: Dict[str, float] = {}
    for key, col in CPS_UNIT_AUDIT.items():
        values, _ = cps_unit_values(df, col, rows)
        rep[key] = float(np.dot(values, uw) / 1e9)
    for key, col in CPS_PERSON_AUDIT.items():
        rep[key] = float(np.dot(df[col].to_numpy(np.float64), pw) / 1e9)
    pe: Dict[str, float] = {}
    if "policyengine_transfer" in ov and "policyengine_tax" in ov:
        tr = ov["policyengine_transfer"]
        split = {"pe_tanf_only", "cps_other_assistance"} <= set(tr.columns)
        unit_cols = ["snap", "housing", "school_lunch", "liheap"]
        person_cols = ["wic", "ssi"]
        if split:
            unit_cols.append("pe_tanf_only")
            person_cols.append("cps_other_assistance")
        else:
            # Legacy overlays: tanf is PolicyEngine US's TANF alone.
            unit_cols.append("tanf")
        pe = overlay_billions(df, tr, unit_cols, person_cols)
        pe["tanf"] = (
            pe.pop("pe_tanf_only") + pe.pop("cps_other_assistance")
            if split
            else pe["tanf"]
        )
        pe.update(
            overlay_billions(df, ov["policyengine_tax"], ["eitc", "actc"])
        )
        pe["social_security"] = rep["social_security"]
    return {
        "cps_reported": {k: round(rep[k], 2) for k in AUDIT_PROGRAMS},
        "pe_statutory": {k: round(pe[k], 2) for k in AUDIT_PROGRAMS if pe},
        "join": JOIN_RULE,
        "weights": {
            "person": PERSON_WEIGHT_RULE,
            "spm_unit": SPM_UNIT_WEIGHT_RULE,
        },
    }


def policyengine_diagnostics(
    overlays: Mapping[int, Mapping],
) -> Optional[dict]:
    """The published manifest's participation and input diagnostics and
    disclosures.

    None unless the overlays come from a published set. Every year that
    read a published set, with PolicyEngine US files or not, must name the
    same one (``overlay_publication`` checks this too); otherwise this
    fails rather than label one set's diagnostics with another's id.
    """
    published = [
        pe
        for pe in (
            getattr(ov, "policyengine", None) or {} for ov in overlays.values()
        )
        if pe.get("status") == "published"
    ]
    if not published:
        return None
    set_ids = sorted({str(pe.get("set_id")) for pe in published})
    if len(set_ids) > 1:
        raise ValueError(
            f"years read different published PolicyEngine US sets {set_ids}"
        )
    pe = published[0]
    man = pe.get("manifest") or {}
    return {
        "set_id": pe.get("set_id"),
        "participation": man.get("participation"),
        "input_diagnostics": man.get("input_diagnostics"),
        "disclosures": man.get("disclosures"),
    }


def main() -> None:
    """Load and check every year's overlays, then build all artifacts.

    Unit bundles go to a temporary folder, and every output is staged
    beside its target before any target changes (``install_outputs``), so
    a failure while checking or computing writes nothing. A
    POVCALC_ALLOW_MISSING_OVERLAYS=1 or POVCALC_USE_DIRTY_OVERLAYS=1 run
    reads a set that fails the shared check (recording its problems),
    writes under build/unpublished/ and skips the DATA_VERSION check.
    """
    use_dirty = use_dirty_overlays()
    allow_missing = allow_missing_overlays() or use_dirty
    # load_cached_overlays runs check_published_set on the set it reads. A
    # local unpublished run reads a set that fails it anyway;
    # overlay_publication then records the problems.
    overlays = {
        ry: load_cached_overlays(
            ry, dirty=use_dirty, allow_problems=allow_missing
        )
        for ry in REFERENCE_YEARS
    }
    excused = {
        str(ry): validate_year_overlays(overlays[ry], ry, allow_missing)
        for ry in REFERENCE_YEARS
    }
    pe_build = json.loads(PE_BUILD_IN.read_text(encoding="utf-8"))
    publication = overlay_publication(overlays, pe_build, allow_missing)
    if allow_missing:
        publication["excused"] = {ry: p for ry, p in excused.items() if p}
    if use_dirty:
        publication["note"] = DIRTY_NOTE
    paths = output_paths(allow_missing)
    with tempfile.TemporaryDirectory(prefix="povcalc-units-") as tmp:
        build_artifacts(
            overlays,
            pe_build,
            publication,
            Path(tmp),
            web_data_dir=paths["web_data"],
            receipt_out=paths["receipt"],
            check_data_version=not allow_missing,
        )


def build_artifacts(
    overlays: Mapping[int, CachedOverlays],
    pe_build: dict,
    publication: dict,
    bundle_dir: Path,
    web_data_dir: Path = WEB_DATA_DIR,
    receipt_out: Path = RECEIPT_OUT,
    check_data_version: bool = True,
    data_version: Optional[str] = None,
    read_committed: Callable[[str], Optional[bytes]] = git_head_bytes,
    read_history: Callable[
        [], Mapping[str, Sequence[str]]
    ] = git_data_version_history,
) -> None:
    """Compute every artifact, then install them all, summary.json last.

    ``check_data_version`` (a published run) first stops when
    DATA_VERSION is not the committed one and App.jsx held it before
    (``require_new_data_version``), then stops before installing anything
    when the web data changed but DATA_VERSION did not
    (``require_data_version_bump``).
    """
    data_version = (
        read_data_version() if data_version is None else data_version
    )
    committed: Optional[Mapping] = None
    history: Mapping[str, Sequence[str]] = {}
    if check_data_version:
        committed = committed_web_data(web_data_names(), read_committed)
        history = read_history()
        # Before the long compute: a new DATA_VERSION must be unused.
        require_new_data_version(data_version, committed, history)
    audits = {}
    bridges = {}
    shapleys = {}
    marginals = {}
    presets_by_year = {}
    model_comparisons = {}
    sensitivities: dict[str, dict] = {}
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
        model_comparisons[str(ry)] = model_comparisons_for(df, ov)
        sensitivity = full_takeup_sensitivity(df, ov, ry)
        if sensitivity is not None:
            sensitivities[str(ry)] = {FULL_TAKEUP_SENSITIVITY: sensitivity}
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

        # Weighted program dollars ($B) for the 2024-2025 calibration audit,
        # joined by key with unit weights for unit payments.
        if ry in (2024, 2025):
            cps_transfer_billions[str(ry)] = program_dollar_audit(df, ov)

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
        "sensitivities": sensitivities,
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
        "policyengine_diagnostics": policyengine_diagnostics(overlays),
    }

    # Serialize everything before any output moves, so a failure here
    # leaves every target as it was.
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
    web_data_dir = Path(web_data_dir)
    moves, texts, record = stage_outputs(
        payload, web_ref, bundle_dir, web_data_dir, receipt_out, data_version
    )
    if check_data_version:
        require_data_version_bump(record, committed, history)
    install_outputs(moves=moves, texts=texts)
    print(
        f"Verified {total_persons:,} rows across {len(REFERENCE_YEARS)} years (0 core mismatches). "
        f"Total gzipped unit bundles: {sum(bundle_sizes.values()) / 1e6:.2f} MB."
    )
    print(f"Wrote {web_data_dir} and {receipt_out}.")


if __name__ == "__main__":
    main()
