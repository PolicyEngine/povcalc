"""Pool CPS ASEC sharing units within households."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .asec import CORRECTED_COLUMNS, require_corrected_spm
from .housing import census_housing_inputs
from .reference import load_spm_base_thresholds

HOUSEHOLD_MEMBERSHIP_COLUMNS = ("PH_SEQ", "SPM_ID", "PERRP", "HRHTYPE")
SOURCE_SPM_ID = "_source_spm_id"
COMPOSITION_COLUMNS = ("SPM_NUMPER", "SPM_NUMKIDS", "SPM_NUMADULTS")
REFERENCE_COLUMNS = ("SPM_HAGE", "SPM_TENMORTSTATUS", "SPM_GEOADJ", "GESTFIPS")
HIPM_UNIT_COLUMNS = (
    "hipm_unit_hin",
    "hipm_unit_hib",
    "hipm_unit_prem",
    "hipm_unit_nonprem_moop",
)
MONEY_COLUMNS = (
    "rec_spm_totval",
    "spm_ss",
    "spm_ssi",
    "spm_tanf",
    "spm_ui",
    "spm_wc",
    "spm_csp_rec",
    "SPM_SNAPSUB",
    "spm_reported_snap",
    "SPM_CAPHOUSESUB",
    "SPM_SCHLUNCH",
    "SPM_ENGVAL",
    "spm_reported_liheap",
    "SPM_WICVAL",
    "SPM_BBSUBVAL",
    "SPM_FEDTAXBC",
    "SPM_EITC",
    "SPM_ACTC",
    "spm_other_credits",
    "rec_spm_sttax",
    "rec_spm_fica",
    "SPM_CAPWKCCXPNS",
    "SPM_WKXPNS",
    "SPM_CHILDCAREXPNS",
    "SPM_MEDXPNS",
    "SPM_CHILDSUPPD",
    *HIPM_UNIT_COLUMNS,
)


def _betson_three_parameter_scale(
    adults: np.ndarray, kids: np.ndarray
) -> np.ndarray:
    """Return the Betson three-parameter scale for a two-adult, two-child base."""
    a = np.maximum(np.asarray(adults, dtype=np.float64), 0.0)
    k = np.maximum(np.asarray(kids, dtype=np.float64), 0.0)
    a = np.where((a == 0) & (k > 0), 1.0, a)
    ref = (2.0 + 0.5 * 2.0) ** 0.7
    raw = np.empty(len(a), dtype=np.float64)
    m1 = (a == 1) & (k == 0)
    raw[m1] = 1.0
    m2 = (a == 2) & (k == 0)
    raw[m2] = 1.41
    msp = (a == 1) & (k >= 1)
    raw[msp] = (1.0 + 0.8 + 0.5 * (k[msp] - 1.0)) ** 0.7
    moth = ~(m1 | m2 | msp)
    raw[moth] = (a[moth] + 0.5 * k[moth]) ** 0.7
    return raw / ref


def _require_columns(df: pd.DataFrame, columns: tuple[str, ...]) -> None:
    missing = sorted(set(columns).difference(df.columns))
    if missing:
        raise ValueError(
            "Household units require CPS ASEC columns " + ", ".join(missing)
        )


def household_membership(
    df: pd.DataFrame,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Return per-person unit IDs, reference-unit flags and fallback count.

    Use the reference SPM ID as the household's ID. Group-quarters units
    keep their own SPM ID and act as their own reference units.
    """
    if df.attrs.get("povcalc_unit") == "household":
        raise ValueError("Household membership requires the original SPM IDs.")
    _require_columns(df, (*HOUSEHOLD_MEMBERSHIP_COLUMNS, "reference_year"))
    year = df["reference_year"]
    if year.nunique() != 1 or year.isna().any():
        raise ValueError(
            "Household units require one CPS ASEC reference year."
        )
    if df[list(HOUSEHOLD_MEMBERSHIP_COLUMNS)].isna().any().any():
        raise ValueError("Household membership columns must contain values.")
    spm_households = df[["SPM_ID", "PH_SEQ"]].drop_duplicates()
    if spm_households["SPM_ID"].duplicated().any():
        raise ValueError("Each SPM_ID must map to exactly one PH_SEQ.")

    household = df["PH_SEQ"]
    spm_id = df["SPM_ID"]
    hrhtype = df["HRHTYPE"].groupby(household, sort=False)
    if hrhtype.nunique().gt(1).any():
        raise ValueError("Each PH_SEQ must have exactly one HRHTYPE.")

    group_quarters = df["HRHTYPE"].isin((9, 10))
    householder = df["PERRP"].isin((40, 41))
    count = (
        householder[~group_quarters]
        .groupby(household[~group_quarters], sort=False)
        .sum()
    )
    fallback_count = int(count.ne(1).sum())
    reference_ids = spm_id.groupby(household, sort=False).min()
    unique_householder = householder & household.map(count).eq(1)
    reference_ids.update(
        df.loc[unique_householder].set_index("PH_SEQ")["SPM_ID"]
    )
    unit_id = household.map(reference_ids).where(~group_quarters, spm_id)
    return unit_id.to_numpy(), spm_id.eq(unit_id).to_numpy(), fallback_count


