"""Build TAXSIM 35 overlays from CPS ASEC person and household files.

Read the cached CPS zips for income years 2018-2025 or the selected
``--years``. Write ``taxsim_<year>.csv.gz`` and ``taxsim_build.json`` to
``--out DIR``. Each overlay has one row per (PH_SEQ, P_SEQ). A tax unit's
first filer carries its taxes and credits, and dependents with income of
their own carry theirs.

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
    dependent_ancestors,
    ensure_asec_zip,
    find_zip_member,
    taxsim_dependent_ages,
    unlisted_survivor_income,
)
from povcalc.reference import pe_parameter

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

TAXSIM_PERSON_COLS = tuple(
    """
    PH_SEQ P_SEQ A_LINENO PEPAR1 PEPAR2 TAX_ID DEP_STAT A_AGE A_HSCOL A_FTPT
    WSAL_VAL SEMP_VAL FRSE_VAL TRDINT_VAL DIV_VAL RNT_VAL ANN_VAL UC_VAL OI_VAL OI_OFF
    SS_VAL RESNSS1 RESNSS2 RSNNOTW RESNSSI1 RESNSSI2 SSI_VAL
    PEN_SC1 PEN_SC2 PEN_VAL1 PEN_VAL2 DST_SC1 DST_SC2 DST_VAL1 DST_VAL2
    SRVS_VAL SUR_SC1 SUR_SC2 SUR_VAL1 SUR_VAL2 DIS_SC1 DIS_SC2 DIS_VAL1 DIS_VAL2
    SPM_ID SPM_CHILDCAREXPNS
    """.split()
)
# CPS lacks capital gains in some years, and has state rebates only in 2022.
OPTIONAL_COLS = ("CAP_VAL", "STTAXREB")


def _load_tax_inputs(reference_year: int) -> pd.DataFrame:
    path = ensure_asec_zip(reference_year)
    sy = int(ASEC_RELEASES[reference_year]["survey_year"])
    yy = f"{sy % 100:02d}"
    want = {*TAXSIM_PERSON_COLS, *OPTIONAL_COLS}
    with zipfile.ZipFile(path) as archive:
        with archive.open(
            find_zip_member(archive, f"pppub{yy}.csv")
        ) as handle:
            pp = pd.read_csv(handle, usecols=lambda c: c in want)
        with archive.open(
            find_zip_member(archive, f"hhpub{yy}.csv")
        ) as handle:
            hh = pd.read_csv(handle, usecols=["H_SEQ", "GESTFIPS"])
    for column in OPTIONAL_COLS:
        if column not in pp:
            pp[column] = 0
    return pp.merge(
        hh.rename(columns={"H_SEQ": "PH_SEQ"}),
        on="PH_SEQ",
        how="left",
        validate="many_to_one",
    )


def _taxable_income(
    pp: pd.DataFrame, reference_year: int, *, payroll: bool = False
) -> pd.DataFrame:
    """Sort each person's taxable income into TAXSIM's fields.

    A source is taxable if Census's own tax model taxes it (Lin 2022, "Methods
    and Assumptions of the CPS ASEC Tax Model", Table 1). The exceptions follow
    the law: strike pay is taxed, and Roth IRA withdrawals and interest inside
    retirement accounts aren't. Untaxed income isn't sent: TAXSIM's
    ``transfers`` field makes more Social Security taxable
    (PolicyEngine/taxsim#116).
    """

    def paid(kind: str, *sources: int) -> pd.Series:
        return sum(
            pp[f"{kind}_VAL{i}"].where(pp[f"{kind}_SC{i}"].isin(sources), 0)
            for i in (1, 2)
        )

    def other(*sources: int) -> pd.Series:
        return pp["OI_VAL"].where(pp["OI_OFF"].isin(sources), 0)

    # Employer disability before retirement and strike pay count as earnings
    # for income tax (IRS Publication 596). Leave payroll wages unchanged.
    retirement_age = pe_parameter(
        "gov.ssa.social_security.minimum_retirement_age", reference_year
    )
    earned = paid("DIS", 2, 3, 5).where(pp["A_AGE"] < retirement_age, 0)
    extra = earned + other(12)
    # Benefits paid on behalf of children are the children's income.
    reasons = pp[["RESNSS1", "RESNSS2"]]
    childrens = reasons.eq(7).any(axis=1) & reasons.isin([0, 7]).all(axis=1)
    railroad = paid("PEN", 7) + paid("SUR", 5) + paid("DIS", 6)
    return pd.DataFrame(
        {
            "wages": pp["WSAL_VAL"] if payroll else pp["WSAL_VAL"] + extra,
            "semp": pp["SEMP_VAL"] + pp["FRSE_VAL"],
            "ui": pp["UC_VAL"],
            "dividends": pp["DIV_VAL"],
            "intrec": pp["TRDINT_VAL"],
            "ltcg": pp["CAP_VAL"],
            # Alimony (source 20) goes here because otherprop would count
            # toward the EITC's investment income limit.
            "pensions": paid("PEN", 1, 2, 3, 4, 5, 6, 8)
            + pp["ANN_VAL"]
            + paid("DST", 1, 2, 4, 5, 6, 7)
            + paid("SUR", 1, 2, 3, 4, 9, 10)
            + unlisted_survivor_income(pp)
            + paid("DIS", 2, 3, 4, 5, 9, 10)
            - earned
            + other(20),
            "gssi": pp["SS_VAL"].mask(childrens, 0) + railroad,
            # Rents, royalties, estates and trusts
            "otherprop": pp["RNT_VAL"] + other(7, 8) + paid("SUR", 8),
            "nonprop": extra if payroll else 0,
        }
    )


def build_taxsim_inputs(
    pp: pd.DataFrame, reference_year: int, *, payroll: bool = False
) -> pd.DataFrame:
    """Return one row per tax return, indexed by the filer's row position.

    Each tax unit's nondependents (one person or a married couple) file one
    return, and each dependent with income of their own files another.
    """
    pp = pp.reset_index(drop=True)
    income = _taxable_income(pp, reference_year, payroll=payroll)
    is_dep = pp["DEP_STAT"] > 0
    deps = pp[is_dep]
    filers = pp[~is_dep].sort_values(["TAX_ID", "P_SEQ"])
    position = filers.groupby("TAX_ID").cumcount()
    if position.max() > 1:
        raise ValueError("A tax unit has more than two nondependents")
    first = filers[position == 0]
    units = first["TAX_ID"]
    # Each unit's spouse, as a row position in pp. No spouse is -1.
    spouse = (
        filers[position == 1]
        .reset_index()
        .set_index("TAX_ID")["index"]
        .reindex(units, fill_value=-1)
        .to_numpy()
    )
    joint = spouse >= 0
    own = deps[(income.loc[deps.index] != 0).any(axis=1)]

    # Parents and grandparents keep their ages so they don't count as children.
    parent, grandparent = dependent_ancestors(pp)
    ancestor = (parent | grandparent)[is_dep]
    age = taxsim_dependent_ages(deps, ancestor)
    ages = (
        deps.assign(age=age)
        .sort_values("age", kind="stable")
        .assign(slot=lambda d: d.groupby("TAX_ID").cumcount() + 1)
        .pivot(index="TAX_ID", columns="slot", values="age")
        .reindex(index=units, columns=range(1, TAXSIM_MAX_AGES + 1))
        .fillna(0)
    )
    # CPS reports childcare costs for the SPM unit. Split them among its tax
    # units by their children under 13, so no cost counts twice.
    young = units.map((deps["A_AGE"] < 13).groupby(deps["TAX_ID"]).sum())
    young = young.fillna(0)
    spm_young = young.groupby(first["SPM_ID"]).transform("sum").clip(lower=1)
    childcare = first["SPM_CHILDCAREXPNS"].clip(lower=0) * young / spm_young

    filer_age = pp["A_AGE"].clip(lower=1)
    if reference_year == 2021:
        # The childless EITC started at 19 that year, but at 24 for college
        # students (26 U.S.C. 32(n)).
        college = (pp["A_HSCOL"] == 2) & (pp["A_FTPT"] == 1)
        student = pp["A_AGE"].between(19, 23) & college
        filer_age = filer_age.mask(student, 18)

    def returns(people: pd.DataFrame) -> pd.DataFrame:
        """Start each filer's return with their own age, pay and state."""
        return pd.DataFrame(
            {
                "state": people["GESTFIPS"].map(FIPS_TO_SOI).fillna(0),
                "mstat": 1,
                "page": filer_age[people.index],
                "pwages": income["wages"][people.index],
                "psemp": income["semp"][people.index],
                "pui": income["ui"][people.index],
            }
        )

    unit_returns = returns(first).assign(
        mstat=np.where(joint, 2, 1),
        depx=units.map(deps.groupby("TAX_ID").size()).fillna(0),
        **{f"age{i}": ages[i].to_numpy() for i in ages},
        childcare=childcare,
    )
    for field, values in (
        ("sage", filer_age),
        ("swages", income["wages"]),
        ("ssemp", income["semp"]),
        ("sui", income["ui"]),
    ):
        unit_returns[field] = np.where(joint, values.to_numpy()[spouse], 0)
    # Leave out dependents' state income tax, about $2 billion a year. TAXSIM
    # gives them no state standard deduction in many states, returns no
    # number in Oregon, and stops altogether in New Jersey.
    dep_returns = returns(own).assign(mstat=8, state=0)
    shared = income.drop(columns=["wages", "semp", "ui"])
    together = shared.loc[filers.index].groupby(filers["TAX_ID"]).sum()
    out = pd.concat(
        [
            unit_returns.join(together.loc[units].set_axis(first.index)),
            dep_returns.join(shared),
        ]
    ).fillna(0)
    out.insert(0, "taxsimid", range(1, len(out) + 1))
    out.insert(1, "year", reference_year)
    whole = out.columns.drop("childcare")
    return out.astype({c: np.int64 for c in whole}).assign(idtl=2)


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
        "pui sui otherprop nonprop"
    ).split()
    # High joint wages make both Social Security and unemployment taxable. All
    # rows share an ID so that only income differs between them.
    rows = pd.DataFrame(0, index=["control", *fields], columns=fields).assign(
        taxsimid=1,
        year=year,
        state=5,
        mstat=2,
        page=40,
        sage=40,
        depx=1,
        age1=5,
        pwages=200_000,
        idtl=2,
    )
    for field in fields:
        rows.loc[field, field] += 1_000
    agi = _run_taxsim(rows, taxsim_bin)["v10"].to_numpy()
    for field, change in zip(fields, agi[1:] - agi[0], strict=True):
        if not change > 0:
            raise RuntimeError(
                f"TAXSIM {year}: {field} changed AGI by {change}"
            )


