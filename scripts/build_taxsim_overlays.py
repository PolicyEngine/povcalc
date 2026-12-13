"""Build TAXSIM 35 overlays from CPS ASEC person and household files.

Read the cached CPS zips for income years 2018-2025 or the selected
``--years``. Write ``taxsim_<year>.csv.gz`` and ``taxsim_build.json`` to
``--out DIR``. Each overlay has one row per (PH_SEQ, P_SEQ). The primary
filer carries the taxes and credits for the whole TAX_ID.

Requires PolicyEngine/taxsim at 9465d26 or later, built with its
``tools/build.sh``. Set POVCALC_TAXSIM_BIN to the checkout's build/taxsim.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import tempfile
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import pandas as pd

from povcalc.asec import (
    ASEC_RELEASES,
    _sha256_file,
    ensure_asec_zip,
    find_zip_member,
)

# Exact inverse of NBER TAXSIM SOI state codes (1=AL..51=WY)
FIPS_TO_SOI: Dict[int, int] = {
    1: 1,
    2: 2,
    4: 3,
    5: 4,
    6: 5,
    8: 6,
    9: 7,
    10: 8,
    11: 9,
    12: 10,
    13: 11,
    15: 12,
    16: 13,
    17: 14,
    18: 15,
    19: 16,
    20: 17,
    21: 18,
    22: 19,
    23: 20,
    24: 21,
    25: 22,
    26: 23,
    27: 24,
    28: 25,
    29: 26,
    30: 27,
    31: 28,
    32: 29,
    33: 30,
    34: 31,
    35: 32,
    36: 33,
    37: 34,
    38: 35,
    39: 36,
    40: 37,
    41: 38,
    42: 39,
    44: 40,
    45: 41,
    46: 42,
    47: 43,
    48: 44,
    49: 45,
    50: 46,
    51: 47,
    53: 48,
    54: 49,
    55: 50,
    56: 51,
}

TAXSIM_YEARS: Tuple[int, ...] = (
    2018,
    2019,
    2020,
    2021,
    2022,
    2023,
    2024,
    2025,
)

DEFAULT_TAXSIM_BIN = Path(
    os.environ.get(
        "POVCALC_TAXSIM_BIN",
        str(
            Path.home()
            / ".cache"
            / "povcalc"
            / "taxsim-src"
            / "build"
            / "taxsim"
        ),
    )
)

# TAXSIM reads the ages of up to ten dependents. Send a larger family's
# ten youngest.
TAXSIM_MAX_AGES = 10

TAXSIM_PERSON_COLS = (
    "PH_SEQ",
    "P_SEQ",
    "TAX_ID",
    "FILESTAT",
    "DEP_STAT",
    "A_AGE",
    "A_HSCOL",
    "A_FTPT",
    "WSAL_VAL",
    "SEMP_VAL",
    "FRSE_VAL",
    "TRDINT_VAL",
    "DIV_VAL",
    "RNT_VAL",
    "PNSN_VAL",
    "ANN_VAL",
    "DBTN_VAL",
    "SS_VAL",
    "UC_VAL",
    "OI_VAL",
    "FIN_VAL",
    "ED_VAL",
    "SRVS_VAL",
    "VET_VAL",
    "WC_VAL",
    "DSAB_VAL",
    "DIS_SC1",
    "DIS_SC2",
    "DIS_VAL1",
    "DIS_VAL2",
    "SPM_ID",
    "SPM_CHILDCAREXPNS",
)


def _load_tax_inputs(reference_year: int) -> pd.DataFrame:
    path = ensure_asec_zip(reference_year)
    sy = int(ASEC_RELEASES[reference_year]["survey_year"])
    yy = f"{sy % 100:02d}"
    want = set(TAXSIM_PERSON_COLS) | {"CAP_VAL"}
    with zipfile.ZipFile(path) as archive:
        with archive.open(
            find_zip_member(archive, f"pppub{yy}.csv")
        ) as handle:
            pp = pd.read_csv(handle, usecols=lambda c: c in want)
        with archive.open(
            find_zip_member(archive, f"hhpub{yy}.csv")
        ) as handle:
            hh = pd.read_csv(handle, usecols=["H_SEQ", "GESTFIPS"])
    if "CAP_VAL" not in pp.columns:
        pp["CAP_VAL"] = 0
    pp = pp.merge(
        hh.rename(columns={"H_SEQ": "PH_SEQ"}),
        on="PH_SEQ",
        how="left",
        validate="many_to_one",
    )
    return pp


def build_taxsim_inputs(pp: pd.DataFrame, reference_year: int) -> pd.DataFrame:
    """Return one row per TAX_ID, indexed by the primary filer's row position."""
    # Identify primary filer, spouse, and dependents within each TAX_ID
    is_dep = pp["DEP_STAT"].to_numpy() > 0

    # Order within TAX_ID: non-dependents first (by P_SEQ), then dependents (by age asc)
    pp = pp.copy()
    pp["_is_dep"] = is_dep.astype(np.int8)
    pp["_row_idx"] = np.arange(len(pp), dtype=np.int64)
    ordered = pp.sort_values(["TAX_ID", "_is_dep", "P_SEQ"], kind="mergesort")

    # Assign role within each TAX_ID
    rank_in_tax = ordered.groupby("TAX_ID").cumcount().to_numpy()
    nd_flag = ordered["_is_dep"].to_numpy() == 0
    joint_flag = ordered["FILESTAT"].isin([1, 2, 3]).to_numpy()

    is_primary = rank_in_tax == 0
    is_spouse = (rank_in_tax == 1) & nd_flag & joint_flag
    is_dep_row = (~is_primary) & (~is_spouse)

    # Primary filer table (one row per TAX_ID)
    prim = ordered.loc[
        is_primary,
        [
            "_row_idx",
            "TAX_ID",
            "PH_SEQ",
            "P_SEQ",
            "GESTFIPS",
            "FILESTAT",
            "A_AGE",
            "WSAL_VAL",
            "SEMP_VAL",
            "FRSE_VAL",
            "UC_VAL",
            "SPM_ID",
            "SPM_CHILDCAREXPNS",
        ],
    ].set_index("TAX_ID")

    sp = ordered.loc[
        is_spouse,
        [
            "TAX_ID",
            "A_AGE",
            "WSAL_VAL",
            "SEMP_VAL",
            "FRSE_VAL",
            "UC_VAL",
        ],
    ].set_index("TAX_ID")

    # Unit-level unearned & capital income summed across primary + spouse
    filers = ordered.loc[is_primary | is_spouse].copy()
    workers = sum(
        filers[f"DIS_VAL{i}"].clip(lower=0).where(filers[f"DIS_SC{i}"] == 1, 0)
        for i in (1, 2)
    )
    filers["nonprop"] = filers["OI_VAL"].clip(lower=0) + (
        filers["DSAB_VAL"] - workers
    ).clip(lower=0)
    transfers = ["ED_VAL", "FIN_VAL", "SRVS_VAL", "VET_VAL", "WC_VAL"]
    filers["transfers"] = filers[transfers].clip(lower=0).sum(axis=1) + workers
    fgrp = filers.groupby("TAX_ID")
    dividends = fgrp["DIV_VAL"].sum()
    intrec = fgrp["TRDINT_VAL"].sum()
    pensions = (
        fgrp["PNSN_VAL"].sum() + fgrp["ANN_VAL"].sum() + fgrp["DBTN_VAL"].sum()
    )
    gssi = fgrp["SS_VAL"].sum()
    other = fgrp[["RNT_VAL", "nonprop", "transfers"]].sum().reindex(prim.index)
    ltcg = fgrp["CAP_VAL"].sum()

    # Send each dependent's age, so TAXSIM applies each year's credit ages.
    # Its counts by age can't express 2021's higher credit for young children,
    # and from 2024 it gives the child tax credit to everyone in dep18.
    deps = ordered.loc[is_dep_row]
    student = (deps["A_HSCOL"] == 2) & (deps["A_FTPT"] == 1)
    # Full-time students under 24 qualify for the EITC alone, as 18-year-olds
    # do. TAXSIM reads age 0 as no dependent, so infants count as 1.
    age = (
        deps["A_AGE"]
        .mask(student & deps["A_AGE"].between(19, 23), 18)
        .clip(lower=1)
    )
    ages = (
        deps.assign(age=age)
        .sort_values("age", kind="stable")
        .assign(slot=lambda d: d.groupby("TAX_ID").cumcount() + 1)
        .pivot(index="TAX_ID", columns="slot", values="age")
        .reindex(index=prim.index, columns=range(1, TAXSIM_MAX_AGES + 1))
        .fillna(0)
        .astype(np.int64)
    )
    depx = deps.groupby("TAX_ID").size().reindex(prim.index, fill_value=0)
    # CPS reports childcare costs for the SPM unit. Split them among its tax
    # units by their children under 13, so no cost counts twice.
    young = (
        (deps["A_AGE"] < 13)
        .groupby(deps["TAX_ID"])
        .sum()
        .reindex(prim.index, fill_value=0)
    )
    spm_young = young.groupby(prim["SPM_ID"]).transform("sum").clip(lower=1)
    childcare = (
        prim["SPM_CHILDCAREXPNS"].clip(lower=0) * young / spm_young
    ).round()

    n_units = len(prim)
    has_sp = prim.index.isin(sp.index)
    mstat = np.where(has_sp, 2, 1)

    return pd.DataFrame(
        {
            "taxsimid": np.arange(1, n_units + 1, dtype=np.int64),
            "year": np.full(n_units, reference_year, dtype=np.int64),
            "state": prim["GESTFIPS"]
            .map(FIPS_TO_SOI)
            .fillna(0)
            .astype(np.int64)
            .to_numpy(),
            "mstat": mstat,
            "page": np.maximum(prim["A_AGE"].to_numpy(dtype=np.int64), 1),
            "sage": sp["A_AGE"]
            .reindex(prim.index, fill_value=0)
            .to_numpy(dtype=np.int64),
            "depx": depx.to_numpy(dtype=np.int64),
            **{f"age{i}": ages[i].to_numpy() for i in ages},
            "pwages": prim["WSAL_VAL"].to_numpy(dtype=np.int64),
            "swages": sp["WSAL_VAL"]
            .reindex(prim.index, fill_value=0)
            .to_numpy(dtype=np.int64),
            "psemp": (prim["SEMP_VAL"] + prim["FRSE_VAL"]).to_numpy(
                dtype=np.int64
            ),
            "ssemp": (
                sp["SEMP_VAL"].reindex(prim.index, fill_value=0)
                + sp["FRSE_VAL"].reindex(prim.index, fill_value=0)
            ).to_numpy(dtype=np.int64),
            "dividends": np.maximum(
                dividends.reindex(prim.index, fill_value=0).to_numpy(
                    dtype=np.int64
                ),
                0,
            ),
            "intrec": np.maximum(
                intrec.reindex(prim.index, fill_value=0).to_numpy(
                    dtype=np.int64
                ),
                0,
            ),
            "ltcg": ltcg.reindex(prim.index, fill_value=0).to_numpy(
                dtype=np.int64
            ),
            "pensions": np.maximum(
                pensions.reindex(prim.index, fill_value=0).to_numpy(
                    dtype=np.int64
                ),
                0,
            ),
            "gssi": np.maximum(
                gssi.reindex(prim.index, fill_value=0).to_numpy(
                    dtype=np.int64
                ),
                0,
            ),
            "pui": np.maximum(prim["UC_VAL"].to_numpy(dtype=np.int64), 0),
            "sui": np.maximum(
                sp["UC_VAL"]
                .reindex(prim.index, fill_value=0)
                .to_numpy(dtype=np.int64),
                0,
            ),
            "otherprop": other["RNT_VAL"].to_numpy(dtype=np.int64),
            "nonprop": other["nonprop"].to_numpy(dtype=np.int64),
            "transfers": other["transfers"].to_numpy(dtype=np.int64),
            "childcare": childcare.to_numpy(dtype=np.int64),
            "idtl": np.full(n_units, 2, dtype=np.int64),
        },
        index=prim["_row_idx"],
    )


