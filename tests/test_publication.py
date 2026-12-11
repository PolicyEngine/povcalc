"""Offline tests of the PolicyEngine US overlay publication chain (D4).

Stages, merges and publishes small synthetic overlays in temporary folders
and checks what povcalc.engine and scripts/build_all_artifacts.py accept.
Nothing here imports PolicyEngine or reads real CPS ASEC files.
"""

from __future__ import annotations

import datetime
import gzip
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import povcalc.engine as engine
from povcalc.asec import ASEC_RELEASES
from povcalc.engine import (
    CachedOverlays,
    _align_and_sum_overlay,
    legacy_overlay_label,
    load_cached_overlays,
)
from povcalc.export import build_web_unit_bundle
from povcalc.pe_diagnostics import DISCLOSURES
from povcalc.pe_inputs import (
    INPUT_DIAGNOSTIC_KEYS,
    INPUT_NOTES,
    household_chunk,
)

REPO = Path(__file__).resolve().parent.parent
OVERLAYS = REPO / "scripts" / "build_policyengine_overlays.py"
ARTIFACTS = REPO / "scripts" / "build_all_artifacts.py"
TAXSIM = REPO / "scripts" / "build_taxsim_overlays.py"
COMMIT = "a" * 40
OTHER_COMMIT = "b" * 40
DIRTY_SHA = "d" * 64
LEGACY_BUILD = {"version": "1.822.5", "commit": "cae6fc2", "editable": True}
# The povcalc folder a run imported (require_povcalc_origin).
ORIGIN = str((REPO / "povcalc").resolve())
SHARES = {"interest": {"value": 0.5, "soi_tax_year": 2020}}
START = datetime.datetime(2026, 12, 9, 16, 0, tzinfo=datetime.timezone.utc)


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mod():
    return load(OVERLAYS, "overlays_publication")


@pytest.fixture(scope="module")
def art():
    return load(ARTIFACTS, "artifacts_publication")


@pytest.fixture(scope="module")
def taxsim():
    return load(TAXSIM, "taxsim_publication")


def cps_keys(households: int = 4, persons: int = 2) -> pd.DataFrame:
    return pd.DataFrame(
        [
            (h, p)
            for h in range(1, households + 1)
            for p in range(1, persons + 1)
        ],
        columns=["PH_SEQ", "P_SEQ"],
    )


def overlay(mod, kind: str, keys: pd.DataFrame, scale: int = 1):
    """A synthetic overlay of ``kind`` with distinct values per person."""
    cols = mod.TAX_COLUMNS if kind == "tax" else mod.TRANSFER_COLUMNS
    df = keys.reset_index(drop=True).copy()
    base = np.arange(1, len(df) + 1, dtype=np.float64) * scale
    for j, col in enumerate(cols):
        df[col] = base * (j + 1)
    return df


def zip_sha(year: int) -> str:
    """The CPS ASEC zip SHA-256 povcalc reads for ``year``."""
    return str(ASEC_RELEASES[year]["sha256"])


def binding(mod, year=2024, kind="tax", mode="reported", **over):
    dirty = over.pop("dirty", False)
    commit = {
        "povcalc_commit": over.pop("commit", COMMIT),
        "povcalc_dirty": dirty,
        "povcalc_dirty_sha256": over.pop(
            "dirty_sha", DIRTY_SHA if dirty else None
        ),
    }
    versions = {
        "policyengine_us": over.pop("us", mod.PE_US_PIN),
        "policyengine_core": over.pop("core", mod.PE_CORE_PIN),
    }
    zip_digest = over.pop("zip", zip_sha(year))
    origin = over.pop("origin", ORIGIN)
    assert not over, over
    return mod.run_binding(
        year, mode, kind, zip_digest, commit, versions, SHARES, origin
    )


def pe_build(mod) -> dict:
    return {
        "version": mod.PE_US_PIN,
        "policyengine_core_version": mod.PE_CORE_PIN,
        "editable": False,
        "local_checkout": False,
        "commit": None,
        "installed_from": "PyPI wheel",
        "recorded_on": "2026-12-09",
    }


def input_stand_in(n: int) -> dict:
    """Stand-in input diagnostics for a chunk of ``n`` persons."""
    return {
        "early_withdrawals_excluded_persons": n,
        "early_withdrawals_excluded_weighted_billions": 0.5 * n,
        "retirement_distributions_weighted_billions_by_dst_sc": {
            "1": 0.25 * n
        },
        "dbtn_val_mismatch": {
            "persons": n,
            "absolute_dollars": 2 * n,
            "net_dollars": -n,
            "weighted_absolute_billions": 0.5 * n,
        },
        "public_assistance_persons_by_paw_typ": {"2": 1},
        "public_assistance_weighted_billions_by_paw_typ": {"2": 0.125},
        "input_notes": dict(INPUT_NOTES),
    }


def chunk_diagnostics(part: pd.DataFrame, i: int) -> dict:
    """Stand-in run diagnostics: participation and input counts that add
    up."""
    return {
        "chunk": i,
        **input_stand_in(len(part)),
        "participation": {
            "join": "by key",
            "persons": len(part),
            "programs": {"snap": {"weighted": {"both": 1.5 * len(part)}}},
        },
        "disclosures": dict(DISCLOSURES),
    }


def stage(mod, out, bind, frame, chunks=2, persons_in_year=None, diag=None):
    """Write ``frame`` as ``chunks`` household chunks of one staged run."""
    n = len(frame) if persons_in_year is None else persons_in_year
    ph = frame["PH_SEQ"].to_numpy()
    diag = diag or chunk_diagnostics
    for i in range(chunks):
        part = frame[household_chunk(ph, i, chunks)].reset_index(drop=True)
        mod.write_chunk(
            out, bind, part, (i, chunks), n, diag(part, i), pe_build(mod)
        )
    return mod.stage_dir(out, mod.run_id(bind))


def stem(mod, bind) -> str:
    return mod.overlay_stem(bind["kind"], bind["reference_year"], bind["mode"])


def stage_and_merge(mod, out, bind, keys, scale=1, chunks=2):
    folder = stage(mod, out, bind, overlay(mod, bind["kind"], keys, scale))
    merged, sidecar = mod.merge_chunks(folder, stem(mod, bind), chunks, keys)
    mod.write_merged(folder, merged, sidecar)
    return folder


EXPECTED_2024 = [
    (2024, "tax", "reported"),
    (2024, "transfer", "reported"),
    (2024, "transfer", "full"),
]


def stage_2024(mod, out, keys, scale=1, **over):
    for year, kind, mode in EXPECTED_2024:
        stage_and_merge(
            mod, out, binding(mod, year, kind, mode, **over), keys, scale
        )


def write_gz(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, compression="gzip")


def legacy_build_for(root: Path) -> dict:
    """LEGACY_BUILD listing the SHA-256 of the flat PE files in ``root``."""
    return {
        **LEGACY_BUILD,
        "legacy_overlays": {
            "sha256": {
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(root.glob("policyengine_*.csv.gz"))
            }
        },
    }


@pytest.fixture
def cache(tmp_path, monkeypatch, mod):
    """A cache with legacy flat files, a TAXSIM file and a legacy build
    that lists the flat files' SHA-256."""
    root = tmp_path / "cache"
    keys = cps_keys()
    write_gz(
        overlay(mod, "tax", keys, scale=1000),
        root / "policyengine_tax_2024.csv.gz",
    )
    legacy_tr = overlay(mod, "transfer", keys, scale=1000)
    legacy_tr = legacy_tr.drop(
        columns=["pe_tanf_only", "cps_other_assistance"]
    )
    write_gz(legacy_tr, root / "policyengine_transfer_2024.csv.gz")
    taxsim = overlay(mod, "tax", keys, scale=7)
    write_gz(taxsim, root / "taxsim_2024.csv.gz")
    build = tmp_path / "policyengine_us_build.json"
    build.write_text(json.dumps(legacy_build_for(root)), encoding="utf-8")
    monkeypatch.setenv("POVCALC_OVERLAY_CACHE", str(root))
    monkeypatch.setattr(engine, "PE_BUILD_RECORD", build)
    # Consumers check a published set against the overlays every year
    # needs; these tests publish 2024's only.
    monkeypatch.setattr(
        engine, "expected_pe_overlays", lambda years=None: list(EXPECTED_2024)
    )
    monkeypatch.delenv("POVCALC_ALLOW_MISSING_OVERLAYS", raising=False)
    monkeypatch.delenv("POVCALC_USE_DIRTY_OVERLAYS", raising=False)
    return {
        "root": root,
        "build": build,
        "keys": keys,
        "out": tmp_path / "work",
    }


def publish(mod, cache, now=START, **kw):
    return mod.publish_set(
        cache["out"],
        cache["root"],
        expected=EXPECTED_2024,
        build_path=cache["build"],
        now=now,
        **kw,
    )


# --- pins, binding and run id ------------------------------------------------


def test_require_pins_checks_versions_and_install_source(mod):
    pinned = {
        "policyengine_us": mod.PE_US_PIN,
        "policyengine_core": mod.PE_CORE_PIN,
    }
    assert mod.require_pins(pinned, lambda dist: None) == pinned
    with pytest.raises(SystemExit, match="the pin is"):
        mod.require_pins(
            {**pinned, "policyengine_us": "2.185.0"}, lambda dist: None
        )
    with pytest.raises(SystemExit, match="not a package index"):
        mod.require_pins(pinned, lambda dist: "file:///checkout")


@pytest.mark.parametrize("cmd", ["check", "run"])
def test_check_and_run_stop_on_pins_before_importing_policyengine(
    mod, monkeypatch, tmp_path, cmd
):
    monkeypatch.setattr(
        mod,
        "installed_pe_versions",
        lambda: {"policyengine_us": "2.185.0", "policyengine_core": None},
    )
    monkeypatch.setattr(mod, "_direct_url", lambda dist: None)
    argv = [cmd, "--year", "2024"]
    if cmd == "run":
        argv += ["--out-dir", str(tmp_path)]
    with pytest.raises(SystemExit, match="pins not met"):
        mod.main(argv)
    assert "policyengine_us" not in sys.modules
    assert not (tmp_path / "staging").exists()


def installed_packages(site: Path) -> dict:
    """Stand-in policyengine-us and policyengine-core installs in ``site``,
    as (module, distribution) pairs; nothing imports PolicyEngine."""
    import types
    from pathlib import PurePosixPath

    out = {}
    for package, dist_name in (
        ("policyengine_us", "policyengine-us"),
        ("policyengine_core", "policyengine-core"),
    ):
        init = site / package / "__init__.py"
        init.parent.mkdir(parents=True, exist_ok=True)
        init.write_text("")
        module = types.ModuleType(package)
        module.__file__ = str(init)
        dist = types.SimpleNamespace(
            files=[PurePosixPath(f"{package}/__init__.py")],
            locate_file=lambda rel, site=site: site / str(rel),
        )
        out[dist_name] = (module, dist)
    return out


def test_require_imported_pins_checks_where_policyengine_was_imported(
    mod, tmp_path
):
    """require_pins reads metadata only; a checkout earlier on sys.path
    (PYTHONPATH) would run its own code under the pinned version, so the
    imported files must be the ones the distributions installed."""
    site = tmp_path / "site-packages"
    pkgs = installed_packages(site)
    modules = {m.__name__: m for m, _ in pkgs.values()}
    dists = {name: d for name, (_, d) in pkgs.items()}
    folders = mod.require_imported_pins(modules, dists.__getitem__)
    assert folders == {
        "policyengine_us": str((site / "policyengine_us").resolve()),
        "policyengine_core": str((site / "policyengine_core").resolve()),
    }

    # policyengine_us imported from a checkout on PYTHONPATH.
    checkout = tmp_path / "checkout" / "policyengine_us" / "__init__.py"
    checkout.parent.mkdir(parents=True)
    checkout.write_text("")
    shadow = type(modules["policyengine_us"])("policyengine_us")
    shadow.__file__ = str(checkout)
    with pytest.raises(SystemExit, match="imported from .*checkout"):
        mod.require_imported_pins(
            {**modules, "policyengine_us": shadow}, dists.__getitem__
        )

    # A distribution whose RECORD does not list the package, a package
    # not imported, and a distribution not installed.
    bare = dict(dists)
    bare["policyengine-core"] = type(dists["policyengine-core"])(
        files=[], locate_file=dists["policyengine-core"].locate_file
    )
    with pytest.raises(SystemExit, match="RECORD does not list"):
        mod.require_imported_pins(modules, bare.__getitem__)
    with pytest.raises(SystemExit, match="not imported from a file"):
        mod.require_imported_pins(
            {"policyengine_us": modules["policyengine_us"]},
            dists.__getitem__,
        )

    def missing(name):
        raise mod.importlib.metadata.PackageNotFoundError(name)

    with pytest.raises(SystemExit, match="not installed"):
        mod.require_imported_pins(modules, missing)


@pytest.mark.parametrize("cmd", ["check", "run", "preflight"])
def test_commands_stop_when_policyengine_is_imported_from_elsewhere(
    mod, monkeypatch, tmp_path, cmd
):
    """check, run and preflight check the imported files right after the
    import, before reading SOI shares or CPS ASEC."""
    import types

    site = tmp_path / "site-packages"
    pkgs = installed_packages(site)
    checkout = tmp_path / "checkout" / "policyengine_us" / "__init__.py"
    checkout.parent.mkdir(parents=True)
    checkout.write_text("")
    shadow = types.ModuleType("policyengine_us")
    shadow.__file__ = str(checkout)
    system_stub = types.ModuleType("policyengine_us.system")
    system_stub.system = object()
    monkeypatch.setitem(sys.modules, "policyengine_us", shadow)
    monkeypatch.setitem(sys.modules, "policyengine_us.system", system_stub)
    monkeypatch.setitem(
        sys.modules, "policyengine_core", pkgs["policyengine-core"][0]
    )
    pinned = {
        "policyengine_us": mod.PE_US_PIN,
        "policyengine_core": mod.PE_CORE_PIN,
    }
    monkeypatch.setattr(mod, "installed_pe_versions", lambda: pinned)
    monkeypatch.setattr(mod, "_direct_url", lambda dist: None)
    monkeypatch.setattr(mod, "_distribution", lambda name: pkgs[name][1])
    monkeypatch.setattr(
        mod,
        "povcalc_commit",
        lambda allow_dirty=False: {
            "povcalc_commit": COMMIT,
            "povcalc_dirty": False,
            "povcalc_dirty_sha256": None,
        },
    )

    def must_not_run(*args, **kwargs):
        raise AssertionError("read SOI shares before checking imports")

    monkeypatch.setattr(mod, "soi_series", must_not_run)
    argv = [cmd, "--year", "2024"]
    if cmd == "run":
        argv += ["--out-dir", str(tmp_path)]
    if cmd == "preflight":
        argv += ["--out", str(tmp_path / "verdict.json")]
    with pytest.raises(SystemExit, match="not the pinned installs"):
        mod.main(argv)
    assert not (tmp_path / "staging").exists()
    assert not (tmp_path / "verdict.json").exists()


def fake_git(clean: bool, diff: bytes = b"", untracked: str = ""):
    """Stand-ins for ``_git`` and ``_git_bytes`` (nothing runs git)."""

    def run(*args):
        if args[0] == "rev-parse":
            return COMMIT + "\n"
        if args[0] == "ls-files":
            assert args[1:5] == ("--others", "--exclude-standard", "-z", "--")
            return untracked
        assert args[:3] == ("status", "--porcelain", "--")
        assert set(args[3:]) == {"povcalc", "scripts"}
        return "" if clean else " M povcalc/engine.py\n"

    def run_bytes(*args):
        assert args[:4] == ("diff", "--binary", "HEAD", "--")
        assert set(args[4:]) == {"povcalc", "scripts"}
        return diff

    return run, run_bytes


def test_povcalc_commit_refuses_dirty_code_unless_allowed(mod, tmp_path):
    git, git_bytes = fake_git(True)
    assert mod.povcalc_commit(git=git, git_bytes=git_bytes) == {
        "povcalc_commit": COMMIT,
        "povcalc_dirty": False,
        "povcalc_dirty_sha256": None,
    }
    git, git_bytes = fake_git(False, b"diff A")
    with pytest.raises(SystemExit, match="allow-dirty"):
        mod.povcalc_commit(git=git, git_bytes=git_bytes)
    a = mod.povcalc_commit(True, git=git, git_bytes=git_bytes)
    assert a["povcalc_dirty"] and len(a["povcalc_dirty_sha256"]) == 64

    # Different uncommitted code gives a different hash, and so a
    # different run id.
    git, git_bytes = fake_git(False, b"diff B")
    b = mod.povcalc_commit(True, git=git, git_bytes=git_bytes)
    assert b["povcalc_dirty_sha256"] != a["povcalc_dirty_sha256"]
    assert mod.run_id(
        binding(mod, dirty=True, dirty_sha=a["povcalc_dirty_sha256"])
    ) != mod.run_id(
        binding(mod, dirty=True, dirty_sha=b["povcalc_dirty_sha256"])
    )
    # An untracked file's bytes count too.
    (tmp_path / "povcalc").mkdir()
    new_file = tmp_path / "povcalc" / "new.py"
    new_file.write_text("x = 1\n")
    git, git_bytes = fake_git(False, b"diff A", "povcalc/new.py\0")
    c = mod.povcalc_commit(True, git=git, git_bytes=git_bytes, root=tmp_path)
    new_file.write_text("x = 2\n")
    d = mod.povcalc_commit(True, git=git, git_bytes=git_bytes, root=tmp_path)
    assert (
        len(
            {
                a["povcalc_dirty_sha256"],
                c["povcalc_dirty_sha256"],
                d["povcalc_dirty_sha256"],
            }
        )
        == 3
    )

    # A dirty binding must carry the hash, and a clean one none.
    with pytest.raises(ValueError, match="povcalc_dirty_sha256"):
        binding(mod, dirty=True, dirty_sha=None)
    with pytest.raises(ValueError, match="povcalc_dirty_sha256"):
        binding(mod, dirty=False, dirty_sha=DIRTY_SHA)


def test_run_id_hashes_the_canonical_binding(mod):
    a = binding(mod)
    shuffled = dict(reversed(list(a.items())))
    rid = mod.run_id(a)
    assert rid == mod.run_id(shuffled)
    assert len(rid) == 16 and int(rid, 16) >= 0
    assert set(a) == {
        "reference_year",
        "mode",
        "kind",
        "asec_zip_sha256",
        "povcalc_commit",
        "povcalc_dirty",
        "povcalc_dirty_sha256",
        "povcalc_origin",
        "policyengine_us",
        "policyengine_core",
        "soi_shares",
        "school_meals_scope",
    }
    assert a["povcalc_origin"] == ORIGIN
    assert a["school_meals_scope"] == mod.TAX_SCHOOL_MEALS_SCOPE
    tr = binding(mod, kind="transfer")
    assert tr["school_meals_scope"] == mod.SCHOOL_MEALS_SCOPE
    others = [
        binding(mod, commit=OTHER_COMMIT),
        binding(mod, dirty=True),
        binding(mod, dirty=True, dirty_sha="e" * 64),
        binding(mod, zip="f" * 64),
        binding(mod, kind="transfer", mode="full"),
        binding(mod, year=2025),
        binding(mod, us="2.185.0"),
        binding(mod, origin="/elsewhere/povcalc"),
    ]
    assert len({rid, *(mod.run_id(b) for b in others)}) == 1 + len(others)


# --- staging and merge -------------------------------------------------------


def test_chunks_stage_under_the_run_id_and_merge(mod, tmp_path):
    keys = cps_keys()
    bind = binding(mod)
    frame = overlay(mod, "tax", keys)
    folder = stage(mod, tmp_path, bind, frame)
    assert folder == tmp_path / "staging" / mod.run_id(bind)
    sidecar = json.loads(
        (folder / f"{stem(mod, bind)}.chunk1of2.json").read_text()
    )
    assert sidecar["binding"] == bind
    assert sidecar["chunk"] == [1, 2]
    assert sidecar["persons_in_year"] == len(keys)
    assert sidecar["persons_in_chunk"] == sidecar["rows"] == 4
    assert sidecar["households_in_chunk"] == 2
    assert sidecar["csv_sha256"] == mod.sha256(folder / sidecar["csv"])
    assert sidecar["columns"] == list(frame.columns)
    merged, merged_sidecar = mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    pd.testing.assert_frame_equal(merged, frame)
    path = mod.write_merged(folder, merged, merged_sidecar)
    written = json.loads(path.read_text())
    assert written["merged"] and written["chunks"] == 2
    assert written["csv_sha256"] == mod.sha256(folder / written["csv"])
    assert set(written["chunk_sidecar_sha256"]) == {
        f"{stem(mod, bind)}.chunk0of2",
        f"{stem(mod, bind)}.chunk1of2",
    }


