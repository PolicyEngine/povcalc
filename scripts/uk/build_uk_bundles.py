#!/usr/bin/env python3
"""Build the Microcosm UK unit bundles through policyengine.py (local only).

Runs the dataset that the installed ``policyengine[uk]`` bundle certifies
(``pe.uk.managed_microsimulation()``; Amendment A1.3) for each year in
``UK_BUNDLE_YEARS``, aggregates every HBAI component to household and
benefit-unit column groups (design section 3.5), checks the tier-1
identities of section 3.6 on the model's floats and again on the integer
bundle, and writes ``units_uk_{year}.json.gz``.

Step 0 (section 3.2) runs first: variable names, enum members, dataset
columns, the managed provenance and weighted aggregates next to the
release's own diagnostics. If the gate fails the build stops.

Outputs:

- ``~/.cache/povcalc/uk/units_uk_{year}.json.gz`` (always; outside the
  repository). The certified ``.h5`` is materialised under
  ``~/.cache/povcalc/uk/data/`` because policyengine.py caches it relative
  to the working directory, which this script sets there.
- ``~/.cache/povcalc/uk/policyengine_uk_build.local.json``: the full gate
  and audit record, including pound aggregates and medians.
- ``povcalc/uk/data/policyengine_uk_build.json``: package pins, bundle id,
  the published dataset's identity (release, build, revision, sha256), the
  build date and pass/fail of the gate and the tier-1 audit only. Nothing
  computed from the microdata (counts, gaps, diffs, rates, medians, real
  bundle hashes) is committed until a person clears it (Amendment A2.1);
  ``--rewrite-committed-record`` regenerates it from the local record.
- ``--local-demo``: also ``web/public/data/uk/local/`` (gitignored), the
  one place under ``web/public`` this script writes without
  ``--i-have-publication-approval`` (Amendment A1.5, D6).

Usage:
    HUGGING_FACE_TOKEN=... python scripts/uk/build_uk_bundles.py \
        [--years 2024 2025 2026] [--local-demo] [--gate-only]
    python scripts/uk/build_uk_bundles.py --rewrite-committed-record
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import sys
import time
from importlib import metadata
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from povcalc.uk.bundle import (  # noqa: E402
    ADD_COLUMNS,
    CACHE_DIR,
    CODES,
    EQUIVALISATION_SCALE,
    HOUSING_COLUMNS,
    LOCAL_DEMO_DIR,
    REPORTED_GROUPS,
    SCHEMA,
    SOURCE_COLUMN,
    SUBTRACT_COLUMNS,
    UK_BUNDLE_YEARS,
    WEB_DATA_DIR,
    allocate_rounded,
    bundle_filename,
    fiscal_year_label,
    inverse_cdf_median,
    path_is_inside,
    source_index,
    validate_uk_bundle,
    verify_uk_bundle_identities,
    write_bundle_file,
)

COMPONENT_GROUPS = REPO_ROOT / "povcalc/uk/data/hbai_component_groups.json"
BUILD_RECORD = REPO_ROOT / "povcalc/uk/data/policyengine_uk_build.json"
LOCAL_RECORD_NAME = "policyengine_uk_build.local.json"
POLICYENGINE_PIN = "policyengine[uk]==6.28.0"
WEIGHT_SCALE = 100
FLOAT_TOLERANCE = 0.01
# policyengine-uk returns float32. The model sums the HBAI components in
# float32, the audit re-sums them in float64, so the two can differ by a
# few float32 units in the last place of the amounts involved (about a
# pound on a household with tens of millions of income). The identity
# checks therefore allow FLOAT_TOLERANCE plus this share of the sum of the
# absolute components; the equivalisation factors (order one) get the
# matching absolute allowance.
FLOAT32_RELATIVE_TOLERANCE = 1e-6
EQUIVALISATION_TOLERANCE = 1e-6
GATE_AGGREGATE_TOLERANCE = 0.02
# Step 0 compares each model total with the sum of the release's own
# final calibration estimates for these targets (calibration_diagnostics
# .json, built with the data's own model pin). Target names, not values.
# The household count is compared for England, the only nation with
# household-count targets in the release.
GATE_AGGREGATES = {
    "universal_credit": {"targets": ["obr.universal_credit"]},
    "state_pension": {
        "targets": ["dwp.state_pension.amount", "dfc_ni.state_pension.amount"]
    },
    "income_tax": {"targets": ["obr.income_tax"]},
    "national_insurance": {
        "targets": ["obr.ni_employee", "obr.ni_self_employed"]
    },
    "household_weight": {
        "target_prefix": "ons.households.english_regions@",
        "country": "ENGLAND",
    },
}
# Diagnostics the release ships beside the .h5, fetched through the
# bundle's managed dataset keys.
DIAGNOSTIC_KEYS = ("score_vs_reference", "calibration_diagnostics")
# Section 3.4: every name the build reads (identifiers, demographics,
# HBAI classification and model outputs). The add and subtract lists are
# imported from the model, not listed here.
IDENTIFIER_VARIABLES = (
    "person_id",
    "person_benunit_id",
    "person_household_id",
    "benunit_id",
    "household_id",
    "household_weight",
    "person_weight",
    "benunit_weight",
    "household_count_people",
)
DEMOGRAPHIC_VARIABLES = (
    "age",
    "gender",
    "region",
    "country",
    "tenure_type",
    "family_type",
    "employment_status",
    "in_work",
    "is_disabled_for_benefits",
    "is_household_head",
    "is_benunit_head",
)
HBAI_PERSON_VARIABLES = (
    "is_hbai_dependent_child",
    "is_hbai_adult",
    "is_hbai_working_age_adult",
    "is_hbai_pensioner",
    "hbai_person_type",
    "is_hbai_child_under_14",
    "is_hbai_child_aged_14_or_over",
)
MODEL_OUTPUT_VARIABLES = (
    "household_equivalisation_bhc",
    "household_equivalisation_ahc",
    "hbai_household_net_income_before_reset_to_zero",
    "hbai_household_net_income",
    "hbai_household_net_income_ahc",
    "equiv_hbai_household_net_income",
    "equiv_hbai_household_net_income_ahc",
    "in_poverty_bhc",
    "in_poverty_ahc",
    "in_absolute_poverty_fye2011_bhc",
    "in_absolute_poverty_fye2011_ahc",
    "in_relative_poverty_bhc",
    "in_relative_poverty_ahc",
    "in_deep_poverty_bhc",
    "in_deep_poverty_ahc",
    "poverty_threshold_bhc",
    "poverty_threshold_ahc",
    "poverty_threshold_fye2011_bhc",
    "poverty_threshold_fye2011_ahc",
    "poverty_gap_bhc",
    "poverty_gap_ahc",
    "squared_poverty_gap_bhc",
    "squared_poverty_gap_ahc",
    "household_market_income",
    "household_benefits",
    "household_tax",
)
#: Dataset column naming the survey household a row was copied from.
SOURCE_ID_VARIABLE = "source_household_id"
EXTRA_VARIABLES = (
    "mortgage_capital_repayment",
    "childcare_expenses",
    "domestic_energy_consumption",
    "savings",
    "net_financial_wealth",
)
ENUMS = {
    "region": "region",
    "country": "country",
    "tenure_type": "tenure",
    "family_type": "famtype",
}
#: Largest relative gap between the engine's median, on integer weights, and
#: the model's, on its own float weights.
MEDIAN_RELATIVE_TOLERANCE = 0.001
#: Largest gap between a bundle's rate and policyengine.py's own (a share:
#: 0.0005 is 0.05 percentage points, half the last digit shown).
CROSSCHECK_TOLERANCE = 0.0005
# Enum members a positive-weight household must not carry (A2.8).
EXCLUDED_MEMBERS = ("UNKNOWN",)
POVERTY_FLAGS = {
    "abs_poor_bhc": "in_poverty_bhc",
    "abs_poor_ahc": "in_poverty_ahc",
    "abs11_poor_bhc": "in_absolute_poverty_fye2011_bhc",
    "abs11_poor_ahc": "in_absolute_poverty_fye2011_ahc",
    "rel_poor_bhc": "in_relative_poverty_bhc",
    "rel_poor_ahc": "in_relative_poverty_ahc",
}
LINES = {
    "abs_line_bhc": "poverty_threshold_bhc",
    "abs_line_ahc": "poverty_threshold_ahc",
    "abs11_line_bhc": "poverty_threshold_fye2011_bhc",
    "abs11_line_ahc": "poverty_threshold_fye2011_ahc",
}


# ----------------------------------------------------------------------
# Paths (no model needed)
# ----------------------------------------------------------------------


def check_output_dir(
    path: Path, *, approval: bool = False, local_demo: bool = False
) -> Path:
    """Resolve ``path`` and refuse every folder of the repository (D6).

    Real unit data may go outside the repository, or into the gitignored
    ``web/public/data/uk/local/`` with ``local_demo``. ``approval`` (once
    publication is cleared) opens ``web/public/data/uk`` and nothing else.
    Folders are compared on disk, so ``..``, a link or another spelling of
    the same folder cannot slip past.
    """
    resolved = Path(path).expanduser().resolve()
    if not path_is_inside(resolved, REPO_ROOT):
        return resolved
    if local_demo and path_is_inside(resolved, LOCAL_DEMO_DIR):
        return resolved
    if approval and path_is_inside(resolved, WEB_DATA_DIR):
        return resolved
    raise PermissionError(
        f"Refusing to write real UK unit data to {resolved}, inside the "
        "repository: Microcosm UK is private FRS- and SPI-derived data "
        "(design D6, R1). Use --local-demo for the gitignored "
        "web/public/data/uk/local/ folder, or pass "
        "--i-have-publication-approval once publication in "
        "web/public/data/uk is cleared."
    )


def load_component_groups() -> dict:
    return json.loads(COMPONENT_GROUPS.read_text())


def component_columns(groups: dict) -> dict[str, str]:
    """Map each policyengine-uk variable to its bundle column."""
    mapping = {}
    for section in ("groups", "housing", "extras"):
        for column, entry in groups[section].items():
            for name in entry["variables"]:
                mapping[name] = column
    return mapping


def route_components(
    adds: list[str], subtracts: list[str], groups: dict
) -> tuple[dict[str, list[str]], list[str]]:
    """Assign the model's adds and subtracts to bundle column groups.

    A name the map does not know, or maps with the wrong sign, goes to the
    catch-all column (``oth_add`` / ``oth_sub``) and is returned in the
    unknown list, so reconstruction stays exact.
    """
    table = groups["groups"]
    catch = groups["catch_all"]
    routed: dict[str, list[str]] = {c: [] for c in table}
    unknown = []
    for names, sign, fallback in (
        (adds, 1, catch["add"]),
        (subtracts, -1, catch["subtract"]),
    ):
        for name in names:
            column = next(
                (
                    c
                    for c, entry in table.items()
                    if name in entry["variables"] and entry["sign"] == sign
                ),
                None,
            )
            if column is None:
                unknown.append(name)
                column = fallback
            routed[column].append(name)
    return routed, unknown


def reported_by_group(groups: dict) -> dict[str, list[str]]:
    """The reported variables of each component group that has any."""
    out: dict[str, list[str]] = {}
    for name in groups["reported_benefits"]["reported"]:
        modelled = name.removesuffix("_reported")
        column = next(
            c
            for c, entry in groups["groups"].items()
            if modelled in entry["variables"]
        )
        out.setdefault(column, []).append(name)
    if set(out) != set(REPORTED_GROUPS):
        raise AssertionError(
            f"reported benefits fall in {sorted(out)}, not "
            f"{sorted(REPORTED_GROUPS)}"
        )
    return out


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _versions() -> dict:
    out = {}
    for name in ("policyengine", "policyengine-uk", "policyengine-core"):
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = None
    return out


# ----------------------------------------------------------------------
# Model access
# ----------------------------------------------------------------------


def managed_simulation():
    """``pe.uk.managed_microsimulation()`` with the cache as working dir.

    policyengine.py materialises the certified dataset under ``./data``;
    running from the repository would put private data in the tree.
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    os.chdir(CACHE_DIR)
    import policyengine as pe

    return pe.uk.managed_microsimulation()


