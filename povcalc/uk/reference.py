"""Packaged reference tables for UK poverty measurement.

Every number lives in ``povcalc/uk/data/*.json`` with its source:

- ``pe_uk_parameters.json``: generated from policyengine-uk 3.0.1 by
  ``scripts/uk/build_pe_uk_parameters.py`` (equivalence weights, absolute
  lines, OBR indices, weeks per year).
- ``hbai_medians_and_lines.json``, ``inflation_indices.json``,
  ``hbai_benchmarks.json``, ``statutory_targets.json`` and
  ``deprivation_and_persistence_benchmarks.json``: transcribed from the
  pinned files in ``data/uk_benchmark_sources/`` by its
  ``build_uk_reference_data.py``.
- ``methods.json``, ``equivalence_scales.json``, ``smc_benchmarks.json``,
  ``mis_budgets.json``, ``destitution_thresholds.json`` and
  ``fuel_poverty_benchmarks.json``: hand-written, each value with its
  source (and ``status`` where it is a povcalc choice or still pending).
- ``hbai_component_groups.json``: the bundle column map (data piece).

:func:`load_uk_reference` returns them as one JSON-serialisable dict whose
``methods``, ``equivalence_scales``, ``medians_and_lines``,
``inflation_indices``, ``budgets`` and ``component_groups`` keys follow the
engine ``ref`` contract (UK design Amendment A2.3). Missing data raises
``FileNotFoundError`` or ``KeyError`` only.
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

DATA_DIR = Path(__file__).resolve().parent / "data"

FILES = {
    "pe_parameters": "pe_uk_parameters.json",
    "methods": "methods.json",
    "equivalence_scales": "equivalence_scales.json",
    "medians_and_lines": "hbai_medians_and_lines.json",
    "inflation_indices": "inflation_indices.json",
    "benchmarks": "hbai_benchmarks.json",
    "statutory_targets": "statutory_targets.json",
    "smc": "smc_benchmarks.json",
    "mis": "mis_budgets.json",
    "destitution": "destitution_thresholds.json",
    "fuel_poverty": "fuel_poverty_benchmarks.json",
    "deprivation_and_persistence": (
        "deprivation_and_persistence_benchmarks.json"
    ),
    "component_groups": "hbai_component_groups.json",
}

WEIGHT_KEYS = ("first_adult", "other_adult", "child_14_plus", "child_under_14")
AHC_HOUSING_COSTS = ("hbai", "hbai_plus_mortgage_capital", "ahc")
BHC_HOUSING_COSTS = ("none", "bhc")
ABSOLUTE_ANCHORS = ("fye2025", "fye2011")


def _read(name: str) -> dict:
    path = DATA_DIR / name
    if not path.exists():
        raise FileNotFoundError(
            f"povcalc/uk/data/{name} is missing; rebuild it (see "
            "povcalc/uk/reference.py)."
        )
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _raw(key: str) -> dict:
    return _read(FILES[key])


def _val(entry: Any) -> Any:
    if isinstance(entry, Mapping) and "value" in entry:
        return entry["value"]
    return entry


def variant_for(housing_costs: str) -> str:
    """``"bhc"`` or ``"ahc"`` for a ``housing_costs`` value."""
    if housing_costs in BHC_HOUSING_COSTS:
        return "bhc"
    if housing_costs in AHC_HOUSING_COSTS:
        return "ahc"
    raise ValueError(
        f"housing_costs {housing_costs!r} is not one of "
        f"{BHC_HOUSING_COSTS + AHC_HOUSING_COSTS}"
    )


# --------------------------------------------------------------------------
# Engine views
# --------------------------------------------------------------------------


def _latest(series: Mapping[str, Any]) -> Any:
    return series[max(series, key=int)]


def _equivalence_scales(pe: dict, raw: dict) -> dict:
    values = pe["values"]
    scales = {}
    for name, entry in raw["scales"].items():
        out = {
            k: v
            for k, v in entry.items()
            if k not in ("from_pe_parameters", "same_as", "variant")
        }
        paths = entry.get("from_pe_parameters")
        if paths:
            for variant, mapping in paths.items():
                out[variant] = {
                    weight: _latest(values[path])
                    for weight, path in mapping.items()
                }
            out["parameter_paths"] = paths
        scales[name] = out
    for name, entry in raw["scales"].items():
        if "same_as" in entry:
            weights = dict(scales[entry["same_as"]][entry["variant"]])
            scales[name]["any"] = weights
            scales[name][entry["variant"]] = dict(weights)
    for name, entry in scales.items():
        for variant in ("bhc", "ahc", "any"):
            if variant in entry and set(entry[variant]) != set(WEIGHT_KEYS):
                raise KeyError(
                    f"equivalence scale {name!r} ({variant}) needs weights "
                    f"{WEIGHT_KEYS}"
                )
    return scales


def _bundle_years() -> tuple:
    try:
        from .spec import UK_BUNDLE_YEARS
    except ImportError:
        return ()
    return tuple(UK_BUNDLE_YEARS)


def _move_table(table: dict, ratio: float, method: str) -> dict:
    out = {}
    for label, entry in table.items():
        out[label] = {
            "value": float(_val(entry)) * ratio,
            "derived": method,
            "source_title": entry.get("source_title"),
            "source_url": entry.get("source_url"),
        }
    return out


def _budget_tables(
    published: Dict[str, dict],
    derived_index: str,
    indices: dict,
    formula: Optional[dict] = None,
    labels: tuple = (),
) -> dict:
    """Published budget tables, gaps filled from the published formula and
    bundle years without a table filled by the index, all flagged."""
    out = {y: dict(t) for y, t in published.items()}
    if formula:
        for year, table in out.items():
            coef = formula.get(year)
            if not coef:
                continue
            first = float(_val(coef["first_adult"]))
            other = float(_val(coef["additional_adult"]))
            child = float(_val(coef["child"]))
            for label in labels:
                if label in table:
                    continue
                adults, children = _label_composition(label)
                if adults is None:
                    continue
                table[label] = {
                    "value": first
                    + other * max(adults - 1, 0)
                    + child * children,
                    "derived": "published_best_fit_formula",
                    "source_title": coef.get("source_title"),
                    "source_url": coef.get("source_url"),
                }
    series = indices[derived_index]["bhc"]
    for year in _bundle_years():
        key = str(year)
        if key in out or key not in series:
            continue
        candidates = [y for y in published if y in series]
        if not candidates:
            continue
        base = min(candidates, key=lambda y: abs(int(y) - year))
        ratio = float(series[key]) / float(series[base])
        out[key] = _move_table(
            out[base], ratio, f"{derived_index}_moved_from_{base}"
        )
    return out


def _budget_rules(
    published: Dict[str, dict], derived_index: str, indices: dict
) -> dict:
    """A budget's published amounts per adult and child, for every bundle
    year: moved by the index where nothing is published, and flagged."""
    keys = ("first_adult", "additional_adult", "child")
    out = {
        year: {k: rule[k] for k in keys} for year, rule in published.items()
    }
    series = indices[derived_index]["bhc"]
    for year in _bundle_years():
        key = str(year)
        candidates = [y for y in published if y in series]
        if key in out or key not in series or not candidates:
            continue
        base = min(candidates, key=lambda y: abs(int(y) - year))
        out[key] = _move_table(
            out[base],
            float(series[key]) / float(series[base]),
            f"{derived_index}_moved_from_{base}",
        )
    return out


def _label_composition(label: str):
    """Adults and children for an A2.5 ``mis_type`` label."""
    if label.startswith("SINGLE"):
        return 1, 0
    if label in ("COUPLE_WORKING_AGE", "COUPLE_PENSIONER"):
        return 2, 0
    head, _, n = label.rpartition("_")
    if n.isdigit() and head in ("LONE_PARENT", "COUPLE"):
        return (1 if head == "LONE_PARENT" else 2), int(n)
    return None, None


def _mis_labels() -> tuple:
    try:
        from .bundle import CODES
    except ImportError:
        return ()
    return tuple(CODES.get("mis_type", ()))


def _budgets(raw_mis: dict, raw_dest: dict, indices: dict) -> dict:
    mis_index = raw_mis["derived_years"]["index"]
    dest_index = raw_dest["derived_years"]["index"]
    return {
        "mis": _budget_tables(raw_mis["budgets"], mis_index, indices),
        "destitution": _budget_tables(
            raw_dest["thresholds"],
            dest_index,
            indices,
            formula=raw_dest.get("formula"),
            labels=_mis_labels(),
        ),
    }


@lru_cache(maxsize=1)
def _reference() -> dict:
    pe = _raw("pe_parameters")
    indices = _raw("inflation_indices")["indices"]
    ref = {
        "pe_parameters": pe,
        "methods": _raw("methods")["methods"],
        "equivalence_scales": _equivalence_scales(
            pe, _raw("equivalence_scales")
        ),
        "medians_and_lines": _raw("medians_and_lines"),
        "inflation_indices": indices,
        "benchmarks": _raw("benchmarks"),
        "statutory_targets": _raw("statutory_targets"),
        "smc": _raw("smc"),
        "mis": _raw("mis"),
        "destitution": _raw("destitution"),
        "fuel_poverty": _raw("fuel_poverty"),
        "deprivation_and_persistence": _raw("deprivation_and_persistence"),
        "component_groups": _raw("component_groups"),
    }
    ref["budgets"] = _budgets(ref["mis"], ref["destitution"], indices)
    ref["budget_formulas"] = {
        "destitution": _budget_rules(
            ref["destitution"].get("formula") or {},
            ref["destitution"]["derived_years"]["index"],
            indices,
        )
    }
    return ref


def load_uk_reference() -> dict:
    """Return every UK reference table as one JSON-serialisable dict.

    The result is a fresh copy; callers may change it.
    """
    return copy.deepcopy(_reference())


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def uk_inflation_factor(
    index: str, from_year: int, to_year: int, housing_costs: str = "none"
) -> float:
    """``index[to_year] / index[from_year]`` (BHC or AHC variant)."""
    indices = _reference()["inflation_indices"]
    if index not in indices:
        raise ValueError(
            f"Unknown UK inflation index {index!r}; choose from "
            f"{sorted(indices)}"
        )
    series = indices[index][variant_for(housing_costs)]
    for year in (from_year, to_year):
        if str(year) not in series:
            raise ValueError(
                f"Index {index!r} has no value for {year}; it covers "
                f"{min(series, key=int)} to {max(series, key=int)}."
            )
    return float(series[str(to_year)]) / float(series[str(from_year)])


def equivalence_weights(scale: str, housing_costs: str = "none") -> dict:
    """Weights, form and exponent of an equivalence scale."""
    scales = _reference()["equivalence_scales"]
    key = "modified_oecd" if scale.startswith("modified_oecd") else scale
    if key not in scales:
        raise ValueError(
            f"Unknown equivalence scale {scale!r}; choose from "
            f"{sorted(scales)}"
        )
    entry = scales[key]
    if scale == "modified_oecd_bhc":
        variant = "bhc"
    elif scale == "modified_oecd_ahc":
        variant = "ahc"
    else:
        variant = variant_for(housing_costs)
    weights = entry.get(variant) or entry.get("any")
    return {
        **{k: float(weights[k]) for k in WEIGHT_KEYS},
        "form": entry.get("form", "additive"),
        "exponent": float(entry.get("exponent", 1.0)),
    }


def published_median(year: int, housing_costs: str = "none") -> float:
    """Published HBAI median, weekly pounds in that year's prices."""
    table = _reference()["medians_and_lines"]["published_median_week"]
    series = table[variant_for(housing_costs)]
    if str(year) not in series:
        raise ValueError(
            f"No published HBAI median for {year}; povcalc holds "
            f"{', '.join(sorted(series))}."
        )
    return float(series[str(year)])


def published_line(
    anchor: str, year: int, housing_costs: str = "none"
) -> float:
    """Weekly line for the reference household.

    ``anchor="contemporary"``: the headline share of the published median.
    ``"fye2025"`` / ``"fye2011"``: the absolute line held by policyengine-
    uk (via ``pe_uk_parameters.json``).
    """
    ref = _reference()
    variant = variant_for(housing_costs)
    if anchor == "contemporary":
        share = float(_val(ref["methods"]["headline_median_share"]))
        return share * published_median(year, housing_costs)
    if anchor not in ABSOLUTE_ANCHORS:
        raise ValueError(
            f"anchor {anchor!r} is not contemporary or one of "
            f"{ABSOLUTE_ANCHORS}"
        )
    series = ref["medians_and_lines"]["absolute_line_week"][anchor][variant]
    if str(year) not in series:
        raise ValueError(
            f"No {anchor} absolute line for {year}; povcalc holds "
            f"{min(series, key=int)} to {max(series, key=int)}."
        )
    return float(series[str(year)])


def method(key: str) -> Any:
    """The value of one ``methods.json`` entry."""
    return _val(_reference()["methods"][key])