def _run_taxsim(ts_in: pd.DataFrame, taxsim_bin: Path) -> pd.DataFrame:
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = subprocess.run(
            [str(taxsim_bin)],
            input=ts_in.to_csv(index=False).encode("ascii"),
            capture_output=True,
            cwd=tmpdir,
            check=False,
        )
    if proc.returncode != 0:
        raise RuntimeError(
            f"TAXSIM exited {proc.returncode}.\n"
            f"STDOUT tail:\n{proc.stdout.decode('utf-8', 'replace')[-1000:]}\n"
            f"STDERR tail:\n{proc.stderr.decode('utf-8', 'replace')[-1000:]}"
        )
    ts_out = pd.read_csv(io.BytesIO(proc.stdout))
    ts_out.columns = [c.strip() for c in ts_out.columns]
    if ts_out["taxsimid"].tolist() != ts_in["taxsimid"].tolist():
        raise RuntimeError(
            f"TAXSIM returned {len(ts_out)} rows for {len(ts_in)} inputs, or "
            "returned them out of order. "
            f"stderr={proc.stderr.decode('utf-8', 'replace')[:400]}"
        )
    return ts_out


def _check_taxsim(year: int, taxsim_bin: Path) -> None:
    """Check each income field against AGI before processing CPS records."""
    fields = (
        "pwages swages psemp ssemp dividends intrec ltcg pensions gssi "
        "pui sui otherprop nonprop transfers"
    ).split()
    # High joint wages make both Social Security and unemployment taxable.
    base = pd.DataFrame(0, index=fields, columns=fields).assign(
        taxsimid=range(1, len(fields) + 1),
        year=year,
        state=5,
        mstat=2,
        page=40,
        sage=40,
        pwages=200_000,
        idtl=2,
    )
    raised = base.copy()
    for field in fields:
        raised.loc[field, field] += 1_000
    before = _run_taxsim(base, taxsim_bin)["v10"].to_numpy()
    after = _run_taxsim(raised, taxsim_bin)["v10"].to_numpy()
    for field, change in zip(fields, after - before, strict=True):
        valid = change == 0 if field == "transfers" else change > 0
        if not np.isfinite(change) or not valid:
            raise RuntimeError(
                f"TAXSIM {year}: {field} changed AGI by {change}"
            )


