"""Audit household pooling using local, verified CPS ASEC files.

Run ``python scripts/check_household_units.py`` for all reference years.
Use ``--year`` one or more times to select individual reference years.
"""

from __future__ import annotations

import argparse
from dataclasses import replace

import numpy as np
import pandas as pd

from povcalc.asec import load_asec_microdata
from povcalc.engine import (
    _weighted_rate,
    compute_resources,
    compute_thresholds,
)
from povcalc.household import (
    _betson_three_parameter_scale,
    build_household_frame,
    household_thresholds,
)
from povcalc.reference import REFERENCE_YEARS
from povcalc.spec import PRESETS


def _report_poverty(
    df: pd.DataFrame, spm_counts: pd.Series, unpooled: pd.Series
) -> bool:
    household = build_household_frame(df)
    print(
        "  Householder fallbacks used:",
        household.attrs["householder_fallback_count"],
    )

    spm = PRESETS["spm"]
    pooled = replace(spm, pool_household=True)
    spm_resources = compute_resources(df, spm)
    hh_resources = compute_resources(household, pooled)
    spm_thresholds, _ = compute_thresholds(df, spm)
    hh_thresholds, _ = compute_thresholds(household, pooled)
    spm_poor = spm_resources < spm_thresholds
    hh_poor = hh_resources < hh_thresholds

    weights = df["weight"].to_numpy()
    print("  Weighted person poverty rates (SPM / whole household):")
    for label, mask in (
        ("Overall", np.ones(len(df), dtype=bool)),
        ("1 SPM unit", spm_counts.eq(1).to_numpy()),
        ("2 SPM units", spm_counts.eq(2).to_numpy()),
        ("3+ SPM units", spm_counts.ge(3).to_numpy()),
    ):
        w = weights[mask]
        if w.sum() == 0:
            print(f"    {label}: No weighted observations")
            continue
        census = _weighted_rate(spm_poor[mask], w)
        household_rate = _weighted_rate(hh_poor[mask], w)
        print(f"    {label}: {census:.4f}% / {household_rate:.4f}%")

    mismatches = {
        "resources": int(((spm_resources != hh_resources) & unpooled).sum()),
        "thresholds": int(
            ((spm_thresholds != hh_thresholds) & unpooled).sum()
        ),
        "poverty status": int(((spm_poor != hh_poor) & unpooled).sum()),
    }
    print("  Unpooled person mismatches:", mismatches)
    return not any(mismatches.values())


def check_year(df: pd.DataFrame, year: int) -> bool:
    """Print household diagnostics and return whether the identities hold."""
    by_household = df.groupby("PH_SEQ", sort=False, dropna=False)
    by_spm = df.groupby("SPM_ID", sort=False, dropna=False)
    spm_counts = by_household["SPM_ID"].transform("nunique")
    multi_unit = spm_counts.gt(1)
    weights = df["weight"].to_numpy()
    print(
        f"  {len(df):,} persons, {by_household.ngroups:,} households, "
        f"{by_spm.ngroups:,} SPM units"
    )
    print(
        f"  Persons in multi-unit households: {multi_unit.sum():,} "
        f"({_weighted_rate(multi_unit.to_numpy(), weights):.4f}% weighted)"
    )
    bad_spm_ids = by_spm["PH_SEQ"].nunique(dropna=False).ne(1).sum()
    missing_ids = df[["PH_SEQ", "SPM_ID"]].isna().any(axis=1).sum()
    print(f"  SPM IDs that span households: {bad_spm_ids:,}")
    print(f"  Persons with missing household or SPM IDs: {missing_ids:,}")

    household_type = df.drop_duplicates("PH_SEQ")["HRHTYPE"]
    type_counts = household_type.value_counts(dropna=False).sort_index()
    group_quarters = df["HRHTYPE"].isin((9, 10))
    print("  Household counts by HRHTYPE:", type_counts.to_dict())
    print(f"  Group-quarters persons: {group_quarters.sum():,}")

    perrp = df["PERRP"].map({40: 1, 41: 2}).fillna(0)
    exprrp = df["A_EXPRRP"].where(df["A_EXPRRP"].isin((1, 2)), 0)
    reference_counts = perrp.ne(0).groupby(df["PH_SEQ"], dropna=False).sum()
    reference_histogram = reference_counts.value_counts().sort_index()
    print("  Household counts by number of PERRP reference persons:", end=" ")
    print(reference_histogram.to_dict())
    agrees = perrp.eq(exprrp)
    print(
        f"  PERRP and A_EXPRRP reference-person agreement: "
        f"{agrees.sum():,}/{len(df):,} persons, "
        f"{df.loc[~agrees, 'PH_SEQ'].nunique():,} households with a mismatch"
    )

    units = df.drop_duplicates(["PH_SEQ", "SPM_ID"])
    unit_households = units.groupby("PH_SEQ", sort=False, dropna=False)
    attributes = ["SPM_TENMORTSTATUS", "GESTFIPS", "SPM_GEOADJ"]
    mixed = unit_households[attributes].nunique(dropna=False).gt(1).sum()
    print("  Households with attributes that differ across SPM units:")
    for attribute, count in mixed.items():
        print(f"    {attribute}: {count:,}")
    published_counts = unit_households["SPM_NUMPER"].sum()
    bad_counts = published_counts.ne(by_household.size()).sum()
    print(f"  Households with an SPM_NUMPER sum mismatch: {bad_counts:,}")

    single = df.loc[spm_counts.eq(1)].drop_duplicates("PH_SEQ")
    scale = _betson_three_parameter_scale(
        single["SPM_NUMADULTS"].to_numpy(), single["SPM_NUMKIDS"].to_numpy()
    )
    formula = household_thresholds(
        year,
        single["SPM_TENMORTSTATUS"].to_numpy(),
        scale,
        single["SPM_GEOADJ"].to_numpy(),
    )
    differences = np.abs(formula - single["SPM_POVTHRESHOLD"].to_numpy())
    # Published geography has limited precision. This comparison reports
    # the gap between the formula and the published threshold.
    print(
        f"  Formula differences in one-unit households: "
        f"{np.count_nonzero(differences):,}/{len(single):,}, "
        f"max ${differences.max(initial=0):,.0f}"
    )

    if bad_spm_ids or missing_ids or bad_counts:
        return False
    return _report_poverty(df, spm_counts, ~multi_unit | group_quarters)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--year", type=int, choices=REFERENCE_YEARS, action="append"
    )
    args = parser.parse_args()
    failures = []
    for year in args.year or REFERENCE_YEARS:
        print(f"Reference year {year}")
        try:
            passed = check_year(
                load_asec_microdata(year, download=False), year
            )
        except (FileNotFoundError, KeyError, ValueError) as exc:
            print(f"  Check failed: {exc}")
            passed = False
        if not passed:
            failures.append(year)
    if failures:
        print(f"Failed reference years: {', '.join(map(str, failures))}")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