def hbai_lists(sim) -> tuple[list[str], list[str], list[str]]:
    from policyengine_uk.variables.household.income.hbai_household_net_income import (  # noqa: E501
        HBAI_HOUSEHOLD_NET_INCOME_ADDS,
        HBAI_HOUSEHOLD_NET_INCOME_SUBTRACTS,
    )

    ahc = sim.tax_benefit_system.variables["hbai_household_net_income_ahc"]
    return (
        list(HBAI_HOUSEHOLD_NET_INCOME_ADDS),
        list(HBAI_HOUSEHOLD_NET_INCOME_SUBTRACTS),
        list(ahc.subtracts),
    )


def _values(sim, name: str, year: int) -> np.ndarray:
    result = sim.calculate(name, year)
    return np.asarray(getattr(result, "values", result))


def source_household_ids(sim, year: int) -> np.ndarray:
    """The survey household behind each household row of the dataset.

    Microcosm UK holds several copies of some survey households; the
    dataset's ``source_household_id`` says which. The column is not a model
    variable, so it is read from the household table and put in the model's
    household order. Refuses a dataset without it: disclosure control
    cannot run on row counts.
    """
    dataset = getattr(sim, "dataset", None)
    if dataset is not None and hasattr(dataset, "get_year"):
        dataset = dataset.get_year(year)
    elif isinstance(getattr(dataset, "datasets", None), dict):
        dataset = dataset.datasets[year]
    table = getattr(dataset, "household", None)
    columns = getattr(table, "columns", ())
    if SOURCE_ID_VARIABLE not in columns:
        raise AssertionError(
            f"the dataset's household table has no {SOURCE_ID_VARIABLE} "
            "column, so copies of one survey household cannot be told apart"
        )
    order = _positions(
        np.asarray(table["household_id"]), _values(sim, "household_id", year)
    )
    ids = np.asarray(table[SOURCE_ID_VARIABLE])[order]
    if np.any(table[SOURCE_ID_VARIABLE].isna()):
        raise AssertionError(f"{SOURCE_ID_VARIABLE} has missing values")
    return ids


def _entity(sim, name: str) -> str:
    return sim.tax_benefit_system.variables[name].entity.key


