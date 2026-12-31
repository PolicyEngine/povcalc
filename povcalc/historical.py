"""Historical CPS ASEC (2009-2017) + Census SPM research file loader and auditor.

Extends povcalc's verified public-use microdata pipeline back nine years to
reference years 2009-2017 (survey years 2010-2018), pairing Census's fixed-width
CPS ASEC public-use files with Census's public-use SPM Research Files
(`spmresearch2009new.dta` through `spmresearch2017.dta`), all pinned by SHA-256.

Verifies row-by-row `diff == 0` identities on `SPM_TOTVAL` (cross-file sum of
fixed-width `PTOTVAL`), `SPM_RESOURCES` (including 2009 Economic Recovery
Payments `FERP_VAL`), `SPM_POOR`, `SPM_POVTHRESHOLD`, and Official+ poverty
(`FTOTVAL < FPOVCUT`), plus `SPM_FEDTAX` (including 2009-2010 Making Work Pay
`SPM_MWP`, within the $1.00 whole-dollar rounding tolerance of `spmu_fedtaxbc`
in 2012-2013), and reconstructs Census `TAX_ID` units for historical
`PolicyEngine/taxsim` overlays.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd

from .asec import (
    FAMILY_NUMBER_LIMIT,
    HOUSEHOLD_NUMBER_LIMIT,
    _id_values,
    _sha256_file,
    dependent_ancestors,
    taxsim_dependent_ages,
    unlisted_survivor_income,
)
from .reference import pe_parameter

HISTORICAL_YEARS: Tuple[int, ...] = (
    2009,
    2010,
    2011,
    2012,
    2013,
    2014,
    2015,
    2016,
    2017,
)

# Exact 2-adult, 2-child BLS/Census SPM base thresholds for 2009-2017
# (Census Supplemental Poverty Measure README, Table on p. 19; verified to
# 0.0000 max error against SPMu_PovThreshold / (SPMu_EquivScale * SPMu_GeoAdj)).
HISTORICAL_SPM_BASE_THRESHOLDS: Dict[int, Dict[int, float]] = {
    2009: {1: 24450.0, 2: 20298.0, 3: 23874.0},
    2010: {1: 25018.0, 2: 20590.0, 3: 24391.0},
    2011: {1: 25703.0, 2: 21175.0, 3: 25222.0},
    2012: {1: 25784.0, 2: 21400.0, 3: 25105.0},
    2013: {1: 25639.0, 2: 21397.0, 3: 25144.0},
    2014: {1: 25844.0, 2: 21380.0, 3: 25460.0},
    2015: {1: 25930.0, 2: 21806.0, 3: 25583.0},
    2016: {1: 26336.0, 2: 22298.0, 3: 26104.0},
    2017: {1: 27085.0, 2: 23261.0, 3: 27005.0},
}

_CPS_BASE = "https://www2.census.gov/programs-surveys/cps/datasets"
_SPM_BASE = (
    "https://www2.census.gov/programs-surveys/supplemental-poverty-measure/"
    "datasets/spm"
)
_DATA_DIR = Path(__file__).resolve().parent / "data"

HISTORICAL_RELEASES: Dict[int, Dict[str, object]] = {
    2009: {
        "survey_year": 2010,
        "asec_file": "asec2010_pubuse.dat.gz",
        "asec_url": f"{_CPS_BASE}/2010/march/asec2010_pubuse.dat.gz",
        "asec_sha256": (
            "48e51537515e2e4361504538bad52fbc56880c8888336bfaf093729eeec85cda"
        ),
        "dd_file": None,  # Uses packaged povcalc/data/asec2010_layout.json
        "dd_url": None,
        "dd_sha256": None,
        "spm_file": "spmresearch2009new.dta",
        "spm_url": f"{_SPM_BASE}/spmresearch2009new.dta",
        "spm_sha256": (
            "999956fa6900060df11075885b1da9d3bf3e1278721c7353a22d6c65074041d3"
        ),
    },
    2010: {
        "survey_year": 2011,
        "asec_file": "asec2011_pubuse.dat.gz",
        "asec_url": f"{_CPS_BASE}/2011/march/asec2011_pubuse.dat.gz",
        "asec_sha256": (
            "a174402d74234174896476648a60a8f63259ca11394b8ba30eba66482952885e"
        ),
        "dd_file": "asec2011_pubuse.dd.txt",
        "dd_url": f"{_CPS_BASE}/2011/march/asec2011_pubuse.dd.txt",
        "dd_sha256": (
            "9ec14c2a11c6d511eb6ec7dd64187ccbe1cb62a6cba89b64460c2321e2b8a43e"
        ),
        "spm_file": "spmresearch2010new.dta",
        "spm_url": f"{_SPM_BASE}/spmresearch2010new.dta",
        "spm_sha256": (
            "d7f3d07d09dc1c9b37d24f6aa4f2227689cba53e0660cf58525add636a78defc"
        ),
    },
    2011: {
        "survey_year": 2012,
        "asec_file": "asec2012_pubuse.dat.gz",
        "asec_url": f"{_CPS_BASE}/2012/march/asec2012_pubuse.dat.gz",
        "asec_sha256": (
            "f9f8e49a84f725aa5e6180e8d843aee212891431f87c7db4009fa70af9bd8d1c"
        ),
        "dd_file": "asec2012early_pubuse.dd.txt",
        "dd_url": f"{_CPS_BASE}/2012/march/asec2012early_pubuse.dd.txt",
        "dd_sha256": (
            "e0bfbb33be51645eeca85ed78b5b34671e8fb581f1bfcdc557c74a83f2ed0ff5"
        ),
        "spm_file": "spmresearch2011new.dta",
        "spm_url": f"{_SPM_BASE}/spmresearch2011new.dta",
        "spm_sha256": (
            "e39e65013a10a387d8d733e1b21c72774f59b17b3fbdd6493eea4e99f8625f3c"
        ),
    },
    2012: {
        "survey_year": 2013,
        "asec_file": "asec2013_pubuse.dat.gz",
        "asec_url": f"{_CPS_BASE}/2013/march/asec2013_pubuse.dat.gz",
        "asec_sha256": (
            "567308e2c0862f6129b07c822c9ebe2f353fc5e7e9fd31f35fda31cfd428852f"
        ),
        "dd_file": "asec2013early_pubuse.dd.txt",
        "dd_url": f"{_CPS_BASE}/2013/march/asec2013early_pubuse.dd.txt",
        "dd_sha256": (
            "58dc1f14ad13c3c0cc851b43c814ac3de23313a2c7aa3adf8f6f6a02114ea56d"
        ),
        "spm_file": "spmresearch2012new.dta",
        "spm_url": f"{_SPM_BASE}/spmresearch2012new.dta",
        "spm_sha256": (
            "d61efd436ca547042bc4dbf9f5d6252e4d6b2ffc6cd898c355762176fe377d92"
        ),
    },
    2013: {
        "survey_year": 2014,
        "asec_file": "asec2014_pubuse_tax_fix_5x8_2017.dat.gz",
        "asec_url": (
            f"{_CPS_BASE}/2014/march/asec2014_pubuse_tax_fix_5x8_2017.dat.gz"
        ),
        "asec_sha256": (
            "9199c0859762cad52c31a8928d2193554541386e750b02dd5bd0a9fc75bc2515"
        ),
        "dd_file": "asec2014early_pubuse.dd.txt",
        "dd_url": f"{_CPS_BASE}/2014/march/asec2014early_pubuse.dd.txt",
        "dd_sha256": (
            "4978c5efc08690fa219166b3a021f041b436243efff91dd68db303eef8d73633"
        ),
        "spm_file": "spmresearch2013new.dta",
        "spm_url": f"{_SPM_BASE}/spmresearch2013new.dta",
        "spm_sha256": (
            "fbc30e7535700be3b48777b04891a9426ee9647733caf802306a91042f48ea92"
        ),
    },
    2014: {
        "survey_year": 2015,
        "asec_file": "asec2015_pubuse.dat.gz",
        "asec_url": f"{_CPS_BASE}/2015/march/asec2015_pubuse.dat.gz",
        "asec_sha256": (
            "a770f968db6b294cde4ad4df07d8f2a4a19e62d637e09a8773186f73d21b322d"
        ),
        "dd_file": "asec2015early_pubuse.dd.txt",
        "dd_url": f"{_CPS_BASE}/2015/march/asec2015early_pubuse.dd.txt",
        "dd_sha256": (
            "131535ff2206f1cbe6b7f1fe3e64c7f47051c1ed2e3db970dc3790905fd9a8fe"
        ),
        "spm_file": "spmresearch2014.dta",
        "spm_url": f"{_SPM_BASE}/spmresearch2014.dta",
        "spm_sha256": (
            "c1b771a759b1a5341f1517ae00b5b2a3cdec31be532e02649bcd684d4326d724"
        ),
    },
    2015: {
        "survey_year": 2016,
        "asec_file": "asec2016_pubuse_v3.dat.gz",
        "asec_url": f"{_CPS_BASE}/2016/march/asec2016_pubuse_v3.dat.gz",
        "asec_sha256": (
            "25cf5a6fd39c8eb4a10cf95d2adf6957775cf8c861fb01ffddf6478946cfa884"
        ),
        "dd_file": "asec2016_pubuse.dd.txt",
        "dd_url": f"{_CPS_BASE}/2016/march/asec2016_pubuse.dd.txt",
        "dd_sha256": (
            "0d4d8e4711b8157aee436cd068ccf0820a40b2abe583a38c21852d8f3767b3df"
        ),
        "spm_file": "spmresearch2015.dta",
        "spm_url": f"{_SPM_BASE}/spmresearch2015.dta",
        "spm_sha256": (
            "2a09de43f31b3d0bed909283519617503f3d8cb3f4d7841e3f348faa609d088c"
        ),
    },
    2016: {
        "survey_year": 2017,
        "asec_file": "asec2017_pubuse.dat.gz",
        "asec_url": f"{_CPS_BASE}/2017/march/asec2017_pubuse.dat.gz",
        "asec_sha256": (
            "9bd27168a8da621431a8e2b55556d0d8fc4c921167ed65f56683fbe07b258218"
        ),
        "dd_file": "08ASEC2017_Data_Dict_Full.txt",
        "dd_url": f"{_CPS_BASE}/2017/march/08ASEC2017_Data_Dict_Full.txt",
        "dd_sha256": (
            "0e9ff2ee6bf50acbbe182d861f94d372afdd3c5d6c81ae8c03873cf7855c1ccc"
        ),
        "spm_file": "spmresearch2016.dta",
        "spm_url": f"{_SPM_BASE}/spmresearch2016.dta",
        "spm_sha256": (
            "788580a53608987844d44fd734ae5068b9e3f0212f53cf54e713783136204e9a"
        ),
    },
    2017: {
        "survey_year": 2018,
        "asec_file": "asec2018_pubuse.dat.gz",
        "asec_url": f"{_CPS_BASE}/2018/march/asec2018_pubuse.dat.gz",
        "asec_sha256": (
            "dbf453e91c32935651cb6bf71e45c947af2b8875f4af75efe218ad1943d1496c"
        ),
        "dd_file": "08ASEC2018_Data_Dict_Full.txt",
        "dd_url": f"{_CPS_BASE}/2018/march/08ASEC2018_Data_Dict_Full.txt",
        "dd_sha256": (
            "eb6ad973a5a1da618d2e7d3938bcafc83ab95e44d0d791318360c1d612258838"
        ),
        "spm_file": "spmresearch2017.dta",
        "spm_url": f"{_SPM_BASE}/spmresearch2017.dta",
        "spm_sha256": (
            "81ff21752c261af833f025d7178a7d1d9834146fea699d9df4ca81440ffbffb9"
        ),
    },
}

HISTORICAL_PERSON_FIELDS: Tuple[str, ...] = tuple(
    """
    PH_SEQ PF_SEQ PPPOS A_LINENO A_SPOUSE PELNMOM PELNDAD
    A_AGE A_SEX A_HSCOL A_FTPT RSNNOTW RESNSSI1 RESNSSI2
    A_FAMTYP A_FAMREL PERRP FAMREL POV_UNIV PERLIS PTOTVAL PEARNVAL POTHVAL
    WSAL_VAL SEMP_VAL FRSE_VAL UC_VAL WC_VAL SS_VAL SSI_VAL PAW_VAL VET_VAL
    SRVS_VAL DSAB_VAL RET_VAL1 RET_VAL2 RET_SC1 RET_SC2 RTM_VAL SUR_SC1 SUR_SC2
    SUR_VAL1 SUR_VAL2 DIS_SC1 DIS_SC2 DIS_VAL1 DIS_VAL2 INT_VAL DIV_VAL
    RNT_VAL ED_VAL CSP_VAL ALM_VAL FIN_VAL OI_VAL OI_OFF RESNSS1 RESNSS2
    DEP_STAT FILESTAT FEDTAX_AC FEDTAX_BC EIT_CRED ACTC_CRD STATETAX_AC
    STATETAX_A FICA MARSUPWT PRDTRACE PRDTHSP
    """.split()
)

# Fields absent in specific historical years (SY2010 omits POV_UNIV; SY2015+
# replaced ALM_VAL with OI_OFF == 20; SY2016 uses STATETAX_A vs STATETAX_AC;
# some synthetic frames omit RESNSS/school/parent columns).
OPTIONAL_HISTORICAL_PERSON_FIELDS = frozenset(
    {
        "POV_UNIV",
        "ALM_VAL",
        "STATETAX_A",
        "STATETAX_AC",
        "RESNSSI1",
        "RESNSSI2",
        "RESNSS1",
        "RESNSS2",
        "A_HSCOL",
        "A_FTPT",
        "PELNMOM",
        "PELNDAD",
    }
)

HISTORICAL_HOUSEHOLD_FIELDS: Tuple[str, ...] = (
    "H_SEQ",
    "GESTFIPS",
    "GTMETSTA",
    "HFDVAL",
    "HENGVAL",
)

# Exact inverse of NBER TAXSIM SOI state codes (1=AL..51=WY)
_FIPS_TO_SOI: Dict[int, int] = {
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


def default_historical_cache_dir() -> Path:
    env = os.environ.get("POVCALC_HISTORICAL_CACHE")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "spm-calculator" / "cps-asec-historical"


def _ensure_pinned_file(
    path: Path, url: str, expected_sha256: str, download: bool = False
) -> Path:
    if not path.exists():
        if not download:
            raise FileNotFoundError(
                f"{path} not found. Download {url} there, or pass download=True."
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(path.suffix + ".part")
        urllib.request.urlretrieve(url, partial)
        digest = _sha256_file(partial)
        if digest != expected_sha256:
            partial.unlink(missing_ok=True)
            raise ValueError(
                f"Downloaded {url} has SHA-256 {digest}, expected {expected_sha256}."
            )
        partial.replace(path)
    digest = _sha256_file(path)
    if digest != expected_sha256:
        raise ValueError(
            f"{path} has SHA-256 {digest}, expected {expected_sha256}."
        )
    return path


def parse_asec_data_dictionary(
    path: Path | str,
) -> Dict[str, Dict[str, Tuple[int, int]]]:
    """Parse a Census CPS ASEC fixed-width data dictionary (`.dd.txt` or JSON).

    Normalizes hyphenated pre-2016 names (e.g. ``PH-SEQ``) to underscored
    uppercase names (``PH_SEQ``) and returns 0-based ``(start, end)`` slices
    keyed by record type (``H``, ``F``, ``P``).
    """
    path = Path(path)
    if path.suffix == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))["records"]
        return {
            rec: {k: (int(v[0]), int(v[1])) for k, v in fields.items()}
            for rec, fields in raw.items()
        }
    text = path.read_text(encoding="latin-1")
    sections: Dict[str, Dict[str, Tuple[int, int]]] = {
        "H": {},
        "F": {},
        "P": {},
    }
    current: Optional[str] = None
    for line in text.splitlines():
        match = re.match(r"^D\s+(\S+)\s+(\d+)\s+(\d+)", line)
        if not match:
            continue
        name = match.group(1).replace("-", "_").upper()
        length, start = int(match.group(2)), int(match.group(3))
        if name == "HRECORD":
            current = "H"
        elif name == "FRECORD":
            current = "F"
        elif name == "PRECORD":
            current = "P"
        if current and name != "FILLER":
            sections[current][name] = (start - 1, start - 1 + length)
    return sections


def parse_fixed_width_asec(
    dat_gz_path: Path | str,
    layout: Dict[str, Dict[str, Tuple[int, int]]],
    person_fields: Tuple[str, ...] = HISTORICAL_PERSON_FIELDS,
    household_fields: Tuple[str, ...] = HISTORICAL_HOUSEHOLD_FIELDS,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Read person (`3`) and household (`1`) records from a gzipped ASCII ASEC."""
    dat_gz_path = Path(dat_gz_path)
    missing_p = [
        col
        for col in person_fields
        if col not in layout["P"]
        and col not in OPTIONAL_HISTORICAL_PERSON_FIELDS
    ]
    missing_h = [col for col in household_fields if col not in layout["H"]]
    if missing_p or missing_h:
        raise KeyError(
            f"Layout missing required fields: person={missing_p}, "
            f"household={missing_h}"
        )
    p_slices = [
        (col, *layout["P"][col]) for col in person_fields if col in layout["P"]
    ]
    h_slices = [
        (col, *layout["H"][col])
        for col in household_fields
        if col in layout["H"]
    ]
    p_max_end = max((e for _, _, e in p_slices), default=0)
    h_max_end = max((e for _, _, e in h_slices), default=0)
    p_rows = []
    h_rows = []
    opener = gzip.open if dat_gz_path.suffix == ".gz" else open
    with opener(dat_gz_path, "rb") as handle:
        for line_no, raw_line in enumerate(handle, start=1):
            line = raw_line.rstrip(b"\r\n")
            rec = line[:1]
            if rec == b"3":
                if len(line) < p_max_end:
                    raise ValueError(
                        f"{dat_gz_path}:{line_no}: truncated person record "
                        f"({len(line)} < {p_max_end} bytes)"
                    )
                p_rows.append([int(line[s:e]) for _, s, e in p_slices])
            elif rec == b"1":
                if len(line) < h_max_end:
                    raise ValueError(
                        f"{dat_gz_path}:{line_no}: truncated household record "
                        f"({len(line)} < {h_max_end} bytes)"
                    )
                h_rows.append([int(line[s:e]) for _, s, e in h_slices])
    pp = pd.DataFrame(p_rows, columns=[col for col, _, _ in p_slices])
    hh = pd.DataFrame(h_rows, columns=[col for col, _, _ in h_slices])
    return pp, hh


