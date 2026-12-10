"""Precompute NBER TAXSIM 35 tax overlays on CPS ASEC (reference years 2018-2025).

Uses the exact Census ``TAX_ID`` tax-unit structure from CPS ASEC so the
comparison against the Census Tax Model is strictly apples-to-apples.

Output per year (``~/.cache/povcalc/overlays/taxsim_<year>.csv.gz``):
person-level DataFrame keyed by ``(PH_SEQ, P_SEQ)`` with columns:
``fedtax_bc``, ``eitc``, ``actc``, ``other_credits``, ``sttax``, ``fica``
assigned to the tax-unit primary filer (0 for other members of the same
``TAX_ID``) so unit summation over ``SPM_ID``, ``opm_unit_id``, or
``split_unit_id`` is exact and double-count-free.

Uses the PolicyEngine/taxsim Fortran build (commit ``550e194``, upstream
NBER TAXSIM 35 compilation date ``2026120313``), which implements federal
and state tax law through 2025 (``parameter(last=2025)`` in ``taxsim.for``
and state modules) and FICA through 2026.
"""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import pandas as pd

from povcalc import PovertyMeasure, evaluate_measure, load_asec_microdata
from povcalc.asec import ASEC_RELEASES, ensure_asec_zip, find_zip_member
from povcalc.overlay_lock import cache_writer_lock, require_cache_write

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

OVERLAY_CACHE_DIR = Path(
    os.environ.get(
        "POVCALC_OVERLAY_CACHE",
        str(Path.home() / ".cache" / "povcalc" / "overlays"),
    )
)

