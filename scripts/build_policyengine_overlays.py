"""Precompute PolicyEngine US tax and transfer overlays on CPS ASEC.

PolicyEngine US's vectorized ``Microsimulation`` runs directly on CPS ASEC
public-use microdata, keeping its ``TAX_ID`` tax units, ``SPM_ID`` SPM units
and ``PH_SEQ`` households. ``povcalc/pe_inputs.py`` maps CPS columns to
PolicyEngine US inputs; this script reads the IRS SOI income splits from the
raw YAML files of the pinned PolicyEngine US package (observed years only,
never the uprated parameter tree), checks every input name against the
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

The transfer overlays' ``tanf`` column replaces only the TANF part of CPS
public assistance (PAW_VAL). It is PolicyEngine US's TANF (on the SPM
unit's first member) plus the person's CPS PAW_VAL when PAW_TYP is 2
(other assistance only: general, emergency or refugee cash assistance and
the like), so that assistance stays in SPM resources when a measure swaps
CPS PAW_VAL for the overlay. A PAW_TYP 3 amount (TANF and other assistance)
cannot be split, so it counts wholly as TANF and PolicyEngine US's TANF
replaces it. The diagnostic columns ``pe_tanf_only`` and
``cps_other_assistance`` hold the two parts; no measure reads them.

School lunch. Census's SPM_SCHLUNCH values school lunch only, while
PolicyEngine US's free and reduced-price school meals add breakfast (the
School Breakfast Program) to lunch (the National School Lunch Program).
So the transfer simulation runs under a reform that sets every leaf under
``gov.usda.school_meals.amount.sbp`` to 0 for all time, enumerated from
the loaded parameter tree, and checks after building the simulation that
every breakfast rate reads 0 and every lunch rate is unchanged. The
``school_lunch`` column is then PolicyEngine US's lunch-only value. Census
still differs: it adds the value of USDA Foods (commodities) and imputes
Summer EBT, while PolicyEngine US values each free or reduced-price lunch
at the federal reimbursement rate for its tier less the paid-meal rate.
The tax overlay does not read school meals, so it comes from a simulation
without the reform.

Each run simulates one year (optionally one household chunk) in its own
process, so peak memory stays bounded; run it under
``~/reviews/uk-hub/tools/run_capped.py --rss-gb <cap>``. ``check``,
``run`` and ``preflight`` first check the source structure
(``check_source_structure``): household chunks are independent only if
every unit stays within one household. ``preflight`` runs one reference
year's household chunk 0 of 64 whole and as chunks 0 and 1 of 128, in
both take-up modes, and writes a JSON verdict that fails unless the
outputs match person by person. Outputs are written atomically.
``manifest`` runs last: it fails unless every expected overlay exists,
then records checksums, the PolicyEngine US build and the SOI splits in
``policyengine_overlay_manifest.json`` and
``povcalc/data/policyengine_us_build.json``.

Usage (in a virtual environment holding the pinned policyengine-us):
    python scripts/build_policyengine_overlays.py check --year 2024
    python scripts/build_policyengine_overlays.py preflight --year 2024 \\
        --out FILE.json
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
    INPUT_NOTES,
    MONTHLY_INPUTS,
    OPTIONAL_PERSON_COLS,
    PAW_TYP_TANF,
    PERSON_COLS,
    SOI_YAML_DIR,
    TAKEUP_MODES,
    build_input_arrays,
    check_source_structure,
    cps_other_assistance,
    household_chunk,
    input_diagnostics,
    person_takeup_flags,
    read_soi_series,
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
# ``tanf`` = ``pe_tanf_only`` + ``cps_other_assistance`` (see the module
# docstring); the last two are diagnostics that no measure reads.
TRANSFER_COLUMNS = (
    "ssi",
    "tanf",
    "snap",
    "housing",
    "school_lunch",
    "liheap",
    "wic",
    "broadband",
    "pe_tanf_only",
    "cps_other_assistance",
)
WIC_CHILD_AGE_PARAMETER = "gov.usda.wic.age_limit.child"
# School meal reimbursement rates: breakfast (School Breakfast Program) and
# lunch (National School Lunch Program). The transfer reform zeroes every
# breakfast leaf (module docstring).
SCHOOL_BREAKFAST_PARAMETER = "gov.usda.school_meals.amount.sbp"
SCHOOL_LUNCH_PARAMETER = "gov.usda.school_meals.amount.nslp"
SCHOOL_MEALS_REFORM_NAME = "povcalc school lunch only"
SCHOOL_MEALS_SCOPE = "NSLP lunch only (SBP rates set to 0 by reform)"
SCHOOL_MEALS_NOTES: Dict[str, str] = {
    "scope": (
        "school_lunch is PolicyEngine US's free plus reduced-price school "
        "meals with every School Breakfast Program rate "
        f"({SCHOOL_BREAKFAST_PARAMETER}) set to 0 by reform, so it values "
        "lunch only, the scope of Census's SPM_SCHLUNCH."
    ),
    "census_differences": (
        "Census also adds the value of USDA Foods (commodities) and imputes "
        "Summer EBT; PolicyEngine US values each free or reduced-price "
        "lunch at the federal reimbursement rate for its tier less the "
        "paid-meal rate."
    ),
}
# Preflight: chunk 0 of PREFLIGHT_CHUNKS whole, then as chunks 0 and 1 of
# twice as many. Dollar outputs are rounded to cents, so whole and chunked
# runs may differ by at most one cent.
PREFLIGHT_CHUNKS = 64
PREFLIGHT_DOLLAR_TOLERANCE = 0.01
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


def soi_series(root=None) -> Dict[str, Dict[int, float]]:
    """Each SOI split series' observed values by tax year.

    Reads the raw YAML files in the installed policyengine-us package
    (``SOI_YAML_DIR``), never the processed parameter tree: PolicyEngine US
    uprates these series, which appends projected years to the tree. Pass
    ``root`` to read another folder (tests use fixtures).
    """
    if root is None:
        from importlib.resources import files

        root = files("policyengine_us").joinpath(*SOI_YAML_DIR.split("/"))
    return read_soi_series(root)


def soi_source() -> str:
    """Where ``soi_series`` read the SOI values, for the shares' record."""
    version = importlib.metadata.version("policyengine-us")
    return f"raw YAML at policyengine-us {version}"