class Structure:
    """Index maps between people, benefit units and households."""

    def __init__(self, sim, year: int):
        hh_id = _values(sim, "household_id", year)
        bu_id = _values(sim, "benunit_id", year)
        p_hh = _values(sim, "person_household_id", year)
        p_bu = _values(sim, "person_benunit_id", year)
        self.n_hh, self.n_bu = len(hh_id), len(bu_id)
        self.person_hh = _positions(hh_id, p_hh)
        self.person_bu = _positions(bu_id, p_bu)
        bu_hh = np.full(self.n_bu, -1, dtype=np.int64)
        bu_hh[self.person_bu] = self.person_hh
        if np.any(bu_hh < 0):
            raise AssertionError("a benefit unit has no members")
        self.bu_hh = bu_hh
        # The head's benefit unit takes household-level items (rule R13).
        head = _values(sim, "is_household_head", year).astype(bool)
        head_bu = np.full(self.n_hh, -1, dtype=np.int64)
        head_bu[self.person_hh[head]] = self.person_bu[head]
        first_bu = np.full(self.n_hh, self.n_bu, dtype=np.int64)
        np.minimum.at(first_bu, bu_hh, np.arange(self.n_bu))
        self.head_bu = np.where(head_bu >= 0, head_bu, first_bu)
        self.n_head_fallback = int(np.sum(head_bu < 0))

    def to_bu(self, values: np.ndarray, entity: str) -> np.ndarray:
        values = np.asarray(values, dtype=np.float64)
        if entity == "person":
            return np.bincount(
                self.person_bu, weights=values, minlength=self.n_bu
            )
        if entity == "benunit":
            return values
        if entity == "household":
            out = np.zeros(self.n_bu)
            out[self.head_bu] = values
            return out
        raise ValueError(f"unsupported entity {entity!r}")

    def bu_to_hh(self, values: np.ndarray) -> np.ndarray:
        return np.bincount(self.bu_hh, weights=values, minlength=self.n_hh)

    def person_to(self, values: np.ndarray, level: str) -> np.ndarray:
        index = self.person_hh if level == "household" else self.person_bu
        size = self.n_hh if level == "household" else self.n_bu
        return np.bincount(
            index, weights=np.asarray(values, dtype=np.float64), minlength=size
        )


def _positions(ids: np.ndarray, member_ids: np.ndarray) -> np.ndarray:
    order = np.argsort(ids, kind="stable")
    found = np.searchsorted(ids[order], member_ids)
    positions = order[np.minimum(found, len(ids) - 1)]
    if np.any(ids[positions] != member_ids):
        raise AssertionError("a person points at a missing unit")
    return positions.astype(np.int64)


def _decode(values) -> np.ndarray:
    return np.asarray(
        [v.decode() if isinstance(v, bytes) else str(v) for v in values],
        dtype=object,
    )


def _enum_codes(names: np.ndarray, labels: list[str], what: str):
    lookup = {label: i for i, label in enumerate(labels)}
    codes = np.asarray([lookup.get(n, -1) for n in names], dtype=np.int64)
    if np.any(codes < 0):
        bad = sorted(set(names[codes < 0]))
        raise AssertionError(f"{what} has members outside the codes: {bad}")
    return codes


# ----------------------------------------------------------------------
# Composition and codes (pure numpy)
# ----------------------------------------------------------------------


def composition_codes(
    n_adult, n_pen, n_u14, n_14p, n_working_age, n_working, n_units=None
) -> dict[str, np.ndarray]:
    """Family type, work status and MIS type from HBAI counts.

    ``n_units`` (benefit units per household) marks multi-unit households,
    which get ``MULTI_UNIT`` and no MIS type.
    """
    n_adult = np.asarray(n_adult)
    kids = np.asarray(n_u14) + np.asarray(n_14p)
    famtypes = CODES["famtype"]
    single = n_adult <= 1
    famtype = np.where(
        single,
        np.where(kids > 0, famtypes.index("LONE_PARENT"), 0),
        np.where(
            kids > 0,
            famtypes.index("COUPLE_WITH_CHILDREN"),
            famtypes.index("COUPLE_NO_CHILDREN"),
        ),
    )
    work_labels = CODES["work"]
    n_working_age = np.asarray(n_working_age)
    n_working = np.asarray(n_working)
    work = np.select(
        [
            n_working_age == 0,
            n_working >= n_working_age,
            n_working > 0,
        ],
        [
            work_labels.index("PENSIONER_HOUSEHOLD"),
            work_labels.index("ALL_ADULTS_WORKING"),
            work_labels.index("SOME_WORKING"),
        ],
        work_labels.index("WORKLESS"),
    )
    labels = CODES["mis_type"]
    n_pen = np.asarray(n_pen)
    mis = np.full(len(n_adult), -1, dtype=np.int64)
    for i in range(len(n_adult)):
        adults, children, pens = int(n_adult[i]), int(kids[i]), int(n_pen[i])
        if adults == 1:
            stem, single_label = "LONE_PARENT", "SINGLE"
        elif adults == 2:
            stem, single_label = "COUPLE", "COUPLE"
        else:
            continue
        if children:
            label = f"{stem}_{children}"
        elif pens == adults:
            label = f"{single_label}_PENSIONER"
        elif pens == 0:
            label = f"{single_label}_WORKING_AGE"
        else:
            label = None
        if label in labels:
            mis[i] = labels.index(label)
    if n_units is not None:
        multi = np.asarray(n_units) > 1
        famtype = np.where(multi, famtypes.index("MULTI_UNIT"), famtype)
        mis = np.where(multi, -1, mis)
    return {
        "famtype": famtype.astype(np.int64),
        "work": work.astype(np.int64),
        "mis_type": mis,
    }


# ----------------------------------------------------------------------
# Step 0: compatibility gate
# ----------------------------------------------------------------------


def _h5_columns(path: Path) -> dict[str, list[str]]:
    import pandas as pd

    out = {}
    with pd.HDFStore(path, mode="r") as store:
        for key in store.keys():
            name = key.strip("/")
            frame = store.select(key, stop=1)
            out[name] = [str(c) for c in getattr(frame, "columns", [])]
    return out


def _diagnostics() -> dict:
    """Fetch the release's diagnostics through the managed bundle keys."""
    from policyengine.provenance.dataset_materialization import (
        materialize_dataset,
    )

    out = {}
    for key in DIAGNOSTIC_KEYS:
        try:
            source = materialize_dataset("uk", key)
            out[key] = {
                "path": str(source.path),
                "data": json.loads(Path(source.path).read_text()),
            }
        except Exception as exc:  # recorded, the gate decides
            out[key] = {"error": f"{type(exc).__name__}: {exc}"}
    return out


def release_estimates(diagnostics: dict, spec: dict):
    """Sum the release's final estimates for one gate aggregate.

    Returns ``(value, period, names)``; ``value`` is None when the
    diagnostics lack the targets.
    """
    entry = diagnostics.get("calibration_diagnostics", {})
    targets = entry.get("data", {}).get("targets", []) if entry else []
    chosen = []
    for target in targets:
        base = str(target.get("target_name") or target.get("name", ""))
        base = base.split("@2", 1)[0] if "@2" in base else base
        name = str(target.get("name", ""))
        if base in spec.get("targets", ()) or (
            spec.get("target_prefix")
            and name.startswith(spec["target_prefix"])
        ):
            chosen.append(target)
    if not chosen:
        return None, None, []
    periods = sorted({int(t["period"]) for t in chosen})
    if len(periods) != 1:
        return None, None, [t["name"] for t in chosen]
    value = float(sum(float(t["final_estimate"]) for t in chosen))
    return value, periods[0], sorted(t["name"] for t in chosen)