def test_merge_fails_on_mixed_bindings(mod, tmp_path):
    keys = cps_keys()
    a = binding(mod)
    b = binding(mod, commit=OTHER_COMMIT)
    frame = overlay(mod, "tax", keys)
    folder_a = stage(mod, tmp_path, a, frame)
    folder_b = stage(mod, tmp_path, b, frame)
    name = f"{stem(mod, a)}.chunk1of2"
    attempt = json.loads((folder_b / f"{name}.json").read_text())["csv"]
    for file in (f"{name}.json", attempt):
        shutil.copyfile(folder_b / file, folder_a / file)
    with pytest.raises(ValueError, match="binding differs"):
        mod.merge_chunks(folder_a, stem(mod, a), 2, keys)
    # Two staged runs of one overlay are ambiguous until --run-id picks one.
    with pytest.raises(SystemExit, match="--run-id"):
        mod.find_stage(
            tmp_path, stem(mod, a), f"{stem(mod, a)}.chunk*of*.json"
        )
    picked = mod.find_stage(
        tmp_path,
        stem(mod, a),
        f"{stem(mod, a)}.chunk*of*.json",
        [mod.run_id(b)],
    )
    assert picked == folder_b


def test_merge_fails_when_a_chunk_does_not_match_its_hash(mod, tmp_path):
    keys = cps_keys()
    bind = binding(mod)
    folder = stage(mod, tmp_path, bind, overlay(mod, "tax", keys))
    side = json.loads(
        (folder / f"{stem(mod, bind)}.chunk1of2.json").read_text()
    )
    csv = folder / side["csv"]
    tampered = pd.read_csv(csv)
    tampered.loc[0, "eitc"] += 1
    tampered.to_csv(csv, index=False, compression="gzip")
    with pytest.raises(ValueError, match="SHA-256"):
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)


def test_merge_fails_on_missing_extra_or_duplicate_keys(mod, tmp_path):
    keys = cps_keys()
    bind = binding(mod)
    # A CPS person the run never saw.
    more = pd.concat([keys, pd.DataFrame({"PH_SEQ": [9], "P_SEQ": [1]})])
    folder = stage(
        mod, tmp_path / "a", bind, overlay(mod, "tax", keys), persons_in_year=9
    )
    with pytest.raises(ValueError, match="1 CPS persons missing"):
        mod.merge_chunks(
            folder, stem(mod, bind), 2, more.reset_index(drop=True)
        )
    # A person CPS does not have (in place of one it has).
    swapped = keys.copy()
    swapped.iloc[-1] = [9, 1]
    folder = stage(mod, tmp_path / "b", bind, overlay(mod, "tax", swapped))
    with pytest.raises(ValueError, match="1 persons not in CPS"):
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    # The same person in two chunks.
    dup = overlay(mod, "tax", keys)
    dup.loc[0, ["PH_SEQ", "P_SEQ"]] = [3, 1]
    folder = stage(mod, tmp_path / "c", bind, dup)
    with pytest.raises(ValueError, match="duplicate person keys"):
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)


def test_merge_checks_counts_columns_and_values(mod, tmp_path):
    keys = cps_keys()
    bind = binding(mod)
    good = overlay(mod, "tax", keys)
    folder = stage(mod, tmp_path / "a", bind, good)
    (folder / f"{stem(mod, bind)}.chunk1of2.json").unlink()
    with pytest.raises(FileNotFoundError, match="chunk 1/2"):
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    folder = stage(mod, tmp_path / "b", bind, good)
    side = folder / f"{stem(mod, bind)}.chunk1of2.json"
    data = json.loads(side.read_text())
    data["persons_in_year"] = 7
    side.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="disagree on persons"):
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    bad = good.copy()
    bad.loc[2, "sttax"] = np.nan
    folder = stage(mod, tmp_path / "c", bind, bad)
    with pytest.raises(ValueError, match="non-finite"):
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    folder = stage(mod, tmp_path / "d", bind, good.drop(columns=["fica"]))
    with pytest.raises(ValueError, match="missing columns"):
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)


def recorded_csv(folder: Path, chunk_name: str) -> Path:
    """The attempt file a chunk's sidecar records."""
    side = json.loads((folder / f"{chunk_name}.json").read_text())
    return folder / side["csv"]


def test_merge_refuses_a_chunk_replaced_after_its_attempt_hashed_it(
    mod, tmp_path, monkeypatch
):
    """D10: the attempt hashes the bytes it wrote, not whatever the path
    holds later. Another writer replaces the chunk's file right after the
    attempt puts it in place (before the sidecar is written) and again
    after the sidecar is written; merge fails both times."""
    keys = cps_keys()
    bind = binding(mod)
    good, other = overlay(mod, "tax", keys), overlay(mod, "tax", keys, 9)
    name = f"{stem(mod, bind)}.chunk1of2"
    real_replace = os.replace
    swapped = []

    def replace(src, dst):
        real_replace(src, dst)
        if Path(dst).name.startswith(name) and str(dst).endswith(".csv.gz"):
            # Another writer's bytes land on the same file.
            part = other[household_chunk(other["PH_SEQ"].to_numpy(), 1, 2)]
            part.reset_index(drop=True).to_csv(
                dst, index=False, compression="gzip"
            )
            swapped.append(Path(dst).name)

    monkeypatch.setattr(mod.os, "replace", replace)
    folder = stage(mod, tmp_path / "a", bind, good)
    monkeypatch.setattr(mod.os, "replace", real_replace)
    assert swapped
    with pytest.raises(ValueError, match="SHA-256"):
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)

    # Replaced after the sidecar recorded it.
    folder = stage(mod, tmp_path / "b", bind, good)
    write_gz(overlay(mod, "tax", keys, 9).iloc[4:], recorded_csv(folder, name))
    with pytest.raises(ValueError, match="SHA-256"):
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)


def test_merge_parses_the_bytes_it_verified(mod, tmp_path, monkeypatch):
    """D10: merge reads each recorded file once and parses the bytes it
    hashed. A retry that replaces the file after the hash check, before
    the parse, cannot change what is merged."""
    keys = cps_keys()
    bind = binding(mod)
    good = overlay(mod, "tax", keys)
    folder = stage(mod, tmp_path, bind, good)
    files = [
        recorded_csv(folder, f"{stem(mod, bind)}.chunk{i}of2") for i in (0, 1)
    ]
    other = overlay(mod, "tax", keys, 9)
    real_read_csv = pd.read_csv
    calls = []

    def read_csv(source, *args, **kwargs):
        # Merge reads chunk k's file, checks it, then parses: a retry
        # replaces chunk k's file with other values right then.
        k = len(calls)
        calls.append(k)
        if k < len(files):
            ph = other["PH_SEQ"].to_numpy()
            part = other[household_chunk(ph, k, 2)].reset_index(drop=True)
            write_gz(part, files[k])
        return real_read_csv(source, *args, **kwargs)

    monkeypatch.setattr(pd, "read_csv", read_csv)
    merged, _ = mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    monkeypatch.setattr(pd, "read_csv", real_read_csv)
    pd.testing.assert_frame_equal(merged, good)


def test_two_attempts_for_one_chunk_merge_only_the_recorded_one(mod, tmp_path):
    """D10: each attempt writes its own immutable file. Two attempts at
    chunk 1 race, and the first attempt's sidecar lands last: merge reads
    the file that sidecar records, with its diagnostics, never the other
    attempt's file. A sidecar naming a file that is not an attempt of its
    chunk fails."""
    keys = cps_keys()
    bind = binding(mod)
    first, second = overlay(mod, "tax", keys), overlay(mod, "tax", keys, 5)
    folder = stage(mod, tmp_path, bind, first)
    name = f"{stem(mod, bind)}.chunk1of2"
    side = folder / f"{name}.json"
    first_sidecar = side.read_bytes()
    ph = second["PH_SEQ"].to_numpy()
    part = second[household_chunk(ph, 1, 2)].reset_index(drop=True)
    mod.write_chunk(
        tmp_path,
        bind,
        part,
        (1, 2),
        len(keys),
        {**chunk_diagnostics(part, 1), "attempt": "second"},
        pe_build(mod),
    )
    attempts = sorted(folder.glob(f"{name}.*.csv.gz"))
    assert len(attempts) == 2
    # The second attempt's sidecar names its own file; merge uses it.
    merged, merged_side = mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    assert merged_side["diagnostics"]["1/2"]["attempt"] == "second"
    assert merged["eitc"].tolist()[4:] == part["eitc"].tolist()
    # The first attempt's sidecar lands last: its own file, its own data.
    side.write_bytes(first_sidecar)
    merged, merged_side = mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    pd.testing.assert_frame_equal(merged, first)
    recorded = json.loads(first_sidecar)
    assert merged_side["chunk_csv"][name] == {
        "csv": recorded["csv"],
        "sha256": recorded["csv_sha256"],
    }
    assert "attempt" not in merged_side["diagnostics"]["1/2"]
    # A sidecar that names another chunk's attempt, or a file that is not
    # an attempt, fails.
    chunk0 = json.loads(
        (folder / f"{stem(mod, bind)}.chunk0of2.json").read_text()
    )
    for foreign in (chunk0["csv"], f"{name}.csv.gz", "other.csv.gz"):
        side.write_text(json.dumps({**recorded, "csv": foreign}))
        with pytest.raises(ValueError, match="not a write attempt"):
            mod.merge_chunks(folder, stem(mod, bind), 2, keys)


def test_merge_refuses_a_fractional_key(mod, tmp_path):
    """D14: a fractional key fails before any key is cast. Here an extra
    row (2, 1.5) would cast to (2, 1), a person the chunk already has, so
    the key sets would still match although the merge has one row too
    many."""
    keys = cps_keys()
    bind = binding(mod)
    frame = overlay(mod, "tax", keys)
    extra = frame.iloc[[2]].assign(P_SEQ=1.5)
    frame = pd.concat([frame, extra], ignore_index=True)
    folder = stage(mod, tmp_path, bind, frame, persons_in_year=len(keys))
    with pytest.raises(ValueError, match="not whole numbers") as err:
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    assert "9 rows for 8 CPS persons" in str(err.value)


def test_merge_refuses_a_missing_row(mod, tmp_path):
    """D14: CPS person (1, 1) has no row; a row keyed (1, 1.25) stands in
    its place, which a cast to integers would turn into (1, 1). Merge
    fails rather than write the merged overlay."""
    keys = cps_keys()
    bind = binding(mod)
    frame = overlay(mod, "tax", keys)
    frame["P_SEQ"] = frame["P_SEQ"].astype(np.float64)
    frame.loc[0, "P_SEQ"] = 1.25
    folder = stage(mod, tmp_path, bind, frame, persons_in_year=len(keys))
    with pytest.raises(ValueError, match="not whole numbers"):
        mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    assert not (folder / f"{stem(mod, bind)}.csv.gz").exists()
    # The same check with whole-number keys names the missing person.
    with pytest.raises(ValueError, match=r"1 CPS persons missing.*\(1, 1\)"):
        mod.check_overlay_frame(
            overlay(mod, "tax", keys).iloc[1:],
            mod.overlay_columns("tax"),
            keys,
            "x",
        )


# --- publish and load --------------------------------------------------------


def test_held_writer_lock_blocks_retry_and_merge(mod, cache, monkeypatch):
    """D22: neither command can start work if another writer owns the cache."""
    out = cache["out"]
    stage_2024(mod, out, cache["keys"])
    lock = out / ".overlay-writer.lock"
    holder = {
        "pid": 4321,
        "host": "fixture-host",
        "subcommand": "publish",
        "started_at": START.isoformat(),
    }
    lock.write_text(json.dumps(holder))

    def must_not_run(*args, **kwargs):
        raise AssertionError("a blocked writer started work")

    monkeypatch.setattr(mod, "require_povcalc_origin", must_not_run)
    monkeypatch.setattr(mod, "load_cps_keys", must_not_run)
    for command, flags in (
        ("run", ["--chunk", "1/2"]),
        ("merge", ["--chunks", "2"]),
    ):
        with pytest.raises(SystemExit, match="locked by") as caught:
            mod.main(
                [command, "--year", "2024", "--out-dir", str(out), *flags]
            )
        message = str(caught.value)
        assert "4321" in message and "fixture-host" in message
        assert "publish" in message and START.isoformat() in message
        assert str(lock) in message and "remove" in message
        assert json.loads(lock.read_text()) == holder


@pytest.mark.parametrize("held_root", ["out", "root"])
def test_held_writer_lock_blocks_publish(mod, cache, held_root):
    """D22: publish needs both its staging and destination roots locked."""
    stage_2024(mod, cache["out"], cache["keys"])
    lock = cache[held_root] / ".overlay-writer.lock"
    holder = {
        "pid": 4321,
        "host": "fixture-host",
        "subcommand": "run",
        "started_at": START.isoformat(),
    }
    lock.write_text(json.dumps(holder))
    with pytest.raises(SystemExit, match="locked by.*fixture-host"):
        publish(mod, cache)
    assert json.loads(lock.read_text()) == holder
    other = "out" if held_root == "root" else "root"
    assert not (cache[other] / lock.name).exists()
    assert not (cache["root"] / "CURRENT").exists()


def test_publish_holds_writer_locks_through_the_pointer_update(
    mod, cache, monkeypatch
):
    """D22: a retry cannot supersede the selected merge during publish."""
    stage_2024(mod, cache["out"], cache["keys"])
    real_write_pointer = mod.write_pointer
    roots = [cache["out"], cache["root"], cache["build"].parent]
    locks = [root / ".overlay-writer.lock" for root in roots]

    def write_pointer(*args, **kwargs):
        for lock in locks:
            holder = json.loads(lock.read_text())
            assert holder["pid"] == os.getpid()
            assert holder["host"]
            assert holder["subcommand"] == "publish"
            datetime.datetime.fromisoformat(holder["started_at"])
        with pytest.raises(SystemExit, match="locked by"):
            mod.main(
                [
                    "run",
                    "--year",
                    "2024",
                    "--chunk",
                    "1/2",
                    "--out-dir",
                    str(cache["out"]),
                ]
            )
        return real_write_pointer(*args, **kwargs)

    monkeypatch.setattr(mod, "write_pointer", write_pointer)
    final = publish(mod, cache)
    assert (cache["root"] / "CURRENT").read_text().strip() == final.name
    assert all(not lock.exists() for lock in locks)


def test_publish_takes_one_lock_when_staging_and_cache_share_a_root(
    mod, cache, monkeypatch
):
    """D22: the usual layout has staging and published sets side by side."""
    root = cache["root"]
    stage_2024(mod, root, cache["keys"])
    real_write_pointer = mod.write_pointer

    def write_pointer(*args, **kwargs):
        assert (root / ".overlay-writer.lock").is_file()
        return real_write_pointer(*args, **kwargs)

    monkeypatch.setattr(mod, "write_pointer", write_pointer)
    final = mod.publish_set(
        root,
        root,
        expected=EXPECTED_2024,
        build_path=cache["build"],
        now=START,
    )
    assert (root / "CURRENT").read_text().strip() == final.name
    assert not (root / ".overlay-writer.lock").exists()


@pytest.mark.parametrize(
    "location", ["default", "configured", "alternate", "alias", "staging"]
)
def test_preflight_verdict_in_cache_respects_writer_lock(
    mod, cache, monkeypatch, tmp_path, location
):
    """D30: a verdict shares the lock of the cache that contains it."""
    monkeypatch.setattr(mod, "OVERLAY_CACHE_DIR", cache["root"])
    configured = location in {"default", "configured"}
    root = cache["root"] if configured else cache["out"]
    name = "preflight.json" if location == "default" else "verdict.json"
    verdict = root / name
    if location == "alias":
        reports = root / "reports"
        reports.mkdir(parents=True)
        alias = tmp_path / "alias"
        alias.symlink_to(reports, target_is_directory=True)
        verdict = alias / "verdict.json"
    if location == "staging":
        stage_2024(mod, root, cache["keys"])
        folder = root / mod.STAGING_DIR / mod.run_id(binding(mod))
        verdict = next(folder.glob("*.chunk0of2.json"))
    before = verdict.read_bytes() if verdict.exists() else None

    def must_not_run(*args, **kwargs):
        raise AssertionError("a blocked preflight started work")

    monkeypatch.setattr(mod, "require_povcalc_origin", must_not_run)
    lock = root / ".overlay-writer.lock"
    argv = ["preflight", "--year", "2024"]
    if location != "default":
        argv += ["--out", str(verdict)]
    with mod.cache_writer_lock(root, "run"):
        holder = lock.read_bytes()
        with pytest.raises(SystemExit, match="locked by"):
            mod.main(argv)
        assert lock.read_bytes() == holder
    if before is None:
        assert not verdict.exists()
    else:
        assert verdict.read_bytes() == before


def test_preflight_releases_writer_lock_after_an_exception(
    mod, cache, monkeypatch
):
    monkeypatch.setattr(mod, "OVERLAY_CACHE_DIR", cache["root"])
    root = cache["out"]
    reports = root / "reports"
    reports.mkdir(parents=True)
    (root / mod.STAGING_DIR).mkdir()
    verdict = reports / "verdict.json"
    lock = reports / ".overlay-writer.lock"

    def fail_preflight(*_args):
        assert json.loads(lock.read_text())["subcommand"] == "preflight"
        assert not (root / lock.name).exists()
        raise RuntimeError("preflight failed")

    monkeypatch.setattr(mod, "_preflight", fail_preflight)
    with pytest.raises(RuntimeError, match="preflight failed"):
        mod.main(["preflight", "--year", "2024", "--out", str(verdict)])
    assert not lock.exists()
    assert not verdict.exists()


def test_writer_lock_is_released_after_an_exception(mod, cache, monkeypatch):
    """D22: an interrupted command does not leave a lock behind."""
    out = cache["out"]
    stage_2024(mod, out, cache["keys"])
    lock = out / ".overlay-writer.lock"

    def interrupted(year):
        assert json.loads(lock.read_text())["subcommand"] == "merge"
        raise KeyboardInterrupt

    monkeypatch.setattr(mod, "load_cps_keys", interrupted)
    argv = ["merge", "--year", "2024", "--chunks", "2", "--out-dir", str(out)]
    with pytest.raises(KeyboardInterrupt):
        mod.main(argv)
    assert not lock.exists()
    monkeypatch.setattr(mod, "load_cps_keys", lambda year: cache["keys"])
    mod.main(argv)
    assert not lock.exists()


def test_lock_release_keeps_body_error(mod, tmp_path, monkeypatch):
    lock = tmp_path.resolve() / ".overlay-writer.lock"
    unlink = Path.unlink

    def fail_release(path, *args, **kwargs):
        if path == lock:
            raise PermissionError("fixture cannot release the lock")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_release)
    with pytest.raises(RuntimeError, match="writer failed") as caught:
        with mod.cache_writer_lock(tmp_path, "merge"):
            raise RuntimeError("writer failed")
    (note,) = caught.value.__notes__
    assert str(lock) in note
    assert "fixture cannot release the lock" in note


@pytest.mark.parametrize("location", ["same", "nested"])
def test_held_overlay_lock_blocks_taxsim_writer(
    mod, taxsim, tmp_path, monkeypatch, location
):
    root = tmp_path / "overlays"
    cache = root if location == "same" else root / "nested" / "cache"
    monkeypatch.setattr(taxsim, "OVERLAY_CACHE_DIR", cache)
    monkeypatch.setattr(sys, "argv", [str(TAXSIM), "2024"])

    def must_not_build(year):
        pytest.fail("a blocked TAXSIM writer started work")

    monkeypatch.setattr(taxsim, "build_taxsim_year", must_not_build)
    with mod.cache_writer_lock(root, "run"):
        with pytest.raises(SystemExit, match="locked by.*run"):
            taxsim.main()
        assert (root / ".overlay-writer.lock").exists()
        assert not (cache / "taxsim_2024.csv.gz").exists()


def test_taxsim_writer_rejects_output_symlink_outside_cache(
    taxsim, tmp_path, monkeypatch
):
    cache = tmp_path / "overlays"
    other = tmp_path / "other-cache"
    cache.mkdir()
    other.mkdir()
    output = cache / "taxsim_2024.csv.gz"
    target = other / output.name
    target.write_bytes(b"existing TAXSIM output")
    output.symlink_to(target)
    monkeypatch.setattr(taxsim, "OVERLAY_CACHE_DIR", cache)
    monkeypatch.setattr(sys, "argv", [str(TAXSIM), "2024"])
    overlay = pd.DataFrame({"value": [1]})
    monkeypatch.setattr(taxsim, "build_taxsim_year", lambda year: overlay)

    def must_not_audit(year):
        pytest.fail("a rejected TAXSIM write reached the audit")

    monkeypatch.setattr(taxsim, "load_asec_microdata", must_not_audit)
    with pytest.raises(SystemExit, match="outside locked directory"):
        taxsim.main()
    assert target.read_bytes() == b"existing TAXSIM output"
    assert not (cache / ".overlay-writer.lock").exists()


def test_taxsim_writer_releases_overlay_lock_after_write_error(
    taxsim, tmp_path, monkeypatch
):
    root = tmp_path / "overlays"
    lock = root / ".overlay-writer.lock"
    monkeypatch.setattr(taxsim, "OVERLAY_CACHE_DIR", root)
    monkeypatch.setattr(sys, "argv", [str(TAXSIM), "2024"])

    def fail_write(path, **kwargs):
        assert path.resolve() == root.resolve() / "taxsim_2024.csv.gz"
        assert lock.is_file()
        assert json.loads(lock.read_text())["subcommand"] == "taxsim"
        raise OSError("interrupted TAXSIM write")

    overlay = pd.DataFrame()
    monkeypatch.setattr(overlay, "to_csv", fail_write)
    monkeypatch.setattr(taxsim, "build_taxsim_year", lambda year: overlay)
    with pytest.raises(OSError, match="interrupted TAXSIM write"):
        taxsim.main()
    assert not lock.exists()