def wic_child_age_limit(parameters, year: int) -> float:
    """PolicyEngine US's WIC child age limit for ``year``."""
    node = parameters
    for part in WIC_CHILD_AGE_PARAMETER.split("."):
        node = getattr(node, part)
    value = float(node(f"{year}-01-01"))
    if not value > 0:
        raise ValueError(f"{WIC_CHILD_AGE_PARAMETER} is {value} in {year}")
    return value


def parameter_leaves(parameters, path: str) -> List[str]:
    """Dotted paths of every leaf parameter under ``path``.

    Reads the loaded tree (``ParameterNode.children`` down to parameters,
    which hold ``values_list``), so leaves added or renamed upstream are
    never missed. A node that is neither, such as a scale, fails.
    """
    leaves: List[str] = []

    def walk(node, where: str) -> None:
        children = getattr(node, "children", None)
        if children is not None:
            for name in sorted(children):
                walk(children[name], f"{where}.{name}")
        elif hasattr(node, "values_list"):
            leaves.append(where)
        else:
            raise TypeError(f"{where} is neither a node nor a parameter")

    walk(parameters.get_child(path), path)
    return leaves


def school_breakfast_reform_values(parameters) -> Dict[str, Dict[str, float]]:
    """Reform values that set every breakfast rate to 0 for all time.

    The zero is a float: ``school_meal_daily_rate`` divides into a copy of
    the rate array, which must stay a float array.
    """
    leaves = parameter_leaves(parameters, SCHOOL_BREAKFAST_PARAMETER)
    if not leaves:
        raise ValueError(f"{SCHOOL_BREAKFAST_PARAMETER} has no leaves")
    return {leaf: {"ETERNITY": 0.0} for leaf in leaves}


def school_breakfast_reform(parameters):
    """A PolicyEngine Core reform that zeroes every breakfast rate.

    ``Reform.from_dict`` (policyengine-core 3.43.0) maps "ETERNITY" to
    ``Parameter.update(value=...)``, which replaces every dated value.
    """
    from policyengine_core.reforms import Reform

    return Reform.from_dict(
        school_breakfast_reform_values(parameters),
        country_id="us",
        name=SCHOOL_MEALS_REFORM_NAME,
    )


def reformed_system(system, reform):
    """The system a Microsimulation built with ``reform`` uses.

    PolicyEngine US 2.184.2 derives it from the default system when it can
    (``derive_reform_system``), as ``Microsimulation`` does, and otherwise
    builds ``CountryTaxBenefitSystem(reform=...)``. Nothing is simulated.
    """
    can_derive = getattr(system, "can_derive_reform_systems", None)
    if can_derive is not None and can_derive():
        return system.derive_reform_system(reform)
    return type(system)(reform=reform)