def household_thresholds(
    year: int, tenure: np.ndarray, scale: np.ndarray, geoadj: np.ndarray
) -> np.ndarray:
    """Return rounded thresholds from the published bases by tenure."""
    bases = load_spm_base_thresholds()[year]
    if not np.isin(tenure, list(bases)).all():
        raise ValueError("Household thresholds require a valid SPM tenure.")
    base = pd.Series(tenure).map(bases).to_numpy(dtype=np.float64)
    return np.round(base * scale * geoadj)


def build_household_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Replace SPM unit columns with household values.

    Sum published amounts once per SPM unit, including work and child
    care, housing subsidies and HIPM amounts after their original caps.
    Round HIPM amounts per source SPM unit before pooling, as the browser
    bundle does. Keep the source SPM IDs for processing person overlays.
    """
    if df.attrs.get("povcalc_unit") == "household":
        return df
    unit_id, is_reference, fallbacks = household_membership(df)
    # Selecting one row per unit and summing can both hide missing values.
    if CORRECTED_COLUMNS.keys() & set(df):
        require_corrected_spm(df, df["reference_year"].iat[0])
    sum_cols = [*COMPOSITION_COLUMNS, *MONEY_COLUMNS]
    for column in ("corrected_housing_subsidy", "corrected_other_resources"):
        if column in df:
            sum_cols.append(column)
    ref_cols = [*REFERENCE_COLUMNS, "SPM_EQUIVSCALE", "SPM_POVTHRESHOLD"]
    _require_columns(df, (*sum_cols, *ref_cols))

    first_in_spm = ~df["SPM_ID"].duplicated().to_numpy()
    spm_groups = unit_id[first_in_spm]
    spm_units = df.loc[first_in_spm, sum_cols]
    # Estimate payments on each source unit's income before pooling.
    spm_units["_household_housing_need"], spm_units["_household_payment"] = (
        census_housing_inputs(df.loc[first_in_spm])
    )
    if "corrected_housing_subsidy" in df:
        spm_units["_household_corrected_need"], _ = census_housing_inputs(
            df.loc[first_in_spm], corrected=True
        )
    hipm_cols = list(HIPM_UNIT_COLUMNS)
    spm_units[hipm_cols] = np.round(spm_units[hipm_cols])
    groups = spm_units.groupby(spm_groups, sort=False)
    pooled = groups.sum(min_count=1)
    counts = groups.size()
    person_counts = pd.Series(unit_id).value_counts()
    if not pooled["SPM_NUMPER"].eq(person_counts).fillna(False).all():
        raise ValueError("Household SPM_NUMPER sums must match person counts.")

    refs = df.loc[is_reference & first_in_spm, ["SPM_ID", *ref_cols]]
    attrs = refs.set_index("SPM_ID")
    multi = counts.index[counts.gt(1)]
    if len(multi):
        comp = pooled.loc[multi]
        ref = attrs.loc[multi]
        scale = _betson_three_parameter_scale(
            comp["SPM_NUMADULTS"].to_numpy(), comp["SPM_NUMKIDS"].to_numpy()
        )
        attrs.loc[multi, "SPM_EQUIVSCALE"] = scale
        attrs.loc[multi, "SPM_POVTHRESHOLD"] = household_thresholds(
            int(df["reference_year"].iloc[0]),
            ref["SPM_TENMORTSTATUS"].to_numpy(),
            scale,
            ref["SPM_GEOADJ"].to_numpy(),
        )

    out = df.copy()
    out[pooled.columns] = pooled.loc[unit_id].set_axis(out.index)
    out[ref_cols] = attrs.loc[unit_id].set_axis(out.index)
    out[SOURCE_SPM_ID] = df["SPM_ID"]
    out["SPM_ID"] = unit_id
    out.attrs["povcalc_unit"] = "household"
    out.attrs["householder_fallback_count"] = fallbacks
    return out
