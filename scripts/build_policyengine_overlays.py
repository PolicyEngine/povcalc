"""Precompute PolicyEngine US tax & transfer overlays on CPS ASEC (2021-2025).

Runs in a single process using PolicyEngine US's vectorized ``Microsimulation``
directly on CPS ASEC microdata (keeping the exact ``TAX_ID`` tax units,
``SPM_ID`` SPM units, and ``PH_SEQ`` households from CPS ASEC).

Records the policyengine-us build it ran on in
``povcalc/data/policyengine_us_build.json``.

Outputs per year in ``~/.cache/povcalc/overlays/``:
- ``policyengine_tax_<year>.csv.gz``: person-level ``(PH_SEQ, P_SEQ)`` with
  ``fedtax_bc``, ``eitc``, ``actc``, ``other_credits``, ``sttax``, ``fica``
- ``policyengine_transfer_<year>.csv.gz``: person-level ``(PH_SEQ, P_SEQ)`` with
  ``ssi``, ``tanf``, ``snap``, ``housing``, ``school_lunch``, ``liheap``,
  ``wic``, ``broadband`` (keeping reported SS/UI/WC/child support unchanged).

Usage:
    PYTHONPATH=/Users/maxghenis/PolicyEngine/povcalc \
        ~/PolicyEngine/policyengine-us/.venv/bin/python -B \
        scripts/build_policyengine_overlays.py
"""

from __future__ import annotations

import datetime
import importlib.metadata
import json
import os
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Dict, Tuple

import h5py
import numpy as np
import pandas as pd
from policyengine_core.data import Dataset
from policyengine_us import Microsimulation

from povcalc import PovertyMeasure, evaluate_measure, load_asec_microdata
from povcalc.asec import ASEC_RELEASES, ensure_asec_zip, find_zip_member
from povcalc.engine import PE_TAX_OVERLAY_YEARS, PE_TRANSFER_OVERLAY_YEARS

OVERLAY_CACHE_DIR = Path(
    os.environ.get(
        "POVCALC_OVERLAY_CACHE",
        str(Path.home() / ".cache" / "povcalc" / "overlays"),
    )
)

PE_BUILD_OUT = (
    Path(__file__).resolve().parent.parent
    / "povcalc"
    / "data"
    / "policyengine_us_build.json"
)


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
    """Keep hand-recorded build fields while the run uses the same checkout.

    ``policyengine_us_build.json`` also holds fields this script cannot detect
    (base release, upstream commits, PyPI publish record and listing check,
    note). They describe one version and commit, so drop them when either
    changes. Commits match by abbreviation prefix (``same_commit``).
    """
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return prov
    if old.get("version") != prov.get("version") or not same_commit(
        old.get("commit"), prov.get("commit")
    ):
        return prov
    merged = dict(old)
    merged.update(prov)
    return merged


PE_PERSON_COLS = (
    "PH_SEQ",
    "PF_SEQ",
    "P_SEQ",
    "A_LINENO",
    "A_SPOUSE",
    "A_AGE",
    "A_SEX",
    "TAX_ID",
    "FILESTAT",
    "DEP_STAT",
    "SPM_ID",
    "SPM_HEAD",
    "SPM_NUMPER",
    "SPM_NUMADULTS",
    "SPM_NUMKIDS",
    "SPM_TENMORTSTATUS",
    "SPM_GEOADJ",
    "SPM_CAPHOUSESUB",
    "SPM_SCHLUNCH",
    "SPM_ENGVAL",
    "SPM_WICVAL",
    "SPM_BBSUBVAL",
    "SPM_CHILDCAREXPNS",
    "SPM_CAPWKCCXPNS",
    "SPM_MEDXPNS",
    "SPM_CHILDSUPPD",
    "MARSUPWT",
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
    "SSI_VAL",
    "PAW_VAL",
    "UC_VAL",
    "WC_VAL",
    "VET_VAL",
    "SRVS_VAL",
    "DSAB_VAL",
    "CSP_VAL",
    "FIN_VAL",
    "ED_VAL",
    "OI_VAL",
    "PHIP_VAL",
    "PMED_VAL",
    "POTC_VAL",
    "PEDISDRS",
    "PEDISEAR",
    "PEDISEYE",
    "PEDISOUT",
    "PEDISPHY",
    "PEDISREM",
    "CAP_VAL",
)


class _TempH5Dataset(Dataset):
    data_format = Dataset.TIME_PERIOD_ARRAYS

    def __init__(self, file_path: Path, year: int) -> None:
        self.file_path = file_path
        self.time_period = year
        self.name = f"povcalc_cps_{year}"
        self.label = f"CPS ASEC {year}"

    def generate(self) -> None:
        pass