def _dated_values(parameter) -> List[Tuple[str, object]]:
    return [(v.instant_str, v.value) for v in parameter.values_list]


def check_school_breakfast_reform(
    system, baseline_parameters, year: int
) -> dict:
    """Fail unless ``system`` runs with breakfast at 0 and lunch unchanged.

    Every breakfast leaf (the same set as the baseline tree's) must hold
    only zeros and read 0 at January 1 of ``year`` through
    ``get_parameters_at_instant``, the call formulas use; every lunch leaf
    must hold the baseline's dated values.
    """
    tree = system.parameters
    leaves = parameter_leaves(tree, SCHOOL_BREAKFAST_PARAMETER)
    baseline_leaves = parameter_leaves(
        baseline_parameters, SCHOOL_BREAKFAST_PARAMETER
    )
    if leaves != baseline_leaves:
        raise AssertionError(
            f"{SCHOOL_BREAKFAST_PARAMETER} leaves differ from the baseline"
        )
    instant = f"{year}-01-01"
    at_instant = system.get_parameters_at_instant(instant)
    for path in leaves:
        stored = [value for _, value in _dated_values(tree.get_child(path))]
        node = at_instant
        for part in path.split("."):
            node = node[part]
        if any(value != 0 for value in stored) or node != 0:
            raise AssertionError(f"The reform did not zero {path}")
    lunch = parameter_leaves(baseline_parameters, SCHOOL_LUNCH_PARAMETER)
    if parameter_leaves(tree, SCHOOL_LUNCH_PARAMETER) != lunch:
        raise AssertionError(f"{SCHOOL_LUNCH_PARAMETER} leaves changed")
    for path in lunch:
        if _dated_values(tree.get_child(path)) != _dated_values(
            baseline_parameters.get_child(path)
        ):
            raise AssertionError(f"The reform changed {path}")
    return {
        "school_meals_scope": SCHOOL_MEALS_SCOPE,
        "breakfast_leaves_zeroed": len(leaves),
        "lunch_leaves_unchanged": len(lunch),
        "checked_at": instant,
    }