def reconstruct_legacy_tax_units(df: pd.DataFrame) -> pd.Series:
    """Reconstruct Census tax unit IDs (`TAX_ID`) for pre-2019 legacy CPS ASEC.

    Legacy CPS ASEC omits `TAX_ID` but gives each person's line number
    (`A_LINENO`), spouse line (`A_SPOUSE`), filing status (`FILESTAT`), and
    claiming filer line (`DEP_STAT`, 0 for nondependents). Joint filers
    (`FILESTAT` in {1, 2, 3}) pair only with a reciprocal joint-filing
    nondependent spouse (anchored on the spouse with lower `P_SEQ`, or lower
    `A_LINENO` if `P_SEQ` is absent); dependents resolve 1-hop via `DEP_STAT`.
    On the 2018-2025 files, which publish `TAX_ID`, these rules give all
    1,221,587 people the ID that Census does. The 2009-2017 files have no
    `TAX_ID` to check against.
    """
    ph_seq = _id_values(df["PH_SEQ"], HOUSEHOLD_NUMBER_LIMIT)
    lineno = _id_values(df["A_LINENO"], FAMILY_NUMBER_LIMIT)
    if len(lineno) and int(lineno.min()) < 1:
        raise ValueError("A_LINENO must contain integers in [1, 100)")
    spouse_line = _id_values(df["A_SPOUSE"], FAMILY_NUMBER_LIMIT)
    dep_stat = _id_values(df["DEP_STAT"], FAMILY_NUMBER_LIMIT)
    if pd.MultiIndex.from_arrays([ph_seq, lineno]).has_duplicates:
        raise ValueError("Duplicate (PH_SEQ, A_LINENO) keys in microdata")

    is_dep = dep_stat > 0
    joint_cand = (
        (~is_dep)
        & df["FILESTAT"].isin([1, 2, 3]).to_numpy()
        & (spouse_line > 0)
    )
    cand_spouse = dict(
        zip(
            zip(ph_seq[joint_cand], lineno[joint_cand]),
            spouse_line[joint_cand],
        )
    )
    joint_filer = np.fromiter(
        (
            bool(jc and cand_spouse.get((int(h), int(s))) == int(ln))
            for jc, h, ln, s in zip(joint_cand, ph_seq, lineno, spouse_line)
        ),
        dtype=bool,
        count=len(df),
    )
    if "P_SEQ" in df.columns:
        pseq = df["P_SEQ"].to_numpy(dtype=np.int64)
        pseq_map = dict(zip(zip(ph_seq, lineno), pseq))
        sp_pseq = np.fromiter(
            (
                pseq_map.get((int(h), int(s)), np.iinfo(np.int64).max)
                for h, s in zip(ph_seq, spouse_line)
            ),
            dtype=np.int64,
            count=len(df),
        )
        filer_anchor = np.where(
            joint_filer & (sp_pseq < pseq), spouse_line, lineno
        )
    else:
        filer_anchor = np.where(
            joint_filer, np.minimum(lineno, spouse_line), lineno
        )
    tax_id = pd.Series(
        ph_seq * FAMILY_NUMBER_LIMIT + filer_anchor,
        index=df.index,
        dtype=np.int64,
    )

    filer_map = pd.Series(
        tax_id[~is_dep].to_numpy(),
        index=pd.MultiIndex.from_arrays([ph_seq[~is_dep], lineno[~is_dep]]),
    )
    dep_mapped = pd.Series(
        pd.MultiIndex.from_arrays([ph_seq[is_dep], dep_stat[is_dep]]).map(
            filer_map
        ),
        index=df.index[is_dep],
    )
    fallback = ph_seq[is_dep] * FAMILY_NUMBER_LIMIT + dep_stat[is_dep]
    tax_id.loc[is_dep] = dep_mapped.fillna(
        pd.Series(fallback, index=df.index[is_dep])
    ).astype(np.int64)

    nondep_sizes = df.loc[~is_dep].groupby(tax_id[~is_dep]).size()
    if len(nondep_sizes) and int(nondep_sizes.max()) > 2:
        raise ValueError(
            f"Reconstructed tax unit has {int(nondep_sizes.max())} nondependents"
        )
    return tax_id


