"""Build the UK receipt, summary and browser reference tables.

Loads the UK unit bundles for every bundle year, checks the tier-1
identities of each, evaluates every preset, the decompositions and the
inflation index sweeps, compares the headline cells with the published
HBAI figures (tier 2), and writes:

- ``--synthetic``: runs on the committed synthetic bundles
  (``web/public/data/uk/units_uk_synthetic_YYYY.json.gz``) and writes the
  committed outputs ``povcalc/uk/data/receipt_uk.json``,
  ``web/public/data/uk/summary.json`` and ``web/public/data/uk/reference.json``,
  each marked ``synthetic: true``.
- default (real data): runs on the Microcosm UK bundles in
  ``~/.cache/povcalc/uk/`` and writes the receipt, summary and reference
  there only. Real-data aggregates are not committed until a person clears
  them for publication (design Amendment A2.1).
- ``--local-demo`` (real data): also writes the summary and reference, with
  the local bundles listed under ``published_bundles``, to the gitignored
  ``web/public/data/uk/local/`` (Amendment A1.5).

Usage:
    python scripts/uk/build_uk_artifacts.py --synthetic
    python scripts/uk/build_uk_artifacts.py [--local-demo]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Iterable, Optional

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

WEB_UK = REPO / "web" / "public" / "data" / "uk"
LOCAL_DEMO = WEB_UK / "local"
RECEIPT_COMMITTED = REPO / "povcalc" / "uk" / "data" / "receipt_uk.json"
BUILD_RECORD = REPO / "povcalc" / "uk" / "data" / "policyengine_uk_build.json"
CACHE = Path.home() / ".cache" / "povcalc" / "uk"
LOCAL_BUILD_RECORD_NAME = "policyengine_uk_build.local.json"


class PublicationGuardError(RuntimeError):
    """A real-data output would land in a committed location."""


def output_paths(
    *, synthetic: bool, local_demo: bool = False, cache: Path = CACHE
) -> dict:
    """Where each output goes. Real data never reaches a committed path."""
    if synthetic:
        if local_demo:
            raise ValueError("--local-demo is for real data only.")
        return {
            "receipt": [RECEIPT_COMMITTED],
            "summary": [WEB_UK / "summary.json"],
            "reference": [WEB_UK / "reference.json"],
        }
    out = {
        "receipt": [cache / "receipt_uk.json"],
        "summary": [cache / "summary.json"],
        "reference": [cache / "reference.json"],
    }
    if local_demo:
        out["summary"].append(LOCAL_DEMO / "summary.json")
        out["reference"].append(LOCAL_DEMO / "reference.json")
    return out


def _is_committed(path: Path) -> bool:
    """Whether ``path`` could be committed: anywhere in the repository but
    the gitignored demo folder, however the path is spelled."""
    from povcalc.uk.bundle import path_is_inside

    return path_is_inside(path, REPO) and not path_is_inside(path, LOCAL_DEMO)


def check_publication(payload: dict, path: Path) -> None:
    """Refuse to write a non-synthetic payload to a committed path."""
    if _is_committed(path) and payload.get("synthetic") is not True:
        raise PublicationGuardError(
            f"Refusing to write real-data output to committed path {path}; "
            "real-data aggregates stay in ~/.cache/povcalc/uk/ or "
            "web/public/data/uk/local/ until cleared for publication."
        )


def committed_files_problems(root: Path = WEB_UK) -> list[str]:
    """Files under ``root`` (outside local/) whose ``synthetic`` flag is not
    true, for JSON files that carry the flag."""
    import gzip

    problems = []
    if not root.is_dir():
        return problems
    for path in sorted(root.rglob("*")):
        if not path.is_file() or LOCAL_DEMO in path.parents:
            continue
        if not (path.suffix == ".json" or path.name.endswith(".json.gz")):
            continue
        raw = path.read_bytes()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            problems.append(f"{path}: not JSON")
            continue
        if isinstance(data, dict):
            # A unit bundle must say it is synthetic; so must any file that
            # carries the flag.
            unit_table = "household" in data or "benefit_unit" in data
            if unit_table or "synthetic" in data:
                if data.get("synthetic") is not True:
                    problems.append(f"{path}: synthetic is not true")
    return problems


def write_json(payload: dict, path: Path, *, compact: bool) -> int:
    check_publication(payload, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        text = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    else:
        text = json.dumps(payload, indent=1, allow_nan=False) + "\n"
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def _sha256(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def bundle_path(year: int, *, synthetic: bool, cache: Path = CACHE) -> Path:
    from povcalc.uk.bundle import bundle_filename

    if synthetic:
        return WEB_UK / bundle_filename(year, synthetic=True)
    return cache / bundle_filename(year)


def load_bundles(
    years: Iterable[int], *, synthetic: bool, cache: Path = CACHE
) -> dict:
    """Load and validate every year's bundle; fail clearly if one is absent."""
    from povcalc.uk.bundle import load_uk_bundle

    missing = [
        bundle_path(y, synthetic=synthetic, cache=cache)
        for y in years
        if not bundle_path(y, synthetic=synthetic, cache=cache).is_file()
    ]
    if missing:
        hint = (
            "Run scripts/uk/make_uk_fixture.py first."
            if synthetic
            else "Build them with scripts/uk/build_uk_bundles.py, or pass "
            "--synthetic to build the committed synthetic outputs."
        )
        raise SystemExit(
            "Missing UK bundles:\n  "
            + "\n  ".join(str(p) for p in missing)
            + f"\n{hint}"
        )
    if not synthetic:
        check_build_record(years, cache)
    bundles = {}
    for y in years:
        path = bundle_path(y, synthetic=synthetic, cache=cache)
        b = load_uk_bundle(y, bundle_path=path)
        if bool(b.get("synthetic")) != synthetic:
            raise SystemExit(
                f"{path} has synthetic={b.get('synthetic')}, expected "
                f"{synthetic}."
            )
        bundles[y] = b
    return bundles