def model_total(sim, name: str, year: int, spec: dict) -> float:
    if name == "household_weight":
        weights = _values(sim, "household_weight", year).astype(np.float64)
        country = spec.get("country")
        if country:
            names = _decode(_values(sim, "country", year))
            weights = weights[names == country]
        return float(weights.sum())
    return float(sim.calculate(name, year).sum())


def run_gate(sim, year: int, *, dataset_path: Path | None) -> dict:
    """Step 0 of section 3.2 for ``year``; returns the gate record."""
    started = time.time()
    system = sim.tax_benefit_system
    adds, subtracts, ahc_subtracts = hbai_lists(sim)
    groups = load_component_groups()
    reported = groups["reported_benefits"]["reported"]
    wanted = (
        IDENTIFIER_VARIABLES
        + DEMOGRAPHIC_VARIABLES
        + HBAI_PERSON_VARIABLES
        + MODEL_OUTPUT_VARIABLES
        + EXTRA_VARIABLES
        + tuple(adds)
        + tuple(subtracts)
        + tuple(ahc_subtracts)
        + tuple(reported)
        + tuple(r.removesuffix("_reported") for r in reported)
    )
    wanted = tuple(dict.fromkeys(wanted))
    missing = [n for n in wanted if n not in system.variables]
    record: dict = {
        "year": year,
        "fiscal_year_label": fiscal_year_label(year),
        "variables_checked": len(wanted),
        "variables_missing": missing,
        "hbai_adds": adds,
        "hbai_subtracts": subtracts,
        "ahc_subtracts": ahc_subtracts,
    }
    _, unknown = route_components(adds, subtracts, groups)
    record["components_unmapped"] = unknown
    record["enums"] = {
        name: [m.name for m in system.variables[name].possible_values]
        for name in ENUMS
    }
    enum_problems = []
    for name, code_key in ENUMS.items():
        members = set(record["enums"][name]) - set(EXCLUDED_MEMBERS)
        if members != set(CODES[code_key]) - {"MULTI_UNIT"}:
            enum_problems.append(name)
    record["enum_mismatches"] = enum_problems

    if dataset_path is not None and dataset_path.exists():
        columns = _h5_columns(dataset_path)
        all_columns = sorted({c for cols in columns.values() for c in cols})
        record["dataset_tables"] = {k: len(v) for k, v in columns.items()}
        record["dataset_columns_unknown_to_model"] = [
            c for c in all_columns if c not in system.variables
        ]
        hbai_inputs = [
            n
            for n in list(adds) + list(subtracts) + list(ahc_subtracts)
            if not system.variables[n].formulas
            and not getattr(system.variables[n], "adds", None)
        ]
        record["hbai_input_variables_absent_from_dataset"] = [
            n for n in hbai_inputs if n not in all_columns
        ]
    else:
        record["dataset_columns_unknown_to_model"] = None
        record["hbai_input_variables_absent_from_dataset"] = None

    diagnostics = _diagnostics()
    comparisons = {}
    for name, spec in GATE_AGGREGATES.items():
        value, period, names = release_estimates(diagnostics, spec)
        total = (
            None if period is None else model_total(sim, name, period, spec)
        )
        gap = None if not value or total is None else total / value - 1
        comparisons[name] = {
            "model_total": total,
            "release_value": value,
            "release_field": names,
            "period": period,
            "relative_gap": gap,
            "within_tolerance": None
            if gap is None
            else abs(gap) <= GATE_AGGREGATE_TOLERANCE,
        }
    record["aggregate_tolerance"] = GATE_AGGREGATE_TOLERANCE
    record["aggregates"] = comparisons
    record["diagnostics_files"] = {
        k: v.get("path") or v.get("error") for k, v in diagnostics.items()
    }
    hbai_missing = [
        n for n in adds + subtracts + ahc_subtracts if n in missing
    ]
    failures = []
    if hbai_missing:
        failures.append(f"HBAI components missing: {hbai_missing}")
    if missing:
        failures.append(f"section 3.4 variables missing: {missing}")
    if enum_problems:
        failures.append(f"enum members differ: {enum_problems}")
    off = [n for n, c in comparisons.items() if c["within_tolerance"] is False]
    if off:
        failures.append(f"aggregates beyond tolerance: {off}")
    unchecked = [
        n for n, c in comparisons.items() if c["within_tolerance"] is None
    ]
    record["aggregates_without_release_value"] = unchecked
    if unchecked:
        failures.append(f"aggregates with no release estimate: {unchecked}")
    record["failures"] = failures
    record["passed"] = not failures
    record["seconds"] = round(time.time() - started, 1)
    return record


# ----------------------------------------------------------------------
# Extraction
# ----------------------------------------------------------------------


def _model_median(income: np.ndarray, person_weight: np.ndarray) -> float:
    from microdf import MicroSeries

    return float(MicroSeries(income, weights=person_weight).median())


def _parameter_weights(sim, year: int, basis: str) -> dict:
    scale = sim.tax_benefit_system.parameters(
        f"{year}-01-01"
    ).household.demographic.equiv
    node = getattr(scale, basis)
    return {
        "first_adult": float(node.first_adult),
        "other_adult": float(node.second_adult),
        "child_14_plus": float(node.child_over_14),
        "child_under_14": float(node.child_under_14),
    }