def load_historical_asec_microdata(
    reference_year: int,
    cache_dir: Optional[Path] = None,
    download: bool = False,
) -> pd.DataFrame:
    """Load and merge 2009-2017 CPS ASEC ASCII + Census SPM Research `.dta`."""
    if reference_year not in HISTORICAL_RELEASES:
        raise ValueError(
            f"Unsupported historical reference year {reference_year}; "
            f"expected one of {HISTORICAL_YEARS}"
        )
    meta = HISTORICAL_RELEASES[reference_year]
    folder = (
        Path(cache_dir).expanduser()
        if cache_dir is not None
        else default_historical_cache_dir()
    )
    asec_path = _ensure_pinned_file(
        folder / str(meta["asec_file"]),
        str(meta["asec_url"]),
        str(meta["asec_sha256"]),
        download=download,
    )
    spm_path = _ensure_pinned_file(
        folder / str(meta["spm_file"]),
        str(meta["spm_url"]),
        str(meta["spm_sha256"]),
        download=download,
    )
    if meta["dd_file"] is None:
        dd_path = _DATA_DIR / "asec2010_layout.json"
    else:
        dd_path = _ensure_pinned_file(
            folder / str(meta["dd_file"]),
            str(meta["dd_url"]),
            str(meta["dd_sha256"]),
            download=download,
        )

    layout = parse_asec_data_dictionary(dd_path)
    pp, hh = parse_fixed_width_asec(asec_path, layout)
    spm = pd.read_stata(spm_path)
    spm.columns = [c.lower() for c in spm.columns]

    # Normalize year-specific column variants
    if "STATETAX_A" not in pp and "STATETAX_AC" in pp:
        pp["STATETAX_A"] = pp["STATETAX_AC"]
    if "POV_UNIV" not in pp:
        # SY2010 omits POV_UNIV; Census official poverty universe excludes
        # unrelated individuals under age 15 (A_FAMTYP == 5 & A_AGE < 15).
        pp["POV_UNIV"] = (
            ~((pp["A_FAMTYP"] == 5) & (pp["A_AGE"] < 15))
        ).astype(np.int64)
    for col in ("ALM_VAL", "RESNSS1", "RESNSS2", "A_HSCOL", "A_FTPT"):
        if col not in pp:
            pp[col] = 0
    pp["PEPAR1"] = pp["PELNMOM"] if "PELNMOM" in pp else -1
    pp["PEPAR2"] = pp["PELNDAD"] if "PELNDAD" in pp else -1

    df = pp.merge(
        hh.rename(columns={"H_SEQ": "PH_SEQ"}),
        on="PH_SEQ",
        how="left",
        validate="many_to_one",
    ).merge(
        spm,
        left_on=["PH_SEQ", "PPPOS"],
        right_on=["h_seq", "pppos"],
        how="inner",
        validate="1:1",
    )
    if len(df) != len(pp) or len(df) != len(spm):
        raise ValueError(
            f"RY{reference_year} merge mismatch: ASEC={len(pp)}, "
            f"SPM={len(spm)}, merged={len(df)}"
        )

    # Map SPM Research columns onto canonical povcalc names
    rename_spm = {
        "spmu_id": "SPM_ID",
        "spmu_poor": "SPM_POOR",
        "spmu_povthreshold": "SPM_POVTHRESHOLD",
        "spmu_equivscale": "SPM_EQUIVSCALE",
        "spmu_geoadj": "SPM_GEOADJ",
        "spmu_numper": "SPM_NUMPER",
        "spmu_numkids": "SPM_NUMKIDS",
        "spmu_numadults": "SPM_NUMADULTS",
        "spmu_tenmortstatus": "SPM_TENMORTSTATUS",
        "spmu_resources": "SPM_RESOURCES",
        "spmu_totval": "SPM_TOTVAL",
        "spmu_snapsub": "SPM_SNAPSUB",
        "spmu_caphousesub": "SPM_CAPHOUSESUB",
        "spmu_schlunch": "SPM_SCHLUNCH",
        "spmu_engval": "SPM_ENGVAL",
        "spmu_wicval": "SPM_WICVAL",
        "spmu_fedtax": "SPM_FEDTAX",
        "spmu_fedtaxbc": "SPM_FEDTAXBC",
        "spmu_eitc": "SPM_EITC",
        "spmu_actc": "SPM_ACTC",
        "spmu_fica": "SPM_FICA",
        "spmu_sttax": "SPM_STTAX",
        "spmu_childsuppd": "SPM_CHILDSUPPD",
        "spmu_capwknchcarexpns": "SPM_CAPWKCCXPNS",
        "spmu_wkxpns": "SPM_WKXPNS",
        "spmu_childcare": "SPM_CHILDCAREXPNS",
        "spmu_medoopnmcareb": "SPM_MEDXPNS",
        "spmu_hage": "SPM_HAGE",
        "spmu_wcohabit": "SPM_WCOHABIT",
        "spmu_wui_lt15": "SPM_WUI_LT15",
        "famhead": "SPM_HEAD",
        "poor": "OPM_PLUS_POOR",
        "ftotval": "FTOTVAL",
        "fpovcut": "FPOVCUT",
    }
    df = df.rename(columns=rename_spm)
    df["SPM_MWP"] = df["spmu_mwp"].astype(float) if "spmu_mwp" in df else 0.0
    df["FERP_VAL"] = df["ferp_val"].astype(float) if "ferp_val" in df else 0.0
    df["P_SEQ"] = df["PPPOS"] - 40
    df["TAX_ID"] = reconstruct_legacy_tax_units(df)
    df["reference_year"] = int(reference_year)
    # In 2009-2010, SPM Research files carry 2010-Census-control revised weights
    # (`marsupwt`), while legacy ASEC carries original 2000-Census weights
    # (`MARSUPWT`). `weight` uses the SPM Research weight so weighted SPM
    # counts match Census README Table 1 exactly. Census's SPM series uses the
    # 2010 controls from its first year, 2009, and its official series from
    # 2010 (P60-283 Table B-2, note 8, and Table A-3, note 6). From 2011 the
    # two weights are the same.
    df["spm_weight"] = df["marsupwt"].astype(float) / 100.0
    official = "marsupwt" if reference_year == 2010 else "MARSUPWT"
    df["opm_weight"] = df[official].astype(float) / 100.0
    df["weight"] = df["spm_weight"]
    df["spm_unit_weight"] = df["spmu_weight"].astype(float) / 100.0
    return df