def check_build_record(years: Iterable[int], cache: Path) -> None:
    """Refuse real bundles their own build record does not vouch for.

    The record must say every tier-1 check passed, and hold the sha256 of
    each file, so a bundle from an earlier or failed build is not used.
    """
    from scripts.uk.build_uk_bundles import committed_record

    path = cache / LOCAL_BUILD_RECORD_NAME
    rebuild = "Rebuild with scripts/uk/build_uk_bundles.py."
    if not path.is_file():
        raise SystemExit(f"No build record at {path}. {rebuild}")
    record = json.loads(path.read_text(encoding="utf-8"))
    tier1 = committed_record(record).get("tier1_audit") or {}
    if tier1.get("passed") is not True:
        raise SystemExit(f"{path}: tier 1 did not pass. {rebuild}")
    hashes = record.get("bundles") or {}
    for y in years:
        file = bundle_path(y, synthetic=False, cache=cache)
        if hashes.get(file.name) != _sha256(file):
            raise SystemExit(
                f"{file} is not the file its build record describes. {rebuild}"
            )


def resolve_reference(bundles: dict) -> tuple[dict, str]:
    """The packaged reference, else (synthetic data only) the fixture ref."""
    try:
        from povcalc.uk.reference import load_uk_reference

        return load_uk_reference(), "povcalc/uk/data (load_uk_reference)"
    except (ImportError, FileNotFoundError, KeyError) as exc:
        first = bundles[min(bundles)]
        if first.get("synthetic") and "fixture_ref" in first:
            return first["fixture_ref"], (
                f"bundle fixture_ref (packaged reference unavailable: {exc})"
            )
        raise


def audit_bundles(bundles: dict, ref: Optional[dict]) -> dict:
    """Tier-1 audit of every bundle; any failure aborts the build."""
    from povcalc.uk.bundle import verify_uk_bundle_identities

    audits = {}
    for y, b in bundles.items():
        audit = verify_uk_bundle_identities(b, ref=b.get("fixture_ref") or ref)
        record = audit.to_dict()
        if not audit.ok:
            raise AssertionError(
                f"UK bundle {y} failed the tier-1 audit: {record['problems']}"
            )
        audits[str(y)] = record
    return audits


def gate_for_summary(build_record: Optional[dict], synthetic: bool):
    """The step 0 compatibility gate of the Microcosm UK build, summarised
    for the Verification tab, or None without a build record."""
    from povcalc.uk.export import summarise_compatibility_gate

    if not build_record or "compatibility_gate" not in build_record:
        return None
    gate = summarise_compatibility_gate(build_record["compatibility_gate"])
    dataset = build_record.get("dataset") or {}
    tier1 = (build_record.get("tier1_audit") or {}).get("passed")
    out = {
        "applies_to": "Microcosm UK unit bundles (real data)",
        "note": (
            "The synthetic demonstration bundles did not pass through this "
            "gate; it is the record of the Microcosm UK build."
            if synthetic
            else None
        ),
        "policyengine": build_record.get("policyengine"),
        "policyengine_uk": build_record.get("policyengine_uk"),
        "policyengine_core": build_record.get("policyengine_core"),
        "dataset_release": dataset.get("release"),
        "dataset_build": dataset.get("build"),
        "dataset_sha256_verified": dataset.get("sha256_verified"),
        "built_on": build_record.get("built_on"),
        "tier1_audit_passed": tier1,
        **(gate or {}),
    }
    for key in ("built_on", "tier1_audit_passed"):
        if out[key] is None:
            del out[key]
    return out


