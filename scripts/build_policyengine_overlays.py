"""Precompute PolicyEngine US tax and transfer overlays on CPS ASEC.

PolicyEngine US's vectorized ``Microsimulation`` runs directly on CPS ASEC
public-use microdata, keeping its ``TAX_ID`` tax units, ``SPM_ID`` SPM units
and ``PH_SEQ`` households. ``povcalc/pe_inputs.py`` maps CPS columns to
PolicyEngine US inputs; this script reads the IRS SOI income splits from the
pinned PolicyEngine US parameter tree, checks every input name against the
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

Each run simulates one year (optionally one household chunk) in its own
process, so peak memory stays bounded; run it under
``~/reviews/uk-hub/tools/run_capped.py --rss-gb <cap>``. Outputs are
written atomically. ``manifest`` runs last: it fails unless every expected
overlay exists, then records checksums, the PolicyEngine US build and the
SOI splits in ``policyengine_overlay_manifest.json`` and
``povcalc/data/policyengine_us_build.json``.

Usage (in a virtual environment holding the pinned policyengine-us):
    python scripts/build_policyengine_overlays.py check --year 2024
    python scripts/build_policyengine_overlays.py run --year 2024 \\
        --part all --out-dir DIR [--chunk 0/16]
    python scripts/build_policyengine_overlays.py run --year 2024 \\
        --part transfer --takeup full --out-dir DIR
    python scripts/build_policyengine_overlays.py merge --year 2024 \\
        --part all --chunks 16 --out-dir DIR
    python scripts/build_policyengine_overlays.py manifest --out-dir DIR
"""

from __future__ import annotations

import argparse
import datetime
import gc
import hashlib
import importlib.metadata
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from povcalc.asec import (  # noqa: E402
    ASEC_RELEASES,
    ensure_asec_zip,
    find_zip_member,
)
from povcalc.engine import (  # noqa: E402
    PE_TAX_OVERLAY_YEARS,
    PE_TRANSFER_OVERLAY_YEARS,
)
from povcalc.pe_inputs import (  # noqa: E402
    HOUSEHOLD_COLS,
    MONTHLY_INPUTS,
    OPTIONAL_PERSON_COLS,
    PERSON_COLS,
    SOI_SPLITS,
    TAKEUP_MODES,
    build_input_arrays,
    household_chunk,
    soi_shares,
)

OVERLAY_CACHE_DIR = Path(
    os.environ.get(
        "POVCALC_OVERLAY_CACHE",
        str(Path.home() / ".cache" / "povcalc" / "overlays"),
    )
)
PE_BUILD_OUT = REPO / "povcalc" / "data" / "policyengine_us_build.json"
MANIFEST_NAME = "policyengine_overlay_manifest.json"
PARTS = ("tax", "transfer", "all")
TAX_COLUMNS = ("fedtax_bc", "eitc", "actc", "other_credits", "sttax", "fica")
TRANSFER_COLUMNS = (
    "ssi",
    "tanf",
    "snap",
    "housing",
    "school_lunch",
    "liheap",
    "wic",
    "broadband",
)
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
    """Keep hand-recorded build fields while the run uses the same build.

    ``policyengine_us_build.json`` also holds fields this script cannot detect
    (base release, upstream commits, PyPI publish record and listing check,
    note). They describe one version and commit, so drop them when either
    changes. Commits match by abbreviation prefix (``same_commit``); two
    PyPI installs of the same version count as the same build.
    """
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return prov
    if old.get("version") != prov.get("version"):
        return prov
    if (old.get("commit") or prov.get("commit")) and not same_commit(
        old.get("commit"), prov.get("commit")
    ):
        return prov
    merged = dict(old)
    merged.update(prov)
    return merged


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


def soi_series(parameters) -> Dict[str, Dict[int, float]]:
    """Each SOI split parameter's values by tax year, from PolicyEngine US."""
    node = parameters.calibration.gov.irs.soi
    out: Dict[str, Dict[int, float]] = {}
    for pair in SOI_SPLITS.values():
        for name in pair:
            param = getattr(node, name)
            out[name] = {
                int(p.instant_str[:4]): float(p.value)
                for p in param.values_list
                if p.value is not None
            }
    return out


def check_input_names(variables: Mapping, names: Iterable[str]) -> None:
    """Fail unless PolicyEngine US defines every input the overlay writes.

    PolicyEngine Core drops unknown dataset variables without a warning, so
    a renamed or removed variable would silently leave an input unset.
    """
    names = list(names)
    unknown = sorted(n for n in names if n not in variables)
    if unknown:
        raise KeyError(f"PolicyEngine US does not define {unknown}")
    wrong_period = sorted(
        n
        for n in names
        if n in MONTHLY_INPUTS
        and str(variables[n].definition_period) != "month"
    )
    if wrong_period:
        raise ValueError(f"Expected monthly variables: {wrong_period}")