def extract_year(sim, year: int, *, sample: int | None = None) -> dict:
    """Run the model for ``year`` and return ``{"bundle", "audit"}``.

    The float audit (tier 1 on the model's own values) runs on the whole
    population; ``sample`` keeps only the first ``sample`` positive-weight
    households in the returned bundle (for the model test).
    """
    started = time.time()
    s = Structure(sim, year)
    groups = load_component_groups()
    adds, subtracts, ahc_subtracts = hbai_lists(sim)
    routed, unknown = route_components(adds, subtracts, groups)

    def to_bu(name: str) -> np.ndarray:
        return s.to_bu(_values(sim, name, year), _entity(sim, name))

    # Money columns in floats at benefit-unit level.
    floats: dict[str, np.ndarray] = {}
    for column, names in routed.items():
        acc = np.zeros(s.n_bu)
        for name in names:
            acc += to_bu(name)
        floats[column] = acc
    for column, entry in groups["housing"].items():
        floats[column] = sum(to_bu(n) for n in entry["variables"])
    for column, entry in groups["extras"].items():
        floats[column] = sum(to_bu(n) for n in entry["variables"])
    base_year = _dataset_year(sim)
    if year == base_year:
        for group, names_in in reported_by_group(groups).items():
            floats[f"rep_{group}"] = sum(
                (to_bu(n) for n in names_in), np.zeros(s.n_bu)
            )
            floats[f"mod_{group}"] = sum(
                (to_bu(n.removesuffix("_reported")) for n in names_in),
                np.zeros(s.n_bu),
            )

    # Model outputs (household).
    hh = {
        name: _values(sim, name, year).astype(np.float64)
        for name in (
            "household_weight",
            "household_count_people",
            "hbai_household_net_income_before_reset_to_zero",
            "hbai_household_net_income",
            "hbai_household_net_income_ahc",
            "household_equivalisation_bhc",
            "household_equivalisation_ahc",
            "equiv_hbai_household_net_income",
            "equiv_hbai_household_net_income_ahc",
            *POVERTY_FLAGS.values(),
            *LINES.values(),
        )
    }

    # Tier 1 on floats.
    bu_pre = sum(floats[c] for c in ADD_COLUMNS) - sum(
        floats[c] for c in SUBTRACT_COLUMNS
    )
    hh_pre = s.bu_to_hh(bu_pre)
    model_pre = hh["hbai_household_net_income_before_reset_to_zero"]
    model_bhc = hh["hbai_household_net_income"]
    model_ahc = hh["hbai_household_net_income_ahc"]
    hh_housing = s.bu_to_hh(sum(floats[c] for c in HOUSING_COLUMNS))
    hh_scale = s.bu_to_hh(
        sum(np.abs(floats[c]) for c in (*ADD_COLUMNS, *SUBTRACT_COLUMNS))
    )
    pre_tolerance = FLOAT_TOLERANCE + FLOAT32_RELATIVE_TOLERANCE * hh_scale
    ahc_tolerance = FLOAT_TOLERANCE + FLOAT32_RELATIVE_TOLERANCE * (
        np.abs(model_bhc)
        + s.bu_to_hh(sum(np.abs(floats[c]) for c in HOUSING_COLUMNS))
    )
    pre_diff = np.abs(hh_pre - model_pre)
    ahc_diff = np.abs(model_bhc - hh_housing - model_ahc)
    float_audit = {
        "identity_bhc_max_abs_diff": float(pre_diff.max()),
        "identity_bhc_max_excess_over_tolerance": float(
            (pre_diff - pre_tolerance).max()
        ),
        "identity_bhc_mismatches": int(np.sum(pre_diff > pre_tolerance)),
        "reset_mismatches": int(
            np.sum(np.abs(np.maximum(model_pre, 0) - model_bhc) > 1e-6)
        ),
        "ahc_max_abs_diff": float(ahc_diff.max()),
        "ahc_mismatches": int(np.sum(ahc_diff > ahc_tolerance)),
        "float32_relative_tolerance": FLOAT32_RELATIVE_TOLERANCE,
        "components_unmapped": unknown,
    }

    # People and composition.
    person = {
        name: _values(sim, name, year)
        for name in (
            "age",
            "is_hbai_adult",
            "is_hbai_child_under_14",
            "is_hbai_child_aged_14_or_over",
            "is_hbai_pensioner",
            "is_hbai_working_age_adult",
            "in_work",
            "is_disabled_for_benefits",
            "is_household_head",
            "is_benunit_head",
            "person_weight",
        )
    }
    flags = {
        k: np.asarray(v, dtype=bool)
        for k, v in person.items()
        if k not in ("age", "person_weight")
    }
    working = flags["in_work"] & flags["is_hbai_working_age_adult"]

    def counts(level: str) -> dict[str, np.ndarray]:
        def count(mask):
            return np.rint(s.person_to(mask, level)).astype(np.int64)

        size = s.n_hh if level == "household" else s.n_bu
        out = {
            "nper": count(np.ones_like(flags["is_hbai_adult"])),
            "n_adult": count(flags["is_hbai_adult"]),
            "n_ch_u14": count(flags["is_hbai_child_under_14"]),
            "n_ch_14p": count(flags["is_hbai_child_aged_14_or_over"]),
            "n_pen": count(flags["is_hbai_pensioner"]),
            "n_wa": count(flags["is_hbai_working_age_adult"]),
            "n_working": count(working),
            "n_dis": count(flags["is_disabled_for_benefits"]),
        }
        head = (
            "is_household_head"
            if level == "household"
            else ("is_benunit_head")
        )
        index = s.person_hh if level == "household" else s.person_bu
        hage = np.zeros(size)
        mask = flags[head]
        hage[index[mask]] = person["age"][mask]
        out["hage"] = np.rint(hage).astype(np.int64)
        return out

    hh_counts = counts("household")
    bu_counts = counts("benunit")
    n_children = hh_counts["n_ch_u14"] + hh_counts["n_ch_14p"]
    dependent = _values(sim, "is_hbai_dependent_child", year).astype(bool)
    child_check = int(
        np.sum(
            np.rint(s.person_to(dependent, "household")).astype(np.int64)
            != n_children
        )
    )
    adult_check = int(
        np.sum(hh_counts["n_wa"] + hh_counts["n_pen"] != hh_counts["n_adult"])
    )
    float_audit["child_count_mismatches"] = child_check
    float_audit["adult_type_mismatches"] = adult_check
    float_audit["household_head_fallbacks"] = s.n_head_fallback

    # Equivalisation from counts and the model's own parameters.
    weights = {b: _parameter_weights(sim, year, b) for b in ("bhc", "ahc")}
    from povcalc.uk.bundle import additive_factor

    eq_mismatch = {}
    for basis in ("bhc", "ahc"):
        recomputed = additive_factor(hh_counts, weights[basis])
        model = hh[f"household_equivalisation_{basis}"]
        eq_mismatch[basis] = int(
            np.sum(np.abs(recomputed - model) > EQUIVALISATION_TOLERANCE)
        )
    float_audit["equivalisation_mismatches"] = eq_mismatch

    # Codes.
    names = {
        k: _decode(_values(sim, k, year)) for k in ENUMS if k != "family_type"
    }
    raw_weight = hh["household_weight"]
    w_int = np.rint(raw_weight * WEIGHT_SCALE).astype(np.int64)
    keep = w_int > 0
    for name in names:
        bad = keep & np.isin(names[name], EXCLUDED_MEMBERS)
        if np.any(bad):
            raise AssertionError(
                f"{int(bad.sum())} positive-weight households have "
                f"{name} = UNKNOWN"
            )
    safe = {
        name: np.where(keep, values, CODES[ENUMS[name]][0])
        for name, values in names.items()
    }
    region = _enum_codes(safe["region"], CODES["region"], "region")
    country = _enum_codes(safe["country"], CODES["country"], "country")
    tenure = _enum_codes(safe["tenure_type"], CODES["tenure"], "tenure")
    n_units = np.bincount(s.bu_hh, minlength=s.n_hh)
    hh_codes = composition_codes(
        hh_counts["n_adult"],
        hh_counts["n_pen"],
        hh_counts["n_ch_u14"],
        hh_counts["n_ch_14p"],
        hh_counts["n_wa"],
        hh_counts["n_working"],
        n_units=n_units,
    )
    bu_codes = composition_codes(
        bu_counts["n_adult"],
        bu_counts["n_pen"],
        bu_counts["n_ch_u14"],
        bu_counts["n_ch_14p"],
        bu_counts["n_wa"],
        bu_counts["n_working"],
    )

    # Integer money columns: household rounded, benefit units allocated.
    hh_int, bu_int = {}, {}
    for name, values in floats.items():
        hh_int[name], bu_int[name] = allocate_rounded(values, s.bu_hh, s.n_hh)
    for table, pre in ((hh_int, model_pre), (bu_int, bu_pre)):
        integer_sum = sum(table[c] for c in ADD_COLUMNS) - sum(
            table[c] for c in SUBTRACT_COLUMNS
        )
        table["resid_bhc"] = np.rint(pre).astype(np.int64) - integer_sum

    def unit_table(c, codes, w, hh_index=None):
        nper = c["nper"]
        any_dis = (c["n_dis"] > 0).astype(np.int64)
        any_work = (c["n_working"] > 0).astype(np.int64)
        return {
            "w_all": w * nper,
            "w_child": w * (c["n_ch_u14"] + c["n_ch_14p"]),
            "w_wa": w * c["n_wa"],
            "w_pen": w * c["n_pen"],
            "w_dis": w * nper * any_dis,
            "w_inwork": w * nper * any_work,
            "nper": nper,
            "n_adult": c["n_adult"],
            "n_ch_u14": c["n_ch_u14"],
            "n_ch_14p": c["n_ch_14p"],
            "n_pen": c["n_pen"],
            "hage": c["hage"],
            "region": region if hh_index is None else region[hh_index],
            "country": country if hh_index is None else country[hh_index],
            "tenure": tenure if hh_index is None else tenure[hh_index],
            "famtype": codes["famtype"],
            "work": codes["work"],
            "any_dis": any_dis,
            "mis_type": codes["mis_type"],
        }

    household = unit_table(hh_counts, hh_codes, w_int)
    household.update(hh_int)
    household[SOURCE_COLUMN] = source_index(source_household_ids(sim, year))
    benefit_unit = unit_table(bu_counts, bu_codes, w_int[s.bu_hh], s.bu_hh)
    benefit_unit.update(bu_int)
    benefit_unit["hh"] = s.bu_hh

    # Weight conservation against the model's person weights.
    person_total = float(np.asarray(person["person_weight"]).sum())
    float_audit["person_weight_total_relative_gap"] = (
        float(household["w_all"].sum()) / WEIGHT_SCALE / person_total - 1
    )
    float_audit["adult_child_type_sum_mismatches"] = int(
        np.sum(
            household["w_child"] + household["w_wa"] + household["w_pen"]
            != household["w_all"]
        )
    )

    # pe block from the model.
    pe_rows = {
        "bhc_pre": np.rint(model_pre).astype(np.int64),
    }
    pe_rows["bhc"] = np.maximum(pe_rows["bhc_pre"], 0)
    pe_rows["ahc"] = pe_rows["bhc"] - sum(hh_int[c] for c in HOUSING_COLUMNS)
    for basis in ("bhc", "ahc"):
        pe_rows[f"eq_{basis}_1e4"] = np.rint(
            hh[f"household_equivalisation_{basis}"] * EQUIVALISATION_SCALE
        ).astype(np.int64)
    for key, name in POVERTY_FLAGS.items():
        pe_rows[key] = hh[name].astype(np.int64)
    person_w = raw_weight * hh["household_count_people"]
    scalars = {
        "median_bhc": _model_median(
            hh["equiv_hbai_household_net_income"], person_w
        ),
        "median_ahc": _model_median(
            hh["equiv_hbai_household_net_income_ahc"], person_w
        ),
    }
    for key, name in LINES.items():
        values = hh[name]
        if np.ptp(values) > 1e-9:
            raise AssertionError(f"{name} varies across households")
        scalars[key] = float(values[0])

    # Absolute flags from model floats and lines (tier-1 check 5).
    abs_float = {}
    for key, name in POVERTY_FLAGS.items():
        if not key.startswith("abs"):
            continue
        basis = key.rsplit("_", 1)[1]
        income = hh[
            "equiv_hbai_household_net_income"
            if basis == "bhc"
            else "equiv_hbai_household_net_income_ahc"
        ]
        line = scalars[key.replace("poor", "line")]
        abs_float[key] = int(
            np.sum((income < line).astype(np.int64) != pe_rows[key])
        )
    float_audit["absolute_flag_mismatches_float"] = abs_float
    # Relative: the engine's median convention on the model's floats.
    engine_median = {}
    for basis, name in (
        ("bhc", "equiv_hbai_household_net_income"),
        ("ahc", "equiv_hbai_household_net_income_ahc"),
    ):
        engine_median[basis] = inverse_cdf_median(
            hh[name][keep], np.rint(person_w[keep] * WEIGHT_SCALE)
        )
    float_audit["median_engine_vs_model_relative_gap"] = {
        b: engine_median[b] / scalars[f"median_{b}"] - 1
        if scalars[f"median_{b}"]
        else None
        for b in ("bhc", "ahc")
    }
    share = _headline_share()
    if share is not None:
        rel = {}
        for basis, name in (
            ("bhc", "equiv_hbai_household_net_income"),
            ("ahc", "equiv_hbai_household_net_income_ahc"),
        ):
            flags_now = hh[name] < share * scalars[f"median_{basis}"]
            rel[basis] = int(
                np.sum(
                    flags_now.astype(np.int64) != pe_rows[f"rel_poor_{basis}"]
                )
            )
        float_audit["relative_flag_mismatches_float"] = rel
    else:
        float_audit["relative_flag_mismatches_float"] = (
            "skipped: methods.json headline_median_share not available"
        )

    # Keep positive-weight households and re-index benefit units.
    keep_index = np.flatnonzero(keep)
    if sample is not None:
        keep_index = keep_index[:sample]
    new_position = np.full(s.n_hh, -1, dtype=np.int64)
    new_position[keep_index] = np.arange(len(keep_index))
    bu_keep = new_position[s.bu_hh] >= 0
    household = {k: v[keep_index] for k, v in household.items()}
    benefit_unit = {k: v[bu_keep] for k, v in benefit_unit.items()}
    benefit_unit["hh"] = new_position[s.bu_hh[bu_keep]]
    pe_rows = {k: v[keep_index] for k, v in pe_rows.items()}

    bundle_pe = {k: [int(x) for x in v] for k, v in pe_rows.items()}
    bundle_pe.update(scalars)
    provenance = dict(getattr(sim, "policyengine_bundle", {}) or {})
    provenance = json.loads(json.dumps(provenance, default=str))
    bundle = {
        "schema": SCHEMA,
        "country": "uk",
        "year": year,
        "fiscal_year_label": fiscal_year_label(year),
        "dataset": "microcosm_uk",
        "release": _release_from_uri(
            provenance.get("runtime_dataset_uri", "")
        ),
        "build": provenance.get("certified_data_build_id"),
        "policyengine_uk_version": _versions()["policyengine-uk"],
        "policyengine_version": _versions()["policyengine"],
        "synthetic": False,
        "calculated_only": True,
        "weight_scale": WEIGHT_SCALE,
        "base_year": base_year,
        "codes": CODES,
        "household": {k: [int(x) for x in v] for k, v in household.items()},
        "benefit_unit": {
            k: [int(x) for x in v] for k, v in benefit_unit.items()
        },
        "pe": bundle_pe,
        "policyengine_bundle": _provenance_summary(provenance),
        "sample": sample,
    }
    validate_uk_bundle(bundle)
    ref = {
        "equivalence_scales": {"modified_oecd": weights},
        "methods": (
            {"headline_median_share": {"value": share}}
            if share is not None
            else {}
        ),
    }
    integer_audit = verify_uk_bundle_identities(bundle, ref=ref)
    audit = {
        "float": float_audit,
        "integer": integer_audit.to_dict(),
        "n_households_model": s.n_hh,
        "n_households_zero_weight": int(np.sum(~keep)),
        "n_benefit_units_model": s.n_bu,
        "seconds": round(time.time() - started, 1),
    }
    bundle["audit"] = audit
    problems = tier1_problems(float_audit) + integer_audit.problems
    if problems:
        raise AssertionError(f"{year} tier-1 audit failed: {problems}")
    return {"bundle": bundle, "audit": audit, "scalars": scalars}