def build_taxsim_year(
    reference_year: int, taxsim_bin: Path = DEFAULT_TAXSIM_BIN
) -> pd.DataFrame:
    """Run TAXSIM on CPS tax units and assign the results to primary filers."""
    t0 = time.time()
    pp = _load_tax_inputs(reference_year)
    ts_in = build_taxsim_inputs(pp, reference_year)
    n_units = len(ts_in)
    ts_out = _run_taxsim(ts_in, taxsim_bin)

    fiitax = ts_out["fiitax"].to_numpy(dtype=np.float64)
    siitax = ts_out["siitax"].to_numpy(dtype=np.float64)
    # tfica = taxpayer (employee + SE) FICA; fica in TAXSIM includes employer share
    tfica = ts_out["tfica"].to_numpy(dtype=np.float64)
    eitc = ts_out["v25"].to_numpy(dtype=np.float64)
    actc = (
        ts_out["actc"].to_numpy(dtype=np.float64)
        if "actc" in ts_out.columns
        else ts_out["v23"].to_numpy(dtype=np.float64)
    )
    cares = (
        ts_out["cares"].to_numpy(dtype=np.float64)
        if "cares" in ts_out.columns
        else (
            ts_out["v45"].to_numpy(dtype=np.float64)
            if "v45" in ts_out.columns
            else np.zeros(n_units, dtype=np.float64)
        )
    )
    # The child and dependent care credit (v24) was refundable only in 2021.
    other_credits = cares
    if reference_year == 2021:
        other_credits = cares + ts_out["v24"].to_numpy(dtype=np.float64)
    # Count any other refund as a credit too, so tax before credits is never
    # negative and fedtax_bc - eitc - actc - other_credits equals fiitax.
    credits = eitc + actc + other_credits
    other_credits = other_credits + np.maximum(0.0, -(fiitax + credits))
    fedtax_bc = fiitax + eitc + actc + other_credits

    # Map back onto person-level rows (primary filer carries tax-unit totals, 0 elsewhere)
    n_persons = len(pp)
    out = pd.DataFrame(
        {
            "PH_SEQ": pp["PH_SEQ"].to_numpy(dtype=np.int64),
            "P_SEQ": pp["P_SEQ"].to_numpy(dtype=np.int64),
            "fedtax_bc": np.zeros(n_persons, dtype=np.float64),
            "eitc": np.zeros(n_persons, dtype=np.float64),
            "actc": np.zeros(n_persons, dtype=np.float64),
            "other_credits": np.zeros(n_persons, dtype=np.float64),
            "sttax": np.zeros(n_persons, dtype=np.float64),
            "fica": np.zeros(n_persons, dtype=np.float64),
        }
    )
    p_idx = ts_in.index
    out.loc[p_idx, "fedtax_bc"] = np.round(fedtax_bc, 2)
    out.loc[p_idx, "eitc"] = np.round(eitc, 2)
    out.loc[p_idx, "actc"] = np.round(actc, 2)
    out.loc[p_idx, "other_credits"] = np.round(other_credits, 2)
    out.loc[p_idx, "sttax"] = np.round(siitax, 2)
    out.loc[p_idx, "fica"] = np.round(tfica, 2)

    elapsed = time.time() - t0
    print(
        f"TAXSIM35 RY{reference_year}: {n_units:,} tax units in {elapsed:.1f}s"
    )
    return out


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", repo, *args], text=True
    ).strip()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--years",
        type=int,
        nargs="+",
        choices=TAXSIM_YEARS,
        default=TAXSIM_YEARS,
    )
    args = parser.parse_args(argv)

    binary = DEFAULT_TAXSIM_BIN.resolve()
    repo = binary.parents[1]
    if _git(
        repo, "status", "--porcelain", "--untracked-files=all", "--", "src/"
    ):
        raise RuntimeError(f"Uncommitted changes under {repo / 'src'}")
    build = {
        "generated_by": "scripts/build_taxsim_overlays.py",
        "taxsim_repo": "PolicyEngine/taxsim",
        "taxsim_commit": _git(repo, "rev-parse", "HEAD"),
        "povcalc_commit": _git(
            Path(__file__).resolve().parents[1], "rev-parse", "HEAD"
        ),
        "inputs": {},
        "overlays": {},
    }
    for year in args.years:
        _check_taxsim(year, binary)

    args.out.mkdir(parents=True, exist_ok=True)
    record = args.out / "taxsim_build.json"
    record.unlink(missing_ok=True)
    for year in args.years:
        overlay = build_taxsim_year(year, binary)
        # ensure_asec_zip verifies the archive against this digest.
        build["inputs"][str(year)] = {
            key: ASEC_RELEASES[year][key] for key in ("zip_name", "sha256")
        }
        path = args.out / f"taxsim_{year}.csv.gz"
        overlay.to_csv(
            path, index=False, compression={"method": "gzip", "mtime": 0}
        )
        build["overlays"][path.name] = _sha256_file(path)
    build["built_at"] = datetime.now(UTC).isoformat()
    record.write_text(json.dumps(build, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
