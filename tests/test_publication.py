"""Offline tests of the PolicyEngine US overlay publication chain (D4).

Stages, merges and publishes small synthetic overlays in temporary folders
and checks what povcalc.engine and scripts/build_all_artifacts.py accept.
Nothing here imports PolicyEngine or reads real CPS ASEC files.
"""

from __future__ import annotations

import datetime
import gzip
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import povcalc.engine as engine
from povcalc.engine import (
    CachedOverlays,
    _align_and_sum_overlay,
    legacy_overlay_label,
    load_cached_overlays,
)
from povcalc.pe_diagnostics import DISCLOSURES
from povcalc.pe_inputs import household_chunk

REPO = Path(__file__).resolve().parent.parent
OVERLAYS = REPO / "scripts" / "build_policyengine_overlays.py"
ARTIFACTS = REPO / "scripts" / "build_all_artifacts.py"
COMMIT = "a" * 40
OTHER_COMMIT = "b" * 40
ZIP_SHA = "c" * 64
LEGACY_BUILD = {"version": "1.822.5", "commit": "cae6fc2", "editable": True}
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


def binding(mod, year=2024, kind="tax", mode="reported", **over):
    commit = {
        "povcalc_commit": over.pop("commit", COMMIT),
        "povcalc_dirty": over.pop("dirty", False),
    }
    versions = {
        "policyengine_us": over.pop("us", mod.PE_US_PIN),
        "policyengine_core": over.pop("core", mod.PE_CORE_PIN),
    }
    return mod.run_binding(year, mode, kind, ZIP_SHA, commit, versions, SHARES)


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