def build_taxsim_year(
    reference_year: int, taxsim_bin: Path = DEFAULT_TAXSIM_BIN
) -> pd.DataFrame:
    """Run TAXSIM on CPS tax returns and assign the results to their filers."""
    t0 = time.time()
    pp = _load_tax_inputs(reference_year)
    ts_in = build_taxsim_inputs(pp, reference_year)
    if reference_year == 2022:
        # Use Census's state rebates, below. TAXSIM leaves out California's,
        # among others. Option 27 set to 2 turns TAXSIM's off.
        ts_in = ts_in.assign(opt1=27, opt1v=2)
    ts_out = _run_taxsim(ts_in, taxsim_bin).set_axis(ts_in.index)

    payroll = build_taxsim_inputs(pp, reference_year, payroll=True)
    fica = ts_out["tfica"]
    if payroll["nonprop"].any():
        fica = _run_taxsim(payroll, taxsim_bin).set_axis(payroll.index)[
            "tfica"
        ]

    fiitax, siitax, cares = ts_out["fiitax"], ts_out["siitax"], ts_out["cares"]
    eitc, actc = ts_out["v25"], ts_out["actc"]
    rebates = pd.Series(0.0, index=ts_in.index)
    if reference_year in (2021, 2023, 2024, 2025):
        # Option 27 can change federal tax too. Only compare state tax.
        without = _run_taxsim(ts_in.assign(opt1=27, opt1v=2), taxsim_bin)
        difference = without.set_axis(ts_in.index)["siitax"] - siitax
        # Oregon's standing kicker stays in PolicyEngine's return-year tax.
        eligible = (pp.loc[ts_in.index, "GESTFIPS"] != 41) & (ts_in.mstat != 8)
        rebates = difference.where(eligible, 0)
    if reference_year == 2020:
        # The law pays the two stimulus payments for children under 17 (26
        # U.S.C. 6428 and 6428A), but TAXSIM stops at 12. Take the payments,
        # and nothing else, from a second run with older children sent as 12.
        ages = ts_in.filter(regex=r"^age\d")
        younger = ts_in.assign(**ages.mask(ages.isin(range(13, 17)), 12))
        paid = _run_taxsim(younger, taxsim_bin).set_axis(ts_in.index)["cares"]
        fiitax, cares = fiitax + cares - paid, paid

    # The child and dependent care credit (v24) was refundable only in 2021.
    other_credits = cares + (ts_out["v24"] if reference_year == 2021 else 0)
    # Count any other refund as a credit too, so tax before credits is never
    # negative and fedtax_bc - eitc - actc - other_credits equals fiitax.
    credits = eitc + actc + other_credits
    other_credits = other_credits + (-(fiitax + credits)).clip(lower=0)
    out = pd.DataFrame(
        {
            "fedtax_bc": fiitax + eitc + actc + other_credits,
            "eitc": eitc,
            "actc": actc,
            "other_credits": other_credits,
            "sttax": siitax,
            "state_rebates_paid": rebates,
            # tfica leaves out the employer's share, which fica includes
            "fica": fica,
        }
    ).reindex(range(len(pp)), fill_value=0)
    if reference_year == 2022:
        # Census records the rebate on each person who files, and -1 for none.
        out["state_rebates_paid"] = pp["STTAXREB"].clip(lower=0)
        out["sttax"] -= out["state_rebates_paid"]
    if (out["state_rebates_paid"] < -0.01).any():
        raise ValueError(f"Negative state rebate in {reference_year}")
    out = pd.concat([pp[["PH_SEQ", "P_SEQ"]], out.round(2)], axis=1)
    print(
        f"TAXSIM35 RY{reference_year}: {len(ts_in):,} returns in "
        f"{time.time() - t0:.1f}s"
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
        "taxsim_sha256": _sha256_file(binary),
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