def _load_asec_tables(
    reference_year: int,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    path = ensure_asec_zip(reference_year)
    sy = int(ASEC_RELEASES[reference_year]["survey_year"])
    yy = f"{sy % 100:02d}"
    want_p = set(PE_PERSON_COLS)
    with zipfile.ZipFile(path) as archive:
        with archive.open(
            find_zip_member(archive, f"pppub{yy}.csv")
        ) as handle:
            pp = pd.read_csv(handle, usecols=lambda c: c in want_p)
        with archive.open(
            find_zip_member(archive, f"ffpub{yy}.csv")
        ) as handle:
            ff = pd.read_csv(handle, usecols=["FH_SEQ", "FFPOS"])
        with archive.open(
            find_zip_member(archive, f"hhpub{yy}.csv")
        ) as handle:
            hh = pd.read_csv(
                handle,
                usecols=lambda c: (
                    c in {"H_SEQ", "GESTFIPS", "HSUP_WGT", "GTCO"}
                ),
            )
    for opt in ("SPM_BBSUBVAL", "CAP_VAL"):
        if opt not in pp.columns:
            pp[opt] = 0
    if "GTCO" not in hh.columns:
        hh["GTCO"] = 0
    return pp, ff, hh


def _write_pe_h5(
    pp: pd.DataFrame,
    ff: pd.DataFrame,
    hh: pd.DataFrame,
    reference_year: int,
    h5_path: Path,
) -> Dict[str, np.ndarray]:
    """Write a minimal PolicyEngine US HDF5 dataset from CPS ASEC tables."""
    yr = str(reference_year)
    # Keep only households & families referenced by persons
    hh_used = hh[hh["H_SEQ"].isin(pp["PH_SEQ"].unique())].drop_duplicates(
        "H_SEQ"
    )
    fam_keys = pp["PH_SEQ"].to_numpy(dtype=np.int64) * 100 + pp[
        "PF_SEQ"
    ].to_numpy(dtype=np.int64)
    ff_ids = ff["FH_SEQ"].to_numpy(dtype=np.int64) * 100 + ff[
        "FFPOS"
    ].to_numpy(dtype=np.int64)
    ff_used_ids = np.unique(fam_keys)
    _ = ff_ids  # keep unique referenced families

    tax_ids = pp["TAX_ID"].drop_duplicates().to_numpy(dtype=np.int64)
    spm_u = pp.drop_duplicates("SPM_ID")
    spm_ids = spm_u["SPM_ID"].to_numpy(dtype=np.int64)

    # Marital unit IDs (same convention as policyengine-us-data)
    raw_mu = pp["PH_SEQ"].to_numpy(dtype=np.int64) * 1_000_000 + np.maximum(
        pp["A_LINENO"].to_numpy(dtype=np.int64),
        pp["A_SPOUSE"].to_numpy(dtype=np.int64),
    )
    mu_codes = pd.Series(raw_mu).rank(method="dense").to_numpy(dtype=np.int64)
    mu_unique = np.unique(mu_codes)

    dis_cols = [
        "PEDISDRS",
        "PEDISEAR",
        "PEDISEYE",
        "PEDISOUT",
        "PEDISPHY",
        "PEDISREM",
    ]
    is_disabled = (pp[dis_cols] == 1).any(axis=1).to_numpy(dtype=bool)

    tenure_map = {
        1: "OWNER_WITH_MORTGAGE",
        2: "OWNER_WITHOUT_MORTGAGE",
        3: "RENTER",
    }
    tenure_str = (
        spm_u["SPM_TENMORTSTATUS"]
        .map(tenure_map)
        .fillna("RENTER")
        .to_numpy(dtype="S24")
    )

    arrays: Dict[str, np.ndarray] = {
        "person_id": pp["PH_SEQ"].to_numpy(dtype=np.int64) * 100
        + pp["P_SEQ"].to_numpy(dtype=np.int64),
        "person_household_id": pp["PH_SEQ"].to_numpy(dtype=np.int64),
        "person_family_id": fam_keys,
        "person_tax_unit_id": pp["TAX_ID"].to_numpy(dtype=np.int64),
        "person_spm_unit_id": pp["SPM_ID"].to_numpy(dtype=np.int64),
        "person_marital_unit_id": mu_codes,
        "household_id": hh_used["H_SEQ"].to_numpy(dtype=np.int64),
        "family_id": ff_used_ids,
        "tax_unit_id": tax_ids,
        "spm_unit_id": spm_ids,
        "marital_unit_id": mu_unique,
        "household_weight": hh_used["HSUP_WGT"].to_numpy(dtype=np.float32)
        / 100.0,
        "state_fips": hh_used["GESTFIPS"].to_numpy(dtype=np.int32),
        "county_fips": hh_used["GTCO"].to_numpy(dtype=np.int32),
        "is_household_head": (pp["P_SEQ"].to_numpy() == 1),
        "age": pp["A_AGE"].to_numpy(dtype=np.float32),
        "is_female": (pp["A_SEX"].to_numpy() == 2),
        "is_blind": (pp["PEDISEYE"].to_numpy() == 1),
        "is_disabled": is_disabled,
        "is_tax_unit_dependent": (pp["DEP_STAT"].to_numpy() > 0),
        "employment_income": pp["WSAL_VAL"].to_numpy(dtype=np.float32),
        "self_employment_income": pp["SEMP_VAL"].to_numpy(dtype=np.float32),
        "farm_income": pp["FRSE_VAL"].to_numpy(dtype=np.float32),
        "taxable_interest_income": (
            pp["INT_VAL"].to_numpy(dtype=np.float32) * 0.9
        ),
        "tax_exempt_interest_income": (
            pp["INT_VAL"].to_numpy(dtype=np.float32) * 0.1
        ),
        "qualified_dividend_income": (
            pp["DIV_VAL"].to_numpy(dtype=np.float32) * 0.75
        ),
        "non_qualified_dividend_income": (
            pp["DIV_VAL"].to_numpy(dtype=np.float32) * 0.25
        ),
        "rental_income": pp["RNT_VAL"].to_numpy(dtype=np.float32),
        "long_term_capital_gains": pp["CAP_VAL"].to_numpy(dtype=np.float32),
        "taxable_private_pension_income": (
            (pp["PNSN_VAL"] + pp["ANN_VAL"] + pp["DBTN_VAL"]).to_numpy(
                dtype=np.float32
            )
            * 0.85
        ),
        "tax_exempt_private_pension_income": (
            (pp["PNSN_VAL"] + pp["ANN_VAL"] + pp["DBTN_VAL"]).to_numpy(
                dtype=np.float32
            )
            * 0.15
        ),
        "social_security_retirement": np.where(
            pp["A_AGE"].to_numpy() >= 62,
            pp["SS_VAL"].to_numpy(dtype=np.float32),
            0.0,
        ),
        "social_security_disability": np.where(
            pp["A_AGE"].to_numpy() < 62,
            pp["SS_VAL"].to_numpy(dtype=np.float32),
            0.0,
        ),
        "unemployment_compensation": pp["UC_VAL"].to_numpy(dtype=np.float32),
        "workers_compensation": pp["WC_VAL"].to_numpy(dtype=np.float32),
        "child_support_received": pp["CSP_VAL"].to_numpy(dtype=np.float32),
        "disability_benefits": pp["DSAB_VAL"].to_numpy(dtype=np.float32),
        "health_insurance_premiums_without_medicare_part_b": pp[
            "PHIP_VAL"
        ].to_numpy(dtype=np.float32),
        "over_the_counter_health_expenses": pp["POTC_VAL"].to_numpy(
            dtype=np.float32
        ),
        "other_medical_expenses": pp["PMED_VAL"].to_numpy(dtype=np.float32),
        "spm_unit_pre_subsidy_childcare_expenses": spm_u[
            "SPM_CHILDCAREXPNS"
        ].to_numpy(dtype=np.float32),
        "spm_unit_capped_housing_subsidy_reported": spm_u[
            "SPM_CAPHOUSESUB"
        ].to_numpy(dtype=np.float32),
        "free_school_meals_reported": spm_u["SPM_SCHLUNCH"].to_numpy(
            dtype=np.float32
        ),
        "spm_unit_energy_subsidy_reported": spm_u["SPM_ENGVAL"].to_numpy(
            dtype=np.float32
        ),
        "spm_unit_wic_reported": spm_u["SPM_WICVAL"].to_numpy(
            dtype=np.float32
        ),
        "spm_unit_broadband_subsidy_reported": spm_u["SPM_BBSUBVAL"].to_numpy(
            dtype=np.float32
        ),
        "spm_unit_tenure_type": tenure_str,
    }

    with h5py.File(h5_path, "w") as f:
        for var_name, arr in arrays.items():
            grp = f.create_group(var_name)
            grp.create_dataset(yr, data=arr)
    return {"tax_ids": tax_ids, "spm_ids": spm_ids}


def build_policyengine_year(
    reference_year: int,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Run PolicyEngine US taxes and transfers on CPS ASEC ``reference_year``."""
    t0 = time.time()
    pp, ff, hh = _load_asec_tables(reference_year)

    with tempfile.TemporaryDirectory() as tmpdir:
        h5_path = Path(tmpdir) / f"cps_{reference_year}.h5"
        ids = _write_pe_h5(pp, ff, hh, reference_year, h5_path)
        ds = _TempH5Dataset(h5_path, reference_year)
        sim = Microsimulation(dataset=ds)

        # --- Tax unit outputs ---
        fed_net = np.asarray(
            sim.calculate("income_tax", reference_year), dtype=np.float64
        )
        fed_bc = np.asarray(
            sim.calculate(
                "income_tax_before_refundable_credits", reference_year
            ),
            dtype=np.float64,
        )
        eitc_tu = np.asarray(
            sim.calculate("eitc", reference_year), dtype=np.float64
        )
        actc_tu = np.asarray(
            sim.calculate("refundable_ctc", reference_year), dtype=np.float64
        )
        st_tu = np.asarray(
            sim.calculate("state_income_tax", reference_year), dtype=np.float64
        )
        emp_fica_tu = np.asarray(
            sim.calculate("employee_payroll_tax", reference_year),
            dtype=np.float64,
        )
        se_fica_p = np.asarray(
            sim.calculate("self_employment_tax", reference_year),
            dtype=np.float64,
        )

        # Ensure exact identity: fedtax_bc - eitc - actc - other_credits == fed_net
        other_cred_tu = (fed_bc - fed_net) - eitc_tu - actc_tu
        # Guard negative other_credits if any rounding/nonrefundable interaction occurs
        neg_mask = other_cred_tu < 0
        if neg_mask.any():
            fed_bc = np.where(neg_mask, fed_net + eitc_tu + actc_tu, fed_bc)
            other_cred_tu = np.where(neg_mask, 0.0, other_cred_tu)

        # --- Transfer outputs ---
        snap_spm = np.asarray(
            sim.calculate("snap", reference_year), dtype=np.float64
        )
        tanf_spm = np.asarray(
            sim.calculate("tanf", reference_year), dtype=np.float64
        )
        fsm_spm = np.asarray(
            sim.calculate("free_school_meals", reference_year),
            dtype=np.float64,
        )
        rpsm_spm = np.asarray(
            sim.calculate("reduced_price_school_meals", reference_year),
            dtype=np.float64,
        )
        lunch_spm = fsm_spm + rpsm_spm
        ssi_p = np.asarray(
            sim.calculate("ssi", reference_year), dtype=np.float64
        )
        wic_p = np.asarray(
            sim.calculate("wic", reference_year), dtype=np.float64
        )

    n_persons = len(pp)
    # Assign tax_unit values to the first person of each TAX_ID (0 on other members)
    tax_first_pos = (
        pd.Series(np.arange(n_persons, dtype=np.int64))
        .groupby(pp["TAX_ID"].to_numpy(), sort=False)
        .first()
        .reindex(ids["tax_ids"])
        .to_numpy(dtype=np.int64)
    )
    tax_df = pd.DataFrame(
        {
            "PH_SEQ": pp["PH_SEQ"].to_numpy(dtype=np.int64),
            "P_SEQ": pp["P_SEQ"].to_numpy(dtype=np.int64),
            "fedtax_bc": np.zeros(n_persons, dtype=np.float64),
            "eitc": np.zeros(n_persons, dtype=np.float64),
            "actc": np.zeros(n_persons, dtype=np.float64),
            "other_credits": np.zeros(n_persons, dtype=np.float64),
            "sttax": np.zeros(n_persons, dtype=np.float64),
            "fica": np.round(se_fica_p, 2),
        }
    )
    tax_df.loc[tax_first_pos, "fedtax_bc"] = np.round(fed_bc, 2)
    tax_df.loc[tax_first_pos, "eitc"] = np.round(eitc_tu, 2)
    tax_df.loc[tax_first_pos, "actc"] = np.round(actc_tu, 2)
    tax_df.loc[tax_first_pos, "other_credits"] = np.round(other_cred_tu, 2)
    tax_df.loc[tax_first_pos, "sttax"] = np.round(st_tu, 2)
    tax_df.loc[tax_first_pos, "fica"] += np.round(emp_fica_tu, 2)

    # Assign spm_unit transfer values to the first person of each SPM_ID (0 on others)
    spm_first_pos = (
        pd.Series(np.arange(n_persons, dtype=np.int64))
        .groupby(pp["SPM_ID"].to_numpy(), sort=False)
        .first()
        .reindex(ids["spm_ids"])
        .to_numpy(dtype=np.int64)
    )
    spm_u = pp.iloc[spm_first_pos]
    tr_df = pd.DataFrame(
        {
            "PH_SEQ": pp["PH_SEQ"].to_numpy(dtype=np.int64),
            "P_SEQ": pp["P_SEQ"].to_numpy(dtype=np.int64),
            "ssi": np.round(ssi_p, 2),
            "tanf": np.zeros(n_persons, dtype=np.float64),
            "snap": np.zeros(n_persons, dtype=np.float64),
            "housing": np.zeros(n_persons, dtype=np.float64),
            "school_lunch": np.zeros(n_persons, dtype=np.float64),
            "liheap": np.zeros(n_persons, dtype=np.float64),
            "wic": np.round(wic_p, 2),
            "broadband": np.zeros(n_persons, dtype=np.float64),
        }
    )
    tr_df.loc[spm_first_pos, "tanf"] = np.round(tanf_spm, 2)
    tr_df.loc[spm_first_pos, "snap"] = np.round(snap_spm, 2)
    tr_df.loc[spm_first_pos, "school_lunch"] = np.round(lunch_spm, 2)
    # Keep CPS ASEC values for housing subsidy, LIHEAP, and ACP broadband
    tr_df.loc[spm_first_pos, "housing"] = spm_u["SPM_CAPHOUSESUB"].to_numpy(
        dtype=np.float64
    )
    tr_df.loc[spm_first_pos, "liheap"] = spm_u["SPM_ENGVAL"].to_numpy(
        dtype=np.float64
    )
    tr_df.loc[spm_first_pos, "broadband"] = spm_u["SPM_BBSUBVAL"].to_numpy(
        dtype=np.float64
    )

    elapsed = time.time() - t0
    print(
        f"PolicyEngine US RY{reference_year}: {n_persons:,} persons in {elapsed:.1f}s"
    )
    return tax_df, tr_df


def main() -> None:
    import sys

    OVERLAY_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    PE_BUILD_OUT.write_text(
        json.dumps(
            merge_recorded_build(policyengine_us_provenance()), indent=1
        )
        + "\n",
        encoding="utf-8",
    )
    years = (
        [int(a) for a in sys.argv[1:]]
        if len(sys.argv) > 1
        else list(PE_TAX_OVERLAY_YEARS)
    )
    for ry in years:
        tax_ov, tr_ov = build_policyengine_year(ry)
        if ry in PE_TAX_OVERLAY_YEARS:
            tax_ov.to_csv(
                OVERLAY_CACHE_DIR / f"policyengine_tax_{ry}.csv.gz",
                index=False,
                compression="gzip",
            )
        if ry in PE_TRANSFER_OVERLAY_YEARS:
            tr_ov.to_csv(
                OVERLAY_CACHE_DIR / f"policyengine_transfer_{ry}.csv.gz",
                index=False,
                compression="gzip",
            )

        # Audit against Census on same ASEC year
        df = load_asec_microdata(ry)
        r_cen = evaluate_measure(df, PovertyMeasure.from_preset("spm"))
        r_pe_tax = evaluate_measure(
            df,
            PovertyMeasure.from_preset("spm", tax_model="policyengine"),
            overlays={"tax": tax_ov},
        )
        r_pe_tr = evaluate_measure(
            df,
            PovertyMeasure.from_preset("spm", transfer_source="policyengine"),
            overlays={"transfer": tr_ov},
        )
        r_pe_both = evaluate_measure(
            df,
            PovertyMeasure.from_preset(
                "spm", tax_model="policyengine", transfer_source="policyengine"
            ),
            overlays={"tax": tax_ov, "transfer": tr_ov},
        )
        print(
            f"  Audit RY{ry}: Census={r_cen['all_pct']:.2f}% | "
            f"PE Tax={r_pe_tax['all_pct']:.2f}% | "
            f"PE Transfers={r_pe_tr['all_pct']:.2f}% | "
            f"PE Both={r_pe_both['all_pct']:.2f}% "
            f"(child: Census {r_cen['child_pct']:.2f}%, PE Tax {r_pe_tax['child_pct']:.2f}%, PE Both {r_pe_both['child_pct']:.2f}%)"
        )


if __name__ == "__main__":
    main()