def write_h5(arrays: Mapping[str, np.ndarray], year: int, path: Path) -> None:
    """Write inputs in PolicyEngine Core's TIME_PERIOD_ARRAYS layout."""
    import h5py

    with h5py.File(path, "w") as f:
        for name, arr in arrays.items():
            grp = f.create_group(name)
            if name in MONTHLY_INPUTS:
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
) -> Tuple[Optional[pd.DataFrame], Optional[pd.DataFrame], dict]:
    """Run PolicyEngine US on these persons; return overlays and checks."""
    from policyengine_core.data import Dataset
    from policyengine_us import Microsimulation

    class _H5(Dataset):
        data_format = Dataset.TIME_PERIOD_ARRAYS

        def __init__(self, file_path: Path) -> None:
            self.file_path = file_path
            self.time_period = year
            self.name = f"povcalc_cps_{year}"
            self.label = f"CPS ASEC {year}"

        def generate(self) -> None:
            pass

    arrays = build_input_arrays(pp, hh, shares, takeup=takeup)
    tax_df = tr_df = None
    checks: dict = {"persons": len(pp), "takeup": takeup}
    with tempfile.TemporaryDirectory() as tmp:
        h5 = Path(tmp) / f"cps_{year}.h5"
        write_h5(arrays, year, h5)
        sim = Microsimulation(dataset=_H5(h5))
        check_input_names(sim.tax_benefit_system.variables, arrays)
        person_ids = np.asarray(sim.calculate("person_id", year).values)
        if not np.array_equal(person_ids, arrays["person_id"]):
            raise AssertionError("PolicyEngine US reordered persons")
        n = len(pp)
        key = {
            "PH_SEQ": pp["PH_SEQ"].to_numpy(dtype=np.int64),
            "P_SEQ": pp["P_SEQ"].to_numpy(dtype=np.int64),
        }
        if "tax" in kinds:
            tax_df = tax_overlay(sim, pp, year, key, n)
            checks.update(tax_checks(sim, pp, year))
        if "transfer" in kinds:
            tr_df = transfer_overlay(sim, pp, year, key, n)
            checks.update(transfer_checks(pp, tr_df))
        del sim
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
    lunch = spm["free_school_meals"] + spm["reduced_price_school_meals"]
    for col, series in (
        ("snap", spm["snap"]),
        ("tanf", spm["tanf"]),
        ("school_lunch", lunch),
    ):
        df.loc[rows, col] = np.round(series.loc[ids].to_numpy(), 2)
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
    """Weighted program totals and recipient counts for the audit."""
    w = pp["MARSUPWT"].to_numpy(dtype=np.float64) / 100.0
    out: dict = {}
    for col in ("ssi", "tanf", "snap", "school_lunch", "wic"):
        v = tr_df[col].to_numpy(dtype=np.float64)
        out[f"{col}_positive_rows"] = int((v > 0).sum())
        out[f"{col}_weighted_billions"] = float((v * w).sum() / 1e9)
    return out


# --- file handling ----------------------------------------------------------


def overlay_stem(kind: str, year: int, takeup: str = "reported") -> str:
    if kind == "tax":
        return f"policyengine_tax_{year}"
    if takeup == "full":
        return f"policyengine_transfer_full_takeup_{year}"
    return f"policyengine_transfer_{year}"


def atomic_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    df.to_csv(tmp, index=False, compression="gzip")
    os.replace(tmp, path)