def test_publish_flips_the_pointer_atomically_and_load_reads_through_it(
    mod, cache, monkeypatch
):
    root, keys = cache["root"], cache["keys"]
    before = load_cached_overlays(2024)
    assert before.policyengine["status"] == "legacy"
    assert before["policyengine_tax"]["eitc"].iloc[0] == 2000

    stage_2024(mod, cache["out"], keys, scale=1)
    replaced = []
    real_replace = os.replace

    def replace(src, dst):
        replaced.append(Path(dst).name)
        return real_replace(src, dst)

    monkeypatch.setattr(mod.os, "replace", replace)
    first = publish(mod, cache)
    assert (root / "CURRENT").read_text().strip() == first.name
    # The pointer flips in one replace, last; the build record comes just
    # before it (record first, pointer last).
    assert replaced.count("CURRENT") == 1
    assert replaced[-2:] == [cache["build"].name, "CURRENT"]
    assert sorted(p.name for p in first.iterdir()) == sorted(
        [mod.MANIFEST_NAME, *mod.expected_overlays([2024])]
    )
    assert not list((root / "sets").glob(".incoming-*"))
    manifest = json.loads((first / mod.MANIFEST_NAME).read_text())
    assert manifest["set_id"] == first.name
    assert manifest["povcalc_commit"] == COMMIT
    entry = manifest["files"]["policyengine_transfer_full_takeup_2024.csv.gz"]
    assert entry["mode"] == "full"
    assert entry["takeup"] == mod.TAKEUP_LABELS["full"]
    assert entry["sha256"] == mod.sha256(
        first / "policyengine_transfer_full_takeup_2024.csv.gz"
    )

    after = load_cached_overlays(2024)
    pe = after.policyengine
    assert pe["status"] == "published" and pe["set_id"] == first.name
    assert after["policyengine_tax"]["eitc"].iloc[0] == 2
    assert set(after) == {
        "taxsim",
        "policyengine_tax",
        "policyengine_transfer",
        "policyengine_transfer_full_takeup",
    }
    for key, digest in pe["sha256"].items():
        name = engine.pe_overlay_names(2024)[key]
        assert manifest["files"][name]["sha256"] == digest

    # policyengine_us_build.json names the set.
    build = json.loads(cache["build"].read_text())
    assert build["overlay_set"] == first.name
    assert build["version"] == mod.PE_US_PIN
    assert build["povcalc_commit"] == COMMIT

    # A second publish makes a fresh set; the first stays intact for any
    # reader that already resolved it.
    shutil.rmtree(cache["out"])
    stage_2024(mod, cache["out"], keys, scale=3)
    second = publish(mod, cache, now=START + datetime.timedelta(hours=1))
    assert second != first and first.is_dir()
    assert (root / "CURRENT").read_text().strip() == second.name
    assert load_cached_overlays(2024)["policyengine_tax"]["eitc"].iloc[0] == 6

    # A caller that names the folder reads its flat files, pointer or not.
    explicit = load_cached_overlays(2024, cache_dir=root)
    assert explicit.policyengine["status"] == "explicit"
    assert explicit["policyengine_tax"]["eitc"].iloc[0] == 2000


def test_failed_publish_leaves_the_pointer_alone(mod, cache):
    stage_2024(mod, cache["out"], cache["keys"])
    first = publish(mod, cache)
    build_before = cache["build"].read_text()
    folder = mod.find_stage(
        cache["out"], "policyengine_tax_2024", "policyengine_tax_2024.json"
    )
    write_gz(
        pd.DataFrame({"PH_SEQ": [1]}), folder / "policyengine_tax_2024.csv.gz"
    )
    with pytest.raises(ValueError, match="SHA-256"):
        publish(mod, cache, now=START + datetime.timedelta(hours=1))
    assert (cache["root"] / "CURRENT").read_text().strip() == first.name
    assert [p.name for p in (cache["root"] / "sets").iterdir()] == [first.name]
    assert cache["build"].read_text() == build_before


@pytest.mark.parametrize("scale", [1, 5])
def test_publish_requires_a_new_merge_after_a_chunk_retry(mod, cache, scale):
    """D18: even a retry with identical values supersedes the old merge."""
    root, out, keys = cache["root"], cache["out"], cache["keys"]
    stage_2024(mod, out, keys)
    first = publish(mod, cache)
    build_before = cache["build"].read_text()

    # A retry selects a fresh attempt for chunk 1; the merged files
    # still exist and agree with each other, but use the earlier attempt.
    bind = binding(mod)
    folder = mod.stage_dir(out, mod.run_id(bind))
    frame = overlay(mod, "tax", keys, scale)
    part = frame[household_chunk(frame["PH_SEQ"].to_numpy(), 1, 2)]
    part = part.reset_index(drop=True)
    mod.write_chunk(
        out,
        bind,
        part,
        (1, 2),
        len(keys),
        chunk_diagnostics(part, 1),
        pe_build(mod),
    )
    later = START + datetime.timedelta(hours=1)
    with pytest.raises(ValueError, match="attempt changed since merge"):
        publish(mod, cache, now=later)
    assert (root / "CURRENT").read_text().strip() == first.name
    assert cache["build"].read_text() == build_before

    # Re-merging the newly selected attempts permits publication.
    merged, sidecar = mod.merge_chunks(folder, stem(mod, bind), 2, keys)
    mod.write_merged(folder, merged, sidecar)
    final = publish(mod, cache, now=later)
    assert (root / "CURRENT").read_text().strip() == final.name
    got = pd.read_csv(final / "policyengine_tax_2024.csv.gz")
    pd.testing.assert_frame_equal(got, merged)
    assert got["eitc"].tolist()[4:] == part["eitc"].tolist()


def test_publish_requires_every_selected_chunk_sidecar(mod, cache):
    stage_2024(mod, cache["out"], cache["keys"])
    bind = binding(mod)
    folder = mod.stage_dir(cache["out"], mod.run_id(bind))
    (folder / f"{stem(mod, bind)}.chunk1of2.json").unlink()
    with pytest.raises(ValueError, match="selected chunk sidecar is missing"):
        publish(mod, cache)
    assert not (cache["root"] / "CURRENT").exists()


def test_publish_does_not_fall_back_to_an_unselected_run(mod, cache):
    """D18: a selected run without a merge cannot use a sole older one."""
    out, keys = cache["out"], cache["keys"]
    stage_2024(mod, out, keys)
    newer = binding(mod, commit=OTHER_COMMIT)
    stage(mod, out, newer, overlay(mod, "tax", keys, scale=5))
    selected = mod.run_id(newer)
    run_ids = [selected] + [
        mod.run_id(binding(mod, y, k, m)) for y, k, m in EXPECTED_2024[1:]
    ]
    with pytest.raises(SystemExit, match=rf"--run-id.*{selected}"):
        publish(mod, cache, run_ids=run_ids)
    assert not (cache["root"] / "CURRENT").exists()

    # Selecting all the actual merged runs still works.
    run_ids[0] = mod.run_id(binding(mod))
    final = publish(mod, cache, run_ids=run_ids)
    assert (cache["root"] / "CURRENT").read_text().strip() == final.name


def test_publish_rejects_an_extra_unknown_run_id(mod, cache):
    """D25: every explicit ID must match, even with all nine valid IDs."""
    expected = [
        (year, "tax", "reported") for year in mod.PE_TAX_OVERLAY_YEARS
    ] + [
        (year, "transfer", mode)
        for year in mod.PE_TRANSFER_OVERLAY_YEARS
        for mode in ("reported", "full")
    ]
    run_ids = []
    for year, kind, mode in expected:
        bind = binding(mod, year, kind, mode)
        stage_and_merge(mod, cache["out"], bind, cache["keys"])
        run_ids.append(mod.run_id(bind))
    assert len(run_ids) == 9
    unknown = "deadbeefdeadbeef"

    def publish_ids(ids):
        return mod.publish_set(
            cache["out"],
            cache["root"],
            expected=expected,
            run_ids=ids,
            build_path=cache["build"],
            now=START,
        )

    with pytest.raises(SystemExit, match=f"--run-id.*{unknown}"):
        publish_ids([*run_ids, unknown])
    assert not (cache["root"] / "CURRENT").exists()
    final = publish_ids(run_ids)
    assert (cache["root"] / "CURRENT").read_text().strip() == final.name


def test_an_interrupted_record_write_leaves_current_on_the_previous_set(
    mod, cache, monkeypatch
):
    """D11: publish writes the build record before it moves CURRENT. A
    record write that fails leaves CURRENT, the record and what consumers
    read on the previous set. A failure after the record but before the
    pointer leaves CURRENT on the previous set too, and consumers refuse
    it, because the record no longer names it, until a publish finishes."""
    root, keys = cache["root"], cache["keys"]
    stage_2024(mod, cache["out"], keys)
    first = publish(mod, cache)
    record_before = cache["build"].read_text()
    shutil.rmtree(cache["out"])
    stage_2024(mod, cache["out"], keys, scale=3)
    real_atomic_json = mod.atomic_json

    def interrupted(obj, path):
        if Path(path) == cache["build"]:
            raise KeyboardInterrupt("interrupted while writing the record")
        return real_atomic_json(obj, path)

    monkeypatch.setattr(mod, "atomic_json", interrupted)
    with pytest.raises(KeyboardInterrupt):
        publish(mod, cache, now=START + datetime.timedelta(hours=1))
    monkeypatch.setattr(mod, "atomic_json", real_atomic_json)
    assert (root / "CURRENT").read_text().strip() == first.name
    assert cache["build"].read_text() == record_before
    assert load_cached_overlays(2024)["policyengine_tax"]["eitc"].iloc[0] == 2

    real_write_pointer = mod.write_pointer

    def no_pointer(*args, **kwargs):
        raise KeyboardInterrupt("interrupted before the pointer moved")

    monkeypatch.setattr(mod, "write_pointer", no_pointer)
    with pytest.raises(KeyboardInterrupt):
        publish(mod, cache, now=START + datetime.timedelta(hours=2))
    monkeypatch.setattr(mod, "write_pointer", real_write_pointer)
    assert (root / "CURRENT").read_text().strip() == first.name
    assert json.loads(cache["build"].read_text())["overlay_set"] != first.name
    with pytest.raises(ValueError, match="publish did not finish"):
        load_cached_overlays(2024)
    # A publish that finishes puts every consumer back on one set.
    third = publish(mod, cache, now=START + datetime.timedelta(hours=3))
    assert load_cached_overlays(2024).policyengine["set_id"] == third.name


def break_set(mod, cache, problem: str) -> Path:
    """Publish 2024's set and leave it in the state ``problem`` names."""
    root, keys, out = cache["root"], cache["keys"], cache["out"]
    if problem == "dirty":
        # A dirty set that a stale or foreign CURRENT names.
        stage_2024(mod, out, keys, dirty=True)
        final = publish(mod, cache, allow_dirty=True)
        (root / "CURRENT").write_text(final.name + "\n")
        return final
    stage_2024(mod, out, keys)
    if problem == "incomplete":
        # Published without the full take-up overlay.
        return mod.publish_set(
            out,
            root,
            expected=EXPECTED_2024[:2],
            build_path=cache["build"],
            now=START,
        )
    final = publish(mod, cache)
    if problem == "record":
        # A build record that names another set.
        record = json.loads(cache["build"].read_text())
        record["overlay_set"] = "20261209T150000Z-000000000000"
        cache["build"].write_text(json.dumps(record))
    elif problem == "pins":
        # A set recorded at another PolicyEngine US build.
        path = final / mod.MANIFEST_NAME
        manifest = json.loads(path.read_text())
        manifest["policyengine_us"] = "2.185.0"
        for entry in manifest["files"].values():
            entry["binding"]["policyengine_us"] = "2.185.0"
        path.write_text(json.dumps(manifest))
    elif problem == "file":
        # A listed file gone from the set's folder.
        (final / "policyengine_transfer_full_takeup_2024.csv.gz").unlink()
    else:
        raise ValueError(problem)
    return final


SET_PROBLEMS = {
    "incomplete": "full_takeup_2024.csv.gz is not in the set",
    "record": "publish did not finish, or this checkout's record",
    "pins": "policyengine_us 2.185.0; the pin is 2.184.2",
    "dirty": "uncommitted povcalc code",
    "file": "full_takeup_2024.csv.gz is missing",
}


@pytest.mark.parametrize("problem", sorted(SET_PROBLEMS))
def test_every_consumer_refuses_an_incomplete_or_mismatched_set(
    mod, art, cache, monkeypatch, tmp_path, problem
):
    """D11: load_cached_overlays, evaluate_measure's and the web bundle's
    implicit overlays, and build_all_artifacts all run the one shared
    check, so none of them reads a set that lacks an overlay, records
    other pins, came from uncommitted code or that the build record does
    not name."""
    from povcalc.export import write_web_unit_bundle
    from povcalc.spec import PovertyMeasure

    break_set(mod, cache, problem)
    match = re.escape(SET_PROBLEMS[problem])
    keys = cache["keys"]
    n = len(keys)
    df = keys.assign(reference_year=2024)
    ctx = {
        k: np.zeros(n) for k in ("ss", "ssi", "tanf", "ui", "wc", "csp_rec")
    }
    spec = PovertyMeasure.from_preset("spm", transfer_source="policyengine")
    consumers = {
        "load_cached_overlays": lambda: load_cached_overlays(2024),
        "implicit_cached_overlays": lambda: engine.implicit_cached_overlays(
            2024, n
        ),
        "evaluate_measure": lambda: engine._resolve_transfer_vectors(
            df, spec, ctx, None
        ),
        "write_web_unit_bundle": lambda: write_web_unit_bundle(
            df, tmp_path / "units.json.gz"
        ),
    }
    for name, consume in consumers.items():
        with pytest.raises(ValueError, match=match):
            consume()
    assert not (tmp_path / "units.json.gz").exists()

    # build_all_artifacts stops before writing anything.
    def must_not_build(*args, **kwargs):
        raise AssertionError("build_artifacts ran")

    monkeypatch.setattr(art, "build_artifacts", must_not_build)
    with pytest.raises(ValueError, match=match):
        art.main()


@pytest.mark.parametrize("problem", sorted(SET_PROBLEMS))
def test_taxsim_only_reads_ignore_a_set_that_fails_the_shared_check(
    mod, cache, problem
):
    """D4 and D11: a caller that can use no PolicyEngine US overlay reads
    the TAXSIM flat file alone, so a CURRENT set that fails the shared
    check (for example in a checkout whose build record predates a
    publish from another one) does not stop it. A caller that names any
    PolicyEngine US key still runs the check and fails, and so does
    build_all_artifacts' load of every year."""
    from povcalc.spec import PovertyMeasure

    break_set(mod, cache, problem)
    match = re.escape(SET_PROBLEMS[problem])
    keys = cache["keys"]
    n = len(keys)
    taxsim = pd.read_csv(cache["root"] / "taxsim_2024.csv.gz")

    read = load_cached_overlays(2024, policyengine=False)
    assert set(read) == {"taxsim"}
    assert read.policyengine == {"status": "not read", "sha256": {}}
    implicit = engine.implicit_cached_overlays(
        2024, n, keys=("taxsim_tax", "taxsim")
    )
    assert set(implicit) == {"taxsim"}
    pd.testing.assert_frame_equal(implicit["taxsim"], taxsim)

    # evaluate_measure's tax path: tax_model="taxsim" with no overlays.
    df = keys.assign(reference_year=2024)
    ctx = {"unit_id": df["PH_SEQ"]}
    taxsim_spec = PovertyMeasure.from_preset("spm", tax_model="taxsim")
    got = engine._resolve_tax_vectors(df, taxsim_spec, ctx, None)
    want = engine._resolve_tax_vectors(
        df, taxsim_spec, ctx, {"taxsim": taxsim}
    )
    assert set(got) == set(engine.TAX_OVERLAY_COLUMNS)
    for col in engine.TAX_OVERLAY_COLUMNS:
        np.testing.assert_array_equal(got[col], want[col])

    # A year with no PolicyEngine US overlays reads TAXSIM alone, even with
    # keys=None, as build_web_unit_bundle asks.
    write_gz(
        overlay(mod, "tax", keys, scale=5),
        cache["root"] / "taxsim_2019.csv.gz",
    )
    assert set(engine.implicit_cached_overlays(2019, n)) == {"taxsim"}

    # Any PolicyEngine US key, keys=None in a year with PolicyEngine US
    # overlays, and a load that reads PolicyEngine US overlays (every
    # year build_all_artifacts loads) still run the shared check.
    pe_spec = PovertyMeasure.from_preset("spm", tax_model="policyengine")
    pe_reads = (
        lambda: engine.implicit_cached_overlays(
            2024, n, keys=("policyengine_tax", "policyengine")
        ),
        lambda: engine.implicit_cached_overlays(
            2024, n, keys=("taxsim", "policyengine_transfer")
        ),
        lambda: engine.implicit_cached_overlays(2024, n),
        lambda: engine._resolve_tax_vectors(df, pe_spec, ctx, None),
        lambda: load_cached_overlays(2024),
        lambda: load_cached_overlays(2019),
    )
    for consume in pe_reads:
        with pytest.raises(ValueError, match=match):
            consume()
    with pytest.raises(ValueError, match="policyengine=True"):
        load_cached_overlays(2024, dirty=True, policyengine=False)


@pytest.mark.parametrize("problem", sorted(SET_PROBLEMS))
def test_a_local_run_reads_a_set_that_fails_the_shared_check(
    mod, art, cache, monkeypatch, problem
):
    """D4: POVCALC_ALLOW_MISSING_OVERLAYS=1 still gives a local run when
    CURRENT names a set that fails the shared check, for example in a
    checkout whose build record predates a publish from another one. main()
    reads the set anyway, records the problems, labels the run unpublished
    and writes under build/unpublished/. Implicit callers still refuse
    it."""
    break_set(mod, cache, problem)
    message = SET_PROBLEMS[problem]
    read = load_cached_overlays(2024, allow_problems=True)
    assert any(message in p for p in read.policyengine["problems"])
    assert "policyengine_tax" in read
    with pytest.raises(ValueError, match=re.escape(message)):
        engine.implicit_cached_overlays(2024, len(cache["keys"]))
    seen = {}

    def fake_build(overlays, pe_build, publication, bundle_dir, **kw):
        seen.update(kw, publication=publication, overlays=overlays)

    monkeypatch.setattr(art, "build_artifacts", fake_build)
    monkeypatch.setattr(art, "PE_BUILD_IN", cache["build"])
    monkeypatch.setenv("POVCALC_ALLOW_MISSING_OVERLAYS", "1")
    art.main()
    paths = art.output_paths(True)
    assert seen["web_data_dir"] == paths["web_data"]
    assert seen["receipt_out"] == paths["receipt"]
    assert seen["check_data_version"] is False
    publication = seen["publication"]
    assert publication["status"] == "unpublished"
    assert "build/unpublished/" in publication["note"]
    assert any(message in p for p in publication["problems"])
    assert "policyengine_tax" in seen["overlays"][2024]


def test_build_all_artifacts_runs_the_shared_check_on_what_it_read(
    mod, art, cache
):
    """D11: overlay_publication checks the set it labels with the shared
    check too, so overlays read before a set changed (or handed in) are
    refused for other pins or a missing overlay as well."""
    stage_2024(mod, cache["out"], cache["keys"])
    publish(mod, cache)
    ov = load_cached_overlays(2024)
    build = json.loads(cache["build"].read_text())
    assert art.overlay_publication({2024: ov}, build)["status"] == "published"
    manifest = json.loads(json.dumps(ov.policyengine["manifest"]))
    manifest["policyengine_core"] = "3.44.0"
    other = CachedOverlays(dict(ov), {**ov.policyengine, "manifest": manifest})
    with pytest.raises(ValueError, match="policyengine_core 3.44.0"):
        art.overlay_publication({2024: other}, build)
    record = art.overlay_publication({2024: other}, build, allow_missing=True)
    assert record["status"] == "unpublished"
    del manifest["files"]["policyengine_transfer_full_takeup_2024.csv.gz"]
    manifest["policyengine_core"] = mod.PE_CORE_PIN
    with pytest.raises(ValueError, match="is not in the set"):
        art.overlay_publication({2024: other}, build)