def chunk_diagnostics(part: pd.DataFrame, i: int) -> dict:
    """Stand-in run diagnostics: participation counts that add up."""
    return {
        "chunk": i,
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


@pytest.fixture
def cache(tmp_path, monkeypatch, mod):
    """A cache with legacy flat files, a TAXSIM file and a legacy build."""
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
    build.write_text(json.dumps(LEGACY_BUILD), encoding="utf-8")
    monkeypatch.setenv("POVCALC_OVERLAY_CACHE", str(root))
    monkeypatch.setattr(engine, "PE_BUILD_RECORD", build)
    monkeypatch.delenv("POVCALC_ALLOW_MISSING_OVERLAYS", raising=False)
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


def test_povcalc_commit_refuses_dirty_code_unless_allowed(mod):
    def git(clean):
        def run(*args):
            if args[0] == "rev-parse":
                return COMMIT + "\n"
            assert args[:3] == ("status", "--porcelain", "--")
            assert set(args[3:]) == {"povcalc", "scripts"}
            return "" if clean else " M povcalc/engine.py\n"

        return run

    assert mod.povcalc_commit(git=git(True)) == {
        "povcalc_commit": COMMIT,
        "povcalc_dirty": False,
    }
    with pytest.raises(SystemExit, match="allow-dirty"):
        mod.povcalc_commit(git=git(False))
    assert mod.povcalc_commit(True, git=git(False))["povcalc_dirty"]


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
        "policyengine_us",
        "policyengine_core",
        "soi_shares",
        "school_meals_scope",
    }
    assert a["school_meals_scope"] == mod.TAX_SCHOOL_MEALS_SCOPE
    tr = binding(mod, kind="transfer")
    assert tr["school_meals_scope"] == mod.SCHOOL_MEALS_SCOPE
    others = [
        binding(mod, commit=OTHER_COMMIT),
        binding(mod, dirty=True),
        binding(mod, kind="transfer", mode="full"),
        binding(mod, year=2025),
        binding(mod, us="2.185.0"),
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
    for suffix in (".json", ".csv.gz"):
        shutil.copyfile(
            folder_b / f"{name}{suffix}", folder_a / f"{name}{suffix}"
        )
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
    csv = folder / f"{stem(mod, bind)}.chunk1of2.csv.gz"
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


# --- publish and load --------------------------------------------------------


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
    # The pointer flips in one replace; the build record is written last.
    assert replaced.count("CURRENT") == 1
    assert replaced[-1] == cache["build"].name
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

    # policyengine_us_build.json is written last and names the set.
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
    shutil.rmtree(out)
    stage_2024(mod, out, keys, dirty=True)
    with pytest.raises(ValueError, match="allow-dirty"):
        publish(mod, cache)
    assert not (cache["root"] / "CURRENT").exists()
    final = publish(mod, cache, allow_dirty=True)
    manifest = json.loads((final / mod.MANIFEST_NAME).read_text())
    assert manifest["povcalc_dirty"] is True


def test_a_broken_pointer_fails_instead_of_falling_back(mod, cache):
    (cache["root"] / "CURRENT").write_text("20261209T160000Z-missing\n")
    with pytest.raises(FileNotFoundError, match="missing"):
        load_cached_overlays(2024)
    (cache["root"] / "CURRENT").write_text("../escape\n")
    with pytest.raises(ValueError, match="no valid set id"):
        load_cached_overlays(2024)


# --- legacy fallback ---------------------------------------------------------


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
    assert "policyengine_transfer_full_takeup" not in ov
    assert art.validate_year_overlays(ov, 2024) == []
    record = art.overlay_publication({2024: ov}, LEGACY_BUILD)
    assert record["status"] == "legacy"
    assert record["label"] == pe["label"]
    assert record["transfer_takeup"] == "full take-up"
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


def test_merge_adds_participation_and_publish_carries_it(mod, cache):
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
    tax = binding(mod, 2024, "tax", "reported")
    tax_folder = mod.stage_dir(cache["out"], mod.run_id(tax))
    tax_merged = json.loads(
        (tax_folder / f"{stem(mod, tax)}.json").read_text()
    )
    assert "participation" not in tax_merged
    final = publish(mod, cache)
    manifest = json.loads((final / mod.MANIFEST_NAME).read_text())
    assert sorted(manifest["participation"]) == [
        "policyengine_transfer_2024.csv.gz",
        "policyengine_transfer_full_takeup_2024.csv.gz",
    ]
    assert (
        manifest["participation"]["policyengine_transfer_2024.csv.gz"]
        == (merged["participation"])
    )
    assert manifest["disclosures"] == DISCLOSURES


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
        diag=lambda part, i: {"chunk": i},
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


def test_build_all_artifacts_refuses_unlisted_or_mismatched_files(
    mod, art, cache, monkeypatch
):
    stage_2024(mod, cache["out"], cache["keys"])
    final = publish(mod, cache)
    tax = final / "policyengine_tax_2024.csv.gz"

    # A file whose bytes differ from its manifest SHA-256.
    original = tax.read_bytes()
    frame = pd.read_csv(tax)
    frame.loc[0, "eitc"] += 1
    write_gz(frame, tax)
    with pytest.raises(ValueError, match="manifest SHA-256"):
        art.validate_year_overlays(load_cached_overlays(2024), 2024)
    with pytest.raises(ValueError, match="manifest SHA-256"):
        art.validate_year_overlays(
            load_cached_overlays(2024), 2024, allow_missing=True
        )
    tax.write_bytes(original)
    good = load_cached_overlays(2024)
    assert art.validate_year_overlays(good, 2024) == []

    # A file the manifest does not list.
    unlisted = CachedOverlays(dict(good), dict(good.policyengine))
    manifest = json.loads(json.dumps(good.policyengine["manifest"]))
    del manifest["files"]["policyengine_tax_2024.csv.gz"]
    unlisted.policyengine["manifest"] = manifest
    with pytest.raises(ValueError, match="has no manifest entry"):
        art.validate_year_overlays(unlisted, 2024)

    # load never reads an unlisted file, so the year then lacks it.
    path = final / mod.MANIFEST_NAME
    path.write_text(json.dumps({**manifest, "set_id": final.name}))
    ov = load_cached_overlays(2024)
    assert "policyengine_tax" not in ov
    with pytest.raises(ValueError, match="missing"):
        art.validate_year_overlays(ov, 2024)
    # A local run may go ahead without it, labelled unpublished.
    assert art.validate_year_overlays(ov, 2024, allow_missing=True)
    build = json.loads(cache["build"].read_text())
    record = art.overlay_publication({2024: ov}, build, allow_missing=True)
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
    build_artifacts writes bundles to main's temporary folder and moves
    them into web/public/data only after the year loop."""
    text = ARTIFACTS.read_text(encoding="utf-8")
    main = text[text.index("def main()") : text.index("def build_artifacts(")]
    assert main.index("validate_year_overlays") < main.index(
        "build_artifacts("
    )
    assert "overlay_publication(" in main
    body = text[text.index("def build_artifacts(") :]
    assert 'WEB_DATA_DIR / f"units_' not in body.split("trend_18_25")[0]
    assert body.index("shutil.move") < body.index("RECEIPT_OUT.write_text")
    assert "reported receipt (CPS ASEC)" not in text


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