# Every number the identities and the published rates rest on. The fixed-width
# parser stops at a blank income amount, so TAXSIM's income inputs, apart from
# child care and state, are not repeated here.
AUDITED_COLUMNS: Tuple[str, ...] = tuple(
    """
    SPM_ID PTOTVAL SPM_TOTVAL SPM_RESOURCES SPM_POVTHRESHOLD SPM_POOR
    SPM_TENMORTSTATUS SPM_EQUIVSCALE SPM_GEOADJ
    SPM_FEDTAX SPM_FEDTAXBC SPM_EITC SPM_ACTC SPM_MWP SPM_STTAX SPM_FICA
    SPM_CAPWKCCXPNS SPM_MEDXPNS SPM_CHILDSUPPD
    SPM_SNAPSUB SPM_WICVAL SPM_SCHLUNCH SPM_CAPHOUSESUB SPM_ENGVAL FERP_VAL
    FTOTVAL FPOVCUT OPM_PLUS_POOR spm_weight opm_weight spm_unit_weight
    A_AGE POV_UNIV PERLIS GESTFIPS SPM_CHILDCAREXPNS
    """.split()
)


@dataclass
class HistoricalAudit:
    reference_year: int
    n_persons: int
    incomplete_rows: int
    spm_totval_mismatches: int
    spm_totval_max_diff: float
    spm_resources_mismatches: int
    spm_resources_max_diff: float
    spm_poor_mismatches: int
    spm_threshold_mismatches: int
    spm_threshold_max_diff: float
    spm_fedtax_mismatches: int
    spm_fedtax_max_diff: float
    opm_plus_mismatches: int

    @property
    def all_core_zero(self) -> bool:
        return (
            self.incomplete_rows == 0
            and self.spm_totval_mismatches == 0
            and self.spm_resources_mismatches == 0
            and self.spm_poor_mismatches == 0
            and self.spm_threshold_mismatches == 0
            and self.spm_fedtax_mismatches == 0
            and self.opm_plus_mismatches == 0
        )

    def to_dict(self) -> Dict[str, object]:
        return {**asdict(self), "all_core_zero": self.all_core_zero}