def test_publish_needs_every_overlay_one_commit_and_the_pins(mod, cache):
    keys = cache["keys"]
    out = cache["out"]
    stage_and_merge(mod, out, binding(mod, 2024, "tax", "reported"), keys)
    stage_and_merge(mod, out, binding(mod, 2024, "transfer", "reported"), keys)
    with pytest.raises(SystemExit, match="policyengine_transfer_full_takeup"):
        publish(mod, cache)
    stage_and_merge(
        mod,
        out,
        binding(mod, 2024, "transfer", "full", commit=OTHER_COMMIT),
        keys,
    )
    with pytest.raises(ValueError, match="povcalc_commit"):
        publish(mod, cache)
    assert not (cache["root"] / "CURRENT").exists()

    shutil.rmtree(out)
    stage_2024(mod, out, keys, us="2.185.0")
    with pytest.raises(ValueError, match="pins"):
        publish(mod, cache)
    # A run that read another CPS ASEC zip than povcalc names now.
    shutil.rmtree(out)
    stage_2024(mod, out, keys, zip="f" * 64)
    with pytest.raises(ValueError, match="ASEC_RELEASES names"):
        publish(mod, cache)
    # Runs from two different uncommitted states never publish together.
    shutil.rmtree(out)
    stage_and_merge(mod, out, binding(mod, 2024, "tax", dirty=True), keys)
    for mode in ("reported", "full"):
        stage_and_merge(
            mod,
            out,
            binding(
                mod, 2024, "transfer", mode, dirty=True, dirty_sha="e" * 64
            ),
            keys,
        )
    with pytest.raises(ValueError, match="povcalc_dirty_sha256"):
        publish(mod, cache, allow_dirty=True)

    shutil.rmtree(out)
    stage_2024(mod, out, keys, dirty=True)
    with pytest.raises(ValueError, match="allow-dirty"):
        publish(mod, cache)
    assert not (cache["root"] / "CURRENT").exists()
    final = publish(mod, cache, allow_dirty=True)
    manifest = json.loads((final / mod.MANIFEST_NAME).read_text())
    assert manifest["povcalc_dirty"] is True
    assert manifest["povcalc_dirty_sha256"] == DIRTY_SHA


def test_a_dirty_publish_never_moves_current(mod, art, cache, monkeypatch):
    """A set published from uncommitted code (publish --allow-dirty) gets
    CURRENT-dirty, never CURRENT or the build record, so no implicit
    consumer reads it. A caller that asks for it gets it, and
    build_all_artifacts built from it writes under build/unpublished/."""
    root, keys = cache["root"], cache["keys"]
    stage_2024(mod, cache["out"], keys)
    clean = publish(mod, cache)
    build_before = cache["build"].read_text()
    shutil.rmtree(cache["out"])
    stage_2024(mod, cache["out"], keys, scale=3, dirty=True)
    dirty = publish(
        mod, cache, now=START + datetime.timedelta(hours=1), allow_dirty=True
    )
    manifest = json.loads((dirty / mod.MANIFEST_NAME).read_text())
    assert manifest["povcalc_dirty"] is True
    assert manifest["povcalc_dirty_sha256"] == DIRTY_SHA
    assert (root / "CURRENT").read_text().strip() == clean.name
    assert (root / "CURRENT-dirty").read_text().strip() == dirty.name
    assert cache["build"].read_text() == build_before

    # Every implicit consumer still reads the clean set.
    ov = load_cached_overlays(2024)
    assert ov.policyengine["set_id"] == clean.name
    assert ov["policyengine_tax"]["eitc"].iloc[0] == 2
    implicit = engine.implicit_cached_overlays(2024, len(keys))
    assert implicit["policyengine_tax"]["eitc"].iloc[0] == 2

    # A caller that asks for the dirty set gets it, marked as such.
    asked = load_cached_overlays(2024, dirty=True)
    assert asked.policyengine["set_id"] == dirty.name
    assert asked.policyengine["pointer"] == "CURRENT-dirty"
    assert asked.policyengine["dirty"] is True
    assert asked["policyengine_tax"]["eitc"].iloc[0] == 6
    with pytest.raises(ValueError, match="pass no cache_dir"):
        load_cached_overlays(2024, cache_dir=root, dirty=True)

    # build_all_artifacts never labels it published.
    build = json.loads(cache["build"].read_text())
    with pytest.raises(ValueError, match="uncommitted povcalc code"):
        art.overlay_publication({2024: asked}, build)
    record = art.overlay_publication({2024: asked}, build, allow_missing=True)
    assert record["status"] == "unpublished"
    assert record["overlays_read"]["povcalc_dirty"] is True
    assert record["overlays_read"]["povcalc_dirty_sha256"] == DIRTY_SHA

    seen = {}

    def fake_build(overlays, pe_build, publication, bundle_dir, **kw):
        seen.update(kw, publication=publication, overlays=overlays)

    monkeypatch.setattr(art, "build_artifacts", fake_build)
    monkeypatch.setenv("POVCALC_USE_DIRTY_OVERLAYS", "1")
    art.main()
    paths = art.output_paths(True)
    assert seen["web_data_dir"] == paths["web_data"]
    assert seen["receipt_out"] == paths["receipt"]
    assert seen["check_data_version"] is False
    assert seen["publication"]["status"] == "unpublished"
    assert seen["publication"]["note"] == art.DIRTY_NOTE
    assert seen["overlays"][2024].policyengine["set_id"] == dirty.name

    # With no dirty set, asking for one fails.
    (root / "CURRENT-dirty").unlink()
    with pytest.raises(FileNotFoundError, match="CURRENT-dirty"):
        load_cached_overlays(2024, dirty=True)


@pytest.mark.parametrize(
    "argv, message",
    [
        (["--year", "2023", "--part", "transfer"], "No transfer reported"),
        (["--year", "2022", "--takeup", "full"], "No all full"),
        (["--year", "2025", "--part", "tax", "--takeup", "full"], "No tax"),
        (["--year", "2019"], "No all reported"),
    ],
)
def test_merge_stops_when_no_overlay_is_published(
    mod, monkeypatch, tmp_path, argv, message
):
    def no_keys(year):
        raise AssertionError("merge read the CPS keys")

    monkeypatch.setattr(mod, "load_cps_keys", no_keys)
    with pytest.raises(SystemExit, match=message):
        mod.main(["merge", *argv, "--chunks", "2", "--out-dir", str(tmp_path)])


@pytest.mark.parametrize("chunks", ["0", "-1"])
def test_merge_rejects_fewer_than_one_chunk(
    mod, monkeypatch, tmp_path, chunks
):
    monkeypatch.setattr(mod, "load_cps_keys", lambda year: 1 / 0)
    with pytest.raises(SystemExit, match="at least 1"):
        mod.main(
            [
                "merge",
                "--year",
                "2024",
                "--chunks",
                chunks,
                "--out-dir",
                str(tmp_path),
            ]
        )


def test_a_broken_pointer_fails_instead_of_falling_back(mod, cache):
    (cache["root"] / "CURRENT").write_text("20261209T160000Z-missing\n")
    with pytest.raises(FileNotFoundError, match="missing"):
        load_cached_overlays(2024)
    (cache["root"] / "CURRENT").write_text("../escape\n")
    with pytest.raises(ValueError, match="no valid set id"):
        load_cached_overlays(2024)


# --- legacy fallback ---------------------------------------------------------


def test_legacy_needs_every_flat_file_to_match_its_recorded_sha256(
    mod, art, cache
):
    """A flat file the build record does not list with its SHA-256 (for
    example one an older overlay script wrote into the cache) has no known
    build, so it is never labelled 1.822.5 + cae6fc2, full take-up."""
    assert load_cached_overlays(2024).policyengine["recognized"]
    tr = cache["root"] / "policyengine_transfer_2024.csv.gz"
    other = overlay(mod, "transfer", cache["keys"], scale=5)
    write_gz(other, tr)
    ov = load_cached_overlays(2024)
    pe = ov.policyengine
    assert pe["status"] == "legacy" and not pe["recognized"]
    assert pe["label"] is None and "transfer_takeup" not in pe
    assert "policyengine_transfer_2024.csv.gz" in pe["note"]
    with pytest.raises(ValueError, match="build is unknown"):
        art.validate_year_overlays(ov, 2024)
    assert art.validate_year_overlays(ov, 2024, allow_missing=True)
    record = art.overlay_publication(
        {2024: ov}, LEGACY_BUILD, allow_missing=True
    )
    assert record["status"] == "unpublished"
    assert "full take-up" not in json.dumps(record)

    # A build record with no hash list recognizes nothing.
    cache["build"].write_text(json.dumps(LEGACY_BUILD))
    write_gz(
        overlay(mod, "transfer", cache["keys"], scale=1000).drop(
            columns=["pe_tanf_only", "cps_other_assistance"]
        ),
        tr,
    )
    assert not load_cached_overlays(2024).policyengine["recognized"]


def test_implicit_loads_refuse_flat_overlays_of_unknown_build(mod, cache):
    """evaluate_measure and build_web_unit_bundle read the cache when they
    get no overlays. They use recognized legacy files, but refuse flat
    files of unknown build (for example one an older overlay script wrote
    into the cache) unless the caller passes them as overlays."""
    from povcalc.spec import PovertyMeasure

    n = len(cache["keys"])
    known = engine.implicit_cached_overlays(2024, n)
    assert {"policyengine_tax", "policyengine_transfer", "taxsim"} <= set(
        known
    )
    # Frames without one row per person are left out, as before.
    assert engine.implicit_cached_overlays(2024, n + 1) == {}

    write_gz(
        overlay(mod, "transfer", cache["keys"], scale=5),
        cache["root"] / "policyengine_transfer_2024.csv.gz",
    )
    with pytest.raises(ValueError, match="no known build"):
        engine.implicit_cached_overlays(2024, n)
    # A TAXSIM request does not read the PolicyEngine US files.
    taxsim = engine.implicit_cached_overlays(
        2024, n, keys=("taxsim_tax", "taxsim")
    )
    assert set(taxsim) == {"taxsim"}

    df = cache["keys"].assign(reference_year=2024)
    ctx = {
        k: np.zeros(n) for k in ("ss", "ssi", "tanf", "ui", "wc", "csp_rec")
    }
    transfers = PovertyMeasure.from_preset(
        "spm", transfer_source="policyengine"
    )
    taxes = PovertyMeasure.from_preset("spm", tax_model="policyengine")
    with pytest.raises(ValueError, match="no known build"):
        engine._resolve_transfer_vectors(df, transfers, ctx, None)
    with pytest.raises(ValueError, match="no known build"):
        engine._resolve_tax_vectors(df, taxes, ctx, None)
    with pytest.raises(ValueError, match="no known build"):
        build_web_unit_bundle(df)


def legacy_year(mod, keys, overlay_keys, recognized: bool):
    """One year's legacy flat overlays as load_cached_overlays returns
    them; recognition is per year, as legacy_overlay_provenance gives it."""
    frames = {
        k: overlay(mod, "tax" if k == "policyengine_tax" else "transfer", keys)
        for k in overlay_keys
    }
    prov = {
        "status": "legacy",
        "recognized": recognized,
        "sha256": {k: hashlib.sha256(k.encode()).hexdigest() for k in frames},
    }
    if recognized:
        prov.update(
            label=legacy_overlay_label(LEGACY_BUILD),
            transfer_takeup=engine.LEGACY_TRANSFER_TAKEUP,
            transfer_mode=engine.LEGACY_TRANSFER_MODE,
            school_meals_scope=engine.LEGACY_SCHOOL_MEALS_SCOPE,
        )
    else:
        prov.update(label=None, note="no match, so their build is unknown")
    return CachedOverlays(frames, prov)


def test_unpublished_legacy_record_needs_every_year_recognized(mod, art):
    """A run over several years labels legacy overlays only when every
    year's flat files are recognized, and takes take-up and school meals
    from the years with a transfer overlay, never from the first year
    (2021 has a tax overlay only)."""
    keys = cps_keys()
    tax, both = (
        ["policyengine_tax"],
        [
            "policyengine_tax",
            "policyengine_transfer",
        ],
    )
    mixed = {
        2021: legacy_year(mod, keys, tax, True),
        2024: legacy_year(mod, keys, both, False),
    }
    record = art.overlay_publication(mixed, LEGACY_BUILD, allow_missing=True)
    read = record["overlays_read"]
    assert read["recognized"] is False and read["label"] is None
    assert read["unrecognized_years"] == [2024]
    assert read["transfer_takeup"] is None
    assert read["transfer_mode"] is None
    assert read["school_meals_scope"] is None
    assert "full take-up" not in json.dumps(record)
    assert any("[2024]" in p for p in record["problems"])
    with pytest.raises(ValueError, match="build is unknown"):
        art.overlay_publication(mixed, LEGACY_BUILD)

    # Every year recognized: the legacy label and the transfer years'
    # take-up and school meals.
    good = {
        2021: legacy_year(mod, keys, tax, True),
        2024: legacy_year(mod, keys, both, True),
    }
    record = art.overlay_publication(good, LEGACY_BUILD)
    assert record["recognized"] is True
    assert record["label"] == legacy_overlay_label(LEGACY_BUILD)
    assert record["unrecognized_years"] == []
    assert record["transfer_mode"] == engine.LEGACY_TRANSFER_MODE
    assert record["school_meals_scope"] == engine.LEGACY_SCHOOL_MEALS_SCOPE

    # An unrecognized tax-only year leaves the transfer years' labels.
    record = art.overlay_publication(
        {
            2021: legacy_year(mod, keys, tax, False),
            2024: legacy_year(mod, keys, both, True),
        },
        LEGACY_BUILD,
        allow_missing=True,
    )["overlays_read"]
    assert record["recognized"] is False and record["label"] is None
    assert record["transfer_mode"] == engine.LEGACY_TRANSFER_MODE

    # Tax overlays only: no transfer take-up to state.
    record = art.overlay_publication(
        {2021: legacy_year(mod, keys, tax, True)}, LEGACY_BUILD
    )
    assert record["recognized"] is True
    assert record["transfer_mode"] is None
    assert record["transfer_takeup"] is None


# The set id publish_set makes: the UTC publish time, then the first 12 hex
# of the SHA-256 of the files' digests.
SET_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{12}")
# Today's legacy flat files: tax 2021-2025 and transfer 2024-2025.
LEGACY_FILES = sorted(
    name
    for ry in range(2021, 2026)
    for key, name in engine.pe_overlay_names(ry).items()
    if key != "policyengine_transfer_full_takeup"
)


def build_record_state(mod, path: Path) -> str:
    """Check that the policyengine_us_build.json at ``path`` is in one of
    its two valid states, and return which.

    Before the first publish ("legacy") it names no overlay set and lists
    the seven legacy flat files, one SHA-256 each, which
    legacy_overlay_provenance recognizes. ``publish`` rewrites it
    ("published"): it names a set id of the form publish_set makes, at the
    pinned PolicyEngine US version, and no flat file counts as legacy.
    """
    record = json.loads(path.read_text(encoding="utf-8"))
    if "overlay_set" not in record:
        recorded = record["legacy_overlays"]["sha256"]
        assert sorted(recorded) == LEGACY_FILES and len(LEGACY_FILES) == 7
        assert all(len(d) == 64 and int(d, 16) >= 0 for d in recorded.values())
        prov = engine.legacy_overlay_provenance(path, files=recorded)
        assert prov["recognized"] and prov["transfer_mode"] == "full"
        prov = engine.legacy_overlay_provenance(
            path, files={LEGACY_FILES[0]: "0" * 64}
        )
        assert not prov["recognized"]
        return "legacy"
    assert SET_ID.fullmatch(str(record["overlay_set"])), record
    assert record["version"] == mod.PE_US_PIN
    # Once a set is named, no flat file is legacy, whatever its SHA-256.
    flat = (record.get("legacy_overlays") or {}).get("sha256") or {
        name: "0" * 64 for name in LEGACY_FILES
    }
    assert not engine.legacy_overlay_provenance(path, files=flat)["recognized"]
    return "published"


def test_the_committed_build_record_is_legacy_or_published(mod):
    """povcalc/data/policyengine_us_build.json lists today's seven legacy
    files until the first publish rewrites it to name the set; either
    state passes, so committing the rewritten record keeps CI green."""
    state = build_record_state(mod, engine.PE_BUILD_RECORD)
    assert state in ("legacy", "published")


def test_the_record_publish_writes_passes_the_committed_record_check(
    mod, cache, tmp_path
):
    """What publish writes over a legacy record is a valid committed record,
    and the check refuses a record in neither state."""
    legacy = tmp_path / "legacy_build.json"
    legacy.write_text(
        json.dumps(
            {
                **LEGACY_BUILD,
                "legacy_overlays": {
                    "sha256": {name: "e" * 64 for name in LEGACY_FILES}
                },
            }
        ),
        encoding="utf-8",
    )
    assert build_record_state(mod, legacy) == "legacy"

    stage_2024(mod, cache["out"], cache["keys"])
    final = publish(mod, cache)
    record = json.loads(cache["build"].read_text())
    assert record["overlay_set"] == final.name
    assert "legacy_overlays" not in record
    assert build_record_state(mod, cache["build"]) == "published"

    for bad in (
        {**record, "version": "1.822.5"},
        {**record, "overlay_set": "not-a-set"},
        {k: v for k, v in record.items() if k != "overlay_set"},
    ):
        path = tmp_path / "bad_build.json"
        path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises((AssertionError, KeyError)):
            build_record_state(mod, path)


@pytest.mark.parametrize(
    "old_version", [LEGACY_BUILD["version"], engine.PE_US_PIN]
)
def test_publish_preserves_the_parameter_snapshot_pin(mod, cache, old_version):
    """D29: the parameter snapshot has its own PolicyEngine US pin."""
    old = json.loads(cache["build"].read_text(encoding="utf-8"))
    committed = json.loads(mod.PE_BUILD_OUT.read_text(encoding="utf-8"))
    pin = {"parameter_pin": committed["parameter_pin"]}
    mod.atomic_json({**old, "version": old_version, **pin}, cache["build"])
    pin_entry = (
        json.dumps(pin, indent=1).removeprefix("{\n").removesuffix("\n}")
    )
    pin_bytes = pin_entry.encode("utf-8")
    assert pin_bytes in cache["build"].read_bytes()

    stage_2024(mod, cache["out"], cache["keys"])
    publish(mod, cache)
    assert pin_bytes in cache["build"].read_bytes()
    provenance = load(
        REPO / "tests" / "test_pe_parameters.py", "pe_parameters_provenance"
    )
    provenance.assert_policy_json_provenance(cache["build"])


