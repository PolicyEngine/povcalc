"""Verified CPS ASEC public-use loader and diff-zero microdata auditor.

Supports reference years 2018-2025 (survey years 2019-2026) with pinned
SHA-256 checksums. Recomputes OPM and SPM resources and poverty status from
the public-use person, family, household and SPM unit columns (SPM status
against Census's published SPM_POVTHRESHOLD) and audits every identity row
by row.
"""

from __future__ import annotations

import hashlib
import os
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd

from .reference import (
    MEDICARE_ELIGIBILITY_AGE,
    REFERENCE_YEARS,
    load_hipm_benchmarks,
    lookup_opm_thresholds,
    lookup_state_aca_silver_annual,
    pe_parameter,
)

ASEC_RELEASES: Dict[int, Dict[str, object]] = {
    2018: {
        "survey_year": 2019,
        "zip_name": "asecpub19csv.zip",
        "url": (
            "https://www2.census.gov/programs-surveys/cps/datasets/"
            "2019/march/asecpub19csv.zip"
        ),
        "bytes": 183520738,
        "sha256": (
            "88d8688ac5e5a1d4d4bd9daf72946d8fd34edda9360b3bbfde602d6ca55fb604"
        ),
    },
    2019: {
        "survey_year": 2020,
        "zip_name": "asecpub20csv.zip",
        "url": (
            "https://www2.census.gov/programs-surveys/cps/datasets/"
            "2020/march/asecpub20csv.zip"
        ),
        "bytes": 162135125,
        "sha256": (
            "f79430c5664745a2ae1c0f7fef615d93fa6b1933d0fe1dabb932ec52c73be591"
        ),
    },
    2020: {
        "survey_year": 2021,
        "zip_name": "asecpub21csv.zip",
        "url": (
            "https://www2.census.gov/programs-surveys/cps/datasets/"
            "2021/march/asecpub21csv.zip"
        ),
        "bytes": 168518554,
        "sha256": (
            "7196ff49c52f833f65c537d66a0c8cc1540a8e31711a09c3730c218b4486c1f4"
        ),
    },
    2021: {
        "survey_year": 2022,
        "zip_name": "asecpub22csv.zip",
        "url": (
            "https://www2.census.gov/programs-surveys/cps/datasets/"
            "2022/march/asecpub22csv.zip"
        ),
        "bytes": 157679473,
        "sha256": (
            "7338011adefca16dae30a4469ddaf0c01cef579b607b26b4bceec749376e4ac9"
        ),
    },
    2022: {
        "survey_year": 2023,
        "zip_name": "asecpub23csv.zip",
        "url": (
            "https://www2.census.gov/programs-surveys/cps/datasets/"
            "2023/march/asecpub23csv.zip"
        ),
        "bytes": 150165063,
        "sha256": (
            "d2e000250782adfbdd7f29c82b66d866591a30f0d330496698ec19f9c784ce11"
        ),
    },
    2023: {
        "survey_year": 2024,
        "zip_name": "asecpub24csv.zip",
        "url": (
            "https://www2.census.gov/programs-surveys/cps/datasets/"
            "2024/march/asecpub24csv.zip"
        ),
        "bytes": 148664101,
        "sha256": (
            "cdb39cdac34bef99dd0940ab28e306f692404c2eea44d85dfd634214872a0a09"
        ),
    },
    2024: {
        "survey_year": 2025,
        "zip_name": "asecpub25csv.zip",
        "url": (
            "https://www2.census.gov/programs-surveys/cps/datasets/"
            "2025/march/asecpub25csv.zip"
        ),
        "bytes": 147271429,
        "sha256": (
            "318845a2b5e0034eb2973898de1738f4df0025727de38499e7669cb9c0deef0b"
        ),
    },
    2025: {
        "survey_year": 2026,
        "zip_name": "asecpub26csv.zip",
        "url": (
            "https://www2.census.gov/programs-surveys/cps/datasets/"
            "2026/march/asecpub26csv.zip"
        ),
        "bytes": 139103894,
        "sha256": (
            "fe819d0d2fc4470c282e76c247b8aa8b6054811619730307e9f2fe6186707d93"
        ),
    },
}

CORRECTED_SPM_EXTRACTS = {
    year: {
        "year": year,
        "file_name": f"spm_{year}_extract.xlsx",
        "url": (
            "https://www2.census.gov/programs-surveys/"
            f"supplemental-poverty-measure/extracts/spm_{year}_extract.xlsx"
        ),
        "bytes": size,
        "sha256": digest,
    }
    for year, size, digest in (
        (
            2019,
            5366571,
            "c2aa3f84a434fea6f71b2f62d3fc6ae435a5ca58c8ad2d4738f12af89a6a1141",
        ),
        (
            2020,
            5551933,
            "10ff10ce5d38effd19dd352fa41edcce89ece9e9b4f511152b40e8adc33f69a1",
        ),
        (
            2021,
            5203548,
            "a6f830cc0ff63ecb6f259af7b11eac2e000e4d862c9e01e4a87caa1f1ed9be74",
        ),
        (
            2022,
            5014325,
            "51ee1a9b21d461ec00fcad5b32d2ba1013c89300a531adfc6d31b647ef16e972",
        ),
        (
            2023,
            4973763,
            "65d9bb57f35cd5712f09ea1a4c1fdad9493d69a2179415b9fbc966260029c970",
        ),
        (
            2024,
            4892797,
            "c35c8a55f07bccde3efc266afc02e9a5b7f603d1bd8a337802664c6192c06d13",
        ),
    )
}

CORRECTED_COLUMNS = {
    "corrected_spm_threshold": "c_thresh",
    "corrected_housing_subsidy": "c_house",
    "corrected_other_resources": "c_other",
}

EARNINGS_COLUMNS: Tuple[str, ...] = ("WSAL_VAL", "SEMP_VAL", "FRSE_VAL")