def load_build_record(*, synthetic: bool, cache: Path = CACHE):
    """The Microcosm UK build record a build embeds.

    Committed outputs (``--synthetic``) embed the committed record, which
    holds provenance and pass/fail only. Real-data outputs, which go to the
    cache and the gitignored local folder only, embed the full local record
    with the gate and audit detail, falling back to the committed one.
    """
    paths = [BUILD_RECORD]
    if not synthetic:
        paths.insert(0, cache / LOCAL_BUILD_RECORD_NAME)
    for path in paths:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    return None


def load_explanations(path: Optional[Path]) -> dict:
    if path is None:
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--synthetic",
        action="store_true",
        help="Run on the committed synthetic bundles and write the "
        "committed outputs.",
    )
    parser.add_argument(
        "--local-demo",
        action="store_true",
        help="Also write real-data summary/reference to "
        "web/public/data/uk/local/ (gitignored).",
    )
    parser.add_argument("--cache-dir", type=Path, default=CACHE)
    parser.add_argument(
        "--explanations",
        type=Path,
        default=None,
        help="JSON mapping benchmark cell ids to written explanations.",
    )
    args = parser.parse_args(argv)

    from povcalc.uk.export import (
        build_uk_benchmark_comparison,
        build_uk_summary,
        build_uk_web_reference,
    )
    from povcalc.uk.spec import UK_BUNDLE_YEARS

    synthetic = bool(args.synthetic)
    paths = output_paths(
        synthetic=synthetic, local_demo=args.local_demo, cache=args.cache_dir
    )
    bundles = load_bundles(
        UK_BUNDLE_YEARS, synthetic=synthetic, cache=args.cache_dir
    )
    ref, ref_source = resolve_reference(bundles)
    audits = audit_bundles(bundles, ref)

    summary = build_uk_summary(bundles, ref=ref, synthetic=synthetic)
    summary["reference_source"] = ref_source
    summary["tier1_audits"] = audits

    benchmarks = build_uk_benchmark_comparison(
        summary, ref=ref, explanations=load_explanations(args.explanations)
    )
    build_record = load_build_record(synthetic=synthetic, cache=args.cache_dir)
    summary["compatibility_gate"] = gate_for_summary(build_record, synthetic)
    receipt = {
        **summary,
        "benchmark_comparison": benchmarks,
        "policyengine_uk_build": build_record,
        "bundle_files": {
            str(y): {
                "file": bundle_path(
                    y, synthetic=synthetic, cache=args.cache_dir
                ).name,
                "sha256": _sha256(
                    bundle_path(y, synthetic=synthetic, cache=args.cache_dir)
                ),
            }
            for y in bundles
        },
    }
    # Every summary carries the tier-2 table: a real-data summary is only
    # ever written to ~/.cache/povcalc/uk/ and the gitignored local demo
    # folder (output_paths, check_publication), where A2.1 lets the
    # comparison be seen; it is not committed until cleared.
    summary["benchmark_comparison"] = benchmarks

    published = []
    if args.local_demo:
        from povcalc.uk.bundle import bundle_filename

        for y in sorted(bundles):
            local = LOCAL_DEMO / bundle_filename(y)
            if local.is_file():
                published.append(
                    {
                        "year": y,
                        "kind": "local",
                        "file": local.name,
                        "sha256": _sha256(local),
                    }
                )
    reference = build_uk_web_reference(ref=ref, synthetic=synthetic)
    local_reference = build_uk_web_reference(
        ref=ref, synthetic=synthetic, published_bundles=published
    )

    sizes = {}
    for path in paths["receipt"]:
        sizes[str(path)] = write_json(receipt, path, compact=False)
    for path in paths["summary"]:
        sizes[str(path)] = write_json(summary, path, compact=True)
    for path in paths["reference"]:
        payload = local_reference if LOCAL_DEMO in path.parents else reference
        sizes[str(path)] = write_json(payload, path, compact=True)

    problems = committed_files_problems()
    if problems:
        raise PublicationGuardError("\n".join(problems))

    flagged = [c for c in benchmarks.get("cells", []) if c.get("flagged")]
    unexplained = [c for c in flagged if not c.get("explanation")]
    for path, size in sizes.items():
        print(f"wrote {path} ({size / 1e3:.1f} kB)")
    print(
        f"{'Synthetic' if synthetic else 'Microcosm UK'} build: "
        f"{len(bundles)} years, tier-1 audits OK, "
        f"{len(benchmarks.get('cells', []))} benchmark cells, "
        f"{len(flagged)} flagged, {len(unexplained)} without explanation."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