@pytest.mark.parametrize("problem", ["permission", "invalid-json", "array"])
def test_publish_stops_when_the_build_record_cannot_be_read(
    mod, cache, monkeypatch, problem
):
    build = cache["build"]
    if problem == "permission":
        read_text = Path.read_text

        def deny_record(path, *args, **kwargs):
            if path == build:
                raise PermissionError("fixture denied the record read")
            return read_text(path, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", deny_record)
    else:
        build.write_text("{invalid" if problem == "invalid-json" else "[]")

    before = build.read_bytes()
    stage_2024(mod, cache["out"], cache["keys"])
    with pytest.raises(ValueError, match="[Bb]uild record") as caught:
        publish(mod, cache)
    assert str(build) in str(caught.value)
    assert build.read_bytes() == before
    assert not (cache["root"] / mod.PE_OVERLAY_POINTER).exists()
    assert not (cache["root"] / mod.PE_OVERLAY_SETS_DIR).exists()


def test_legacy_fallback_is_labelled_legacy(mod, art, cache):
    ov = load_cached_overlays(2024)
    pe = ov.policyengine
    assert pe["status"] == "legacy" and pe["recognized"]
    assert pe["label"] == (
        "legacy overlays (no published set): policyengine-us 1.822.5 "
        "+ cae6fc2, "
        "full take-up, school breakfast and lunch"
    )
    assert pe["label"] == legacy_overlay_label(LEGACY_BUILD)
    assert pe["transfer_takeup"] == "full take-up"
    assert pe["transfer_mode"] == "full"
    assert "policyengine_transfer_full_takeup" not in ov
    assert art.validate_year_overlays(ov, 2024) == []
    record = art.overlay_publication({2024: ov}, LEGACY_BUILD)
    assert record["status"] == "legacy"
    assert record["label"] == pe["label"]
    assert record["transfer_takeup"] == "full take-up"
    assert record["transfer_mode"] == "full"
    assert "reported receipt" not in json.dumps(record)

    # Once a publish has rewritten the build record, flat files with no
    # pointer have no known build: refused, or labelled unpublished.
    cache["build"].write_text(
        json.dumps({"version": mod.PE_US_PIN, "overlay_set": "x"})
    )
    ov = load_cached_overlays(2024)
    assert ov.policyengine["status"] == "legacy"
    assert not ov.policyengine["recognized"]
    with pytest.raises(ValueError, match="no known build|build is unknown"):
        art.validate_year_overlays(ov, 2024)
    excused = art.validate_year_overlays(ov, 2024, allow_missing=True)
    assert excused and "build is unknown" in excused[0]
    record = art.overlay_publication(
        {2024: ov}, {"overlay_set": "x"}, allow_missing=True
    )
    assert record["status"] == "unpublished"
    assert record["overlays_read"]["status"] == "legacy"


def test_merge_adds_participation_and_publish_carries_it(mod, art, cache):
    keys = cps_keys(households=5)
    cache["keys"] = keys
    stage_2024(mod, cache["out"], keys)
    tr = binding(mod, 2024, "transfer", "reported")
    folder = mod.stage_dir(cache["out"], mod.run_id(tr))
    merged = json.loads((folder / f"{stem(mod, tr)}.json").read_text())
    # Two household chunks of 10 persons: the counts add up to the year's.
    assert merged["participation"] == {
        "join": "by key",
        "persons": 10,
        "programs": {"snap": {"weighted": {"both": 15.0}}},
    }
    assert merged["disclosures"] == DISCLOSURES
    # The input diagnostics (D8's excluded early withdrawals among them)
    # add up to the year's for every kind.
    assert merged["input_diagnostics"] == input_stand_in(10) | {
        "public_assistance_persons_by_paw_typ": {"2": 2},
        "public_assistance_weighted_billions_by_paw_typ": {"2": 0.25},
    }
    tax = binding(mod, 2024, "tax", "reported")
    tax_folder = mod.stage_dir(cache["out"], mod.run_id(tax))
    tax_merged = json.loads(
        (tax_folder / f"{stem(mod, tax)}.json").read_text()
    )
    assert "participation" not in tax_merged
    assert tax_merged["input_diagnostics"] == merged["input_diagnostics"]
    final = publish(mod, cache)
    manifest = json.loads((final / mod.MANIFEST_NAME).read_text())
    assert sorted(manifest["input_diagnostics"]) == sorted(
        mod.expected_overlays([2024])
    )
    assert (
        manifest["input_diagnostics"]["policyengine_tax_2024.csv.gz"][
            "early_withdrawals_excluded_weighted_billions"
        ]
        == 5.0
    )
    copied = art.policyengine_diagnostics({2024: load_cached_overlays(2024)})
    assert copied["input_diagnostics"] == manifest["input_diagnostics"]
    assert sorted(manifest["participation"]) == [
        "policyengine_transfer_2024.csv.gz",
        "policyengine_transfer_full_takeup_2024.csv.gz",
    ]
    assert (
        manifest["participation"]["policyengine_transfer_2024.csv.gz"]
        == (merged["participation"])
    )
    # D17: the year's DBTN_VAL comparison, summed over chunks, joins the
    # runs' disclosures.
    by_year = manifest["disclosures"].pop("retirement_source_totals_by_year")
    assert manifest["disclosures"] == DISCLOSURES
    assert "RY2024 different for 10 persons, by $20" in by_year
    assert "-$10 net" in by_year and "$5 billion" in by_year
    assert copied["disclosures"]["retirement_source_totals_by_year"] == (
        by_year
    )


def test_retirement_source_totals_state_each_year(mod):
    """D17: publish discloses each year's DBTN_VAL comparison from the
    runs' input diagnostics; a difference is stated, not fatal, and the
    runs of one year must agree on it."""

    def run(year, persons, absolute=0, net=0, weighted=0.0):
        return (
            Path("."),
            {
                "binding": {"reference_year": year},
                "input_diagnostics": {
                    "dbtn_val_mismatch": {
                        "persons": persons,
                        "absolute_dollars": absolute,
                        "net_dollars": net,
                        "weighted_absolute_billions": weighted,
                    }
                },
            },
        )

    merged = {
        "policyengine_tax_2023.csv.gz": run(2023, 0),
        "policyengine_tax_2024.csv.gz": run(2024, 2, 3_500, 1_200, 0.25),
        "policyengine_transfer_2024.csv.gz": run(2024, 2, 3_500, 1_200, 0.25),
    }
    by_year, text = mod.retirement_source_totals(merged)
    assert by_year["2023"]["persons"] == 0
    assert by_year["2024"]["absolute_dollars"] == 3_500
    assert "RY2023 equal for every person" in text
    assert (
        "RY2024 different for 2 persons, by $3,500 in absolute value and "
        "$1,200 net"
    ) in text
    assert "$0.25 billion" in text

    # Runs of one year that disagree, or a run without the comparison.
    merged["policyengine_transfer_full_takeup_2024.csv.gz"] = run(
        2024, 2, 3_501, 1_200, 0.25
    )
    with pytest.raises(ValueError, match="RY2024 runs disagree"):
        mod.retirement_source_totals(merged)
    merged["policyengine_transfer_full_takeup_2024.csv.gz"] = (
        Path("."),
        {"binding": {"reference_year": 2024}, "input_diagnostics": {"x": 1}},
    )
    with pytest.raises(ValueError, match="no dbtn_val_mismatch"):
        mod.retirement_source_totals(merged)


def test_merge_and_publish_need_input_diagnostics(mod, cache):
    keys = cache["keys"]
    tax = binding(mod, 2024, "tax", "reported")

    def partial(part, i):
        d = chunk_diagnostics(part, i)
        if i == 1:
            del d["early_withdrawals_excluded_persons"]
        return d

    folder = stage(
        mod, cache["out"], tax, overlay(mod, "tax", keys), 2, diag=partial
    )
    with pytest.raises(ValueError, match="lacks input diagnostics"):
        mod.merge_chunks(folder, stem(mod, tax), 2, keys)
    shutil.rmtree(folder)

    # A run without input diagnostics merges but cannot be published.
    stage_2024(mod, cache["out"], keys)
    shutil.rmtree(mod.stage_dir(cache["out"], mod.run_id(tax)))
    folder = stage(
        mod,
        cache["out"],
        tax,
        overlay(mod, "tax", keys),
        2,
        diag=lambda part, i: {"chunk": i},
    )
    merged, sidecar = mod.merge_chunks(folder, stem(mod, tax), 2, keys)
    assert sidecar["input_diagnostics"] is None
    mod.write_merged(folder, merged, sidecar)
    with pytest.raises(ValueError, match="no input diagnostics"):
        publish(mod, cache)
    assert not (cache["root"] / "CURRENT").exists()
    assert set(INPUT_DIAGNOSTIC_KEYS) == set(input_stand_in(1))


def test_merge_and_publish_need_participation_on_transfer_runs(mod, cache):
    keys = cache["keys"]
    tr = binding(mod, 2024, "transfer", "reported")

    def partial(part, i):
        return chunk_diagnostics(part, i) if i == 0 else {"chunk": i}

    folder = stage(
        mod, cache["out"], tr, overlay(mod, "transfer", keys), 2, diag=partial
    )
    with pytest.raises(ValueError, match="1 of 2 chunks have no"):
        mod.merge_chunks(folder, stem(mod, tr), 2, keys)
    shutil.rmtree(folder)

    def disagree(part, i):
        d = chunk_diagnostics(part, i)
        d["participation"]["join"] = f"join {i}"
        return d

    folder = stage(
        mod, cache["out"], tr, overlay(mod, "transfer", keys), 2, diag=disagree
    )
    with pytest.raises(ValueError, match="disagree"):
        mod.merge_chunks(folder, stem(mod, tr), 2, keys)
    shutil.rmtree(folder)

    # A transfer run with no diagnostics merges but cannot be published.
    stage_2024(mod, cache["out"], keys)
    folder = mod.stage_dir(cache["out"], mod.run_id(tr))
    shutil.rmtree(folder)
    folder = stage(
        mod,
        cache["out"],
        tr,
        overlay(mod, "transfer", keys),
        2,
        diag=lambda part, i: {"chunk": i, **input_stand_in(len(part))},
    )
    merged, sidecar = mod.merge_chunks(folder, stem(mod, tr), 2, keys)
    assert sidecar["participation"] is None
    mod.write_merged(folder, merged, sidecar)
    with pytest.raises(ValueError, match="no participation diagnostics"):
        publish(mod, cache)
    assert not (cache["root"] / "CURRENT").exists()


# --- build_all_artifacts -----------------------------------------------------


def test_build_all_artifacts_reads_takeup_from_the_manifest(mod, art, cache):
    stage_2024(mod, cache["out"], cache["keys"])
    final = publish(mod, cache)
    ov = load_cached_overlays(2024)
    assert art.validate_year_overlays(ov, 2024) == []
    build = json.loads(cache["build"].read_text())
    record = art.overlay_publication({2024: ov}, build)
    assert record["status"] == "published"
    assert record["set_id"] == final.name
    assert record["transfer_takeup"] == mod.TAKEUP_LABELS["reported"]
    assert record["transfer_mode"] == "reported"
    assert record["povcalc_dirty"] is False
    assert record["povcalc_dirty_sha256"] is None
    assert record["transfer_takeup_by_overlay"] == {
        "policyengine_transfer": mod.TAKEUP_LABELS["reported"],
        "policyengine_transfer_full_takeup": mod.TAKEUP_LABELS["full"],
    }
    # The label comes from the manifest, not from the builder.
    path = final / mod.MANIFEST_NAME
    manifest = json.loads(path.read_text())
    manifest["files"]["policyengine_transfer_2024.csv.gz"]["takeup"] = "X"
    path.write_text(json.dumps(manifest))
    record = art.overlay_publication({2024: load_cached_overlays(2024)}, build)
    assert record["transfer_takeup"] == "X"
    # A build record that does not name the set means publish did not finish.
    with pytest.raises(ValueError, match="publish did not finish"):
        art.overlay_publication({2024: ov}, LEGACY_BUILD)


def test_a_publish_between_two_years_reads_fails_the_build(mod, art, cache):
    """Each year reads CURRENT on its own. A TAXSIM-only year (2018) that
    read set X while 2024 read set Y must fail, though the build record
    names Y: policyengine_diagnostics reads the first published year, so
    summary.json would label X's diagnostics as set Y's."""
    keys = cache["keys"]
    write_gz(
        overlay(mod, "tax", keys, scale=7),
        cache["root"] / "taxsim_2018.csv.gz",
    )
    stage_2024(mod, cache["out"], keys, scale=1)
    first = publish(mod, cache)
    early = load_cached_overlays(2018)
    assert early.policyengine["status"] == "published"
    assert early.policyengine["set_id"] == first.name
    assert early.policyengine["sha256"] == {}
    # Nothing in a TAXSIM-only year's own checks sees the set.
    assert art.validate_year_overlays(early, 2018) == []

    shutil.rmtree(cache["out"])
    stage_2024(mod, cache["out"], keys, scale=3)
    second = publish(mod, cache, now=START + datetime.timedelta(hours=1))
    late = load_cached_overlays(2024)
    assert late.policyengine["set_id"] == second.name
    build = json.loads(cache["build"].read_text())
    assert build["overlay_set"] == second.name

    raced = {2018: early, 2024: late}
    with pytest.raises(ValueError, match="different published sets"):
        art.overlay_publication(raced, build)
    record = art.overlay_publication(raced, build, allow_missing=True)
    assert record["status"] == "unpublished"
    assert any("different published sets" in p for p in record["problems"])
    with pytest.raises(ValueError, match="different published"):
        art.policyengine_diagnostics(raced)

    # Both years on one set pass, and the diagnostics name that set.
    steady = {2018: load_cached_overlays(2018), 2024: late}
    assert art.overlay_publication(steady, build)["set_id"] == second.name
    assert art.policyengine_diagnostics(steady)["set_id"] == second.name

    # A rollback between reads (2018 published, 2024 legacy) mixes statuses.
    legacy = CachedOverlays(
        {"policyengine_tax": late["policyengine_tax"]},
        {"status": "legacy", "recognized": True, "sha256": {"t": "0" * 64}},
    )
    with pytest.raises(ValueError, match="years mix"):
        art.overlay_publication({2018: early, 2024: legacy}, LEGACY_BUILD)


def test_build_all_artifacts_refuses_unlisted_or_mismatched_files(
    mod, art, cache, monkeypatch
):
    stage_2024(mod, cache["out"], cache["keys"])
    final = publish(mod, cache)
    tax = final / "policyengine_tax_2024.csv.gz"

    # A file whose bytes differ from its manifest SHA-256 fails when read,
    # so neither build_all_artifacts nor a library caller can use it.
    original = tax.read_bytes()
    frame = pd.read_csv(tax)
    frame.loc[0, "eitc"] += 1
    write_gz(frame, tax)
    with pytest.raises(ValueError, match="manifest SHA-256"):
        load_cached_overlays(2024)
    with pytest.raises(ValueError, match="manifest SHA-256"):
        engine.implicit_cached_overlays(2024, len(cache["keys"]))
    # Not even a local run that reads a failing set may use it.
    with pytest.raises(ValueError, match="manifest SHA-256"):
        load_cached_overlays(2024, allow_problems=True)
    tax.write_bytes(original)
    good = load_cached_overlays(2024)
    assert art.validate_year_overlays(good, 2024) == []
    implicit = engine.implicit_cached_overlays(2024, len(cache["keys"]))
    assert {"policyengine_tax", "policyengine_transfer"} <= set(implicit)
    # validate_year_overlays still checks the hashes it is handed.
    forged = CachedOverlays(
        good,
        {
            **good.policyengine,
            "sha256": {
                **good.policyengine["sha256"],
                "policyengine_tax": "0" * 64,
            },
        },
    )
    for allow in (False, True):
        with pytest.raises(ValueError, match="manifest SHA-256"):
            art.validate_year_overlays(forged, 2024, allow_missing=allow)

    # A set whose runs read another CPS ASEC zip than povcalc reads now
    # (for example after a corrected Census re-release) is refused, even
    # for a local run.
    release = art.ASEC_RELEASES[2024]
    monkeypatch.setitem(
        art.ASEC_RELEASES, 2024, {**release, "sha256": "f" * 64}
    )
    for allow in (False, True):
        with pytest.raises(ValueError, match="CPS ASEC zip"):
            art.validate_year_overlays(good, 2024, allow_missing=allow)
    monkeypatch.setitem(art.ASEC_RELEASES, 2024, release)

    # A file the manifest does not list.
    unlisted = CachedOverlays(dict(good), dict(good.policyengine))
    manifest = json.loads(json.dumps(good.policyengine["manifest"]))
    del manifest["files"]["policyengine_tax_2024.csv.gz"]
    unlisted.policyengine["manifest"] = manifest
    with pytest.raises(ValueError, match="has no manifest entry"):
        art.validate_year_overlays(unlisted, 2024)

    # A manifest that no longer lists a needed file is an incomplete set:
    # load refuses the set instead of reading the year without the file.
    path = final / mod.MANIFEST_NAME
    path.write_text(json.dumps({**manifest, "set_id": final.name}))
    with pytest.raises(ValueError, match="2024.csv.gz is not in the set"):
        load_cached_overlays(2024)
    # validate_year_overlays still reports a year it is handed without an
    # overlay; a local run may go ahead without it, labelled unpublished.
    lacking = CachedOverlays(
        {k: v for k, v in good.items() if k != "policyengine_tax"},
        dict(good.policyengine),
    )
    with pytest.raises(ValueError, match="missing"):
        art.validate_year_overlays(lacking, 2024)
    assert art.validate_year_overlays(lacking, 2024, allow_missing=True)
    build = json.loads(cache["build"].read_text())
    record = art.overlay_publication(
        {2024: lacking}, build, allow_missing=True
    )
    assert record["status"] == "unpublished"
    assert "POVCALC_ALLOW_MISSING_OVERLAYS=1" in record["note"]


def test_build_all_artifacts_checks_columns_and_persons(art, mod, cache):
    ov = load_cached_overlays(2024)
    broken = CachedOverlays(dict(ov), dict(ov.policyengine))
    frame = broken["policyengine_transfer"].copy()
    frame.loc[1, "snap"] = np.nan
    broken["policyengine_transfer"] = frame
    with pytest.raises(ValueError, match="snap has missing values"):
        art.validate_year_overlays(broken, 2024)
    broken["policyengine_transfer"] = frame.drop(columns=["wic"])
    with pytest.raises(ValueError, match="lacks columns"):
        art.validate_year_overlays(broken, 2024)
    df = cache["keys"].copy()
    art.check_overlay_persons(df, ov, 2024)
    with pytest.raises(ValueError, match="lacks 1 CPS persons"):
        art.check_overlay_persons(
            pd.concat([df, pd.DataFrame({"PH_SEQ": [9], "P_SEQ": [1]})]),
            ov,
            2024,
        )


def test_build_all_artifacts_writes_nothing_before_every_year_is_checked():
    """main checks every year's overlays before build_artifacts runs;
    build_artifacts writes bundles to main's temporary folder, serializes
    every payload, and only then puts the outputs in place, summary.json
    last."""
    text = ARTIFACTS.read_text(encoding="utf-8")
    main = text[text.index("def main()") : text.index("def build_artifacts(")]
    assert main.index("validate_year_overlays") < main.index(
        "build_artifacts("
    )
    assert "overlay_publication(" in main
    assert "output_paths(allow_missing)" in main
    body = text[text.index("def build_artifacts(") :]
    assert 'WEB_DATA_DIR / f"units_' not in body.split("trend_18_25")[0]
    install = body.index("install_outputs(")
    for step in (
        "build_web_reference()",
        "stage_outputs(",
    ):
        assert body.index(step) < install, step
    assert "write_text(" not in body and "shutil.move" not in body
    # stage_outputs serializes every payload and lists summary.json last.
    stage = text[
        text.index("def stage_outputs(") : text.index("def needed_overlays(")
    ]
    for step in (
        "update_web_data_record(",
        "json.dumps(full, indent=1)",
        "json.dumps(full, separators",
        "json.dumps(web_ref",
    ):
        assert step in stage, step
    texts = stage[stage.index("texts = [") :]
    assert texts.index("reference.json") < texts.index('"summary.json"')
    assert "reported receipt (CPS ASEC)" not in text


def test_install_outputs_stages_everything_then_replaces_summary_last(
    art, tmp_path, monkeypatch
):
    web, data = tmp_path / "web", tmp_path / "data"
    web.mkdir()
    (web / "summary.json").write_text("old summary")
    (web / "units_2024.json.gz").write_text("old units")
    bundle = tmp_path / "bundle.gz"
    bundle.write_text("new units")
    replaced = []
    real_replace = os.replace

    def replace(src, dst):
        replaced.append(Path(dst).name)
        return real_replace(src, dst)

    monkeypatch.setattr(art.os, "replace", replace)
    art.install_outputs(
        [(bundle, web / "units_2024.json.gz")],
        [
            (data / "receipt.json", "new receipt"),
            (web / "summary.json", "new summary"),
        ],
    )
    assert replaced == ["units_2024.json.gz", "receipt.json", "summary.json"]
    assert (web / "summary.json").read_text() == "new summary"
    assert (web / "units_2024.json.gz").read_text() == "new units"
    assert (data / "receipt.json").read_text() == "new receipt"
    assert not list(tmp_path.rglob("*.tmp"))

    # A failure while staging changes no target and leaves no temporary
    # file behind.
    bundle.write_text("newer units")
    blocker = tmp_path / "not_a_folder"
    blocker.write_text("")
    with pytest.raises(OSError):
        art.install_outputs(
            [(bundle, web / "units_2024.json.gz")],
            [
                (web / "summary.json", "newer summary"),
                (blocker / "receipt.json", "newer receipt"),
            ],
        )
    assert (web / "summary.json").read_text() == "new summary"
    assert (web / "units_2024.json.gz").read_text() == "new units"
    assert not list(tmp_path.rglob("*.tmp"))


def test_unpublished_runs_never_write_the_published_paths(
    art, cache, monkeypatch
):
    """POVCALC_ALLOW_MISSING_OVERLAYS=1 labels the outputs unpublished and
    writes them under build/unpublished/, not web/public/data or
    povcalc/data."""
    paths = art.output_paths(True)
    for path in paths.values():
        assert art.UNPUBLISHED_OUT in path.parents
        assert art.WEB_DATA_DIR not in (path, *path.parents)
        assert path != art.RECEIPT_OUT
    assert art.UNPUBLISHED_OUT.parent == art.REPO / "build"
    assert art.output_paths(False) == {
        "web_data": art.WEB_DATA_DIR,
        "receipt": art.RECEIPT_OUT,
    }
    gitignore = (art.REPO / ".gitignore").read_text(encoding="utf-8")
    assert "build/" in gitignore.split()

    seen = {}

    def fake_build(overlays, pe_build, publication, bundle_dir, **kw):
        seen.update(kw, publication=publication)

    monkeypatch.setattr(art, "build_artifacts", fake_build)
    monkeypatch.setenv("POVCALC_ALLOW_MISSING_OVERLAYS", "1")
    art.main()
    assert seen["web_data_dir"] == paths["web_data"]
    assert seen["receipt_out"] == paths["receipt"]
    assert seen["publication"]["status"] == "unpublished"
    assert "build/unpublished/" in seen["publication"]["note"]


# --- Web data record and DATA_VERSION (D12, D19-D27) -------------------------


WEB_DATA = REPO / "web" / "public" / "data"
APP_JSX = REPO / "web" / "src" / "App.jsx"


@pytest.fixture(scope="module")
def web_record():
    return load(REPO / "scripts" / "record_web_data.py", "web_record_tests")


def synthetic_outputs(art, tmp_path, data_version="2027-01-01-v1"):
    """stage_outputs on two synthetic bundles; returns what it staged."""
    bundle_dir = tmp_path / "bundles"
    bundle_dir.mkdir()
    for ry in (2024, 2025):
        (bundle_dir / f"units_{ry}.json.gz").write_bytes(
            gzip.compress(f"bundle {ry}".encode(), mtime=0)
        )
    web, receipt = tmp_path / "web", tmp_path / "receipt.json"
    web.mkdir()
    (web / "admin_benchmarks_2024.json").write_text('{"benchmarks":[]}')
    for ry in (2024, 2025):
        (web / f"units_microcosm_{ry}.json.gz").write_bytes(
            gzip.compress(f"Microcosm {ry}".encode(), mtime=0)
        )
    payload = {"generated_by": "test", "presets": {"2024": {}}}
    web_ref = {"reference_years": [2024, 2025]}
    moves, texts, record = art.stage_outputs(
        payload, web_ref, bundle_dir, web, receipt, data_version, (2024, 2025)
    )
    return bundle_dir, web, receipt, moves, texts, record


def check_writer_records_every_web_file(art, web_record, tmp_path) -> None:
    bundle_dir, web, receipt, moves, texts, record = synthetic_outputs(
        art, tmp_path
    )
    assert moves == [
        (bundle_dir / "units_2024.json.gz", web / "units_2024.json.gz"),
        (bundle_dir / "units_2025.json.gz", web / "units_2025.json.gz"),
    ]
    assert [t[0] for t in texts] == [
        receipt,
        web / "reference.json",
        web / "summary.json",
    ]
    by_target = dict(texts)
    summary = json.loads(by_target[web / "summary.json"])
    assert summary[art.WEB_DATA_KEY] == record
    assert json.loads(by_target[receipt])[art.WEB_DATA_KEY] == record
    assert summary["presets"] == {"2024": {}}
    assert record["data_version"] == "2027-01-01-v1"
    assert record["data_version_source"] == "web/src/App.jsx"
    assert record["sha256"] == {
        "units_2024.json.gz": hashlib.sha256(
            (bundle_dir / "units_2024.json.gz").read_bytes()
        ).hexdigest(),
        "units_2025.json.gz": hashlib.sha256(
            (bundle_dir / "units_2025.json.gz").read_bytes()
        ).hexdigest(),
        "reference.json": hashlib.sha256(
            by_target[web / "reference.json"].encode("utf-8")
        ).hexdigest(),
        "summary.json": hashlib.sha256(
            json.dumps(
                {"generated_by": "test", "presets": {"2024": {}}},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest(),
        **{
            name: hashlib.sha256((web / name).read_bytes()).hexdigest()
            for name in (
                "admin_benchmarks_2024.json",
                "units_microcosm_2024.json.gz",
                "units_microcosm_2025.json.gz",
            )
        },
    }
    # What install_outputs puts in place has the recorded bytes.
    art.install_outputs(moves, texts)
    for name, digest in record["sha256"].items():
        if name == "summary.json":
            assert (
                web_record.summary_sha256(json.loads((web / name).read_text()))
                == digest
            )
        else:
            assert web_record.file_sha256(web / name) == digest


def test_build_all_artifacts_records_every_web_file_and_data_version(
    art, web_record, tmp_path
):
    check_writer_records_every_web_file(art, web_record, tmp_path)


def test_committed_web_data_matches_the_summary_record(web_record):
    """Check all shipped web data against the record or the legacy pin."""
    summary = json.loads((WEB_DATA / "summary.json").read_text("utf-8"))
    web_record.check_web_data_record(
        summary, WEB_DATA, web_record.read_data_version()
    )


def test_legacy_pin_matches_committed_web_data(web_record):
    """The legacy pin matches the exact committed files."""
    summary = json.loads(
        web_record.git_head_bytes("web/public/data/summary.json")
    )
    if web_record.WEB_DATA_KEY in summary:
        return
    committed = web_record.committed_web_data(web_record.web_data_names())
    assert committed["sha256"] == web_record.LEGACY_WEB_DATA["sha256"]


ZERO_SHA = "0" * 40


def ci_base_ref(web_record, env=None):
    """Return the commit CI compares committed data with.

    A pull request compares with its base branch. A push compares with the
    commit before the push, not with origin/main, which is the pushed commit
    itself by then. A push without a previous commit, or a pull request
    without a base branch, fails closed. Outside GitHub Actions the check
    compares with origin/$GITHUB_BASE_REF, or origin/main.
    """
    env = os.environ if env is None else env
    event_name = env.get("GITHUB_EVENT_NAME")
    if event_name in ("pull_request", "pull_request_target"):
        if not env.get("GITHUB_BASE_REF"):
            raise web_record.BaseWebDataUnavailable(
                f"The {event_name} event has no GITHUB_BASE_REF."
            )
        return f"origin/{env['GITHUB_BASE_REF']}"
    if event_name == "push":
        try:
            event = json.loads(
                Path(env["GITHUB_EVENT_PATH"]).read_text("utf-8")
            )
        except (KeyError, OSError, ValueError) as err:
            raise web_record.BaseWebDataUnavailable(
                f"Cannot read the push event payload: {err!r}"
            ) from err
        before = event.get("before") if isinstance(event, dict) else None
        if not isinstance(before, str) or not re.fullmatch(
            r"[0-9a-f]{40}", before
        ):
            raise web_record.BaseWebDataUnavailable(
                f"The push event has no previous commit sha: {before!r}"
            )
        if before == ZERO_SHA:
            raise web_record.BaseWebDataUnavailable(
                "The push created the branch, so there is no previous commit "
                "to compare data with."
            )
        return before
    return f"origin/{env.get('GITHUB_BASE_REF') or 'main'}"


def check_web_data_against_base_for_ci(web_record, env=None, **kwargs):
    env = os.environ if env is None else env
    try:
        base_ref = ci_base_ref(web_record, env)
        web_record.require_web_data_version_bump(base_ref, **kwargs)
    except web_record.BaseWebDataUnavailable as err:
        if "CI" in env:
            pytest.fail(str(err))
        pytest.skip(str(err))


def ci_check_outcome(web_record, env, **kwargs):
    """Run one CI comparison; return ("pass" | "skip" | "fail", message).

    pytest.raises(pytest.fail.Exception) would let a skip through as a
    skipped test, so the tests compare outcomes instead.
    """
    try:
        check_web_data_against_base_for_ci(web_record, env, **kwargs)
    except pytest.skip.Exception as err:
        return "skip", str(err)
    except pytest.fail.Exception as err:
        return "fail", str(err)
    return "pass", ""


def test_committed_web_data_has_version_bump_against_base(web_record):
    """Check committed data changes against the base tree and history."""
    check_web_data_against_base_for_ci(web_record)


@pytest.fixture
def synthetic_legacy(web_record, tmp_path):
    """Legacy bytes with absent, optional Microcosm bundles."""
    names = web_record.web_data_names((2024, 2025))
    hashes = {}
    for name in names:
        if name.startswith("units_microcosm_"):
            hashes[name] = None
        else:
            data = f"legacy {name}".encode()
            (tmp_path / name).write_bytes(data)
            hashes[name] = hashlib.sha256(data).hexdigest()
    hashes["summary.json"] = hashlib.sha256(b"{}").hexdigest()
    return {"data_version": "v3", "sha256": hashes}


@pytest.fixture
def synthetic_base_repo(web_record, tmp_path):
    """A released full record at an actual origin/main ref."""
    import subprocess

    root = tmp_path / "repo"
    web = root / "web" / "public" / "data"
    app = root / "web" / "src" / "App.jsx"
    web.mkdir(parents=True)
    app.parent.mkdir()
    years = web_record.CPS_YEARS
    app.write_text(
        f'const DATA_VERSION = "v5";\nconst YEARS = {list(years)};\n'
    )
    for name in web_record.web_data_names(years):
        if web_record.optional_web_data(name):
            continue
        data = f"old {name}".encode()
        if name.endswith(".gz"):
            data = gzip.compress(data, mtime=0)
        (web / name).write_bytes(data)
    benchmark = "admin_benchmarks_2024.json"
    canonical = root / "povcalc" / "data" / benchmark
    canonical.parent.mkdir(parents=True)
    canonical.write_bytes((web / benchmark).read_bytes())
    payload = {"microcosm": {"presets": {"example": {"rate": 1}}}}
    summary = web_record.update_web_data_record(
        payload, web, "v5", years=years
    )
    (web / "summary.json").write_text(json.dumps(summary))

    def git(*args):
        subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            capture_output=True,
        )

    def commit(message, *, base=None):
        git("add", ".")
        git(
            "-c",
            "user.name=Povcalc tests",
            "-c",
            "user.email=povcalc-test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=/dev/null",
            "commit",
            "-qm",
            message,
        )
        if base:
            git("update-ref", f"refs/remotes/origin/{base}", "HEAD")

    git("init", "-q")
    commit("Released version", base="main")
    return root, web, app, years, summary, commit


@pytest.mark.parametrize(
    "change, bump, passes",
    [
        ("benchmark", False, False),
        ("benchmark", True, True),
        (None, False, True),
        ("preset", False, False),
        ("preset", True, True),
    ],
)
def test_version_bump_compares_against_git_base(
    web_record, synthetic_base_repo, change, bump, passes
):
    root, web, app, years, summary, commit = synthetic_base_repo
    if change == "benchmark":
        (web / "admin_benchmarks_2024.json").write_bytes(b"new benchmarks")
    if change == "preset":
        summary["microcosm"]["presets"]["example"]["rate"] = 2
    version = "v6" if bump else "v5"
    if bump:
        app.write_text(app.read_text().replace('"v5"', f'"{version}"'))
    # Generate a self-consistent candidate record, without the usual local
    # writer's comparison against committed data. CI still must reject it
    # if the files changed and the base branch used the same version.
    candidate = web_record.update_web_data_record(
        summary, web, version, years=years
    )
    if change:
        (web / "summary.json").write_text(json.dumps(candidate))
        commit("Candidate changes")
    if passes:
        web_record.require_web_data_version_bump("origin/main", repo=root)
    else:
        with pytest.raises(SystemExit, match="Bump DATA_VERSION") as err:
            web_record.require_web_data_version_bump("origin/main", repo=root)
        filename = (
            "summary.json"
            if change == "preset"
            else "admin_benchmarks_2024.json"
        )
        assert filename in str(err.value)


@pytest.fixture
def recordless_base_repo(web_record, synthetic_base_repo):
    root, web, app, years, summary, commit = synthetic_base_repo
    record = summary.pop(web_record.WEB_DATA_KEY)
    (web / "summary.json").write_text(json.dumps(summary))
    app.write_text(app.read_text().replace('"v5"', '"v4"'))
    commit("Recordless version", base="legacy")
    return root, web, app, years, summary, record["sha256"], commit


def test_version_bump_compares_against_recordless_git_base(
    web_record, recordless_base_repo, monkeypatch
):
    root, web, _, _, summary, hashes, commit = recordless_base_repo
    name = "admin_benchmarks_2024.json"
    changed = (web / name).read_bytes() + b"\n"
    (web / name).write_bytes(changed)
    candidate_hashes = {**hashes, name: hashlib.sha256(changed).hexdigest()}
    # Change the pin in place so function defaults see the candidate's edit.
    monkeypatch.setitem(web_record.LEGACY_WEB_DATA, "sha256", candidate_hashes)
    monkeypatch.setitem(web_record.LEGACY_WEB_DATA, "data_version", "v4")
    web_record.check_web_data_record(summary, web, "v4")
    commit("Change the benchmark under the same version")
    with pytest.raises(SystemExit, match="Bump DATA_VERSION") as err:
        web_record.require_web_data_version_bump("origin/legacy", repo=root)
    assert name in str(err.value)


def test_web_data_change_cannot_hide_behind_candidate_year_lists(
    web_record, recordless_base_repo, monkeypatch
):
    root, web, app, years, summary, hashes, commit = recordless_base_repo
    name = "units_2018.json.gz"
    remaining_years = tuple(year for year in years if year != 2018)
    names = web_record.web_data_names(remaining_years)
    app.write_text(app.read_text().replace("2018, ", ""))
    (web / name).write_bytes(gzip.compress(b"Changed 2018 bundle", mtime=0))
    candidate_hashes = hashes.copy()
    del candidate_hashes[name]
    monkeypatch.setattr(web_record, "CPS_YEARS", remaining_years)
    monkeypatch.setattr(web_record, "web_data_names", lambda *_: names)
    pin = web_record.LEGACY_WEB_DATA
    monkeypatch.setitem(pin, "sha256", candidate_hashes)
    monkeypatch.setitem(pin, "data_version", "v4")
    web_record.check_web_data_record(summary, web, "v4")
    commit("Change 2018 data and drop it from the candidate lists")
    with pytest.raises(SystemExit, match="Bump DATA_VERSION") as err:
        web_record.require_web_data_version_bump("origin/legacy", repo=root)
    assert name in str(err.value)


def test_web_data_change_and_new_version_require_record(
    web_record, recordless_base_repo, monkeypatch
):
    root, web, app, _, summary, hashes, commit = recordless_base_repo
    name = "admin_benchmarks_2024.json"
    changed = (web / name).read_bytes() + b"\n"
    (web / name).write_bytes(changed)
    (root / "povcalc" / "data" / name).write_bytes(changed)
    candidate_hashes = {**hashes, name: hashlib.sha256(changed).hexdigest()}
    pin = web_record.LEGACY_WEB_DATA
    monkeypatch.setitem(pin, "sha256", candidate_hashes)
    monkeypatch.setitem(pin, "data_version", "v4")
    app.write_text(app.read_text().replace('"v4"', '"v6"'))
    web_record.check_web_data_record(summary, web, "v6")
    commit("Change both benchmark copies and bump the version")
    with pytest.raises(ValueError, match="lacks web_data_files"):
        web_record.require_web_data_version_bump("origin/legacy", repo=root)


def test_web_data_change_rejects_version_previously_used_on_base(
    web_record, recordless_base_repo
):
    root, web, app, years, summary, _, commit = recordless_base_repo
    (web / "admin_benchmarks_2024.json").write_bytes(b"new benchmark bytes")
    app.write_text(app.read_text().replace('"v4"', '"v5"'))
    candidate = web_record.update_web_data_record(
        summary, web, "v5", years=years
    )
    (web / "summary.json").write_text(json.dumps(candidate))
    commit("Change data using a previously released version")
    with pytest.raises(SystemExit, match="already held"):
        web_record.require_web_data_version_bump("origin/legacy", repo=root)


def test_web_data_change_rejects_record_missing_committed_file(
    web_record, synthetic_base_repo
):
    root, web, app, years, summary, commit = synthetic_base_repo
    name = "extra.json"
    (web / name).write_text("{}")
    app.write_text(app.read_text().replace('"v5"', '"v6"'))
    candidate = web_record.update_web_data_record(
        summary, web, "v6", years=years
    )
    (web / "summary.json").write_text(json.dumps(candidate))
    commit("Add data absent from the candidate record")
    with pytest.raises(ValueError, match=name):
        web_record.require_web_data_version_bump("origin/main", repo=root)


def test_unchanged_web_data_ignores_summary_record(
    web_record, synthetic_base_repo
):
    root, web, app, _, _, commit = synthetic_base_repo
    (web / "summary.json").write_text('{"web_data_files":null}')
    commit("Base with an invalid record", base="invalid-record")
    app.write_text(app.read_text().replace('"v5"', '"v6"'))
    commit("Change App without changing any data")
    web_record.require_web_data_version_bump(
        "origin/invalid-record", repo=root
    )


@pytest.mark.parametrize("change", ["add", "remove"])
def test_unlisted_nested_web_data_change_requires_version_bump(
    web_record, synthetic_base_repo, change
):
    root, web, _, _, _, commit = synthetic_base_repo
    name = "new/extra.json"
    extra = web / name
    extra.parent.mkdir()
    extra.write_text("{}")
    if change == "remove":
        commit("Base with an additional data file", base="main")
        extra.unlink()
    commit(f"{change.capitalize()} a nested data file")
    with pytest.raises(SystemExit, match="Bump DATA_VERSION") as err:
        web_record.require_web_data_version_bump("origin/main", repo=root)
    assert name in str(err.value)


def test_ci_requires_readable_base_ref(web_record, synthetic_base_repo):
    # Each call passes its own event metadata, so the test behaves the same
    # on a push, a pull request or a local run.
    root, *_ = synthetic_base_repo
    check_web_data_against_base_for_ci(web_record, {}, repo=root)
    pull = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "main"}
    check_web_data_against_base_for_ci(web_record, pull, repo=root)
    missing = {"GITHUB_BASE_REF": "missing"}
    outcome, message = ci_check_outcome(web_record, missing, repo=root)
    assert outcome == "skip" and "origin/missing" in message
    outcome, message = ci_check_outcome(
        web_record, dict(missing, CI="true"), repo=root
    )
    assert outcome == "fail" and "origin/missing" in message


def test_summary_digest_is_canonical_and_excludes_the_record(web_record):
    payload = {"z": [1, 2], "a": {"b": 1, "a": 2}}
    expected = hashlib.sha256(b'{"a":{"a":2,"b":1},"z":[1,2]}').hexdigest()
    assert web_record.summary_sha256(payload) == expected
    reordered = {
        "a": {"a": 2, "b": 1},
        "z": [1, 2],
        web_record.WEB_DATA_KEY: {"data_version": "v7"},
    }
    assert web_record.summary_sha256(reordered) == expected
    # The builder may pass numeric keys, which JSON writes as strings.
    numeric_keys = {"nested": {2: "two", 10: "ten", "other": "value"}}
    assert web_record.summary_sha256(
        numeric_keys
    ) == web_record.summary_sha256(json.loads(json.dumps(numeric_keys)))


def test_preset_edit_without_bundle_change_requires_bump(
    web_record, synthetic_base_repo
):
    _, web, _, years, summary, _ = synthetic_base_repo
    committed = summary[web_record.WEB_DATA_KEY]
    summary["microcosm"]["presets"]["example"]["rate"] = 2
    with pytest.raises(ValueError, match="summary.json"):
        web_record.check_web_data_record(summary, web, "v5", years=years)
    with pytest.raises(SystemExit, match="Bump DATA_VERSION") as err:
        web_record.update_web_data_record(
            summary, web, "v5", years=years, committed=committed
        )
    assert "summary.json" in str(err.value)
    updated = web_record.update_web_data_record(
        summary, web, "v6", years=years, committed=committed
    )
    web_record.check_web_data_record(updated, web, "v6", years=years)


@pytest.mark.parametrize(
    "name",
    [
        "units_2024.json.gz",
        "units_microcosm_2024.json.gz",
        "reference.json",
        "admin_benchmarks_2024.json",
    ],
)
def test_changed_web_data_requires_record_with_legacy_summary(
    web_record, tmp_path, synthetic_legacy, name
):
    kwargs = {"years": (2024, 2025), "legacy": synthetic_legacy}
    web_record.check_web_data_record({}, tmp_path, "v3", **kwargs)
    (tmp_path / name).write_bytes(b"new bytes next to legacy summary")
    with pytest.raises(
        ValueError, match=r"python scripts/record_web_data\.py"
    ):
        web_record.check_web_data_record({}, tmp_path, "v3", **kwargs)


def test_changed_web_data_with_record_requires_legacy_version_bump(
    web_record, tmp_path, synthetic_legacy
):
    kwargs = {"years": (2024, 2025), "legacy": synthetic_legacy}
    path = tmp_path / "admin_benchmarks_2024.json"
    path.write_bytes(b"new benchmarks")
    with pytest.raises(SystemExit, match="Bump DATA_VERSION"):
        web_record.update_web_data_record(
            {},
            tmp_path,
            "v3",
            years=(2024, 2025),
            committed=synthetic_legacy,
        )
    summary = web_record.update_web_data_record(
        {},
        tmp_path,
        "v4",
        years=(2024, 2025),
        committed=synthetic_legacy,
    )
    web_record.check_web_data_record(summary, tmp_path, "v4", **kwargs)
    record = summary[web_record.WEB_DATA_KEY]
    assert (
        record["sha256"][path.name]
        == hashlib.sha256(b"new benchmarks").hexdigest()
    )
    assert record["sha256"]["units_microcosm_2024.json.gz"] is None

    # A complete and correct hash record cannot excuse the legacy version.
    record["data_version"] = "v3"
    with pytest.raises(ValueError, match="DATA_VERSION"):
        web_record.check_web_data_record(summary, tmp_path, "v3", **kwargs)

    # The app and summary must agree on the version.
    record["data_version"] = "v4"
    with pytest.raises(ValueError, match="DATA_VERSION"):
        web_record.check_web_data_record(summary, tmp_path, "v5", **kwargs)

    # Nor can a complete record excuse changed or omitted file hashes.
    path.write_bytes(b"newer benchmarks")
    with pytest.raises(
        ValueError, match=r"python scripts/record_web_data\.py"
    ):
        web_record.check_web_data_record(summary, tmp_path, "v4", **kwargs)
    path.write_bytes(b"new benchmarks")
    del record["sha256"][path.name]
    with pytest.raises(
        ValueError, match=r"python scripts/record_web_data\.py"
    ):
        web_record.check_web_data_record(summary, tmp_path, "v4", **kwargs)


@pytest.mark.parametrize("name", ["units_2024.json.gz", "reference.json"])
def test_standalone_record_refuses_partly_installed_cps_data(
    web_record, tmp_path, synthetic_legacy, name
):
    # Rebuilding just benchmark or Microcosm data may update the record.
    (tmp_path / "admin_benchmarks_2024.json").write_bytes(b"new benchmarks")
    (tmp_path / "units_microcosm_2024.json.gz").write_bytes(b"new Microcosm")
    for summary in ({}, {web_record.WEB_DATA_KEY: synthetic_legacy}):
        updated = web_record.update_web_data_record(
            summary, tmp_path, "v4", years=(2024, 2025)
        )
        web_record.require_cps_summary_match(
            summary, updated[web_record.WEB_DATA_KEY], legacy=synthetic_legacy
        )

    # The standalone recorder cannot fix a summary left beside new CPS
    # bundles or reference tables by an interrupted all-artifacts build.
    (tmp_path / name).write_bytes(b"new partially installed CPS data")
    for summary in ({}, {web_record.WEB_DATA_KEY: synthetic_legacy}):
        updated = web_record.update_web_data_record(
            summary, tmp_path, "v4", years=(2024, 2025)
        )
        with pytest.raises(ValueError, match="build_all_artifacts.py"):
            web_record.require_cps_summary_match(
                summary,
                updated[web_record.WEB_DATA_KEY],
                legacy=synthetic_legacy,
            )


def test_standalone_recorder_keeps_summary_on_cps_mismatch(
    web_record, tmp_path, synthetic_legacy, monkeypatch
):
    summary = tmp_path / "summary.json"
    before = json.dumps({web_record.WEB_DATA_KEY: synthetic_legacy})
    summary.write_text(before)
    names = web_record.web_data_names((2024, 2025))
    monkeypatch.setattr(web_record, "WEB_DATA_DIR", tmp_path)
    monkeypatch.setattr(web_record, "web_data_names", lambda years=None: names)
    monkeypatch.setattr(web_record, "read_data_version", lambda: "v4")
    monkeypatch.setattr(web_record, "git_data_version_history", lambda: {})
    monkeypatch.setattr(
        web_record, "committed_web_data", lambda names: synthetic_legacy
    )
    units = tmp_path / "units_2024.json.gz"
    units.write_bytes(b"new units")
    with pytest.raises(ValueError, match="build_all_artifacts.py"):
        web_record.main()
    assert summary.read_text() == before

    # With the original CPS file and new independent data, the CLI updates
    # the summary record, which then passes the same check as CI.
    units.write_bytes(b"legacy units_2024.json.gz")
    (tmp_path / "admin_benchmarks_2024.json").write_bytes(b"new benchmarks")
    web_record.main()
    web_record.check_web_data_record(
        json.loads(summary.read_text()),
        tmp_path,
        "v4",
        years=(2024, 2025),
        legacy=synthetic_legacy,
    )


def concatenated_url_prefix(before):
    """Read simple string and identifier operands to the left of a use."""
    operand = re.compile(
        r"""(?:"([^"\n\\]*)"|'([^'\n\\]*)'|([A-Za-z_$][\w$]*))\s*\+\s*$"""
    )
    pieces = []
    while match := operand.search(before):
        double, single, identifier = match.groups()
        if identifier is not None:
            pieces.append("${" + identifier + "}")
        else:
            pieces.append(double if double is not None else single)
        before = before[: match.start()]
    return "".join(reversed(pieces))


# The bundle loaders in App.jsx fetch these templates for each year in YEARS
# and MICROCOSM_YEARS. The scan cannot see where a template's yr comes from,
# so it expands ${yr} only on these exact lines, each of which must appear
# once in App.jsx. Any other ${yr} URL stays unexpanded and fails.
APP_LOADER_LINES = {
    "`${base}data/units_${yr}.json.gz?v=${DATA_VERSION}`,": "units_${yr}.json.gz",
    "`${base}data/units_microcosm_${yr}.json.gz?v=${DATA_VERSION}`,": (
        "units_microcosm_${yr}.json.gz"
    ),
}


# The year list each loader template's effect must draw its years from.
APP_LOADER_YEARS = {
    "units_${yr}.json.gz": ("YEARS", "MICROCOSM_YEARS"),
    "units_microcosm_${yr}.json.gz": ("MICROCOSM_YEARS", "YEARS"),
}
# Any JavaScript number literal: decimal with separators, exponent or
# fraction, hex, octal, binary, BigInt. Loader effects may use only 0.
NUMBER_LITERAL = re.compile(
    r"(?<![\w$.])(?:0[xXoObB][\da-fA-F_]+|\d[\d_]*(?:\.[\d_]*)?"
    r"(?:[eE][+-]?\d+)?|\.\d[\d_]*(?:[eE][+-]?\d+)?)n?(?![\w$])"
)


def identifier(name):
    return re.compile(rf"(?<![\w$]){name}(?![\w$])")


def check_app_loader_lines(app):
    """Each loader template appears exactly once, and the effect around it
    takes its years from its own year list.

    A second copy of a template elsewhere in App.jsx can't borrow the list,
    and the loop feeding a template can't add a year of its own. Inside the
    effect, from its ``useEffect(`` to the template, the scan requires the
    loader's year list, rejects the other loader's list, and rejects every
    number literal but 0, so neither a year nor arithmetic on the list can
    add one. The CPS loader also puts ``cpsBundleStartYear`` first, so every
    ``setCpsBundleStartYear`` call must pass ``year`` and its state must
    start at ``null``. This is a source check, not a parser: a year could
    still arrive through ``year`` itself or a list defined outside the effect.
    """
    stripped = [line.strip() for line in app.splitlines()]
    for loader_line, name in APP_LOADER_LINES.items():
        assert stripped.count(loader_line) == 1, loader_line
        at = app.index(loader_line)
        start = app.rfind("useEffect(", 0, at)
        assert start != -1, f"No effect around {loader_line}"
        window = app[start:at]
        own, other = APP_LOADER_YEARS[name]
        literals = sorted(set(NUMBER_LITERAL.findall(window)) - {"0"})
        assert not literals, (
            f"The effect loading {name} has number literals {literals}"
        )
        assert not identifier(other).search(window), (
            f"The effect loading {name} reads {other}"
        )
        assert identifier(own).search(window), (
            f"The effect loading {name} doesn't read {own}"
        )
    setters = re.findall(r"(?<![\w$])setCpsBundleStartYear\(([^)]*)\)", app)
    assert setters and set(setters) == {"year"}, (
        f"setCpsBundleStartYear is called with {sorted(set(setters))}, not year"
    )
    initial = re.findall(
        r"\[cpsBundleStartYear,\s*setCpsBundleStartYear\]\s*=\s*useState\(([^)]*)\)",
        app,
    )
    assert initial == ["null"], f"cpsBundleStartYear starts at {initial}"


def versioned_fetches(path, source, covered, variables, app=APP_JSX):
    """Account for each DATA_VERSION token, not just known URL patterns.

    This is a conservative source scan, not a JavaScript parser. A new
    expression shape must be recognized here before it can pass CI.
    """
    fetched = set()
    for use in re.finditer(r"(?<![\w$])DATA_VERSION(?![\w$])", source):
        start = source.rfind("\n", 0, use.start()) + 1
        end = source.find("\n", use.end())
        line = source[start : end if end != -1 else len(source)]
        lineno = source.count("\n", 0, start) + 1
        where = f"{path}:{lineno}: {line.strip()}"
        if path == app and re.fullmatch(
            r'const DATA_VERSION = "[^"\n]+";', line
        ):
            continue  # The constant's definition is not a fetch.
        if path == app and line.strip() in {
            "const paperWebHref = `${base}papers/web/index.html?v=${DATA_VERSION}`;",
            "const paperPdfHref = `${base}papers/us-poverty-measurement.pdf?v=${DATA_VERSION}`;",
        }:
            continue  # The two working paper links are not data fetches.

        before = source[: use.start()].rstrip()
        after = source[use.end() :].lstrip()
        if before.endswith("${") and after.startswith("}"):
            backtick = before.rfind("`")
            assert backtick != -1, f"Unrecognized DATA_VERSION use: {where}"
            url = before[backtick + 1 : -2]
        else:
            url = concatenated_url_prefix(before)
        assert url.endswith(("?v=", "&v=")), (
            f"Unrecognized DATA_VERSION use: {where}"
        )
        url = re.split(r"[?&]", url, maxsplit=1)[0]
        match = re.search(r"(?:^|[/}])data/(.+)$", url)
        assert match, f"Unrecognized DATA_VERSION use: {where}"
        name = match[1]
        loader = path == app and APP_LOADER_LINES.get(line.strip()) == name
        names = (
            {name.replace("${yr}", str(yr)) for yr in variables[name]}
            if loader and name in variables
            else {name}
        )
        assert names <= covered, (
            f"Uncovered versioned data file(s) {sorted(names - covered)}: "
            f"{where}"
        )
        fetched.update(names)
    return fetched


def year_list(src_root, app, name):
    """Read a year list from App.jsx or, as on main, lib/variantPresets.js."""
    sources = [app]
    presets = src_root / "lib" / "variantPresets.js"
    if presets.exists():
        sources.append(presets.read_text(encoding="utf-8"))
    found = [
        match
        for source in sources
        for match in re.findall(
            rf"(?:^|\n)\s*(?:export\s+)?const {name} = (?:Object\.freeze\()?\[([^\]]+)\]",
            source,
        )
    ]
    assert len(found) == 1, f"{name} defined {len(found)} times"
    return [int(value) for value in found[0].split(",") if value.strip()]


def scan_browser_data_fetches(covered, src_root=None, app_path=APP_JSX):
    """Return the versioned data files every browser source module fetches."""
    src_root = app_path.parent if src_root is None else src_root
    app = app_path.read_text(encoding="utf-8")
    variables = {
        "units_${yr}.json.gz": year_list(src_root, app, "YEARS"),
        "units_microcosm_${yr}.json.gz": year_list(
            src_root, app, "MICROCOSM_YEARS"
        ),
    }
    check_app_loader_lines(app)
    fetched = set()
    for path in src_root.rglob("*"):
        if path.suffix not in {
            ".js",
            ".jsx",
            ".ts",
            ".tsx",
            ".mjs",
            ".cjs",
            ".mts",
            ".cts",
        }:
            continue
        fetched.update(
            versioned_fetches(
                path,
                path.read_text(encoding="utf-8"),
                covered,
                variables,
                app=app_path,
            )
        )
    return fetched


def test_record_covers_every_versioned_browser_data_fetch(web_record):
    """Expand versioned data URLs in every browser source module."""
    covered = {*web_record.web_data_names(), "summary.json"}
    assert scan_browser_data_fetches(covered) == covered


@pytest.mark.parametrize(
    "source, error",
    [
        ('fetch(base + "data/new.json?v=" + DATA_VERSION)', "new.json"),
        ("fetch(`${base}data/new.json?v=${DATA_VERSION}`)", "new.json"),
        ('const ref = "data/reference.json"; fetch(DATA_VERSION)', "use"),
        (
            "fetch(`${base}data/reference.json?v=${DATA_VERSION}`); fetch(DATA_VERSION)",
            "use",
        ),
        ("fetch(`${base}papers/web/index.html?v=${DATA_VERSION}`)", "use"),
    ],
)
def test_versioned_fetch_scan_rejects_uncovered_uses(
    web_record, source, error
):
    covered = {*web_record.web_data_names(), "summary.json"}
    with pytest.raises(AssertionError, match=error) as exc:
        versioned_fetches(Path("module.js"), "\n" + source, covered, {})
    assert f"module.js:2: {source}" in str(exc.value)


YEAR_VARIABLES = {
    "units_${yr}.json.gz": list(range(2018, 2026)),
    "units_microcosm_${yr}.json.gz": [2024, 2025],
}


@pytest.mark.parametrize(
    "path, source",
    [
        # A loop over its own year list in App.jsx.
        (
            APP_JSX,
            "for (const yr of [2026]) fetch(`${base}data/units_${yr}.json.gz?v=${DATA_VERSION}`)",
        ),
        # The loader's own line, but in another module.
        (
            Path("module.js"),
            "`${base}data/units_${yr}.json.gz?v=${DATA_VERSION}`,",
        ),
        (
            Path("module.js"),
            "`${base}data/units_microcosm_${yr}.json.gz?v=${DATA_VERSION}`,",
        ),
    ],
)
def test_versioned_fetch_scan_expands_years_only_on_app_loader_lines(
    web_record, path, source
):
    covered = {*web_record.web_data_names(), "summary.json"}
    with pytest.raises(AssertionError, match=r"\$\{yr\}"):
        versioned_fetches(path, "\n" + source, covered, YEAR_VARIABLES)


LOADER_STATE = (
    "const [cpsBundleStartYear, setCpsBundleStartYear] = useState(null);\n"
    "const pick = () => setCpsBundleStartYear(year);\n"
)


def loader_app(
    cps_years="[...YEARS].reverse()",
    mc_years="[...MICROCOSM_YEARS].reverse()",
    state=LOADER_STATE,
    loaders=None,
):
    cps, mc = APP_LOADER_LINES if loaders is None else loaders
    return (
        state + "useEffect(() => {\n"
        f"  const order = [cpsBundleStartYear, ...{cps_years}];\n"
        "  if (order.length === 0) return;\n"
        "  for (const yr of order) fetchGzipJson(\n"
        f"    {cps}\n"
        "  );\n"
        "});\n"
        "useEffect(() => {\n"
        f"  for (const yr of {mc_years}) fetchGzipJson(\n"
        f"    {mc}\n"
        "  );\n"
        "});\n"
    )


def test_app_loader_lines_must_each_appear_once():
    cps, mc = APP_LOADER_LINES
    check_app_loader_lines(loader_app())
    for app in (
        loader_app() + cps + "\n",
        loader_app() + mc + "\n",
        loader_app(
            loaders=(cps, "`${base}data/other.json?v=${DATA_VERSION}`,")
        ),
        loader_app(
            loaders=("`${base}data/other.json?v=${DATA_VERSION}`,", mc)
        ),
    ):
        with pytest.raises(AssertionError, match="units_"):
            check_app_loader_lines(app)


@pytest.mark.parametrize(
    "change, error",
    [
        # Issue 11's case: a loop over its own years, split from the template.
        ({"mc_years": "[2026]"}, "2026"),
        ({"cps_years": "[...YEARS, 2026]"}, "2026"),
        # The review's bypasses of a year-only check.
        (
            {
                "mc_years": "[...MICROCOSM_YEARS, Math.max(...MICROCOSM_YEARS) + 1].reverse()"
            },
            r"\['1'\]",
        ),
        (
            {"mc_years": "[...MICROCOSM_YEARS].reverse().concat(2_026)"},
            "2_026",
        ),
        ({"cps_years": "[...YEARS, 0x7EA]"}, "0x7EA"),
        ({"cps_years": "[...YEARS, 2026n]"}, "2026n"),
        ({"cps_years": "[...YEARS, 2.026e3]"}, "2.026e3"),
        ({"cps_years": "extraYears"}, "doesn't read YEARS"),
        ({"cps_years": "[...MICROCOSM_YEARS]"}, "reads MICROCOSM_YEARS"),
        ({"mc_years": "[...YEARS]"}, "reads YEARS"),
        ({"mc_years": "extraYears"}, "doesn't read MICROCOSM_YEARS"),
        # The CPS loader puts cpsBundleStartYear first.
        (
            {"state": LOADER_STATE.replace("Year(year)", "Year(2026)")},
            "setCpsBundleStartYear is called with",
        ),
        (
            {"state": LOADER_STATE + "setCpsBundleStartYear(nextYear);\n"},
            "setCpsBundleStartYear is called with",
        ),
        (
            {
                "state": LOADER_STATE.replace(
                    "useState(null)", "useState(2026)"
                )
            },
            "starts at",
        ),
        ({"state": ""}, "setCpsBundleStartYear is called with"),
    ],
)
def test_app_loader_effects_take_years_from_their_lists(change, error):
    with pytest.raises(AssertionError, match=error):
        check_app_loader_lines(loader_app(**change))


def write_browser_sources(root, app, presets=None):
    (root / "lib").mkdir(parents=True)
    (root / "App.jsx").write_text(app)
    if presets is not None:
        (root / "lib" / "variantPresets.js").write_text(presets)
    return root / "App.jsx"


YEAR_CONSTANTS = (
    "const YEARS = [2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025];\n"
    "const MICROCOSM_YEARS = [2024, 2025];\n"
)


def test_full_scan_checks_the_loader_effects(web_record, tmp_path):
    covered = {*web_record.web_data_names(), "summary.json"}
    good = write_browser_sources(
        tmp_path / "good", YEAR_CONSTANTS + loader_app()
    )
    assert scan_browser_data_fetches(covered, app_path=good) == {
        f"units_{yr}.json.gz" for yr in range(2018, 2026)
    } | {"units_microcosm_2024.json.gz", "units_microcosm_2025.json.gz"}
    bad = write_browser_sources(
        tmp_path / "bad", YEAR_CONSTANTS + loader_app(mc_years="[2026]")
    )
    with pytest.raises(AssertionError, match="2026"):
        scan_browser_data_fetches(covered, app_path=bad)


def test_full_scan_reads_years_from_variant_presets(web_record, tmp_path):
    """Main defines YEARS in lib/variantPresets.js and imports it."""
    covered = {*web_record.web_data_names(), "summary.json"}
    app = write_browser_sources(
        tmp_path / "main",
        "const MICROCOSM_YEARS = [2024, 2025];\n" + loader_app(),
        presets="export const YEARS = [2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025];\n",
    )
    assert "units_2018.json.gz" in scan_browser_data_fetches(
        covered, app_path=app
    )
    # PolicyEngine/povcalc#20 freezes the lists, across several lines.
    frozen = write_browser_sources(
        tmp_path / "frozen",
        "const MICROCOSM_YEARS = Object.freeze([2024, 2025]);\n"
        + loader_app(),
        presets="export const YEARS = Object.freeze([\n  2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025,\n]);\n",
    )
    assert "units_microcosm_2024.json.gz" in scan_browser_data_fetches(
        covered, app_path=frozen
    )
    twice = write_browser_sources(
        tmp_path / "twice",
        YEAR_CONSTANTS + loader_app(),
        presets="export const YEARS = [2018];\n",
    )
    with pytest.raises(AssertionError, match="YEARS defined 2 times"):
        scan_browser_data_fetches(covered, app_path=twice)


def test_versioned_fetch_scan_expands_the_app_loader_lines(web_record):
    covered = {*web_record.web_data_names(), "summary.json"}
    fetched = versioned_fetches(
        APP_JSX, "\n" + "\n".join(APP_LOADER_LINES), covered, YEAR_VARIABLES
    )
    assert fetched == {f"units_{yr}.json.gz" for yr in range(2018, 2026)} | {
        "units_microcosm_2024.json.gz",
        "units_microcosm_2025.json.gz",
    }


def test_ci_compares_a_push_with_its_previous_commit(web_record, tmp_path):
    event = tmp_path / "event.json"
    before = "a" * 40
    event.write_text(json.dumps({"before": before, "after": "b" * 40}))
    push = {"GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_PATH": str(event)}
    assert ci_base_ref(web_record, push) == before
    pull = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_BASE_REF": "main",
        "GITHUB_EVENT_PATH": str(event),
    }
    assert ci_base_ref(web_record, pull) == "origin/main"
    assert (
        ci_base_ref(web_record, dict(pull, GITHUB_BASE_REF="release"))
        == "origin/release"
    )
    # A push ignores a stray GITHUB_BASE_REF.
    assert (
        ci_base_ref(web_record, dict(push, GITHUB_BASE_REF="main")) == before
    )
    assert ci_base_ref(web_record, {}) == "origin/main"
    assert (
        ci_base_ref(web_record, {"GITHUB_BASE_REF": "release"})
        == "origin/release"
    )
    for event_name in ("pull_request", "pull_request_target"):
        event = {"GITHUB_EVENT_NAME": event_name, "GITHUB_BASE_REF": "release"}
        assert ci_base_ref(web_record, event) == "origin/release"
        with pytest.raises(
            web_record.BaseWebDataUnavailable, match="BASE_REF"
        ):
            ci_base_ref(web_record, {"GITHUB_EVENT_NAME": event_name})