OTHER_INCOME_COLUMNS: Tuple[str, ...] = (
    "UC_VAL",
    "WC_VAL",
    "SS_VAL",
    "SSI_VAL",
    "PAW_VAL",
    "VET_VAL",
    "SRVS_VAL",
    "DSAB_VAL",
    "PNSN_VAL",
    "ANN_VAL",
    "DBTN_VAL",
    "INT_VAL",
    "DIV_VAL",
    "RNT_VAL",
    "ED_VAL",
    "CSP_VAL",
    "FIN_VAL",
    "OI_VAL",
)

PERSON_INCOME_COLUMNS: Tuple[str, ...] = (
    EARNINGS_COLUMNS + OTHER_INCOME_COLUMNS
)

PERSON_CORE_COLUMNS: Tuple[str, ...] = (
    "PH_SEQ",
    "PF_SEQ",
    "P_SEQ",
    "PPPOS",
    "PERRP",
    "A_EXPRRP",
    "A_AGE",
    "FAMREL",
    "MARSUPWT",
    "POV_UNIV",
    "PERLIS",
    "PTOTVAL",
    "PEARNVAL",
    "POTHVAL",
    "FEDTAX_AC",
    "FEDTAX_BC",
    "EIT_CRED",
    "ACTC_CRD",
    "STATETAX_A",
    "FICA",
    "COV",
    "MCARE",
    "MCAID",
    "PRIV",
    "PHIP_VAL",
    "PMED_VAL",
    "POTC_VAL",
    "SPM_ID",
    "SPM_HEAD",
    "SPM_HAGE",
    "SPM_WCOHABIT",
    "SPM_WFOSTER22",
    "SPM_WUI_LT15",
    "SPM_NUMPER",
    "SPM_NUMKIDS",
    "SPM_NUMADULTS",
    "SPM_EQUIVSCALE",
    "SPM_GEOADJ",
    "SPM_TENMORTSTATUS",
    "SPM_TOTVAL",
    "SPM_SNAPSUB",
    "SPM_CAPHOUSESUB",
    "SPM_SCHLUNCH",
    "SPM_ENGVAL",
    "SPM_WICVAL",
    "SPM_FEDTAX",
    "SPM_FEDTAXBC",
    "SPM_EITC",
    "SPM_ACTC",
    "SPM_STTAX",
    "SPM_FICA",
    "SPM_WKXPNS",
    "SPM_CHILDCAREXPNS",
    "SPM_CAPWKCCXPNS",
    "SPM_MEDXPNS",
    "SPM_CHILDSUPPD",
    "SPM_RESOURCES",
    "SPM_POVTHRESHOLD",
    "SPM_POOR",
) + PERSON_INCOME_COLUMNS

# Family type and relationship to the family reference person. A source
# without them gets UNRECORDED_FAMILY_CODE, which no CPS code uses.
FAMILY_CODE_COLUMNS: Tuple[str, ...] = ("A_FAMTYP", "A_FAMREL")
UNRECORDED_FAMILY_CODE = -1

OPTIONAL_PERSON_COLUMNS: Tuple[str, ...] = (
    "PEMCPREM",
    "SPM_BBSUBVAL",
    "SPM_EIP",
    "CDC_CRD",
    "A_FAMNUM",
    "A_FAMTYP",
    "A_FAMREL",
    "A_SEX",
    "PRDTRACE",
    "PRDTHSP",
)

FAMILY_COLUMNS: Tuple[str, ...] = (
    "FH_SEQ",
    "FFPOS",
    "FTYPE",
    "FTOTVAL",
    "FPOVCUT",
    "FPERSONS",
    "FRELU18",
    "FAMLIS",
)

HOUSEHOLD_COLUMNS: Tuple[str, ...] = (
    "H_SEQ",
    "GESTFIPS",
    "HRHTYPE",
    "HFDVAL",
    "HENGVAL",
    "GTMETSTA",
)


# ACA family rating (45 CFR 147.102): premiums count at most three covered
# children under age 21. The paper and Explorer state both limits;
# tests/test_admin_benchmarks.py checks that their copy matches these values.
ACA_CHILD_AGE_LIMIT = 21
ACA_RATED_CHILDREN_CAP = 3

# Reserve two keys per two-digit family number. Every packed ID must also
# be an exact integer in the native Stata export's double precision.
FAMILY_NUMBER_LIMIT = 100
HOUSEHOLD_NUMBER_LIMIT = 2**53 // (2 * FAMILY_NUMBER_LIMIT)


def default_cache_dir() -> Path:
    """Return CPS ASEC zip cache directory (reuses spm-calculator cache)."""
    env = os.environ.get("POVCALC_CPS_CACHE") or os.environ.get(
        "SPM_CALCULATOR_CPS_CACHE"
    )
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "spm-calculator" / "cps-asec"


def default_asec_zip_path(reference_year: int) -> Path:
    if reference_year not in ASEC_RELEASES:
        raise ValueError(
            f"Unsupported reference year {reference_year}; "
            f"expected one of {REFERENCE_YEARS}"
        )
    return default_cache_dir() / str(ASEC_RELEASES[reference_year]["zip_name"])


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_asec_zip(
    reference_year: int,
    zip_path: Optional[Path] = None,
    download: bool = False,
) -> Path:
    meta = ASEC_RELEASES[reference_year]
    path = (
        Path(zip_path).expanduser()
        if zip_path is not None
        else default_asec_zip_path(reference_year)
    )
    return _verified_file(path, meta, download)