def tier1_problems(float_audit: dict) -> list[str]:
    problems = []
    for key in (
        "identity_bhc_mismatches",
        "reset_mismatches",
        "ahc_mismatches",
        "child_count_mismatches",
        "adult_type_mismatches",
        "adult_child_type_sum_mismatches",
    ):
        if float_audit[key]:
            problems.append(f"{key} = {float_audit[key]}")
    for group in (
        "equivalisation_mismatches",
        "absolute_flag_mismatches_float",
        "relative_flag_mismatches_float",
    ):
        value = float_audit[group]
        if isinstance(value, dict):
            bad = {k: v for k, v in value.items() if v}
            if bad:
                problems.append(f"{group} = {bad}")
    if abs(float_audit["person_weight_total_relative_gap"]) > 1e-6:
        problems.append("person weights not conserved")
    for basis, gap in (
        float_audit["median_engine_vs_model_relative_gap"] or {}
    ).items():
        if gap is None or not abs(gap) <= MEDIAN_RELATIVE_TOLERANCE:
            problems.append(
                f"the {basis} median differs from the model's by a share of "
                f"{gap}"
            )
    return problems


def crosscheck_problems(crosscheck: dict | None, years) -> list[str]:
    """Why the policyengine.py cross-check does not pass (empty if it does).

    A check that did not run, errored, or compared nothing is a problem.
    """
    if not crosscheck:
        return ["the policyengine.py cross-check did not run"]
    if "error" in crosscheck:
        return [f"policyengine.py cross-check: {crosscheck['error']}"]
    problems = []
    for year in years:
        entries = crosscheck.get(str(year))
        if not entries:
            problems.append(f"{year}: no policyengine.py rates")
        elif "error" in entries:
            problems.append(f"{year}: {entries['error']}")
        else:
            for name, entry in entries.items():
                diff = entry.get("abs_diff")
                if diff is None or not diff <= CROSSCHECK_TOLERANCE:
                    problems.append(
                        f"{year}: {name} differs from policyengine.py by "
                        f"{diff}"
                    )
    return problems