@pytest.mark.parametrize(
    "payload",
    [
        {"before": ZERO_SHA},
        {"before": None},
        {},
        {"before": "abc"},
        [],
        "not json",
    ],
)
def test_ci_push_without_a_previous_commit_fails_closed(
    web_record, tmp_path, payload
):
    event = tmp_path / "event.json"
    event.write_text(
        payload if isinstance(payload, str) else json.dumps(payload)
    )
    push = {"GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_PATH": str(event)}
    with pytest.raises(web_record.BaseWebDataUnavailable):
        ci_base_ref(web_record, push)
    with pytest.raises(web_record.BaseWebDataUnavailable):
        ci_base_ref(web_record, {"GITHUB_EVENT_NAME": "push"})
    outcome, _ = ci_check_outcome(web_record, dict(push, CI="true"))
    assert outcome == "fail"


def test_ci_push_check_uses_the_previous_commit(
    web_record, synthetic_base_repo, tmp_path
):
    """On a push, data changed since the previous commit needs a bump, even
    though origin/main already points at the pushed commit."""
    import subprocess

    root, web, app, years, summary, commit = synthetic_base_repo
    before = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    (web / "admin_benchmarks_2024.json").write_bytes(b"new benchmarks")
    candidate = web_record.update_web_data_record(
        summary, web, "v5", years=years
    )
    (web / "summary.json").write_text(json.dumps(candidate))
    commit("Change data and keep DATA_VERSION", base="main")

    # Comparing with origin/main, now the pushed commit, lets it through.
    web_record.require_web_data_version_bump("origin/main", repo=root)
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"before": before}))
    push = {"GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_PATH": str(event)}
    with pytest.raises(SystemExit, match="Bump DATA_VERSION"):
        check_web_data_against_base_for_ci(web_record, push, repo=root)