def verify_historical_identities(df: pd.DataFrame) -> HistoricalAudit:
    """Verify row-by-row 2009-2017 OPM/SPM identities (<= $1 fedtax rounding in 2012-2013)."""
    ry = int(df["reference_year"].iloc[0])
    # A missing number compares as equal below, so count those rows first.
    finite = np.isfinite(df[list(AUDITED_COLUMNS)].astype(float))
    totval_calc = (
        df["PTOTVAL"].astype(float).groupby(df["SPM_ID"]).transform("sum")
    )
    totval_diff = np.abs(totval_calc - df["SPM_TOTVAL"].astype(float))

    res_calc = (
        df["SPM_TOTVAL"].astype(float)
        - df["SPM_FEDTAX"].astype(float)
        - df["SPM_STTAX"].astype(float)
        - df["SPM_FICA"].astype(float)
        - df["SPM_CAPWKCCXPNS"].astype(float)
        - df["SPM_MEDXPNS"].astype(float)
        - df["SPM_CHILDSUPPD"].astype(float)
        + df["SPM_SNAPSUB"].astype(float)
        + df["SPM_WICVAL"].astype(float)
        + df["SPM_SCHLUNCH"].astype(float)
        + df["SPM_CAPHOUSESUB"].astype(float)
        + df["SPM_ENGVAL"].astype(float)
        + df["FERP_VAL"].astype(float)
    )
    res_diff = np.abs(res_calc - df["SPM_RESOURCES"].astype(float))

    poor_calc = (
        df["SPM_RESOURCES"].astype(float)
        < df["SPM_POVTHRESHOLD"].astype(float)
    ).astype(int)
    poor_mis = int((poor_calc != df["SPM_POOR"]).sum())

    base = df["SPM_TENMORTSTATUS"].map(HISTORICAL_SPM_BASE_THRESHOLDS[ry])
    thr_calc = (
        base.astype(float)
        * df["SPM_EQUIVSCALE"].astype(float)
        * df["SPM_GEOADJ"].astype(float)
    )
    thr_diff = np.abs(thr_calc - df["SPM_POVTHRESHOLD"].astype(float))

    ft_calc = (
        df["SPM_FEDTAXBC"].astype(float)
        - df["SPM_EITC"].astype(float)
        - df["SPM_ACTC"].astype(float)
        - df["SPM_MWP"].astype(float)
    )
    ft_diff = np.abs(ft_calc - df["SPM_FEDTAX"].astype(float))

    opm_plus_calc = (
        df["FTOTVAL"].astype(float) < df["FPOVCUT"].astype(float)
    ).astype(int)
    opm_plus_mis = int((opm_plus_calc != df["OPM_PLUS_POOR"]).sum())
    # 2012-2013 research files round SPMu_FedTaxBC to whole dollars (<= $1)
    ft_tolerance = 1.0 + 1e-6 if ry in (2012, 2013) else 0.01

    return HistoricalAudit(
        reference_year=ry,
        n_persons=len(df),
        incomplete_rows=int((~finite.all(axis=1)).sum()),
        spm_totval_mismatches=int((totval_diff > 1e-4).sum()),
        spm_totval_max_diff=float(totval_diff.max()),
        spm_resources_mismatches=int((res_diff > 1e-4).sum()),
        spm_resources_max_diff=float(res_diff.max()),
        spm_poor_mismatches=poor_mis,
        # An unknown tenure code has no base threshold and counts here.
        spm_threshold_mismatches=int((~(thr_diff <= 1e-3)).sum()),
        spm_threshold_max_diff=float(thr_diff.max()),
        spm_fedtax_mismatches=int((ft_diff > ft_tolerance).sum()),
        spm_fedtax_max_diff=float(ft_diff.max()),
        opm_plus_mismatches=opm_plus_mis,
    )