def _verified_file(path: Path, meta: dict, download: bool) -> Path:
    if not path.exists():
        if not download:
            raise FileNotFoundError(
                f"{path} not found. Download {meta['url']} there, "
                "or pass download=True."
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(path.suffix + ".part")
        urllib.request.urlretrieve(str(meta["url"]), partial)
        digest = _sha256_file(partial)
        if digest != meta["sha256"]:
            raise ValueError(
                f"Downloaded {meta['url']} has SHA-256 {digest}, "
                f"expected {meta['sha256']}."
            )
        partial.replace(path)
    digest = _sha256_file(path)
    if digest != meta["sha256"]:
        raise ValueError(
            f"{path} has SHA-256 {digest}, expected {meta['sha256']}. "
            f"Delete it and download {meta['url']} again. If Census has "
            "replaced the file, povcalc needs an update."
        )
    return path


def _id_values(values: pd.Series, limit: int = 2**63) -> np.ndarray:
    """Reject IDs that would truncate, wrap or spill into another group."""
    integral = pd.api.types.is_integer_dtype(values)
    if pd.api.types.is_float_dtype(values):
        integral = (values % 1 == 0).all()
    if (
        not integral
        or values.isna().any()
        or (values < 0).any()
        or (len(values) and int(values.max()) >= limit)
    ):
        raise ValueError(
            f"{values.name} must contain integers in [0, {limit})"
        )
    return values.to_numpy(dtype=np.int64)


def cannot_work(p: pd.DataFrame) -> pd.Series:
    """Survey evidence of inability to work for the dependent age test."""
    if "RSNNOTW" not in p:
        raise ValueError("The dependent age test requires RSNNOTW")

    def column(name):
        if name not in p:
            return pd.Series(0, index=p.index)
        return p[name].fillna(0)

    own_ssi = (column("SSI_VAL") > 0) & (
        column("RESNSSI1").isin([1, 2]) | column("RESNSSI2").isin([1, 2])
    )
    disability_ss = (column("SS_VAL") > 0) & (
        (column("RESNSS1") == 2) | (column("RESNSS2") == 2)
    )
    return own_ssi | disability_ss | (column("RSNNOTW") == 1)


def taxsim_dependent_ages(deps, ancestor):
    """TAXSIM treats age 18 as passing the qualifying child's age test."""
    age = deps["A_AGE"].clip(lower=1)
    student_age = age.between(19, 23)
    part_time = student_age & (deps["A_FTPT"] == 2)
    full_time = (
        student_age & deps["A_HSCOL"].isin([1, 2]) & (deps["A_FTPT"] == 1)
    )
    return age.where(
        (age < 19) | part_time | ancestor | ~(full_time | cannot_work(deps)),
        18,
    )


def dependent_ancestors(p: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Identify dependents who are a filer's or spouse's parent or grandparent."""
    unit = ["PH_SEQ", "TAX_ID"]
    links = ["PEPAR1", "PEPAR2"]

    def parents_of(children):
        lines = children.melt(unit, links, value_name="A_LINENO")
        return lines.loc[lines.A_LINENO > 0, [*unit, "A_LINENO"]]

    # Follow both links within the household. The intervening parent may
    # file separately, so carry the original tax unit through both steps.
    parents = parents_of(p.loc[p.DEP_STAT == 0, unit + links])
    line = ["PH_SEQ", "A_LINENO"]
    linked = parents.merge(p[line + links], on=line)
    grandparents = parents_of(linked[unit + links])
    people = pd.MultiIndex.from_frame(p[[*unit, "A_LINENO"]])
    dependent = p.DEP_STAT > 0
    return (
        dependent & people.isin(pd.MultiIndex.from_frame(parents)),
        dependent & people.isin(pd.MultiIndex.from_frame(grandparents)),
    )


def _split_unit_ids(frame: pd.DataFrame) -> np.ndarray:
    """Keep the old sort order, breaking ties by the number's source."""
    household = _id_values(frame["PH_SEQ"], HOUSEHOLD_NUMBER_LIMIT)
    number = _id_values(frame["PF_SEQ"], FAMILY_NUMBER_LIMIT).copy()
    sub = np.zeros(len(frame), dtype=bool)
    if "A_FAMTYP" in frame:
        sub = frame["A_FAMTYP"].eq(3).fillna(False).to_numpy(dtype=bool)
        if sub.any() and "A_FAMNUM" in frame:
            number[sub] = _id_values(
                frame.loc[sub, "A_FAMNUM"], FAMILY_NUMBER_LIMIT
            )
    # Even IDs use PF_SEQ, odd IDs identify related subfamilies.
    return 2 * (household * FAMILY_NUMBER_LIMIT + number) + sub


def _apply_aca_3child_cap(
    frame: pd.DataFrame, unit_ids: pd.Series
) -> pd.DataFrame:
    """Per person: health-insurance need and benefit within ``unit_ids``.

    ACA premiums rate at most ACA_RATED_CHILDREN_CAP children under
    ACA_CHILD_AGE_LIMIT in a family (45 CFR 147.102). Each sharing unit keeps
    its own highest-premium children. Medicare enrollees don't count.
    """
    hin = frame["hipm_person_hin_raw"].to_numpy(copy=True)
    child_idx = np.flatnonzero(frame["hipm_aca_child"])
    if child_idx.size:
        ids = unit_ids.to_numpy()
        order = np.lexsort((-hin[child_idx], ids[child_idx]))
        sorted_idx = child_idx[order]
        sorted_u = ids[sorted_idx]
        _, first_pos = np.unique(sorted_u, return_index=True)
        group_starts = np.repeat(
            first_pos, np.diff(np.append(first_pos, len(sorted_u)))
        )
        ranks = np.arange(len(sorted_u)) - group_starts
        hin[sorted_idx[ranks >= ACA_RATED_CHILDREN_CAP]] = 0.0
    hib = np.where(frame["is_insured"].to_numpy() == 1, hin, 0.0)
    return pd.DataFrame({"hin": hin, "hib": hib}, index=frame.index)


def assemble_asec_microdata(
    persons: pd.DataFrame,
    families: pd.DataFrame,
    households: pd.DataFrame,
    reference_year: int,
) -> pd.DataFrame:
    """Join person, family, and household tables and build OPM/SPM/PPM columns."""
    out = persons.merge(
        families,
        left_on=["PH_SEQ", "PF_SEQ"],
        right_on=["FH_SEQ", "FFPOS"],
        how="left",
        validate="many_to_one",
    )
    if out["FTYPE"].isna().any():
        raise ValueError("Some person records have no matching family record.")

    primary = families[families["FTYPE"] == 1][
        ["FH_SEQ", "FFPOS", "FTOTVAL", "FPOVCUT", "FPERSONS", "FRELU18"]
    ].rename(columns=lambda c: c if c == "FH_SEQ" else f"PF1_{c}")
    out = out.merge(
        primary,
        left_on="PH_SEQ",
        right_on="FH_SEQ",
        how="left",
        suffixes=("", "_pf1"),
        validate="many_to_one",
    )
    hh_cols = ["H_SEQ", "GESTFIPS"]
    for opt_hh in ("HFDVAL", "HENGVAL", "GTMETSTA", "HRHTYPE"):
        if opt_hh in households.columns:
            hh_cols.append(opt_hh)
    hh = households[hh_cols].rename(columns={"H_SEQ": "PH_SEQ"})
    out = out.merge(hh, on="PH_SEQ", how="left", validate="many_to_one")
    if out["GESTFIPS"].isna().any():
        raise ValueError("Some person records have no matching household.")
    for opt_hh in ("HFDVAL", "HENGVAL", "GTMETSTA"):
        if opt_hh not in out.columns:
            out[opt_hh] = 0
        else:
            out[opt_hh] = out[opt_hh].fillna(0).astype(np.int64)

    out = out.copy()
    for opt_col in OPTIONAL_PERSON_COLUMNS:
        if opt_col not in out.columns:
            # Synthetic tables can identify subfamilies by PF_SEQ alone.
            if opt_col == "A_FAMNUM" and "A_FAMTYP" in out:
                out[opt_col] = out["PF_SEQ"].where(out["A_FAMTYP"] == 3, 0)
                continue
            # -1 marks family type and relationship as not recorded, so the
            # custom-unit head rule falls back to age (#24); 0 is a real
            # A_FAMREL code ("not in a family").
            out[opt_col] = (
                UNRECORDED_FAMILY_CODE if opt_col in FAMILY_CODE_COLUMNS else 0
            )
    for default_zero in (
        "COV",
        "MCARE",
        "MCAID",
        "PRIV",
        "PHIP_VAL",
        "PMED_VAL",
        "POTC_VAL",
        "SPM_WKXPNS",
        "SPM_CHILDCAREXPNS",
        "EIT_CRED",
        "ACTC_CRD",
        "SPM_WCOHABIT",
        "SPM_WFOSTER22",
        "SPM_WUI_LT15",
    ):
        if default_zero not in out.columns:
            out[default_zero] = 1 if default_zero == "COV" else 0

    out["split_unit_id"] = _split_unit_ids(out)
    is_relsub = out["FTYPE"] == 3
    if is_relsub.any() and out.loc[is_relsub, "PF1_FFPOS"].isna().any():
        raise ValueError(
            "Found related subfamily (FTYPE == 3) without a primary family."
        )
    opm_ffpos = np.where(
        is_relsub,
        out["PF1_FFPOS"].fillna(out["PF_SEQ"]),
        out["PF_SEQ"],
    ).astype(np.int64)

    out = out.copy()
    out["reference_year"] = int(reference_year)
    out["weight"] = out["MARSUPWT"].astype(np.float64) / 100.0
    out["opm_unit_id"] = (
        out["PH_SEQ"].astype(np.int64) * FAMILY_NUMBER_LIMIT + opm_ffpos
    )
    out["opm_ftotval"] = np.where(
        is_relsub, out["PF1_FTOTVAL"], out["FTOTVAL"]
    ).astype(np.int64)
    out["opm_fpovcut"] = np.where(
        is_relsub, out["PF1_FPOVCUT"], out["FPOVCUT"]
    ).astype(np.int64)
    out["opm_fpersons"] = np.where(
        is_relsub, out["PF1_FPERSONS"], out["FPERSONS"]
    ).astype(np.int64)
    out["opm_frelu18"] = np.where(
        is_relsub, out["PF1_FRELU18"], out["FRELU18"]
    ).astype(np.int64)

    # Bottom-up person-level sums from the 21 money-income components
    out["raw_earnings"] = (
        out[list(EARNINGS_COLUMNS)].sum(axis=1).astype(np.int64)
    )
    out["raw_other_income"] = (
        out[list(OTHER_INCOME_COLUMNS)].sum(axis=1).astype(np.int64)
    )
    out["raw21_income"] = (
        out["raw_earnings"] + out["raw_other_income"]
    ).astype(np.int64)

    # OPM unit reconstruction strictly from person records
    out["rec_pov_univ"] = (
        ~((out["FTYPE"] == 5) & (out["A_AGE"] < 15))
    ).astype(np.int64)
    out["rec_opm_nper"] = (
        out.groupby("opm_unit_id")["P_SEQ"].transform("count").astype(np.int64)
    )
    is_opm_head = (out["FTYPE"].isin([1, 4]) & (out["FAMREL"] == 1)) | out[
        "FTYPE"
    ].isin([2, 5])
    out["rec_opm_head_count"] = (
        is_opm_head.groupby(out["opm_unit_id"])
        .transform("sum")
        .astype(np.int64)
    )
    out["rec_opm_head_age"] = (
        out["A_AGE"]
        .where(is_opm_head, -1)
        .groupby(out["opm_unit_id"])
        .transform("max")
        .astype(np.int64)
    )
    is_rel_kid = (
        (out["A_AGE"] < 18)
        & (~out["FTYPE"].isin([2, 5]))
        & (~(out["FTYPE"].isin([1, 4]) & out["FAMREL"].isin([1, 2])))
    )
    out["rec_opm_relu18_raw"] = (
        is_rel_kid.groupby(out["opm_unit_id"])
        .transform("sum")
        .astype(np.int64)
    )
    out["rec_opm_relu18"] = np.minimum(out["rec_opm_relu18_raw"], 9)
    out["rec_opm_raw21_sum"] = (
        out.groupby("opm_unit_id")["raw21_income"]
        .transform("sum")
        .astype(np.int64)
    )
    out["rec_opm_ptotval_sum"] = (
        out.groupby("opm_unit_id")["PTOTVAL"].transform("sum").astype(np.int64)
    )
    out["rec_opm_threshold"] = lookup_opm_thresholds(
        out["rec_opm_nper"].to_numpy(),
        out["rec_opm_relu18"].to_numpy(),
        out["rec_opm_head_age"].to_numpy(),
        reference_year,
    ).astype(np.int64)
    out["rec_opm_poor"] = (
        out["rec_opm_raw21_sum"] < out["rec_opm_threshold"]
    ).astype(np.int64)

    # Cash transfer sub-totals at both OPM-unit and SPM-unit level (for cash toggles)
    for src_col, short in (
        ("SS_VAL", "ss"),
        ("SSI_VAL", "ssi"),
        ("PAW_VAL", "tanf"),
        ("UC_VAL", "ui"),
        ("WC_VAL", "wc"),
        ("CSP_VAL", "csp_rec"),
    ):
        out[f"opm_{short}"] = (
            out.groupby("opm_unit_id")[src_col]
            .transform("sum")
            .astype(np.int64)
        )
        out[f"spm_{short}"] = (
            out.groupby("SPM_ID")[src_col].transform("sum").astype(np.int64)
        )

    # SPM unit aggregations strictly from person records.
    # In RY 2019-2020, 6-22 units have top-coding/EIP adjustments between summed
    # person-level FEDTAX_AC/FICA and unit-level SPM_FEDTAX/SPM_FICA; use the
    # unit-level SPM tax totals in the resource identity so every year 2019-2025
    # reconciles to SPM_RESOURCES and SPM_POOR with zero mismatches.
    out["rec_spm_totval"] = (
        out.groupby("SPM_ID")["PTOTVAL"].transform("sum").astype(np.int64)
    )
    out["rec_spm_fedtax"] = out["SPM_FEDTAX"].astype(np.int64)
    out["rec_spm_sttax"] = out["SPM_STTAX"].astype(np.int64)
    out["rec_spm_fica"] = out["SPM_FICA"].astype(np.int64)
    out["rec_spm_fedtax_sum"] = (
        out.groupby("SPM_ID")["FEDTAX_AC"].transform("sum").astype(np.int64)
    )
    out["rec_spm_sttax_sum"] = (
        out.groupby("SPM_ID")["STATETAX_A"].transform("sum").astype(np.int64)
    )
    out["rec_spm_fica_sum"] = (
        out.groupby("SPM_ID")["FICA"].transform("sum").astype(np.int64)
    )
    out["spm_inkind_total"] = (
        out["SPM_SNAPSUB"]
        + out["SPM_CAPHOUSESUB"]
        + out["SPM_SCHLUNCH"]
        + out["SPM_ENGVAL"]
        + out["SPM_WICVAL"]
        + out["SPM_BBSUBVAL"]
    ).astype(np.int64)
    out["spm_refundable_credits"] = (
        out["SPM_FEDTAXBC"] - out["SPM_FEDTAX"]
    ).astype(np.int64)
    out["spm_other_credits"] = (
        out["spm_refundable_credits"] - out["SPM_EITC"] - out["SPM_ACTC"]
    ).astype(np.int64)
    out["spm_expenses_total"] = (
        out["SPM_CAPWKCCXPNS"] + out["SPM_MEDXPNS"] + out["SPM_CHILDSUPPD"]
    ).astype(np.int64)
    out["rec_spm_resources"] = (
        out["rec_spm_totval"]
        + out["spm_inkind_total"]
        - out["rec_spm_fedtax"]
        - out["rec_spm_sttax"]
        - out["rec_spm_fica"]
        - out["spm_expenses_total"]
    ).astype(np.int64)
    out["rec_spm_poor"] = (
        out["rec_spm_resources"] < out["SPM_POVTHRESHOLD"]
    ).astype(np.int64)

    # Five race/ethnicity groups that don't overlap and cover everyone. Census's
    # P60 race groups, White non-Hispanic aside, also count Hispanic people.
    race_code = out["PRDTRACE"].to_numpy(dtype=np.int64)
    hisp_code = out["PRDTHSP"].to_numpy(dtype=np.int64)
    is_hisp = hisp_code > 0
    out["is_hispanic"] = is_hisp.astype(np.int64)
    out["is_white_nh"] = ((~is_hisp) & (race_code == 1)).astype(np.int64)
    out["is_black_nh"] = ((~is_hisp) & (race_code == 2)).astype(np.int64)
    out["is_asian_nh"] = ((~is_hisp) & (race_code == 4)).astype(np.int64)
    out["is_other_nh"] = (
        (~is_hisp) & (~np.isin(race_code, [1, 2, 4])) & (race_code > 0)
    ).astype(np.int64)
    # Metro/non-metro status (GTMETSTA: 1=metropolitan, 2=non-metropolitan, 3=not identified)
    out["is_metro"] = (out["GTMETSTA"].to_numpy(dtype=np.int64) == 1).astype(
        np.int64
    )
    out["is_nonmetro"] = (
        out["GTMETSTA"].to_numpy(dtype=np.int64) == 2
    ).astype(np.int64)

    # Health-Inclusive Poverty Measure (HIPM) health-insurance need & benefit
    # using 51-state ACA SLCSP benchmarks + MA/DC age curves + per-person NY/VT rates + ACA 3-child (<21) cap
    # and statutory CMS Medicare Part B + Part D base premiums + CMS MA in-network MOOP caps
    hipm_cfg = load_hipm_benchmarks()
    yr_cfg = hipm_cfg["years"][str(reference_year)]
    mcare_annual = float(yr_cfg["medicare_benchmark_annual"])
    age_arr = out["A_AGE"].to_numpy(dtype=np.int64)
    fips_arr = out["GESTFIPS"].to_numpy(dtype=np.int64)
    medicare_age = pe_parameter(MEDICARE_ELIGIBILITY_AGE, reference_year)
    is_medicare = (age_arr >= medicare_age) | (out["MCARE"].to_numpy() == 1)
    is_medicaid = out["MCAID"].to_numpy() == 1
    is_insured = out["COV"].to_numpy() == 1
    aca_person_annual = lookup_state_aca_silver_annual(
        fips_arr, age_arr, reference_year
    )
    # Keep the uncapped benchmark so any sharing unit can rate its own
    # children, including children left out by the SPM unit's cap.
    out["hipm_person_hin_raw"] = np.where(
        is_medicare,
        mcare_annual,
        aca_person_annual,
    )
    out["hipm_aca_child"] = (~is_medicare) & (age_arr < ACA_CHILD_AGE_LIMIT)
    out["is_insured"] = is_insured.astype(np.int64)
    spm_health = _apply_aca_3child_cap(out, out["SPM_ID"])
    opm_health = _apply_aca_3child_cap(out, out["opm_unit_id"])

    # Non-premium MOOP (PMED_VAL + POTC_VAL), capped per insured person at statutory
    # annual ACA OOP max ($7,350-$9,450), statutory CMS Medicare Advantage in-network
    # MOOP cap ($6,700-$9,350), or $0 for Medicaid, CHIP, or other means-tested
    # coverage (MCAID == 1)
    moop_cap_noneld = float(yr_cfg["aca_oop_max_individual"])
    moop_cap_mcare = float(yr_cfg["medicare_ma_moop_cap_individual"])
    person_nonprem_moop = out["PMED_VAL"].to_numpy(dtype=np.float64) + out[
        "POTC_VAL"
    ].to_numpy(dtype=np.float64)
    person_moop_cap = np.where(
        is_medicaid,
        0.0,
        np.where(is_medicare, moop_cap_mcare, moop_cap_noneld),
    )
    person_hipm_nonprem = np.where(
        is_insured,
        np.minimum(person_nonprem_moop, person_moop_cap),
        person_nonprem_moop,
    )
    # Include both private/other premiums (PHIP_VAL) and Medicare Part B premiums (PEMCPREM),
    # as SPM_MEDXPNS does: it is the SPM unit's total of PHIP_VAL, PEMCPREM, PMED_VAL and POTC_VAL.
    person_prem = out["PHIP_VAL"].to_numpy(dtype=np.float64) + out[
        "PEMCPREM"
    ].to_numpy(dtype=np.float64)

    out["hipm_person_hin"] = spm_health["hin"]
    out["hipm_person_hib"] = spm_health["hib"]
    out["hipm_person_prem"] = person_prem
    out["hipm_person_nonprem_moop"] = person_hipm_nonprem
    out["hipm_unit_hin"] = out.groupby("SPM_ID")["hipm_person_hin"].transform(
        "sum"
    )
    out["hipm_unit_hib"] = out.groupby("SPM_ID")["hipm_person_hib"].transform(
        "sum"
    )
    out["hipm_unit_prem"] = out.groupby("SPM_ID")[
        "hipm_person_prem"
    ].transform("sum")
    out["hipm_unit_nonprem_moop"] = out.groupby("SPM_ID")[
        "hipm_person_nonprem_moop"
    ].transform("sum")
    out["person_moop_total"] = (
        out["PHIP_VAL"].to_numpy(dtype=np.float64)
        + out["PEMCPREM"].to_numpy(dtype=np.float64)
        + out["PMED_VAL"].to_numpy(dtype=np.float64)
        + out["POTC_VAL"].to_numpy(dtype=np.float64)
    )
    # Related-family (OPM unit) aggregations of person-level taxes, MOOP, and health flows
    out["opm_fedtax"] = (
        out.groupby("opm_unit_id")["FEDTAX_AC"]
        .transform("sum")
        .astype(np.int64)
    )
    out["opm_fedtax_bc"] = (
        out.groupby("opm_unit_id")["FEDTAX_BC"]
        .transform("sum")
        .astype(np.int64)
    )
    out["opm_eitc"] = (
        out.groupby("opm_unit_id")["EIT_CRED"]
        .transform("sum")
        .astype(np.int64)
    )
    out["opm_actc"] = (
        out.groupby("opm_unit_id")["ACTC_CRD"]
        .transform("sum")
        .astype(np.int64)
    )
    out["opm_other_credits"] = (
        (out["opm_fedtax_bc"] - out["opm_fedtax"])
        - out["opm_eitc"]
        - out["opm_actc"]
    ).astype(np.int64)
    out["opm_sttax"] = (
        out.groupby("opm_unit_id")["STATETAX_A"]
        .transform("sum")
        .astype(np.int64)
    )
    out["opm_fica"] = (
        out.groupby("opm_unit_id")["FICA"].transform("sum").astype(np.int64)
    )
    out["opm_moop"] = out.groupby("opm_unit_id")[
        "person_moop_total"
    ].transform("sum")
    opm_totals = opm_health.groupby(out["opm_unit_id"]).transform("sum")
    out["opm_unit_hin"] = opm_totals["hin"]
    out["opm_unit_hib"] = opm_totals["hib"]
    out["opm_unit_prem"] = out.groupby("opm_unit_id")[
        "hipm_person_prem"
    ].transform("sum")
    out["opm_unit_nonprem_moop"] = out.groupby("opm_unit_id")[
        "hipm_person_nonprem_moop"
    ].transform("sum")

    allocate_reported_dollars(out)
    return out.reset_index(drop=True)


def allocate_reported_dollars(out: pd.DataFrame) -> None:
    """Allocate household-reported SNAP and LIHEAP dollars to units, in place.

    HFDVAL and HENGVAL are household totals. Each SPM unit and related family
    gets the share its members make of the household, which keeps a
    multi-unit household from counting them twice.
    """
    hh_nper = (
        out.groupby("PH_SEQ")["P_SEQ"]
        .transform("count")
        .to_numpy(dtype=np.float64)
    )
    spm_share = out["SPM_NUMPER"].to_numpy(dtype=np.float64) / np.where(
        hh_nper > 0, hh_nper, 1.0
    )
    opm_share = out["rec_opm_nper"].to_numpy(dtype=np.float64) / np.where(
        hh_nper > 0, hh_nper, 1.0
    )
    hfd = out["HFDVAL"].to_numpy(dtype=np.float64)
    heng = out["HENGVAL"].to_numpy(dtype=np.float64)
    out["spm_reported_snap"] = np.round(hfd * spm_share).astype(np.int64)
    out["spm_reported_liheap"] = np.round(heng * spm_share).astype(np.int64)
    out["opm_reported_snap"] = np.round(hfd * opm_share).astype(np.int64)
    out["opm_reported_liheap"] = np.round(heng * opm_share).astype(np.int64)


def find_zip_member(archive: zipfile.ZipFile, filename: str) -> str:
    """Locate ``filename`` at root or inside a nested directory in ``archive``."""
    for name in archive.namelist():
        if name == filename or name.endswith(f"/{filename}"):
            return name
    raise KeyError(f"{filename!r} not found in archive {archive.filename}")


def corrected_extract_path(year: int) -> Path:
    return default_cache_dir() / CORRECTED_SPM_EXTRACTS[year]["file_name"]


def require_corrected_spm(df: pd.DataFrame, year: int) -> None:
    if year not in CORRECTED_SPM_EXTRACTS:
        return
    if not CORRECTED_COLUMNS.keys() <= set(df):
        meta = CORRECTED_SPM_EXTRACTS[year]
        raise ValueError(
            f"Corrected SPM values require {corrected_extract_path(year)} "
            f"from {meta['url']}."
        )
    for column in CORRECTED_COLUMNS:
        values = df[column].to_numpy(dtype=np.float64, na_value=np.nan)
        if not np.isfinite(values).all():
            raise ValueError(
                f"Expected finite {column} values from {corrected_extract_path(year)}."
            )


def attach_corrected_spm(
    df: pd.DataFrame, extract: pd.DataFrame
) -> pd.DataFrame:
    """Match Census's corrected file by person, keeping the survey order."""
    if len(df) != len(extract):
        raise ValueError("Corrected SPM row count differs from the survey")
    extract = extract.rename(columns=str.upper)
    keys = ["PH_SEQ", "PPPOS"]
    fields = [
        "SPM_ID",
        "SPM_POVTHRESHOLD",
        "SPM_CAPHOUSESUB",
        "SPM_RESOURCES",
        "SPM_GEOADJ",
        "SPM_POOR",
    ]
    match = df[keys].join(
        extract.rename(columns={"H_SEQ": "PH_SEQ"}).set_index(keys)[fields],
        on=keys,
        validate="1:1",
    )
    if not np.isfinite(match.to_numpy()).all():
        raise ValueError("Unmatched person or missing corrected SPM value")
    # Labels need not match, but each unit must map to exactly one in both files.
    units = pd.DataFrame(
        {"survey": df.SPM_ID, "extract": match.SPM_ID}
    ).drop_duplicates()
    if (
        units.isna().any().any()
        or units.survey.duplicated().any()
        or units.extract.duplicated().any()
    ):
        raise ValueError("Corrected SPM_ID groups differ from the survey")
    if match[fields].drop_duplicates().SPM_ID.duplicated().any():
        raise ValueError("Corrected SPM values vary within SPM_ID")

    threshold, resources = match.SPM_POVTHRESHOLD, match.SPM_RESOURCES
    for poor in (
        resources < threshold,
        resources.round(2) < threshold.round(2),
    ):
        if not match.SPM_POOR.eq(poor).all():
            raise ValueError(
                "Corrected SPM_POOR disagrees with resources and threshold"
            )
    subsidy = match.SPM_CAPHOUSESUB.round(2)
    # Census also changed resources for some units beyond the subsidy change.
    other = (
        resources.round(2) - (df.SPM_RESOURCES - df.SPM_CAPHOUSESUB + subsidy)
    ).round(2)
    if (
        not np.isfinite(other).all()
        or other.groupby(df.SPM_ID).nunique().gt(1).any()
    ):
        raise ValueError("Invalid change in other resources within SPM_ID")
    return df.assign(
        corrected_spm_threshold=threshold.round(2),
        corrected_housing_subsidy=subsidy,
        corrected_other_resources=other,
    )


def load_asec_microdata(
    reference_year: int,
    zip_path: Optional[Path] = None,
    download: bool = False,
) -> pd.DataFrame:
    """Load and assemble SHA-256 verified CPS ASEC microdata for ``reference_year``."""
    path = ensure_asec_zip(
        reference_year, zip_path=zip_path, download=download
    )
    sy = int(ASEC_RELEASES[reference_year]["survey_year"])
    yy = f"{sy % 100:02d}"
    want_person = set(PERSON_CORE_COLUMNS) | set(OPTIONAL_PERSON_COLUMNS)
    with zipfile.ZipFile(path) as archive:
        with archive.open(
            find_zip_member(archive, f"pppub{yy}.csv")
        ) as handle:
            persons = pd.read_csv(handle, usecols=lambda c: c in want_person)
        with archive.open(
            find_zip_member(archive, f"ffpub{yy}.csv")
        ) as handle:
            families = pd.read_csv(handle, usecols=list(FAMILY_COLUMNS))
        with archive.open(
            find_zip_member(archive, f"hhpub{yy}.csv")
        ) as handle:
            households = pd.read_csv(handle, usecols=list(HOUSEHOLD_COLUMNS))
    df = assemble_asec_microdata(
        persons, families, households, reference_year=reference_year
    )
    if reference_year in CORRECTED_SPM_EXTRACTS:
        path = corrected_extract_path(reference_year)
        if download or path.exists():
            _verified_file(
                path, CORRECTED_SPM_EXTRACTS[reference_year], download
            )
            df = attach_corrected_spm(df, pd.read_excel(path))
    return df


@dataclass(frozen=True)
class MicrodataAudit:
    """Row-by-row microdata identity verification counts for one ASEC year."""

    reference_year: int
    survey_year: int
    n_persons: int
    n_opm_universe: int
    n_opm_units: int
    n_spm_units: int
    pov_univ_mismatches: int
    opm_head_count_mismatches: int
    opm_nper_mismatches: int
    opm_relu18_mismatches: int
    person_pearnval_breakeven_count: int
    person_pearnval_unexplained_mismatches: int
    person_pothval_breakeven_count: int
    person_pothval_unexplained_mismatches: int
    person_ptotval_breakeven_count: int
    person_ptotval_unexplained_mismatches: int
    opm_ftotval_vs_raw21_mismatches: int
    opm_ftotval_vs_ptotval_mismatches: int
    opm_ftotval_vs_ptotval_max_abs_diff: int
    opm_threshold_matrix_mismatches: int
    opm_poor_mismatches: int
    opm_poor_ptotval_mismatches: int
    opm_pumf_perlis_disclosure_diffs: int
    spm_totval_mismatches: int
    spm_fedtax_mismatches: int
    spm_sttax_mismatches: int
    spm_fica_mismatches: int
    spm_resources_mismatches: int
    spm_poor_mismatches: int

    @property
    def all_core_zero(self) -> bool:
        core_fields = (
            self.pov_univ_mismatches,
            self.opm_head_count_mismatches,
            self.opm_nper_mismatches,
            self.opm_relu18_mismatches,
            self.person_pearnval_unexplained_mismatches,
            self.person_pothval_unexplained_mismatches,
            self.person_ptotval_unexplained_mismatches,
            self.opm_ftotval_vs_raw21_mismatches,
            self.opm_threshold_matrix_mismatches,
            self.opm_poor_mismatches,
            self.opm_poor_ptotval_mismatches,
            self.spm_totval_mismatches,
            self.spm_fedtax_mismatches,
            self.spm_sttax_mismatches,
            self.spm_fica_mismatches,
            self.spm_resources_mismatches,
            self.spm_poor_mismatches,
        )
        return all(x == 0 for x in core_fields)

    def to_dict(self) -> Dict[str, object]:
        d = asdict(self)
        d["all_core_zero"] = self.all_core_zero
        return d


def _breakeven_check(
    reported: pd.Series, raw_sum: pd.Series, has_nonzero: pd.Series
) -> Tuple[int, int]:
    diff = reported != raw_sum
    is_sentinel = diff & (raw_sum == 0) & has_nonzero & (reported == 1)
    unexplained = diff & (~is_sentinel)
    return int(is_sentinel.sum()), int(unexplained.sum())


def verify_microdata_identities(df: pd.DataFrame) -> MicrodataAudit:
    """Audit every OPM and SPM microdata arithmetic identity row by row."""
    ref_year = int(df["reference_year"].iloc[0])
    in_u = df["POV_UNIV"] == 1

    has_earn = (df[list(EARNINGS_COLUMNS)] != 0).any(axis=1)
    pearn_be, pearn_unexp = _breakeven_check(
        df["PEARNVAL"], df["raw_earnings"], has_earn
    )
    has_oth = (df[list(OTHER_INCOME_COLUMNS)] != 0).any(axis=1)
    poth_be, poth_unexp = _breakeven_check(
        df["POTHVAL"], df["raw_other_income"], has_oth
    )
    has_any = has_earn | has_oth
    ptot_be, ptot_unexp = _breakeven_check(
        df["PTOTVAL"], df["raw21_income"], has_any
    )

    ptot_ftot_diff = (
        df.loc[in_u, "rec_opm_ptotval_sum"] - df.loc[in_u, "opm_ftotval"]
    ).abs()
    arith_opm_poor = (
        df.loc[in_u, "opm_ftotval"] < df.loc[in_u, "opm_fpovcut"]
    ).astype(np.int64)
    perlis_poor = (df.loc[in_u, "PERLIS"] == 1).astype(np.int64)
    ptot_poor = (
        df.loc[in_u, "rec_opm_ptotval_sum"] < df.loc[in_u, "rec_opm_threshold"]
    ).astype(np.int64)

    return MicrodataAudit(
        reference_year=ref_year,
        survey_year=ref_year + 1,
        n_persons=int(len(df)),
        n_opm_universe=int(in_u.sum()),
        n_opm_units=int(df.loc[in_u, "opm_unit_id"].nunique()),
        n_spm_units=int(df["SPM_ID"].nunique()),
        pov_univ_mismatches=int((df["rec_pov_univ"] != df["POV_UNIV"]).sum()),
        opm_head_count_mismatches=int(
            (df.loc[in_u, "rec_opm_head_count"] != 1).sum()
        ),
        opm_nper_mismatches=int(
            (
                df.loc[in_u, "rec_opm_nper"] != df.loc[in_u, "opm_fpersons"]
            ).sum()
        ),
        opm_relu18_mismatches=int(
            (
                df.loc[in_u, "rec_opm_relu18"] != df.loc[in_u, "opm_frelu18"]
            ).sum()
        ),
        person_pearnval_breakeven_count=pearn_be,
        person_pearnval_unexplained_mismatches=pearn_unexp,
        person_pothval_breakeven_count=poth_be,
        person_pothval_unexplained_mismatches=poth_unexp,
        person_ptotval_breakeven_count=ptot_be,
        person_ptotval_unexplained_mismatches=ptot_unexp,
        opm_ftotval_vs_raw21_mismatches=int(
            (
                df.loc[in_u, "rec_opm_raw21_sum"]
                != df.loc[in_u, "opm_ftotval"]
            ).sum()
        ),
        opm_ftotval_vs_ptotval_mismatches=int((ptot_ftot_diff != 0).sum()),
        opm_ftotval_vs_ptotval_max_abs_diff=(
            int(ptot_ftot_diff.max()) if len(ptot_ftot_diff) else 0
        ),
        opm_threshold_matrix_mismatches=int(
            (
                df.loc[in_u, "rec_opm_threshold"]
                != df.loc[in_u, "opm_fpovcut"]
            ).sum()
        ),
        opm_poor_mismatches=int(
            (df.loc[in_u, "rec_opm_poor"] != arith_opm_poor).sum()
        ),
        opm_poor_ptotval_mismatches=int((ptot_poor != arith_opm_poor).sum()),
        opm_pumf_perlis_disclosure_diffs=int(
            (arith_opm_poor != perlis_poor).sum()
        ),
        spm_totval_mismatches=int(
            (df["rec_spm_totval"] != df["SPM_TOTVAL"]).sum()
        ),
        spm_fedtax_mismatches=int(
            (df["rec_spm_fedtax"] != df["SPM_FEDTAX"]).sum()
        ),
        spm_sttax_mismatches=int(
            (df["rec_spm_sttax"] != df["SPM_STTAX"]).sum()
        ),
        spm_fica_mismatches=int((df["rec_spm_fica"] != df["SPM_FICA"]).sum()),
        spm_resources_mismatches=int(
            (df["rec_spm_resources"] != df["SPM_RESOURCES"]).sum()
        ),
        spm_poor_mismatches=int((df["rec_spm_poor"] != df["SPM_POOR"]).sum()),
    )
