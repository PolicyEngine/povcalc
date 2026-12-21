"""Verify 2009-2017 CPS ASEC + Census SPM identities and build TAXSIM overlays.

Runs across reference years 2009-2017 (1,708,741 person records):
- Verifies row-by-row diff == 0 on SPM_TOTVAL (cross-file PTOTVAL sum),
  SPM_RESOURCES, SPM_POOR, SPM_POVTHRESHOLD, and OPM_PLUS_POOR
  (FTOTVAL < FPOVCUT), plus SPM_FEDTAX within $1.00 whole-dollar rounding in
  2012-2013
- Builds person-level TAXSIM 35 overlays (`taxsim_2009..2017.csv.gz`) and
  `taxsim_historical_build.json` into `--out` (if provided)
- Writes verified summary receipt `povcalc/data/historical_receipt_2009_2017.json`
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd

from povcalc.asec import _sha256_file
from povcalc.historical import (
    HISTORICAL_RELEASES,
    HISTORICAL_YEARS,
    build_historical_taxsim_inputs,
    load_historical_asec_microdata,
    verify_historical_identities,
)
from povcalc.reference import (
    load_inflation_indices,
    load_spm_base_thresholds,
)
from scripts.build_taxsim_overlays import DEFAULT_TAXSIM_BIN, _run_taxsim

REPO = Path(__file__).resolve().parent.parent
RECEIPT_OUT = REPO / "povcalc" / "data" / "historical_receipt_2009_2017.json"


def _rates(
    poor: np.ndarray, ages: np.ndarray, weights: np.ndarray
) -> Dict[str, float]:
    def pct(mask: np.ndarray) -> float:
        w = weights[mask]
        return round(float(np.dot(poor[mask], w) / w.sum()) * 100.0, 4)

    return {
        "all_pct": pct(np.ones(len(poor), dtype=bool)),
        "child_pct": pct(ages < 18),
        "working_age_pct": pct((ages >= 18) & (ages < 65)),
        "senior_pct": pct(ages >= 65),
        "poor_thousands": round(float(np.dot(poor, weights)) / 1000.0, 1),
        "unweighted_poor": int(np.sum(poor)),
    }


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", repo, *args], text=True
    ).strip()


def build_taxsim_overlay_year(
    df: pd.DataFrame, reference_year: int, taxsim_bin: Path
) -> pd.DataFrame:
    ts_in = build_historical_taxsim_inputs(df, reference_year)
    ts_out = _run_taxsim(ts_in, taxsim_bin).set_axis(ts_in.index)
    fiitax, siitax = ts_out["fiitax"], ts_out["siitax"]
    eitc, actc = ts_out["v25"], ts_out["actc"]
    if reference_year in (2009, 2010):
        # TAXSIM subtracts the 2009-2010 refundable Making Work Pay credit
        # (IRC § 36A) inside fiitax without an idtl=2 column. Recover it from
        # tax after nonrefundable credits minus (fiitax + eitc + actc), capped
        # at the statutory $400 single / $800 joint ceiling so rare senior
        # Schedule R elderly credits remain in fedtax_bc.
        earny_pos = (
            ts_in["pwages"]
            + ts_in["swages"]
            + ts_in["psemp"]
            + ts_in["ssemp"]
            + ts_in["nonprop"]
        ) > 0
        tax_after_nonref = (
            ts_out["v28"] + ts_out["v27"] - ts_out["v22"] - ts_out["v24"]
        ).clip(lower=0)
        mwp = (
            (tax_after_nonref - fiitax - eitc - actc)
            .clip(lower=0)
            .where(earny_pos & (ts_in["mstat"] != 8), 0.0)
        )
        mwp_cap = np.where(ts_in["mstat"] == 2, 800.0, 400.0)
        other_credits = mwp.clip(upper=mwp_cap)
    else:
        other_credits = pd.Series(0.0, index=ts_in.index)
    other_credits = other_credits + (
        -(fiitax + eitc + actc + other_credits)
    ).clip(lower=0)
    out = pd.DataFrame(
        {
            "fedtax_bc": fiitax + eitc + actc + other_credits,
            "eitc": eitc,
            "actc": actc,
            "other_credits": other_credits,
            "sttax": siitax,
            "fica": ts_out["tfica"],
        }
    ).reindex(range(len(df)), fill_value=0.0)
    return pd.concat(
        [df[["PH_SEQ", "P_SEQ"]].reset_index(drop=True), out.round(2)], axis=1
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional directory to write taxsim_2009..2017.csv.gz overlays.",
    )
    parser.add_argument(
        "--receipt-out",
        type=Path,
        default=RECEIPT_OUT,
        help="Path to write historical_receipt_2009_2017.json.",
    )
    parser.add_argument(
        "--taxsim-bin",
        type=Path,
        default=None,
        help="Path to compiled PolicyEngine/taxsim binary.",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download missing pinned CPS ASEC and SPM Research files.",
    )
    args = parser.parse_args(argv)

    raw_bin = (
        args.taxsim_bin
        if args.taxsim_bin is not None
        else Path(
            os.environ.get("POVCALC_TAXSIM_BIN", str(DEFAULT_TAXSIM_BIN))
        )
    )
    binary = raw_bin.expanduser().resolve()
    if not binary.is_file():
        raise FileNotFoundError(
            f"TAXSIM binary not found at {binary}. Pass --taxsim-bin or set "
            "POVCALC_TAXSIM_BIN."
        )
    taxsim_repo = binary.parents[1]
    if _git(
        taxsim_repo,
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--",
        "src/",
    ):
        raise RuntimeError(f"Uncommitted changes under {taxsim_repo / 'src'}")
    taxsim_commit = _git(taxsim_repo, "rev-parse", "HEAD")
    taxsim_sha256 = _sha256_file(binary)
    povcalc_commit = _git(REPO, "rev-parse", "HEAD")

    cpi_u = load_inflation_indices()["cpi_u"]["values"]
    base_2019 = load_spm_base_thresholds()[2019]
    audits: Dict[str, object] = {}
    series: Dict[str, object] = {}
    overlay_hashes: Dict[str, str] = {}
    total_rows = 0

    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "taxsim_historical_build.json").unlink(missing_ok=True)

    for ry in HISTORICAL_YEARS:
        t0 = time.time()
        df = load_historical_asec_microdata(ry, download=args.download)
        audit = verify_historical_identities(df)
        if not audit.all_core_zero:
            raise AssertionError(
                f"RY{ry} failed historical diff == 0 audit: {audit.to_dict()}"
            )
        audits[str(ry)] = audit.to_dict()
        total_rows += audit.n_persons

        ov = build_taxsim_overlay_year(df, ry, binary)
        if args.out is not None:
            out_path = args.out / f"taxsim_{ry}.csv.gz"
            ov.to_csv(
                out_path,
                index=False,
                compression={"method": "gzip", "mtime": 0},
            )
            overlay_hashes[out_path.name] = _sha256_file(out_path)

        ages = df["A_AGE"].to_numpy(float)
        w_spm = df["spm_weight"].to_numpy(float)
        w_opm = df["opm_weight"].to_numpy(float)

        # Official OPM (on POV_UNIV == 1 with original CPS ASEC weight)
        opm_u = (df["POV_UNIV"] == 1).to_numpy()
        opm_poor = (df.loc[opm_u, "PERLIS"] == 1).to_numpy(float)
        opm_rates = _rates(opm_poor, ages[opm_u], w_opm[opm_u])

        # Official+ OPM (SPM universe, FTOTVAL < FPOVCUT)
        opm_plus_rates = _rates(
            df["OPM_PLUS_POOR"].to_numpy(float), ages, w_spm
        )

        # Census SPM
        spm_rates = _rates(df["SPM_POOR"].to_numpy(float), ages, w_spm)

        # TAXSIM SPM
        p_fed = (
            ov["fedtax_bc"] - ov["eitc"] - ov["actc"] - ov["other_credits"]
        ).to_numpy(float)
        p_st = ov["sttax"].to_numpy(float)
        p_fica = ov["fica"].to_numpy(float)
        spm_id = df["SPM_ID"].reset_index(drop=True)
        u_fed = pd.Series(p_fed).groupby(spm_id).transform("sum").to_numpy()
        u_st = pd.Series(p_st).groupby(spm_id).transform("sum").to_numpy()
        u_fica = pd.Series(p_fica).groupby(spm_id).transform("sum").to_numpy()
        res_ts = (
            df["SPM_RESOURCES"].to_numpy(float)
            + df["SPM_FEDTAX"].to_numpy(float)
            + df["SPM_STTAX"].to_numpy(float)
            + df["SPM_FICA"].to_numpy(float)
            - (u_fed + u_st + u_fica)
        )
        thr = df["SPM_POVTHRESHOLD"].to_numpy(float)
        ts_rates = _rates((res_ts < thr).astype(float), ages, w_spm)

        # CPI-U anchored SPM from 2019 (consistent with 2018-2025 Explorer anchor)
        # Reconstruct 2019 base threshold deflated by CPI-U(ry) / CPI-U(2019)
        cpi_ratio = cpi_u[str(ry)] / cpi_u["2019"]
        thr_anch19 = (
            df["SPM_TENMORTSTATUS"].map(base_2019).to_numpy(float)
            * df["SPM_EQUIVSCALE"].to_numpy(float)
            * df["SPM_GEOADJ"].to_numpy(float)
            * cpi_ratio
        )
        anch19_rates = _rates(
            (df["SPM_RESOURCES"].to_numpy(float) < thr_anch19).astype(float),
            ages,
            w_spm,
        )

        # Weighted tax aggregates ($B, unit-level using spm_unit_weight)
        uf = (~df["SPM_ID"].duplicated()).to_numpy()
        uw = df.loc[uf, "spm_unit_weight"].to_numpy(float)
        tax_agg = {
            "census_fed_billions": round(
                float(np.dot(df.loc[uf, "SPM_FEDTAX"], uw)) / 1e9, 2
            ),
            "taxsim_fed_billions": round(
                float(np.dot(u_fed[uf], uw)) / 1e9, 2
            ),
            "census_state_billions": round(
                float(np.dot(df.loc[uf, "SPM_STTAX"], uw)) / 1e9, 2
            ),
            "taxsim_state_billions": round(
                float(np.dot(u_st[uf], uw)) / 1e9, 2
            ),
            "census_fica_billions": round(
                float(np.dot(df.loc[uf, "SPM_FICA"], uw)) / 1e9, 2
            ),
            "taxsim_fica_billions": round(
                float(np.dot(u_fica[uf], uw)) / 1e9, 2
            ),
        }

        series[str(ry)] = {
            "opm": opm_rates,
            "opm_plus": opm_plus_rates,
            "spm": spm_rates,
            "spm_taxsim": ts_rates,
            "spm_anchored_2019_cpi_u": anch19_rates,
            "tax_aggregates_billions": tax_agg,
        }
        print(
            f"RY{ry} ({audit.n_persons:,} rows, 0-diff=OK, {time.time() - t0:.1f}s): "
            f"OPM={opm_rates['all_pct']:.2f}%, SPM={spm_rates['all_pct']:.2f}%, "
            f"TAXSIM={ts_rates['all_pct']:.2f}% ({ts_rates['all_pct'] - spm_rates['all_pct']:+.2f}pp), "
            f"Anch19={anch19_rates['all_pct']:.2f}%"
        )

    payload = {
        "generated_by": "scripts/build_historical_2009_2017.py",
        "generated_on": datetime.date.today().isoformat(),
        "versions": {
            "povcalc": "0.1.0",
            "povcalc_commit": povcalc_commit,
            "taxsim_repo": "PolicyEngine/taxsim",
            "taxsim_commit": taxsim_commit[:7],
            "taxsim_commit_full": taxsim_commit,
            "taxsim_sha256": taxsim_sha256,
        },
        "reference_years": list(HISTORICAL_YEARS),
        "total_person_rows_verified": total_rows,
        "all_years_core_zero": all(
            audits[str(ry)]["all_core_zero"] for ry in HISTORICAL_YEARS
        ),
        "inputs": {
            str(ry): HISTORICAL_RELEASES[ry] for ry in HISTORICAL_YEARS
        },
        "microdata_audits": audits,
        "series": series,
    }
    args.receipt_out.parent.mkdir(parents=True, exist_ok=True)
    args.receipt_out.write_text(
        json.dumps(payload, indent=1) + "\n", encoding="utf-8"
    )
    if args.out is not None:
        build_meta = {
            "generated_by": "scripts/build_historical_2009_2017.py",
            "taxsim_repo": "PolicyEngine/taxsim",
            "taxsim_commit": taxsim_commit,
            "taxsim_sha256": taxsim_sha256,
            "povcalc_commit": povcalc_commit,
            "inputs": {
                str(ry): HISTORICAL_RELEASES[ry] for ry in HISTORICAL_YEARS
            },
            "overlays": overlay_hashes,
            "built_at": datetime.datetime.now(datetime.UTC).isoformat(),
        }
        (args.out / "taxsim_historical_build.json").write_text(
            json.dumps(build_meta, indent=2) + "\n", encoding="utf-8"
        )
    print(
        f"Verified {total_rows:,} historical rows across {len(HISTORICAL_YEARS)} "
        f"years (0 core mismatches). Wrote {args.receipt_out}."
    )


if __name__ == "__main__":
    main()