def build_historical_taxsim_inputs(
    df: pd.DataFrame, reference_year: int, *, payroll: bool = False
) -> pd.DataFrame:
    """Build TAXSIM 35 input table from a historical 2009-2017 microdata frame."""
    pp = df.reset_index(drop=True)

    def paid(kind: str, *sources: int) -> pd.Series:
        return sum(
            pp[f"{kind}_VAL{i}"].where(pp[f"{kind}_SC{i}"].isin(sources), 0)
            for i in (1, 2)
        )

    def other(*sources: int) -> pd.Series:
        return pp["OI_VAL"].where(pp["OI_OFF"].isin(sources), 0)

    # Social Security's earliest retirement age (unchanged since 1961).
    retirement_age = pe_parameter(
        "gov.ssa.social_security.minimum_retirement_age", 2018
    )
    earned_dis = paid("DIS", 2, 3, 5).where(pp["A_AGE"] < retirement_age, 0)
    extra = earned_dis + other(12)
    reasons = pp[["RESNSS1", "RESNSS2"]]
    childrens = reasons.eq(7).any(axis=1) & reasons.isin([0, 7]).all(axis=1)
    # Legacy RET_SC codes (SY2010-SY2018): 1=company/union, 2=fed govt,
    # 3=military, 4=state/local, 5=US railroad retirement (taxed as SS),
    # 6=annuities/paid insurance, 7=IRA/Keogh/401k, 8=other.
    railroad = paid("RET", 5) + paid("SUR", 5) + paid("DIS", 6)
    # Census's retirement total sometimes exceeds its two sources. Treat the
    # rest like source 8, other.
    other_ret = (pp["RTM_VAL"] - pp["RET_VAL1"] - pp["RET_VAL2"]).clip(lower=0)
    alimony = pp["ALM_VAL"] if "ALM_VAL" in pp else 0
    income = pd.DataFrame(
        {
            "wages": pp["WSAL_VAL"] if payroll else pp["WSAL_VAL"] + extra,
            "semp": pp["SEMP_VAL"] + pp["FRSE_VAL"],
            "ui": pp["UC_VAL"],
            "dividends": pp["DIV_VAL"],
            "intrec": pp["INT_VAL"],
            "ltcg": 0,
            "pensions": paid("RET", 1, 2, 3, 4, 6, 7, 8)
            + other_ret
            + paid("SUR", 1, 2, 3, 4, 9, 10)
            + unlisted_survivor_income(pp)
            + paid("DIS", 2, 3, 4, 5, 9, 10)
            - earned_dis
            + alimony
            + other(20),
            "gssi": pp["SS_VAL"].mask(childrens, 0) + railroad,
            "otherprop": pp["RNT_VAL"] + other(7, 8) + paid("SUR", 8),
            "nonprop": extra if payroll else 0,
        }
    )

    is_dep = pp["DEP_STAT"] > 0
    deps = pp[is_dep]
    filers = pp[~is_dep].sort_values(["TAX_ID", "P_SEQ"])
    position = filers.groupby("TAX_ID").cumcount()
    if len(position) and position.max() > 1:
        raise ValueError("A tax unit has more than two nondependents")
    first = filers[position == 0]
    units = first["TAX_ID"]
    spouse = (
        filers[position == 1]
        .reset_index()
        .set_index("TAX_ID")["index"]
        .reindex(units, fill_value=-1)
        .to_numpy()
    )
    joint = spouse >= 0
    own = deps[(income.loc[deps.index] != 0).any(axis=1)]

    if "PEPAR1" not in pp and "PELNMOM" in pp:
        pp["PEPAR1"] = pp["PELNMOM"]
    if "PEPAR2" not in pp and "PELNDAD" in pp:
        pp["PEPAR2"] = pp["PELNDAD"]
    if {"A_LINENO", "PEPAR1", "PEPAR2"}.issubset(pp.columns):
        parent, grandparent = dependent_ancestors(pp)
        ancestor = (parent | grandparent)[is_dep]
    else:
        ancestor = pd.Series(False, index=deps.index)
    age = taxsim_dependent_ages(deps, ancestor)
    ages = (
        deps.assign(age=age)
        .sort_values("age", kind="stable")
        .assign(slot=lambda d: d.groupby("TAX_ID").cumcount() + 1)
        .pivot(index="TAX_ID", columns="slot", values="age")
        .reindex(index=units, columns=range(1, 11))
        .fillna(0)
    )
    young = units.map((deps["A_AGE"] < 13).groupby(deps["TAX_ID"]).sum())
    young = young.fillna(0)
    spm_young = young.groupby(first["SPM_ID"]).transform("sum").clip(lower=1)
    childcare = first["SPM_CHILDCAREXPNS"].clip(lower=0) * young / spm_young
    filer_age = pp["A_AGE"].clip(lower=1)

    def returns(people: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "state": people["GESTFIPS"].map(_FIPS_TO_SOI).fillna(0),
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