def test_versioned_fetch_scan_accepts_concatenation(web_record):
    covered = {*web_record.web_data_names(), "summary.json"}
    assert versioned_fetches(
        Path("module.js"),
        'fetch(base + "data/reference.json" + "?v=" +\n DATA_VERSION)',
        covered,
        {},
    ) == {"reference.json"}


def test_read_data_version_reads_app_jsx(web_record):
    assert web_record.APP_JSX == APP_JSX
    version = web_record.read_data_version()
    assert f'const DATA_VERSION = "{version}";' in APP_JSX.read_text()
    assert (
        web_record.read_data_version('const DATA_VERSION = "x-1";\n') == "x-1"
    )
    for bad in ("", 'const DATA_VERSION = "a";\nconst DATA_VERSION = "b";'):
        with pytest.raises(ValueError, match="one DATA_VERSION"):
            web_record.read_data_version(bad)


@pytest.mark.parametrize("version", ["2026-12-09-v3#rerun", "v4?x=1"])
def test_data_version_must_be_a_url_safe_token(web_record, version):
    with pytest.raises(ValueError, match="URL-safe"):
        web_record.read_data_version(f'const DATA_VERSION = "{version}";\n')
    old = {"data_version": "v1", "sha256": {"reference.json": "a" * 64}}
    new = {"data_version": version, "sha256": {"reference.json": "b" * 64}}
    with pytest.raises(ValueError, match="URL-safe"):
        web_record.require_data_version_bump(new, old)
    with pytest.raises(ValueError, match="URL-safe"):
        web_record.require_data_version_bump(new, None)