def check_input_names(variables: Mapping, names: Iterable[str]) -> None:
    """Fail unless PolicyEngine US defines every input the overlay writes.

    PolicyEngine Core drops unknown dataset variables without a warning, so
    a renamed or removed variable would silently leave an input unset.
    ``write_h5`` writes ``MONTHLY_INPUTS`` for each month and every other
    input for the year, so each variable's definition period must match:
    month for the monthly inputs, year or eternity for the rest.
    """
    names = list(names)
    unknown = sorted(n for n in names if n not in variables)
    if unknown:
        raise KeyError(f"PolicyEngine US does not define {unknown}")
    period = {n: str(variables[n].definition_period) for n in names}
    wrong_period = sorted(
        n for n in names if n in MONTHLY_INPUTS and period[n] != "month"
    )
    if wrong_period:
        raise ValueError(f"Expected monthly variables: {wrong_period}")
    not_annual = sorted(
        n
        for n in names
        if n not in MONTHLY_INPUTS and period[n] not in ("year", "eternity")
    )
    if not_annual:
        raise ValueError(f"Expected annual variables: {not_annual}")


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
    wic_child_age: Optional[float] = None,
) -> Tuple[Optional[pd.DataFrame], Optional[pd.DataFrame], dict]:
    """Run PolicyEngine US on these persons; return overlays and checks.

    The tax overlay comes from a simulation of current law. The transfer
    overlay comes from a simulation under ``school_breakfast_reform``,
    checked by ``check_school_breakfast_reform`` before any output is read.
    The two run one after the other, and each is freed before the next.
    """
    from policyengine_core.data import Dataset
    from policyengine_us import Microsimulation
    from policyengine_us.system import system

    class _H5(Dataset):
        data_format = Dataset.TIME_PERIOD_ARRAYS

        def __init__(self, file_path: Path) -> None:
            self.file_path = file_path
            self.time_period = year
            self.name = f"povcalc_cps_{year}"
            self.label = f"CPS ASEC {year}"

        def generate(self) -> None:
            pass

    arrays = build_input_arrays(
        pp, hh, shares, takeup=takeup, wic_child_age_limit=wic_child_age
    )
    tax_df = tr_df = None
    checks: dict = {
        "persons": len(pp),
        "takeup": takeup,
        "wic_child_age_limit": {
            "value": wic_child_age,
            "parameter": WIC_CHILD_AGE_PARAMETER,
        },
        "retirement_inputs_conserved": True,
        **input_diagnostics(pp),
    }
    n = len(pp)
    key = {
        "PH_SEQ": pp["PH_SEQ"].to_numpy(dtype=np.int64),
        "P_SEQ": pp["P_SEQ"].to_numpy(dtype=np.int64),
    }

    def build_sim(h5: Path, reform=None):
        sim = Microsimulation(dataset=_H5(h5), reform=reform)
        check_input_names(sim.tax_benefit_system.variables, arrays)
        person_ids = np.asarray(sim.calculate("person_id", year).values)
        if not np.array_equal(person_ids, arrays["person_id"]):
            raise AssertionError("PolicyEngine US reordered persons")
        return sim

    with tempfile.TemporaryDirectory() as tmp:
        h5 = Path(tmp) / f"cps_{year}.h5"
        write_h5(arrays, year, h5)
        if "tax" in kinds:
            sim = build_sim(h5)
            tax_df = tax_overlay(sim, pp, year, key, n)
            checks.update(tax_checks(sim, pp, year))
            del sim
            gc.collect()
        if "transfer" in kinds:
            sim = build_sim(h5, school_breakfast_reform(system.parameters))
            checks["school_meals_reform"] = check_school_breakfast_reform(
                sim.tax_benefit_system, system.parameters, year
            )
            checks["school_meals_scope"] = SCHOOL_MEALS_SCOPE
            checks["school_meals_notes"] = dict(SCHOOL_MEALS_NOTES)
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
    # Lunch only: the transfer simulation zeroes breakfast rates (module
    # docstring).
    lunch = spm["free_school_meals"] + spm["reduced_price_school_meals"]
    for col, series in (
        ("snap", spm["snap"]),
        ("pe_tanf_only", spm["tanf"]),
        ("school_lunch", lunch),
    ):
        df.loc[rows, col] = np.round(series.loc[ids].to_numpy(), 2)
    # PolicyEngine US's TANF replaces only CPS's TANF; other assistance
    # (PAW_TYP 2) stays (module docstring).
    df["cps_other_assistance"] = np.round(cps_other_assistance(pp), 2)
    df["tanf"] = np.round(df["pe_tanf_only"] + df["cps_other_assistance"], 2)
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
    for col in (
        "ssi",
        "tanf",
        "pe_tanf_only",
        "cps_other_assistance",
        "snap",
        "school_lunch",
        "wic",
    ):
        v = tr_df[col].to_numpy(dtype=np.float64)
        out[f"{col}_positive_rows"] = int((v > 0).sum())
        out[f"{col}_weighted_billions"] = float((v * w).sum() / 1e9)
    replaced = np.isin(pp["PAW_TYP"].to_numpy(dtype=np.int64), PAW_TYP_TANF)
    paw = pp["PAW_VAL"].to_numpy(dtype=np.float64)
    out["cps_tanf_replaced_weighted_billions"] = float(
        np.dot(np.where(replaced, paw, 0), w) / 1e9
    )
    out["tanf_column"] = (
        "PolicyEngine US TANF plus CPS PAW_VAL of persons with PAW_TYP 2 "
        "(other assistance only). " + INPUT_NOTES["tanf_receipt"]
    )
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
    """Check the source, input names and school meal reform; no simulation.

    Checks the year's source structure, checks input names on household
    chunk 0 of 64, builds the reformed parameter tree to confirm breakfast
    rates read 0 and lunch rates are unchanged, and prints the SOI splits.
    """
    from policyengine_us.system import system

    shares = soi_shares(soi_series(), args.year, source=soi_source())
    wic_age = wic_child_age_limit(system.parameters, args.year)
    school_meals = check_school_breakfast_reform(
        reformed_system(system, school_breakfast_reform(system.parameters)),
        system.parameters,
        args.year,
    )
    pp, hh = load_asec_tables(args.year)
    structure = check_source_structure(pp, hh)
    mask = household_chunk(pp["PH_SEQ"].to_numpy(), 0, 64)
    arrays = build_input_arrays(
        pp[mask],
        hh,
        shares,
        takeup="reported",
        wic_child_age_limit=wic_age,
    )
    check_input_names(system.variables, arrays)
    print(
        json.dumps(
            {
                "year": args.year,
                "soi_shares": shares,
                "wic_child_age_limit": wic_age,
                "school_meals_reform": school_meals,
                "source_structure": structure,
                "chunk_inputs": input_diagnostics(pp[mask]),
            },
            indent=1,
        )
    )
    print(f"{len(arrays)} input names exist in PolicyEngine US")