def _headline_share() -> float | None:
    """The headline share from piece 2's methods table, if present."""
    try:
        from povcalc.uk.reference import load_uk_reference

        entry = load_uk_reference()["methods"]["headline_median_share"]
    except Exception:
        path = REPO_ROOT / "povcalc/uk/data/methods.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text())
            entry = data.get("headline_median_share") or data.get(
                "methods", {}
            ).get("headline_median_share")
        except (ValueError, AttributeError):
            return None
    if isinstance(entry, dict):
        entry = entry.get("value")
    return float(entry) if isinstance(entry, (int, float)) else None


def _dataset_year(sim) -> int:
    dataset = getattr(sim, "dataset", None)
    year = getattr(dataset, "time_period", None)
    if year is None:
        return UK_BUNDLE_YEARS[0]
    return int(str(year)[:4])


def _release_from_uri(uri: str) -> str | None:
    parts = uri.split("/releases/")
    return parts[1].split("/")[0] if len(parts) > 1 else None


def _provenance_summary(provenance: dict) -> dict:
    keep = (
        "bundle_id",
        "policyengine_version",
        "model_package",
        "model_version",
        "data_package",
        "data_version",
        "default_dataset",
        "certified_data_build_id",
        "certified_data_artifact_sha256",
        "data_build_model_version",
        "compatibility_basis",
        "certified_by",
        "managed_by",
        "runtime_dataset",
        "runtime_dataset_uri",
        "runtime_dataset_revision",
        "runtime_dataset_sha256",
    )
    return {k: provenance.get(k) for k in keep if k in provenance}


# ----------------------------------------------------------------------
# policyengine.py cross-check (A1.3)
# ----------------------------------------------------------------------


def crosscheck_with_policyengine(years, bundles: dict) -> dict:
    """Compare policyengine.py's own headline rates with each bundle's.

    Uses ``pe.uk.ensure_datasets`` (year files under the cache) and
    ``calculate_uk_poverty_rates``. Returns per-year rate pairs and their
    absolute difference; failures are recorded, not raised.
    """
    out = {}
    try:
        import policyengine as pe
        from policyengine.core import Simulation
        from policyengine.outputs.poverty import calculate_uk_poverty_rates
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    try:
        datasets = pe.uk.ensure_datasets(
            years=list(years), data_folder=str(CACHE_DIR / "data")
        )
    except Exception as exc:
        return {"error": f"ensure_datasets: {type(exc).__name__}: {exc}"}
    model = pe.uk.model
    for key, dataset in datasets.items():
        year = int(getattr(dataset, "year", 0) or str(key).rsplit("_", 1)[-1])
        bundle = bundles.get(year)
        if bundle is None:
            continue
        try:
            simulation = Simulation(
                dataset=dataset, tax_benefit_model_version=model
            )
            simulation.run()
            rates = calculate_uk_poverty_rates(simulation)
            ours = bundle_rates(bundle)
            entries = {}
            for item in rates.outputs:
                name = item.poverty_variable
                theirs = float(item.rate)
                mine = ours.get(name)
                entries[name] = {
                    "policyengine": theirs,
                    "bundle": mine,
                    "abs_diff": None if mine is None else abs(theirs - mine),
                }
            out[str(year)] = entries
        except Exception as exc:
            out[str(year)] = {"error": f"{type(exc).__name__}: {exc}"}
    return out


def bundle_rates(bundle: dict) -> dict[str, float]:
    """Person-weighted rates of the model's own flags in a bundle."""
    w = np.asarray(bundle["household"]["w_all"], dtype=np.float64)
    out = {}
    for key, name in POVERTY_FLAGS.items():
        flags = np.asarray(bundle["pe"][key], dtype=np.float64)
        out[name] = float((flags * w).sum() / w.sum())
    return out


# ----------------------------------------------------------------------
# Records and main
# ----------------------------------------------------------------------


#: The only fields of the committed record. None is derived from the
#: microdata: package pins, the bundle id, the published dataset's identity
#: (release, build, revision, file sha256), the build date and pass/fail
#: booleans. Counts, gaps, diffs, rates, medians and the hashes of the real
#: bundles stay in the local record (Amendment A2.1).
COMMITTED_DATASET_KEYS = (
    "repo_id",
    "release",
    "build",
    "uri",
    "revision",
    "sha256",
    "built_with_model_version",
    "compatibility_basis",
    "certified_by",
    "sha256_verified",
)


def _tier1_passed(audits: dict, crosscheck: dict | None) -> bool | None:
    """True when every year's float and integer tier-1 audit passed and the
    bundles' rates match policyengine.py's."""
    if not audits:
        return None
    if crosscheck_problems(crosscheck, audits):
        return False
    try:
        return all(
            a["integer"].get("ok") is True and not tier1_problems(a["float"])
            for a in audits.values()
        )
    except (KeyError, TypeError, AttributeError):
        return False