def atomic_json(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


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


def run_stem(year: int, part: str, takeup: str, suffix: str = "") -> str:
    return f"run_{year}_{part}_{takeup}{suffix}"


# --- commands ---------------------------------------------------------------


def cmd_check(args) -> None:
    """Check input names on a 1/64 household chunk and print SOI splits."""
    from policyengine_us.system import system

    shares = soi_shares(soi_series(system.parameters), args.year)
    pp, hh = load_asec_tables(args.year)
    mask = household_chunk(pp["PH_SEQ"].to_numpy(), 0, 64)
    arrays = build_input_arrays(pp[mask], hh, shares, takeup="reported")
    check_input_names(system.variables, arrays)
    print(json.dumps({"year": args.year, "soi_shares": shares}, indent=1))
    print(f"{len(arrays)} input names exist in PolicyEngine US")


def cmd_run(args) -> None:
    from policyengine_us.system import system

    year, part, takeup = args.year, args.part, args.takeup
    kinds = kinds_for(part, year, takeup)
    if not kinds:
        raise SystemExit(f"No {part} {takeup} overlay is published for {year}")
    shares = soi_shares(soi_series(system.parameters), year)
    t0 = time.time()
    pp, hh = load_asec_tables(year)
    persons_in_year = len(pp)
    chunk = parse_chunk(args.chunk)
    if chunk:
        pp = pp[household_chunk(pp["PH_SEQ"].to_numpy(), *chunk)]
        pp = pp.reset_index(drop=True)
    tax_df, tr_df, checks = simulate(pp, hh, year, shares, takeup, kinds)
    out = Path(args.out_dir)
    suffix = f".chunk{chunk[0]}of{chunk[1]}" if chunk else ""
    where = out / "parts" if chunk else out
    for kind, df in (("tax", tax_df), ("transfer", tr_df)):
        if df is not None:
            stem = overlay_stem(kind, year, takeup)
            atomic_csv(df, where / f"{stem}{suffix}.csv.gz")
    atomic_json(
        {
            **checks,
            "year": year,
            "part": part,
            "kinds": kinds,
            "chunk": list(chunk) if chunk else None,
            "persons_in_year": persons_in_year,
            "soi_shares": shares,
            "seconds": round(time.time() - t0, 1),
        },
        out / "diagnostics" / f"{run_stem(year, part, takeup, suffix)}.json",
    )
    print(f"RY{year} {part} {takeup}{suffix}: {len(pp):,} persons")


def cmd_merge(args) -> None:
    """Concatenate household chunks in order, after checking all exist."""
    out, k = Path(args.out_dir), args.chunks
    for kind in kinds_for(args.part, args.year, args.takeup):
        stem = overlay_stem(kind, args.year, args.takeup)
        frames, persons_in_year = [], None
        for i in range(k):
            suffix = f".chunk{i}of{k}"
            diag = (
                out
                / "diagnostics"
                / (
                    run_stem(args.year, args.part, args.takeup, suffix)
                    + ".json"
                )
            )
            persons_in_year = json.loads(diag.read_text())["persons_in_year"]
            frames.append(
                pd.read_csv(out / "parts" / f"{stem}{suffix}.csv.gz")
            )
        merged = pd.concat(frames, ignore_index=True)
        if len(merged) != persons_in_year:
            raise AssertionError(
                f"{stem}: {len(merged)} rows, expected {persons_in_year}"
            )
        if merged.duplicated(["PH_SEQ", "P_SEQ"]).any():
            raise AssertionError(f"{stem}: duplicate persons across chunks")
        atomic_csv(merged, out / f"{stem}.csv.gz")
        print(f"merged {k} chunks into {stem}.csv.gz ({len(merged):,} rows)")


def expected_overlays(years: Iterable[int]) -> List[str]:
    names = []
    for y in years:
        if y in PE_TAX_OVERLAY_YEARS:
            names.append(overlay_stem("tax", y))
        if y in PE_TRANSFER_OVERLAY_YEARS:
            names.append(overlay_stem("transfer", y, "reported"))
            names.append(overlay_stem("transfer", y, "full"))
    return [f"{n}.csv.gz" for n in names]


def cmd_manifest(args) -> None:
    """Record checksums and provenance once every overlay exists."""
    out = Path(args.out_dir)
    years = args.years or sorted(
        set(PE_TAX_OVERLAY_YEARS) | set(PE_TRANSFER_OVERLAY_YEARS)
    )
    names = expected_overlays(years)
    missing = [n for n in names if not (out / n).exists()]
    if missing:
        raise SystemExit(f"Missing overlays in {out}: {missing}")
    files = {
        n: {
            "sha256": sha256(out / n),
            "rows": len(pd.read_csv(out / n, usecols=["PH_SEQ"])),
        }
        for n in names
    }
    diagnostics = {
        p.name: json.loads(p.read_text())
        for p in sorted((out / "diagnostics").glob("*.json"))
    }
    prov = policyengine_us_provenance()
    atomic_json(
        {
            "policyengine_us": prov,
            "years": years,
            "files": files,
            "diagnostics": diagnostics,
            "recorded_at": datetime.datetime.now(
                datetime.timezone.utc
            ).isoformat(timespec="seconds"),
        },
        out / MANIFEST_NAME,
    )
    atomic_json(merge_recorded_build(prov), PE_BUILD_OUT)
    print(f"wrote {out / MANIFEST_NAME} and {PE_BUILD_OUT}")


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--year", type=int, required=True)
    for name in ("run", "merge"):
        r = sub.add_parser(name)
        r.add_argument("--year", type=int, required=True)
        r.add_argument("--part", choices=PARTS, default="all")
        r.add_argument("--takeup", choices=TAKEUP_MODES, default="reported")
        r.add_argument("--out-dir", default=str(OVERLAY_CACHE_DIR))
        if name == "run":
            r.add_argument("--chunk", help="household chunk i/K")
        else:
            r.add_argument("--chunks", type=int, required=True)
    m = sub.add_parser("manifest")
    m.add_argument("--out-dir", default=str(OVERLAY_CACHE_DIR))
    m.add_argument("--years", type=int, nargs="*")
    args = ap.parse_args(argv)
    {
        "check": cmd_check,
        "run": cmd_run,
        "merge": cmd_merge,
        "manifest": cmd_manifest,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