def cmd_run(args) -> None:
    from policyengine_us.system import system

    year, part, takeup = args.year, args.part, args.takeup
    kinds = kinds_for(part, year, takeup)
    if not kinds:
        raise SystemExit(f"No {part} {takeup} overlay is published for {year}")
    shares = soi_shares(soi_series(), year, source=soi_source())
    wic_age = (
        wic_child_age_limit(system.parameters, year)
        if takeup == "reported"
        else None
    )
    t0 = time.time()
    pp, hh = load_asec_tables(year)
    structure = check_source_structure(pp, hh)
    persons_in_year = len(pp)
    chunk = parse_chunk(args.chunk)
    if chunk:
        pp = pp[household_chunk(pp["PH_SEQ"].to_numpy(), *chunk)]
        pp = pp.reset_index(drop=True)
    tax_df, tr_df, checks = simulate(
        pp, hh, year, shares, takeup, kinds, wic_child_age=wic_age
    )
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
            "source_structure": structure,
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


# --- preflight ----------------------------------------------------------------


OVERLAY_KEY = ("PH_SEQ", "P_SEQ")


def compare_by_key(
    whole: pd.DataFrame,
    chunked: pd.DataFrame,
    tolerance: float = PREFLIGHT_DOLLAR_TOLERANCE,
) -> dict:
    """Compare two person-keyed outputs row by row on (PH_SEQ, P_SEQ).

    Float columns are dollars: each absolute difference, rounded to cents,
    must be at most ``tolerance``. Every other column is a flag (or code)
    and must match exactly. Both frames must have the same columns and the
    same keys, each once. A missing value never matches.
    """
    key = list(OVERLAY_KEY)
    out: dict = {
        "rows_whole": int(len(whole)),
        "rows_chunked": int(len(chunked)),
        "columns_match": list(whole.columns) == list(chunked.columns),
        "duplicate_keys": int(
            whole.duplicated(key).sum() + chunked.duplicated(key).sum()
        ),
    }
    a = whole.drop_duplicates(key).set_index(key)
    b = chunked.drop_duplicates(key).set_index(key)
    out["missing_keys"] = int((~a.index.isin(b.index)).sum())
    out["extra_keys"] = int((~b.index.isin(a.index)).sum())
    common = a.index[a.index.isin(b.index)]
    a, b = a.loc[common], b.loc[common]
    flags, dollars, over = {}, {}, {}
    for col in [c for c in a.columns if c in b.columns]:
        x, y = a[col].to_numpy(), b[col].to_numpy()
        if pd.api.types.is_float_dtype(a[col]) and pd.api.types.is_float_dtype(
            b[col]
        ):
            diff = np.abs(x - y)
            finite = np.isfinite(diff)
            cents = np.round(np.where(finite, diff, 0), 2)
            dollars[col] = float(cents.max()) if len(cents) else 0.0
            over[col] = int((~finite | (cents > tolerance)).sum())
        else:
            flags[col] = int((x != y).sum())
    out["flag_mismatches"] = flags
    out["dollar_max_abs_diff"] = dollars
    out["dollars_over_tolerance"] = over
    out["identical"] = bool(
        out["columns_match"]
        and not out["duplicate_keys"]
        and not out["missing_keys"]
        and not out["extra_keys"]
        and not any(flags.values())
        and not any(over.values())
    )
    return out