def test_the_data_version_bump_rule(web_record):
    """D12: new web data under an unchanged DATA_VERSION stops the run."""
    old = {
        "data_version": "v1",
        "sha256": {"units_2024.json.gz": "a" * 64, "reference.json": "b" * 64},
    }
    same = {"data_version": "v1", "sha256": dict(old["sha256"])}
    web_record.require_data_version_bump(same, old)
    changed = {
        "data_version": "v1",
        "sha256": {**old["sha256"], "units_2024.json.gz": "c" * 64},
    }
    with pytest.raises(SystemExit, match="Bump DATA_VERSION") as err:
        web_record.require_data_version_bump(changed, old)
    assert "units_2024.json.gz" in str(err.value)
    web_record.require_data_version_bump(
        {**changed, "data_version": "v2"}, old
    )
    # A file the committed tree does not hold counts as changed.
    added = {"data_version": "v1", "sha256": {**old["sha256"], "x": "d"}}
    with pytest.raises(SystemExit, match="Bump DATA_VERSION"):
        web_record.require_data_version_bump(added, old)
    # Nothing committed: nothing to compare.
    web_record.require_data_version_bump(changed, None)
    # A DATA_VERSION other than the committed one must be one App.jsx
    # never held on any local ref, whether or not the files changed.
    held = {"v1": ["c1"], "v2": ["c2a", "c2b"]}
    for new in (
        {**changed, "data_version": "v2"},
        {**same, "data_version": "v2"},
    ):
        with pytest.raises(SystemExit, match="already held it") as err:
            web_record.require_data_version_bump(new, old, held)
        assert "['c2a', 'c2b']" in str(err.value)
    web_record.require_data_version_bump(
        {**changed, "data_version": "v3"}, old, held
    )
    # The committed DATA_VERSION is in the history too; it needs unchanged
    # files, not a new string.
    web_record.require_data_version_bump(same, old, held)
    with pytest.raises(SystemExit, match="Bump DATA_VERSION"):
        web_record.require_data_version_bump(changed, old, held)
    with pytest.raises(SystemExit, match="already held it"):
        web_record.require_data_version_bump(changed, None, held)


def test_committed_web_data_reads_the_record_or_the_legacy_tree(web_record):
    """D12: the committed side of the bump rule is the committed
    summary.json's record; for the legacy summary.json, which has none,
    the committed files' SHA-256 and the committed App.jsx's
    DATA_VERSION (they shipped in one commit)."""
    names = ["units_2024.json.gz", "reference.json"]
    app = b'const X = 1;\nconst DATA_VERSION = "2026-12-09-v3";\n'
    tree = {
        "web/src/App.jsx": app,
        "web/public/data/summary.json": json.dumps({"presets": {}}).encode(),
        # Not gzip: an unreadable bundle's raw bytes are hashed, so it
        # counts as changed.
        "web/public/data/units_2024.json.gz": b"old units",
        "web/public/data/reference.json": b"old reference",
    }
    legacy = web_record.committed_web_data(names, tree.get)
    assert legacy == {
        "data_version": "2026-12-09-v3",
        "sha256": {
            "units_2024.json.gz": hashlib.sha256(b"old units").hexdigest(),
            "reference.json": hashlib.sha256(b"old reference").hexdigest(),
            "summary.json": hashlib.sha256(b'{"presets":{}}').hexdigest(),
        },
    }
    new = {
        "data_version": "2026-12-09-v3",
        "sha256": {
            "units_2024.json.gz": hashlib.sha256(b"new units").hexdigest(),
            "reference.json": legacy["sha256"]["reference.json"],
            "summary.json": legacy["sha256"]["summary.json"],
        },
    }
    with pytest.raises(SystemExit, match="Bump DATA_VERSION"):
        web_record.require_data_version_bump(new, legacy)
    web_record.require_data_version_bump({**new, "data_version": "v4"}, legacy)
    # Once the committed summary.json has the record, that record rules.
    record = {"data_version": "v4", "sha256": dict(new["sha256"])}
    tree["web/public/data/summary.json"] = json.dumps(
        {web_record.WEB_DATA_KEY: record}
    ).encode()
    assert web_record.committed_web_data(names, tree.get) == record
    web_record.require_data_version_bump({**new, "data_version": "v4"}, record)
    assert web_record.committed_web_data(names, {}.get) is None


def test_a_data_version_another_branch_released_stops_the_run(web_record):
    """D12: the version history covers every local ref. This branch's HEAD
    holds 2026-12-09-v3 with the legacy summary; origin/main already
    released 2026-12-09-v4 with other files. Choosing v4 here stops,
    whatever the files; an unused version goes ahead."""
    names = ["units_2024.json.gz", "reference.json"]
    tree = {
        "web/src/App.jsx": b'const DATA_VERSION = "2026-12-09-v3";\n',
        "web/public/data/summary.json": b"{}",
        "web/public/data/units_2024.json.gz": gzip.compress(b"[1]", mtime=0),
        "web/public/data/reference.json": b"{}",
    }
    committed = web_record.committed_web_data(names, tree.get)
    log = "\n".join(
        [
            "commit 1b0c83c8f3c2d1912c227edb7b452a535e891f1c",
            '-const DATA_VERSION = "2026-12-09-v3";',
            '+const DATA_VERSION = "2026-12-09-v4";',
            "commit e0723fd0335dd1e6cf4dec09d80d52c017f549d9",
            '-const DATA_VERSION = "2026-12-08-v4";',
            '+const DATA_VERSION = "2026-12-09-v3";',
        ]
    )
    history = web_record.data_versions_in_log(log)
    new = {
        "data_version": "2026-12-09-v4",
        "sha256": {"units_2024.json.gz": "e" * 64, "reference.json": "f" * 64},
    }
    with pytest.raises(SystemExit, match="1b0c83c8f3c2"):
        web_record.require_new_data_version(
            "2026-12-09-v4", committed, history
        )
    with pytest.raises(SystemExit, match="1b0c83c8f3c2"):
        web_record.require_data_version_bump(new, committed, history)
    # A reverted release: the string stays in the history, so a retry
    # cannot reuse it either.
    with pytest.raises(SystemExit, match="e0723fd0335d"):
        web_record.require_new_data_version(
            "2026-12-08-v4", committed, history
        )
    web_record.require_new_data_version("2026-12-10-v1", committed, history)
    web_record.require_data_version_bump(
        {**new, "data_version": "2026-12-10-v1"}, committed, history
    )


def test_data_versions_in_log_reads_every_held_version(web_record):
    """Added and removed DATA_VERSION lines, indented or not, each with
    the commits whose diff shows them; other lines are ignored."""
    log = "\n".join(
        [
            "commit " + "1" * 40,
            "diff --git a/web/src/App.jsx b/web/src/App.jsx",
            "--- a/web/src/App.jsx",
            "+++ b/web/src/App.jsx",
            "@@ -29 +29 @@",
            '-const DATA_VERSION = "a";',
            '+const DATA_VERSION = "b";',
            "+    fetch(`data/summary.json?v=${DATA_VERSION}`);",
            "commit " + "2" * 40,
            '-    const DATA_VERSION = "old-1";',
            '+const DATA_VERSION = "a";',
            "commit " + "3" * 40,
            '+const DATA_VERSION = "b";',
            ' const DATA_VERSION = "context-only";',
        ]
    )
    assert web_record.data_versions_in_log(log) == {
        "a": ["1" * 12, "2" * 12],
        "b": ["1" * 12, "3" * 12],
        "old-1": ["2" * 12],
    }
    assert web_record.data_versions_in_log("") == {}


def test_git_data_version_history_reads_local_refs(web_record, monkeypatch):
    """The history comes from git log over every local branch,
    remote-tracking branch and tag, and stops when it would be
    incomplete or unreadable. Only read-only git commands run."""
    import subprocess

    calls = []

    def fake(shallow=b"false\n", log=b"", code=0):
        def run_git(*args):
            calls.append(args)
            if args[0] == "rev-parse":
                return subprocess.CompletedProcess(args, 0, shallow, b"")
            return subprocess.CompletedProcess(args, code, log, b"")

        return run_git

    log = b"commit " + b"9" * 40 + b'\n+const DATA_VERSION = "v9";\n'
    monkeypatch.setattr(web_record, "run_git", fake(log=log))
    assert web_record.git_data_version_history() == {"v9": ["9" * 12]}
    args = calls[-1]
    assert args[0] == "log"
    for flag in ("--branches", "--remotes", "--tags", "HEAD", "-m", "-p"):
        assert flag in args, flag
    assert args[-2:] == ("--", "web/src/App.jsx")
    monkeypatch.setattr(web_record, "run_git", fake(shallow=b"true\n"))
    with pytest.raises(SystemExit, match="shallow"):
        web_record.git_data_version_history()
    monkeypatch.setattr(web_record, "run_git", fake(code=128))
    with pytest.raises(SystemExit, match="cannot read the DATA_VERSION"):
        web_record.git_data_version_history()


def test_git_data_version_history_holds_the_committed_version(web_record):
    """On a full checkout, the real history holds HEAD's DATA_VERSION.
    Skip local shallow clones."""
    done = web_record.run_git("rev-parse", "--is-shallow-repository")
    if done.returncode or done.stdout.strip() != b"false":
        pytest.skip("shallow or no git checkout")
    app = web_record.git_head_bytes("web/src/App.jsx")
    history = web_record.git_data_version_history()
    assert web_record.read_data_version(app.decode("utf-8")) in history


def test_build_artifacts_checks_a_new_data_version_before_computing(
    art, tmp_path, monkeypatch
):
    """A used DATA_VERSION stops a published run before any year is
    computed; an unused one goes on to the compute."""

    def computing(year):
        raise AssertionError("computed")

    monkeypatch.setattr(art, "load_asec_microdata", computing)
    tree = {"web/src/App.jsx": b'const DATA_VERSION = "v3";\n'}

    def build(version, history, check=True):
        art.build_artifacts(
            {},
            {},
            {},
            tmp_path,
            web_data_dir=tmp_path / "web",
            receipt_out=tmp_path / "receipt.json",
            check_data_version=check,
            data_version=version,
            read_committed=tree.get,
            read_history=lambda: history,
        )

    with pytest.raises(SystemExit, match="already held it"):
        build("v4", {"v4": ["abc"]})
    for version, history, check in (
        ("v5", {"v4": ["abc"]}, True),
        ("v3", {"v3": ["def"]}, True),
        ("v4", {"v4": ["abc"]}, False),
    ):
        with pytest.raises(AssertionError, match="computed"):
            build(version, history, check)
    assert not (tmp_path / "web").exists()


def test_committed_legacy_bundles_compare_by_bytes(
    web_record, tmp_path, monkeypatch
):
    """Even a byte-identical JSON payload with a new gzip header needs
    a version bump because the legacy pin covers the exact shipped bytes."""
    import povcalc.export as export

    raw = json.dumps({"n_cohabiting_units": 3}, separators=(",", ":"))
    out = io.BytesIO()
    with gzip.GzipFile(
        filename="units_2024.json",
        mode="wb",
        fileobj=out,
        compresslevel=6,
        mtime=1_700_000_000,
    ) as gz:
        gz.write(raw.encode())
    legacy_bytes = out.getvalue()
    assert legacy_bytes[3] & 0x08
    names = ["units_2024.json.gz"]
    tree = {
        "web/src/App.jsx": b'const DATA_VERSION = "v3";\n',
        "web/public/data/summary.json": b"{}",
        "web/public/data/units_2024.json.gz": legacy_bytes,
    }
    committed = web_record.committed_web_data(names, tree.get)
    rebuilt = export.web_bundle_bytes(raw.encode())
    assert rebuilt != legacy_bytes
    digest = hashlib.sha256(rebuilt).hexdigest()
    assert committed["sha256"] == {
        "units_2024.json.gz": hashlib.sha256(legacy_bytes).hexdigest(),
        "summary.json": hashlib.sha256(b"{}").hexdigest(),
    }
    web_record.require_data_version_bump(committed, committed, {"v3": ["c"]})
    new = {"data_version": "v3", "sha256": {"units_2024.json.gz": digest}}
    with pytest.raises(SystemExit, match="Bump DATA_VERSION"):
        web_record.require_data_version_bump(new, committed, {"v3": ["c"]})
    web_record.require_data_version_bump(
        {**new, "data_version": "v4"}, committed, {"v3": ["c"]}
    )
    # What write_web_unit_bundle writes is web_bundle_bytes of its JSON.
    path = tmp_path / "units_2024.json.gz"
    monkeypatch.setattr(
        export, "build_web_unit_bundle", lambda df, overlays=None: {"n": 3}
    )
    export.write_web_unit_bundle(None, path, overlays={})
    assert path.read_bytes() == export.web_bundle_bytes(b'{"n":3}')


def test_web_bundles_are_byte_stable(monkeypatch, tmp_path):
    """The unit bundle gzip holds no file name and mtime 0, so a rebuild
    of the same data gives the same bytes and the bump rule fires only on
    real changes."""
    import povcalc.export as export

    monkeypatch.setattr(
        export, "build_web_unit_bundle", lambda df, overlays=None: {"a": [1]}
    )
    a, b = tmp_path / "units_2024.json.gz", tmp_path / "x" / "other.json.gz"
    export.write_web_unit_bundle(None, a, overlays={})
    export.write_web_unit_bundle(None, b, overlays={})
    assert a.read_bytes() == b.read_bytes()
    header = a.read_bytes()[:10]
    assert header[3] & 0x08 == 0  # no FNAME field
    assert header[4:8] == b"\x00\x00\x00\x00"  # mtime 0
    assert json.loads(gzip.decompress(a.read_bytes())) == {"a": [1]}


# --- the povcalc checkout a run imports (D13) ------------------------------


def test_put_checkout_first_inserts_even_when_the_checkout_is_later(mod):
    repo = Path("/checkout")
    later = ["/other", "/site-packages", "/checkout"]
    assert mod.put_checkout_first(later, repo) == [
        "/checkout",
        "/other",
        "/site-packages",
        "/checkout",
    ]
    first = ["/checkout", "/other"]
    assert mod.put_checkout_first(first, repo) == ["/checkout", "/other"]
    assert mod.put_checkout_first([], repo) == ["/checkout"]


def fake_povcalc(mod, root: Path) -> dict:
    """Stand-in povcalc modules whose files sit under ``root``."""
    import types

    out = {}
    for name in mod.POVCALC_MODULES:
        rel = name.replace(".", "/")
        rel = rel + "/__init__.py" if name == "povcalc" else rel + ".py"
        module = types.ModuleType(name)
        module.__file__ = str(root / rel)
        out[name] = module
    return out


def test_require_povcalc_origin_checks_where_povcalc_came_from(mod, tmp_path):
    """D13: every povcalc module the script imports must resolve under its
    own checkout; the folder is what the binding records."""
    checkout = tmp_path / "checkout"
    modules = fake_povcalc(mod, checkout)
    origin = mod.require_povcalc_origin(modules, checkout)
    assert origin == str((checkout / "povcalc").resolve())
    # Another checkout earlier on sys.path supplied the input mappings.
    other = fake_povcalc(mod, tmp_path / "other")
    mixed = {**modules, "povcalc.pe_inputs": other["povcalc.pe_inputs"]}
    with pytest.raises(SystemExit, match="povcalc.pe_inputs was imported"):
        mod.require_povcalc_origin(mixed, checkout)
    # A path that only starts like the checkout's does not count.
    near = fake_povcalc(mod, tmp_path / "checkout-old")
    with pytest.raises(SystemExit, match="not imported from this checkout"):
        mod.require_povcalc_origin(near, checkout)
    missing = {k: v for k, v in modules.items() if k != "povcalc.engine"}
    with pytest.raises(SystemExit, match="povcalc.engine is not imported"):
        mod.require_povcalc_origin(missing, checkout)
    # This test process imported povcalc from this checkout.
    assert mod.require_povcalc_origin() == ORIGIN


@pytest.mark.parametrize("cmd", ["check", "run", "preflight"])
def test_commands_stop_when_povcalc_is_imported_from_elsewhere(
    mod, monkeypatch, tmp_path, cmd
):
    """D13: check, run and preflight stop on a povcalc from elsewhere
    before the pin check, before importing PolicyEngine and before
    writing anything."""
    stray = fake_povcalc(mod, tmp_path / "other")["povcalc.pe_inputs"]
    monkeypatch.setitem(sys.modules, "povcalc.pe_inputs", stray)

    def must_not_run(*args, **kwargs):
        raise AssertionError("checked pins before the povcalc origin")

    monkeypatch.setattr(mod, "require_pins", must_not_run)
    argv = [cmd, "--year", "2024"]
    if cmd == "run":
        argv += ["--out-dir", str(tmp_path)]
    if cmd == "preflight":
        argv += ["--out", str(tmp_path / "verdict.json")]
    with pytest.raises(SystemExit, match="not imported from this checkout"):
        mod.main(argv)
    assert "policyengine_us" not in sys.modules
    assert not (tmp_path / "staging").exists()
    assert not (tmp_path / "verdict.json").exists()


def test_publish_needs_one_povcalc_origin(mod, cache):
    """D13: runs that imported povcalc from two checkouts of one commit
    never publish together, and the manifest records the one folder."""
    keys, out = cache["keys"], cache["out"]
    stage_and_merge(mod, out, binding(mod, 2024, "tax"), keys)
    stage_and_merge(mod, out, binding(mod, 2024, "transfer"), keys)
    stage_and_merge(
        mod,
        out,
        binding(mod, 2024, "transfer", "full", origin="/elsewhere/povcalc"),
        keys,
    )
    with pytest.raises(ValueError, match="povcalc_origin"):
        publish(mod, cache)
    shutil.rmtree(out)
    stage_2024(mod, out, keys)
    final = publish(mod, cache)
    manifest = json.loads((final / mod.MANIFEST_NAME).read_text())
    assert manifest["povcalc_origin"] == ORIGIN


# --- _align_and_sum_overlay --------------------------------------------------


def test_align_and_sum_overlay_fails_on_a_missing_person():
    df = pd.DataFrame(
        {"PH_SEQ": [1, 1, 2], "P_SEQ": [1, 2, 1], "unit": [10, 10, 20]}
    )
    unit = df["unit"]
    full = pd.DataFrame(
        {
            "PH_SEQ": [2, 1, 1, 3],
            "P_SEQ": [1, 2, 1, 1],
            "snap": [5.0, 1.0, 2.0, 100.0],
            "note": [np.nan] * 4,
        }
    )
    # Extra overlay rows (person 3/1) are allowed; order does not matter.
    out = _align_and_sum_overlay(df, full, unit, ["snap"])
    np.testing.assert_allclose(out["snap"], [3.0, 3.0, 5.0])
    # A NaN outside the requested columns does not matter.
    assert "note" not in out
    with pytest.raises(ValueError, match="no row for 1 of 3 persons"):
        _align_and_sum_overlay(df, full.iloc[1:], unit, ["snap"])
    nan = full.copy()
    nan.loc[1, "snap"] = np.nan
    with pytest.raises(ValueError, match="missing or non-finite"):
        _align_and_sum_overlay(df, nan, unit, ["snap"])
    # The positional path stays for in-memory overlays without keys.
    positional = pd.DataFrame({"snap": [1.0, 2.0, 4.0]})
    out = _align_and_sum_overlay(df, positional, unit, ["snap"])
    np.testing.assert_allclose(out["snap"], [3.0, 3.0, 4.0])


def test_gzip_overlays_are_byte_stable(mod, tmp_path):
    frame = overlay(mod, "tax", cps_keys())
    a, b = tmp_path / "a.csv.gz", tmp_path / "b.csv.gz"
    mod.atomic_csv(frame, a)
    mod.atomic_csv(frame, b)
    assert gzip.decompress(a.read_bytes()) == gzip.decompress(b.read_bytes())
    assert a.read_bytes()[4:8] == b"\x00\x00\x00\x00"