TAXSIM_PERSON_COLS = (
    "PH_SEQ",
    "P_SEQ",
    "TAX_ID",
    "FILESTAT",
    "DEP_STAT",
    "A_AGE",
    "WSAL_VAL",
    "SEMP_VAL",
    "FRSE_VAL",
    "INT_VAL",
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
    "DSAB_VAL",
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


def build_taxsim_year(
    reference_year: int, taxsim_bin: Path = DEFAULT_TAXSIM_BIN
) -> pd.DataFrame:
    """Run NBER TAXSIM 35 on all CPS ASEC ``TAX_ID`` units for ``reference_year``."""
    t0 = time.time()
    pp = _load_tax_inputs(reference_year)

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
    filers = ordered.loc[is_primary | is_spouse]
    fgrp = filers.groupby("TAX_ID")
    dividends = fgrp["DIV_VAL"].sum()
    intrec = fgrp["INT_VAL"].sum()
    pensions = (
        fgrp["PNSN_VAL"].sum() + fgrp["ANN_VAL"].sum() + fgrp["DBTN_VAL"].sum()
    )
    gssi = fgrp["SS_VAL"].sum()
    otherprop = fgrp["RNT_VAL"].sum()
    otherinc = (
        fgrp["OI_VAL"].sum()
        + fgrp["FIN_VAL"].sum()
        + fgrp["ED_VAL"].sum()
        + fgrp["SRVS_VAL"].sum()
        + fgrp["DSAB_VAL"].sum()
    )
    ltcg = fgrp["CAP_VAL"].sum()

    # Dependents: count + standard TAXSIM35 age-bracket counts (handles 4+ kids cleanly!)
    deps = ordered.loc[is_dep_row, ["TAX_ID", "A_AGE"]].copy()
    depx = deps.groupby("TAX_ID").size().reindex(prim.index, fill_value=0)
    dep13 = (
        deps[deps["A_AGE"] < 13]
        .groupby("TAX_ID")
        .size()
        .reindex(prim.index, fill_value=0)
    )
    dep17 = (
        deps[deps["A_AGE"] < 17]
        .groupby("TAX_ID")
        .size()
        .reindex(prim.index, fill_value=0)
    )
    dep18 = (
        deps[deps["A_AGE"] < 19]
        .groupby("TAX_ID")
        .size()
        .reindex(prim.index, fill_value=0)
    )

    n_units = len(prim)
    has_sp = prim.index.isin(sp.index)
    mstat = np.where(has_sp, 2, 1)

    ts_in = pd.DataFrame(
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
            "dep13": dep13.to_numpy(dtype=np.int64),
            "dep17": dep17.to_numpy(dtype=np.int64),
            "dep18": dep18.to_numpy(dtype=np.int64),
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
            "otherprop": (
                otherprop.reindex(prim.index, fill_value=0)
                + np.maximum(otherinc.reindex(prim.index, fill_value=0), 0)
            ).to_numpy(dtype=np.int64),
            "childcare": np.where(
                depx.to_numpy() > 0,
                np.maximum(
                    prim["SPM_CHILDCAREXPNS"].to_numpy(dtype=np.int64), 0
                ),
                0,
            ),
            "idtl": np.full(n_units, 2, dtype=np.int64),
        }
    )

    csv_buf = io.StringIO()
    ts_in.to_csv(csv_buf, index=False)
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = subprocess.run(
            [str(taxsim_bin)],
            input=csv_buf.getvalue().encode("ascii"),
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
    if len(ts_out) != n_units:
        raise RuntimeError(
            f"TAXSIM returned {len(ts_out)} rows for {n_units} inputs. "
            f"stderr={proc.stderr.decode('utf-8', 'replace')[:400]}"
        )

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
    # Any residual refundable credits (e.g. 2021 refundable CDCC v24) so
    # fedtax_bc >= 0 and fedtax_bc - eitc - actc - other_credits == fiitax identically
    rem_refund = np.maximum(0.0, -(fiitax + eitc + actc + cares))
    other_credits = cares + rem_refund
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
    p_idx = prim["_row_idx"].to_numpy(dtype=np.int64)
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


def main() -> None:
    import sys

    years = (
        [int(a) for a in sys.argv[1:]]
        if len(sys.argv) > 1
        else list(TAXSIM_YEARS)
    )
    with cache_writer_lock(OVERLAY_CACHE_DIR, "taxsim") as cache:
        for ry in years:
            ov = build_taxsim_year(ry)
            out_path = cache / f"taxsim_{ry}.csv.gz"
            require_cache_write(out_path, cache)
            ov.to_csv(out_path, index=False, compression="gzip")

            # Audit against Census Tax Model on the same ASEC year
            df = load_asec_microdata(ry)
            r_cen = evaluate_measure(df, PovertyMeasure.from_preset("spm"))
            r_ts = evaluate_measure(
                df,
                PovertyMeasure.from_preset("spm", tax_model="taxsim"),
                overlays={"tax": ov},
            )
            w = df["weight"].to_numpy()
            cen_fed = np.dot(df["FEDTAX_AC"], w) / 1e9
            ts_fed = (
                np.dot(
                    ov["fedtax_bc"]
                    - ov["eitc"]
                    - ov["actc"]
                    - ov["other_credits"],
                    w,
                )
                / 1e9
            )
            cen_st = np.dot(df["STATETAX_A"], w) / 1e9
            ts_st = np.dot(ov["sttax"], w) / 1e9
            cen_fica = np.dot(df["FICA"], w) / 1e9
            ts_fica = np.dot(ov["fica"], w) / 1e9
            print(
                f"  Audit RY{ry}: SPM Census={r_cen['all_pct']:.2f}% vs TAXSIM={r_ts['all_pct']:.2f}% "
                f"(child {r_cen['child_pct']:.2f}% vs {r_ts['child_pct']:.2f}%) | "
                f"FedTax ${cen_fed:.0f}B vs ${ts_fed:.0f}B, StTax ${cen_st:.0f}B vs ${ts_st:.0f}B, "
                f"FICA ${cen_fica:.0f}B vs ${ts_fica:.0f}B"
            )


if __name__ == "__main__":
    main()