def run_preflight(
    pp: pd.DataFrame,
    hh: pd.DataFrame,
    year: int,
    shares: Mapping,
    wic_child_age: float,
    simulate_fn=None,
    chunks: int = PREFLIGHT_CHUNKS,
) -> dict:
    """Simulate one household chunk whole and in two halves; compare.

    Runs household chunk 0 of ``chunks`` whole, then chunks 0 and 1 of
    ``2 * chunks`` (which together hold the same households), in each
    take-up mode with the overlay kinds ``run`` produces for it. Compares
    each overlay, and in reported mode each person's take-up and receipt
    inputs, by (PH_SEQ, P_SEQ) with ``compare_by_key``.
    """
    simulate_fn = simulate_fn or simulate
    ph = pp["PH_SEQ"].to_numpy()
    whole = household_chunk(ph, 0, chunks)
    halves = [household_chunk(ph, i, 2 * chunks) for i in (0, 1)]
    if (halves[0] & halves[1]).any() or not np.array_equal(
        halves[0] | halves[1], whole
    ):
        raise AssertionError("Chunks 0 and 1 of 2K do not split chunk 0 of K")
    runs = {"whole": whole, "half_0": halves[0], "half_1": halves[1]}
    comparisons, school_meals = [], []
    for takeup in TAKEUP_MODES:
        kinds = kinds_for("all", year, takeup)
        age = wic_child_age if takeup == "reported" else None
        frames: Dict[str, Dict[str, pd.DataFrame]] = {}
        for label, mask in runs.items():
            sub = pp[mask].reset_index(drop=True)
            tax_df, tr_df, checks = simulate_fn(
                sub, hh, year, shares, takeup, kinds, wic_child_age=age
            )
            frames[label] = {"tax": tax_df, "transfer": tr_df}
            if takeup == "reported":
                arrays = build_input_arrays(
                    sub, hh, shares, takeup=takeup, wic_child_age_limit=age
                )
                frames[label]["takeup_flags"] = person_takeup_flags(
                    sub, arrays
                )
            if "school_meals_reform" in checks:
                school_meals.append(
                    {
                        "takeup": takeup,
                        "run": label,
                        **checks["school_meals_reform"],
                    }
                )
        compared = list(kinds)
        if takeup == "reported":
            compared.append("takeup_flags")
        for kind in compared:
            if any(frames[label][kind] is None for label in runs):
                raise AssertionError(f"{takeup} {kind}: a run gave no output")
            chunked = pd.concat(
                [frames["half_0"][kind], frames["half_1"][kind]],
                ignore_index=True,
            )
            comparisons.append(
                {
                    "takeup": takeup,
                    "kind": kind,
                    **compare_by_key(frames["whole"][kind], chunked),
                }
            )
    passed = bool(comparisons) and all(c["identical"] for c in comparisons)
    return {
        "verdict": "pass" if passed else "fail",
        "chunks": {
            "whole": f"0/{chunks}",
            "halves": [f"0/{2 * chunks}", f"1/{2 * chunks}"],
        },
        "persons": {label: int(mask.sum()) for label, mask in runs.items()},
        "households": {
            label: int(len(np.unique(ph[mask])))
            for label, mask in runs.items()
        },
        "dollar_tolerance": PREFLIGHT_DOLLAR_TOLERANCE,
        "comparisons": comparisons,
        "school_meals_reform": school_meals,
    }


def cmd_preflight(args) -> None:
    """Gate a full rerun on chunked runs matching a whole run.

    Needs PolicyEngine US. Runs nine small simulations one after the other
    in this one process, freeing each before the next, so run_capped can
    cap its memory. Full take-up has no tax overlay (``kinds_for``), so
    that mode compares the transfer overlay only. Writes the JSON verdict
    to ``--out`` and exits 1 unless every comparison passes.
    """
    year = args.year
    if "tax" not in kinds_for("all", year, "reported") or (
        "transfer" not in kinds_for("all", year, "full")
    ):
        raise SystemExit(
            f"Preflight needs a year with tax and transfer overlays, not {year}"
        )
    from policyengine_us.system import system

    t0 = time.time()
    shares = soi_shares(soi_series(), year, source=soi_source())
    wic_age = wic_child_age_limit(system.parameters, year)
    pp, hh = load_asec_tables(year)
    structure = check_source_structure(pp, hh)
    report = run_preflight(pp, hh, year, shares, wic_age)
    verdict = {
        "year": year,
        **report,
        "source_structure": structure,
        "policyengine_us": importlib.metadata.version("policyengine-us"),
        "policyengine_core": importlib.metadata.version("policyengine-core"),
        "seconds": round(time.time() - t0, 1),
        "recorded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(
            timespec="seconds"
        ),
    }
    atomic_json(verdict, Path(args.out))
    print(f"RY{year} preflight: {report['verdict']} ({args.out})", flush=True)
    if report["verdict"] != "pass":
        raise SystemExit(1)


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--year", type=int, required=True)
    pf = sub.add_parser("preflight")
    pf.add_argument("--year", type=int, required=True)
    pf.add_argument("--out", required=True, help="JSON verdict path")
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
        "preflight": cmd_preflight,
        "run": cmd_run,
        "merge": cmd_merge,
        "manifest": cmd_manifest,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