def committed_record(local: dict) -> dict:
    """The committed build record: provenance and pass/fail only.

    Derived from the full local record so the two cannot disagree. Nothing
    in it is computed from the microdata.
    """
    dataset = local.get("dataset") or {}
    gate = local.get("compatibility_gate") or {}
    audits = local.get("audits") or {}
    record = {
        "description": (
            "Pins and provenance of the Microcosm UK unit bundles, written "
            "by scripts/uk/build_uk_bundles.py: package versions, the "
            "published dataset's identity, the build date and whether the "
            "step 0 compatibility gate and the tier-1 audit passed. Every "
            "value computed from the microdata (counts, gaps, diffs, rates, "
            "medians, bundle hashes) stays in the local record "
            "~/.cache/povcalc/uk/" + LOCAL_RECORD_NAME + " until "
            "publication is cleared (design A2.1)."
        ),
        "synthetic": False,
        "aggregates_withheld": True,
        "data_derived_values_withheld": True,
        "policyengine": local.get("policyengine"),
        "policyengine_requirement": local.get("policyengine_requirement"),
        "policyengine_uk": local.get("policyengine_uk"),
        "policyengine_core": local.get("policyengine_core"),
        "bundle_id": local.get("bundle_id"),
        "built_on": local.get("built_on"),
        "dataset": {
            k: dataset[k] for k in COMMITTED_DATASET_KEYS if k in dataset
        },
        "period_convention": dict(local.get("period_convention") or {}),
        "weight_scale": local.get("weight_scale"),
        "compatibility_gate": {
            "year": gate.get("year"),
            "fiscal_year_label": gate.get("fiscal_year_label"),
            "passed": gate.get("passed") is True,
        },
    }
    passed = _tier1_passed(audits, local.get("policyengine_crosscheck"))
    if passed is not None:
        record["tier1_audit"] = {
            "years": sorted(int(y) for y in audits),
            "passed": passed,
        }
    return record


def write_records(local: dict) -> None:
    """Full record to the cache; provenance and pass/fail to the repo."""
    path = CACHE_DIR / LOCAL_RECORD_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(local, indent=2, default=float) + "\n")
    BUILD_RECORD.write_text(
        json.dumps(committed_record(local), indent=2) + "\n"
    )


def rewrite_committed_record() -> int:
    """Rewrite the committed record from the existing local record."""
    path = CACHE_DIR / LOCAL_RECORD_NAME
    if not path.is_file():
        raise SystemExit(f"No local build record at {path}.")
    local = json.loads(path.read_text())
    if not local.get("built_on"):
        local["built_on"] = datetime.date.fromtimestamp(
            path.stat().st_mtime
        ).isoformat()
    write_records(local)
    print(f"wrote {BUILD_RECORD}", flush=True)
    return 0


def base_record(sim) -> dict:
    provenance = _provenance_summary(
        json.loads(
            json.dumps(getattr(sim, "policyengine_bundle", {}), default=str)
        )
    )
    versions = _versions()
    return {
        "description": (
            "Full local record of the Microcosm UK build, written by "
            "scripts/uk/build_uk_bundles.py. Holds data-derived values; "
            "never commit it."
        ),
        "synthetic": False,
        "aggregates_withheld": True,
        "policyengine": versions["policyengine"],
        "policyengine_requirement": POLICYENGINE_PIN,
        "policyengine_uk": versions["policyengine-uk"],
        "policyengine_core": versions["policyengine-core"],
        "bundle_id": provenance.get("bundle_id"),
        "built_on": datetime.date.today().isoformat(),
        "dataset": {
            "repo_id": "policyengine/populace-uk-private",
            "release": _release_from_uri(
                provenance.get("runtime_dataset_uri", "")
            ),
            "build": provenance.get("certified_data_build_id"),
            "uri": provenance.get("runtime_dataset_uri"),
            "revision": provenance.get("runtime_dataset_revision"),
            "sha256": provenance.get("runtime_dataset_sha256"),
            "built_with_model_version": provenance.get(
                "data_build_model_version"
            ),
            "compatibility_basis": provenance.get("compatibility_basis"),
            "certified_by": provenance.get("certified_by"),
        },
        "period_convention": {
            str(y): fiscal_year_label(y) for y in UK_BUNDLE_YEARS
        },
        "weight_scale": WEIGHT_SCALE,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--years", type=int, nargs="+", default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--local-demo", action="store_true")
    parser.add_argument("--i-have-publication-approval", action="store_true")
    parser.add_argument("--gate-only", action="store_true")
    parser.add_argument(
        "--skip-crosscheck",
        action="store_true",
        help="For debugging: the bundles are recorded as not passing tier 1.",
    )
    parser.add_argument(
        "--rewrite-committed-record",
        action="store_true",
        help="Only rewrite povcalc/uk/data/policyengine_uk_build.json from "
        "the existing local record.",
    )
    args = parser.parse_args(argv)
    if args.rewrite_committed_record:
        return rewrite_committed_record()
    years = tuple(args.years or UK_BUNDLE_YEARS)
    approval = args.i_have_publication_approval
    outputs = [CACHE_DIR]
    if args.local_demo:
        outputs.append(LOCAL_DEMO_DIR)
    if args.out is not None:
        outputs.append(args.out)
    outputs = [
        check_output_dir(p, approval=approval, local_demo=args.local_demo)
        for p in outputs
    ]
    if not os.environ.get("HUGGING_FACE_TOKEN"):
        token_file = Path.home() / ".cache/huggingface/token"
        if token_file.exists():
            os.environ["HUGGING_FACE_TOKEN"] = token_file.read_text().strip()

    sim = managed_simulation()
    local = base_record(sim)
    dataset_path = None
    source = (getattr(sim, "policyengine_bundle", {}) or {}).get(
        "runtime_dataset_source"
    )
    if source:
        dataset_path = (CACHE_DIR / source).resolve()
        if dataset_path.exists():
            digest = sha256_file(dataset_path)
            local["dataset"]["sha256_verified"] = (
                digest == local["dataset"]["sha256"]
            )
    print("Step 0: compatibility gate", flush=True)
    gate = run_gate(sim, years[0], dataset_path=dataset_path)
    local["compatibility_gate"] = gate
    if not gate["passed"]:
        local["bundles"] = {}
        write_records(local)
        print("Gate failed: " + "; ".join(gate["failures"]), flush=True)
        return 2
    if args.gate_only:
        write_records(local)
        print("Gate passed.", flush=True)
        return 0

    # Nothing is written until every year has passed every check.
    bundles, hashes, local_audits = {}, {}, {}
    for year in years:
        print(f"Building {year}", flush=True)
        result = extract_year(sim, year)
        bundles[year] = result["bundle"]
        local_audits[str(year)] = dict(result["audit"], pe=result["scalars"])
    local["audits"] = local_audits
    if not args.skip_crosscheck:
        print("Cross-check with policyengine.py outputs", flush=True)
        local["policyengine_crosscheck"] = crosscheck_with_policyengine(
            years, bundles
        )
        problems = crosscheck_problems(local["policyengine_crosscheck"], years)
        if problems:
            local["bundles"] = {}
            write_records(local)
            print(
                "Cross-check failed, no bundle written: "
                + "; ".join(problems),
                flush=True,
            )
            return 3
    for year, bundle in bundles.items():
        for folder in outputs:
            path = write_bundle_file(bundle, folder / bundle_filename(year))
            hashes[bundle_filename(year)] = sha256_file(path)
            print(f"  wrote {path}", flush=True)
    local["bundles"] = hashes
    write_records(local)
    if args.skip_crosscheck:
        print(
            "Cross-check skipped: the record says tier 1 did not pass, and "
            "build_uk_artifacts.py will refuse these bundles.",
            flush=True,
        )
    print("Done.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
