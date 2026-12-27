"""UK poverty measure engine on precomputed columnar unit bundles.

Implements section 4 of the UK design (binding on this engine and on the
browser engine ``web/src/uk/engine/ukEngine.js``):

- resources from the bundle's column groups, driven by
  ``ref["component_groups"]`` (4.1);
- equivalisation, the person-weighted inverse-CDF median and the line
  under each threshold structure and anchor (4.2);
- the result object (4.3) and fixed versus floating lines (4.4).

Every number the engine applies comes from the bundle or from ``ref``, the
reference dictionary :func:`povcalc.uk.reference.load_uk_reference`
returns. Tests pass a small ``ref`` of their own.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .bundle import REPORTED_GROUPS
from .spec import (
    INCOME_FLAGS,
    MODIFIED_OECD_SCALES,
    NATIONS,
    PRESET_METHOD_KEYS,
    UK_PRESET_APPROXIMATIONS,
    UKPovertyMeasure,
    build_uk_presets,
    method_value,
)

#: Bundle weight column for each ``universe`` value.
UNIVERSE_WEIGHTS = {
    "all": "w_all",
    "children": "w_child",
    "working_age": "w_wa",
    "pensioners": "w_pen",
}
#: Result key, bundle code list, unit column.
BREAKDOWNS = (
    ("by_country", "country", "country"),
    ("by_region", "region", "region"),
    ("by_tenure", "tenure", "tenure"),
    ("by_family_type", "famtype", "famtype"),
    ("by_work_status", "work", "work"),
)
HOUSING_COLUMNS = ("rent", "water", "mortint", "strins", "svc")
#: ``component_groups`` flag values that mean the group is always counted.
ALWAYS_ON = (None, "", "always", "always_on", "always on")
MEDIAN_CONVENTIONS = ("inverse_cdf",)
#: Rates are percentages and counts are thousands of people.
PERCENT = 100
THOUSAND = 1000


# ----------------------------------------------------------------------
# Reference access
# ----------------------------------------------------------------------


def _default_ref() -> dict:
    try:
        from .reference import load_uk_reference
    except ImportError as exc:  # piece 2 not installed
        raise RuntimeError(
            "No ref was passed and povcalc.uk.reference is not available; "
            "pass ref=... (see design Amendment A2.3)."
        ) from exc
    return load_uk_reference()


def _ref(ref: Optional[Mapping]) -> Mapping:
    return _default_ref() if ref is None else ref


def _val(entry: Any) -> Any:
    """Unwrap a ``{"value": ...}`` leaf record."""
    if isinstance(entry, Mapping) and "value" in entry:
        return entry["value"]
    return entry


def _by_year(table: Mapping, year: int, what: str) -> float:
    for key in (str(year), year):
        if key in table:
            return float(_val(table[key]))
    raise ValueError(f"{what} has no value for {year}.")


def _method(ref: Mapping, key: str) -> Any:
    return method_value(ref["methods"], key)


def _weeks(ref: Mapping) -> float:
    return float(_method(ref, "weeks_per_year"))


def _component_groups(ref: Mapping) -> Dict[str, Mapping]:
    groups = ref["component_groups"]
    if isinstance(groups, Mapping) and isinstance(
        groups.get("groups"), Mapping
    ):
        groups = groups["groups"]
    return {
        column: entry
        for column, entry in groups.items()
        if isinstance(entry, Mapping) and "sign" in entry
    }


def _flag_on(spec: UKPovertyMeasure, flag: Any) -> bool:
    if flag in ALWAYS_ON:
        return True
    if flag not in INCOME_FLAGS:
        # A misspelt flag would otherwise switch its group on for good.
        raise ValueError(
            f"component_groups names {flag!r}, which is not an income flag "
            "of UKPovertyMeasure; use null for an always-on group."
        )
    return bool(getattr(spec, flag))


def uk_index_ratio(
    ref: Mapping,
    index: str,
    variant: str,
    to_year: int,
    from_year: int,
    notices: Optional[List[str]] = None,
) -> float:
    """``index[to_year] / index[from_year]`` for the BHC or AHC variant."""
    indices = ref["inflation_indices"]
    if index not in indices:
        raise ValueError(f"inflation index {index!r} is not in ref.")
    entry = indices[index]
    series = entry.get(variant) or entry.get("any")
    if series is None:
        raise ValueError(f"inflation index {index!r} has no {variant} series.")
    what = f"inflation index {index!r} ({variant})"
    ratio = _by_year(series, to_year, what) / _by_year(series, from_year, what)
    projection_from = _val(entry.get("projection_from"))
    if (
        notices is not None
        and projection_from
        and max(to_year, from_year) >= int(projection_from)
    ):
        note = (
            f"{index} values from {int(projection_from)} are projections "
            "(OBR forecast)."
        )
        if note not in notices:
            notices.append(note)
    return ratio


# ----------------------------------------------------------------------
# Bundle access
# ----------------------------------------------------------------------


def _unit_table(bundle: Mapping, spec: UKPovertyMeasure) -> Mapping:
    table = bundle.get(spec.unit)
    if table is None:
        raise ValueError(
            f"bundle has no {spec.unit!r} table; load it with "
            "povcalc.uk.load_uk_bundle (the benefit-unit table may be a "
            "separate file)."
        )
    return table


def _n_units(u: Mapping) -> int:
    return len(u["w_all"])


def _col(u: Mapping, name: str, *, optional: bool = False) -> np.ndarray:
    if name not in u:
        if optional:
            return np.zeros(_n_units(u), dtype=np.float64)
        raise ValueError(f"bundle unit table has no {name!r} column.")
    return np.asarray(u[name], dtype=np.float64)


def _weights(u: Mapping, name: str) -> Optional[np.ndarray]:
    """An integer weight column, or None if the bundle lacks it."""
    if name not in u:
        return None
    w = np.asarray(u[name])
    if np.issubdtype(w.dtype, np.integer):
        return w.astype(np.int64)
    if np.all(np.isfinite(w)) and np.all(w == np.round(w)):
        return w.astype(np.int64)
    return w.astype(np.float64)


def _code_index(bundle: Mapping, kind: str, name: str) -> int:
    codes = list(bundle.get("codes", {}).get(kind, ()))
    if name not in codes:
        raise ValueError(f"bundle codes.{kind} has no {name!r}.")
    return codes.index(name)


def geography_mask(bundle: Mapping, u: Mapping, geography: str) -> np.ndarray:
    """Units inside ``geography`` (``"uk"``, a nation, or an ITL1 region)."""
    n = _n_units(u)
    if geography == "uk":
        return np.ones(n, dtype=bool)
    if geography in NATIONS:
        code = _code_index(bundle, "country", geography.upper())
        return np.asarray(u["country"]) == code
    code = _code_index(bundle, "region", geography)
    return np.asarray(u["region"]) == code


# ----------------------------------------------------------------------
# Resources (4.1)
# ----------------------------------------------------------------------


def _resource_parts(
    bundle: Mapping, spec: UKPovertyMeasure, ref: Mapping
) -> Dict[str, np.ndarray]:
    u = _unit_table(bundle, spec)
    bhc_pre = np.zeros(_n_units(u), dtype=np.float64)
    for column, entry in _component_groups(ref).items():
        if _flag_on(spec, entry.get("flag")):
            sign = int(_val(entry["sign"]))
            bhc_pre = bhc_pre + sign * _col(u, column)
    # The whole-pound rounding residual belongs to the household, not to any
    # one component, so removing a component leaves it in place.
    bhc_pre = bhc_pre + _col(u, "resid_bhc", optional=True)
    if spec.benefit_source == "reported":
        year = bundle.get("year")
        base_year = bundle.get("base_year")
        missing = [
            f"{kind}_{group}"
            for group in REPORTED_GROUPS
            for kind in ("rep", "mod")
            if f"{kind}_{group}" not in u
        ]
        if year != base_year or missing:
            raise ValueError(
                "benefit_source='reported' needs the bundle's base year "
                f"({base_year}) and its rep_ and mod_ columns for each "
                f"benefit group; this bundle is for {year}"
                + (f" and lacks {', '.join(missing)}" if missing else "")
                + "."
            )
        groups = _component_groups(ref)
        for group in REPORTED_GROUPS:
            # A group the spec leaves out has nothing to replace.
            if _flag_on(spec, groups[group].get("flag")):
                bhc_pre = (
                    bhc_pre + _col(u, f"rep_{group}") - _col(u, f"mod_{group}")
                )
    if spec.reset_negative_bhc_to_zero:
        bhc = np.maximum(bhc_pre, 0.0)
    else:
        bhc = bhc_pre
    res = bhc
    if spec.housing_costs != "none":
        for column in HOUSING_COLUMNS:
            res = res - _col(u, column)
    if spec.housing_costs == "hbai_plus_mortgage_capital":
        res = res - _col(u, "mortcap")
    if spec.deduct_childcare:
        res = res - _col(u, "childcare")
    if spec.deduct_energy_costs:
        res = res - _col(u, "energy")
    if spec.add_liquid_assets:
        res = res + _col(u, "liquid")
    # Income on the spec's housing basis, before any other cost: what the
    # energy burden divides by.
    burden = bhc
    if spec.housing_costs != "none":
        for column in HOUSING_COLUMNS:
            burden = burden - _col(u, column)
    if spec.housing_costs == "hbai_plus_mortgage_capital":
        burden = burden - _col(u, "mortcap")
    return {"bhc_pre": bhc_pre, "bhc": bhc, "res": res, "burden": burden}


def compute_uk_resources(
    bundle: Mapping,
    spec: UKPovertyMeasure,
    *,
    ref: Optional[Mapping] = None,
) -> np.ndarray:
    """Resources per unit in annual pounds (section 4.1), unequivalised."""
    return _resource_parts(bundle, spec, _ref(ref))["res"]


# ----------------------------------------------------------------------
# Equivalisation and median (4.2)
# ----------------------------------------------------------------------


def _scale_weights(
    spec: UKPovertyMeasure, ref: Mapping
) -> Tuple[Optional[Mapping], float, bool]:
    """Return ``(weights, exponent, normalise)`` for the spec's scale."""
    name = spec.equivalence_scale
    scales = ref.get("equivalence_scales", {})
    key = "modified_oecd" if name in MODIFIED_OECD_SCALES else name
    entry = scales.get(key)
    if entry is None:
        if name in ("none", "per_capita"):
            return None, 1.0, name == "per_capita"
        raise ValueError(f"equivalence scale {key!r} is not in ref.")
    weights = entry.get(spec.scale_variant) or entry.get("any")
    if weights is None:
        raise ValueError(
            f"equivalence scale {key!r} has no {spec.scale_variant} or any "
            "weights."
        )
    exponent = 1.0
    if entry.get("form") == "power":
        exponent = float(_val(entry["exponent"]))
    # The HBAI modified OECD scale is the model's own and already gives a
    # childless couple 1; every other scale is normalised to that couple
    # so the reference-household line is comparable across scales.
    return weights, exponent, key != "modified_oecd"


def equivalence_factors(
    bundle: Mapping,
    spec: UKPovertyMeasure,
    *,
    ref: Optional[Mapping] = None,
) -> np.ndarray:
    """Equivalisation factor per unit for the spec's scale.

    Additive form: ``first_adult + other_adult * max(adults - 1, 0) +
    child_14_plus * n_ch_14p + child_under_14 * n_ch_u14``, the
    ``household_equivalisation_*`` formula in ``policyengine-uk``. Power
    form raises that sum to ``exponent``. ``none`` is 1 for every unit.
    """
    ref = _ref(ref)
    u = _unit_table(bundle, spec)
    n = _n_units(u)
    if spec.equivalence_scale == "none" and "none" not in ref.get(
        "equivalence_scales", {}
    ):
        return np.ones(n, dtype=np.float64)
    weights, exponent, normalise = _scale_weights(spec, ref)
    adults = _col(u, "n_adult")
    under14 = _col(u, "n_ch_u14")
    over14 = _col(u, "n_ch_14p")
    if weights is None:  # per capita without a ref entry
        factor = adults + under14 + over14
        # A childless couple is two people.
        return factor / 2 if normalise else factor
    first = float(_val(weights["first_adult"]))
    other = float(_val(weights["other_adult"]))
    w14p = float(_val(weights["child_14_plus"]))
    wu14 = float(_val(weights["child_under_14"]))
    total = (
        first
        + other * np.maximum(adults - 1.0, 0.0)
        + w14p * over14
        + wu14 * under14
    )
    couple = first + other
    if exponent != 1.0:
        total = total**exponent
        couple = couple**exponent
    if normalise:
        total = total / couple
    return total


def weighted_median(
    values: np.ndarray,
    weights: np.ndarray,
    convention: str = "inverse_cdf",
) -> float:
    """Weighted median by the inverse CDF with no interpolation.

    Drops units with zero weight, sorts by value (stable) and returns the
    smallest value whose cumulative weight reaches half the total
    (``2 * cum_w >= total_w``, exact on integer weights). This is the
    convention of microdf's ``MicroSeries.median``, which
    ``policyengine-uk`` uses for ``in_relative_poverty_*``. NaN if no unit
    has positive weight.
    """
    if convention not in MEDIAN_CONVENTIONS:
        raise ValueError(
            f"median convention {convention!r} is not one of "
            f"{list(MEDIAN_CONVENTIONS)}."
        )
    values = np.asarray(values, dtype=np.float64)
    weights = np.asarray(weights)
    if values.shape != weights.shape:
        raise ValueError("values and weights differ in length.")
    if not np.issubdtype(weights.dtype, np.integer):
        weights = weights.astype(np.float64)
    keep = weights > 0
    if not np.any(keep):
        return float("nan")
    v = values[keep]
    w = weights[keep]
    order = np.argsort(v, kind="stable")
    cum = np.cumsum(w[order])
    total = cum[-1]
    position = int(np.argmax(2 * cum >= total))
    return float(v[order][position])


def _median_convention(ref: Mapping) -> str:
    methods = ref.get("methods", {})
    if "median_convention" in methods:
        return str(method_value(methods, "median_convention"))
    return MEDIAN_CONVENTIONS[0]


def _model_median(
    bundle: Mapping, spec: UKPovertyMeasure, ref: Mapping
) -> float:
    """Person-weighted median of equivalised resources in the median
    geography, for ``bundle``'s year."""
    u = _unit_table(bundle, spec)
    res = _resource_parts(bundle, spec, ref)["res"]
    factor = equivalence_factors(bundle, spec, ref=ref)
    eq = _equivalise(res, factor)
    geo = spec.geography if spec.median_geography != "uk" else "uk"
    mask = geography_mask(bundle, u, geo)
    w = _weights(u, "w_all")
    return weighted_median(eq[mask], w[mask], _median_convention(ref))


def _finite(value: Optional[float]) -> Optional[float]:
    return None if value is None or not np.isfinite(value) else float(value)


def _equivalise(res: np.ndarray, factor: np.ndarray) -> np.ndarray:
    safe = np.where(factor > 0, factor, 1.0)
    return res / safe


def _bundle_for_year(
    bundle: Mapping,
    year: int,
    bundles_by_year: Optional[Mapping],
) -> Optional[Mapping]:
    if int(bundle["year"]) == year:
        return bundle
    if bundles_by_year is None:
        return None
    return bundles_by_year.get(year, bundles_by_year.get(str(year)))


# ----------------------------------------------------------------------
# Thresholds (4.2)
# ----------------------------------------------------------------------


def _headline_share(ref: Mapping) -> float:
    return float(_method(ref, PRESET_METHOD_KEYS["headline"]))


def _spec_share(spec: UKPovertyMeasure, ref: Mapping) -> float:
    if spec.median_share is not None:
        return float(spec.median_share)
    return _headline_share(ref)


def _spec_limit(spec: UKPovertyMeasure, ref: Mapping) -> float:
    if spec.expenditure_share_limit is not None:
        return float(spec.expenditure_share_limit)
    return float(_method(ref, PRESET_METHOD_KEYS["energy_burden"]))


def _median_line(
    bundle: Mapping,
    spec: UKPovertyMeasure,
    ref: Mapping,
    bundles_by_year: Optional[Mapping],
    notices: List[str],
) -> Dict[str, Any]:
    """Line for the reference household (annual pounds) and the median."""
    year = int(bundle["year"])
    variant = spec.housing_variant
    weeks = _weeks(ref)
    share = _spec_share(spec, ref)
    lines = ref.get("medians_and_lines", {})
    model_median = _model_median(bundle, spec, ref)
    info: Dict[str, Any] = {
        "median": model_median,
        "median_years": [year],
        "line_source": None,
    }
    if spec.anchor == "contemporary" and spec.median_source == "published":
        table = lines["published_median_week"][variant]
        median = _by_year(table, year, f"published {variant} median") * weeks
        info.update(
            median=median, line=share * median, line_source="published_median"
        )
    elif spec.anchor == "contemporary":
        median = model_median
        if spec.median_smoothing_years > 1:
            entered, deflated = [], []
            span = spec.median_smoothing_years
            for y in range(year - span + 1, year + 1):
                other = _bundle_for_year(bundle, y, bundles_by_year)
                if other is None:
                    continue
                m = (
                    model_median
                    if y == year
                    else _model_median(other, spec, ref)
                )
                if y != year:
                    m = m * uk_index_ratio(
                        ref, spec.inflation_index, variant, year, y, notices
                    )
                if not np.isfinite(m):
                    # Nobody in the median geography that year.
                    continue
                entered.append(y)
                deflated.append(m)
            median = float(np.mean(deflated)) if deflated else float("nan")
            info["median_years"] = entered
            if len(entered) < span:
                notices.append(
                    f"Median averaged over {len(entered)} of {span} years "
                    f"({', '.join(map(str, entered))}): the other years are "
                    "not loaded, do not exist or hold nobody in the area."
                )
        info.update(median=median, line=share * median, line_source="model")
    elif spec.anchor in ("fye2025", "fye2011"):
        anchor_year = int(_val(lines["anchor_year"][spec.anchor]))
        published = (
            lines.get("absolute_line_week", {})
            .get(spec.anchor, {})
            .get(variant, {})
        )
        headline = _headline_share(ref)
        if spec.inflation_index == "hbai_deflator" and (
            str(year) in published or year in published
        ):
            line = _by_year(published, year, "absolute line") * weeks
            if share != headline:
                line = line * share / headline
            info.update(line=line, line_source="published_absolute_line")
        else:
            table = lines["published_median_week"][variant]
            anchor_median = (
                _by_year(table, anchor_year, f"published {variant} median")
                * weeks
            )
            ratio = uk_index_ratio(
                ref, spec.inflation_index, variant, year, anchor_year, notices
            )
            info.update(
                line=share * anchor_median * ratio,
                line_source="published_anchor_median",
            )
        info["anchor_year"] = anchor_year
    else:  # bundle_year
        anchor_year = int(spec.anchor_year)
        other = _bundle_for_year(bundle, anchor_year, bundles_by_year)
        if other is None:
            raise ValueError(
                f"anchor='bundle_year' needs the {anchor_year} bundle in "
                "bundles_by_year."
            )
        anchor_median = (
            model_median
            if other is bundle
            else _model_median(other, spec, ref)
        )
        ratio = uk_index_ratio(
            ref, spec.inflation_index, variant, year, anchor_year, notices
        )
        info.update(
            line=share * anchor_median * ratio,
            line_source="bundle_year_model_median",
            anchor_year=anchor_year,
        )
    if spec.anchor == "bundle_year" and not np.isfinite(info["line"]):
        raise ValueError(
            f"The {info['anchor_year']} bundle holds nobody in "
            f"{spec.geography}, so it gives no median to anchor to."
        )
    info["line"] = info["line"] * spec.threshold_multiplier
    return info


def _budget_lines(
    bundle: Mapping,
    spec: UKPovertyMeasure,
    ref: Mapping,
) -> Tuple[np.ndarray, np.ndarray]:
    """Per-unit annual budget line and the covered mask.

    A standard with a published rule per adult and child
    (``ref["budget_formulas"]``, as JRF gives for destitution) covers every
    household; one published only for named family types covers those.
    """
    u = _unit_table(bundle, spec)
    year = int(bundle["year"])
    weeks = _weeks(ref)
    tables = ref["budgets"][spec.budget_standard]
    table = None
    for key in (str(year), year):
        if key in tables:
            table = tables[key]
    if table is None:
        raise ValueError(
            f"{spec.budget_standard} budgets have no table for {year}."
        )
    labels = list(bundle.get("codes", {}).get("mis_type", ()))
    codes = np.asarray(u["mis_type"], dtype=np.int64)
    weekly = np.full(len(codes), np.nan)
    for code in np.unique(codes):
        if code < 0:
            continue
        keys = [str(int(code))]
        if code < len(labels):
            keys.insert(0, labels[code])
        for key in keys:
            if key in table:
                weekly[codes == code] = float(_val(table[key]))
                break
    rules = (ref.get("budget_formulas") or {}).get(spec.budget_standard) or {}
    rule = rules.get(str(year), rules.get(year))
    if rule:
        adults = _col(u, "n_adult")
        children = _col(u, "n_ch_u14") + _col(u, "n_ch_14p")
        by_rule = (
            float(_val(rule["first_adult"]))
            + float(_val(rule["additional_adult"]))
            * np.maximum(adults - 1.0, 0.0)
            + float(_val(rule["child"])) * children
        )
        weekly = np.where(np.isfinite(weekly), weekly, by_rule)
    covered = np.isfinite(weekly)
    line = np.where(covered, weekly, 0.0) * weeks
    line = line * spec.budget_share * spec.threshold_multiplier
    return line, covered


def _held_line(
    bundle: Mapping,
    spec: UKPovertyMeasure,
    ref: Mapping,
    bundles_by_year: Optional[Mapping],
    notices: List[str],
) -> Optional[Dict[str, Any]]:
    """The line and median of the spec a preset is held at, or None."""
    source = spec.line_spec(build_uk_presets(ref["methods"]))
    if source is None:
        return None
    info = _median_line(bundle, source, ref, bundles_by_year, notices)
    return {**info, "line_from": source.name}


def _measure_parts(
    bundle: Mapping,
    spec: UKPovertyMeasure,
    ref: Mapping,
    bundles_by_year: Optional[Mapping],
    fixed_line: Optional[float],
) -> Dict[str, Any]:
    """Everything a result needs: comparison values, per-unit lines,
    eligibility and the line information."""
    notices: List[str] = []
    u = _unit_table(bundle, spec)
    n = _n_units(u)
    parts = _resource_parts(bundle, spec, ref)
    res = parts["res"]
    factor = equivalence_factors(bundle, spec, ref=ref)
    covered = np.ones(n, dtype=bool)
    info: Dict[str, Any] = {
        "median": None,
        "line": None,
        "median_years": None,
        "line_source": None,
    }
    line_mode = "floating"
    if spec.threshold_structure == "median_share":
        eq = _equivalise(res, factor)
        held = (
            _held_line(bundle, spec, ref, bundles_by_year, notices)
            if fixed_line is None
            else None
        )
        if held is not None:
            line_mode = "fixed"
            # The median shown is the one the line is a share of.
            info.update(held, line_source="fixed")
        elif fixed_line is not None:
            line_mode = "fixed"
            info["median"] = _model_median(bundle, spec, ref)
            info["line"] = float(fixed_line)
            info["line_source"] = "fixed"
        else:
            info.update(
                _median_line(bundle, spec, ref, bundles_by_year, notices)
            )
        compare = eq
        line_u = np.full(n, info["line"], dtype=np.float64)
        threshold = line_u * factor
    elif fixed_line is not None:
        raise ValueError(
            "fixed_line applies only to the median_share threshold structure."
        )
    elif spec.threshold_structure == "budget_standard":
        line_u, covered = _budget_lines(bundle, spec, ref)
        compare = res
        threshold = line_u
        info["line_source"] = spec.budget_standard
    else:
        # Poor if energy > limit * income, on the spec's housing basis. A
        # household with no income is above any limit (DESNZ handbook 2026,
        # section 8.1).
        income = parts["burden"]
        limit = _spec_limit(spec, ref) * spec.threshold_multiplier
        compare = np.where(income > 0, limit * income, -np.inf)
        line_u = _col(u, "energy")
        threshold = line_u
        info["line_source"] = "expenditure_share"
    return {
        "res": res,
        "factor": factor,
        "compare": compare,
        "line_u": line_u,
        "threshold": threshold,
        "covered": covered,
        "info": info,
        "notices": notices,
        "line_mode": line_mode,
    }


def compute_uk_thresholds(
    bundle: Mapping,
    spec: UKPovertyMeasure,
    *,
    ref: Optional[Mapping] = None,
    bundles_by_year: Optional[Mapping] = None,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Per-unit line in unequivalised annual pounds, and line information.

    For ``median_share`` the per-unit line is the reference-household line
    times the unit's equivalisation factor (reporting only: the engine
    classifies on equivalised income, ``res / factor < line``). For
    ``budget_standard`` it is the family-type budget (NaN-free; 0 where not
    covered). For ``expenditure_share`` it is the unit's energy spending,
    compared with ``limit`` times income on the spec's housing basis.
    """
    ref = _ref(ref)
    parts = _measure_parts(bundle, spec, ref, bundles_by_year, None)
    info = dict(parts["info"])
    info.update(
        factor=parts["factor"],
        covered=parts["covered"],
        notices=parts["notices"],
    )
    return parts["threshold"], info


# ----------------------------------------------------------------------
# Evaluation (4.3)
# ----------------------------------------------------------------------


def _resolve_spec(
    spec: UKPovertyMeasure | str, ref: Mapping
) -> UKPovertyMeasure:
    if isinstance(spec, UKPovertyMeasure):
        return spec
    return UKPovertyMeasure.from_preset(spec, ref=ref)


def _preset_notices(spec: UKPovertyMeasure, ref: Mapping) -> List[str]:
    """Notices a spec carries because it equals a preset."""
    matched = spec.matching_preset(build_uk_presets(ref["methods"]))
    note = UK_PRESET_APPROXIMATIONS.get(matched)
    return [] if note is None else [note]


def _notices_for(
    bundle: Mapping,
    spec: UKPovertyMeasure,
    ref: Mapping,
    preset_notes: List[str],
    base: List[str],
) -> List[str]:
    notices = [str(note) for note in bundle.get("notices", ())]
    if bundle.get("synthetic") and not notices:
        notices.append(
            "Synthetic demonstration data: figures do not describe the UK."
        )
    notices.extend(spec.approximation_notices)
    if spec.add_liquid_assets and not bundle.get("synthetic"):
        notices.append(
            "Savings are imputed from the Wealth and Assets Survey."
        )
    notices.extend(preset_notes)
    if spec.unit == "benefit_unit":
        notices.append(
            "Benefit-unit measures are experimental: household-level items "
            "are allocated to the household head's benefit unit."
        )
    if spec.geography != "uk":
        notices.append(
            "Sub-UK estimates rest on small samples; official regional "
            "figures are averages over several years."
        )
    lowest = method_value(ref["methods"], PRESET_METHOD_KEYS["share_40"])
    if spec.threshold_structure == "median_share" and _spec_share(
        spec, ref
    ) <= float(lowest):
        notices.append(
            "Very low incomes are poorly measured; read rates at the "
            "lowest line with caution."
        )
    for note in base:
        if note not in notices:
            notices.append(note)
    return notices


def evaluate_uk_measure(
    bundle: Mapping,
    spec: UKPovertyMeasure | str,
    *,
    ref: Optional[Mapping] = None,
    bundles_by_year: Optional[Mapping[int, Mapping]] = None,
    fixed_line: Optional[float] = None,
    return_units: bool = False,
) -> Dict[str, Any]:
    """Evaluate ``spec`` on a UK unit bundle (design section 4).

    ``fixed_line`` (annual pounds, reference household, equivalised) holds
    the line fixed instead of recomputing it; the ``pre_tax_benefit``
    preset is evaluated at the ``hbai_relative_bhc`` line by default.
    ``bundles_by_year`` supplies other bundle years for the
    ``bundle_year`` anchor and median smoothing.
    """
    ref = _ref(ref)
    spec = _resolve_spec(spec, ref)
    u = _unit_table(bundle, spec)
    parts = _measure_parts(bundle, spec, ref, bundles_by_year, fixed_line)
    compare = parts["compare"]
    line_u = parts["line_u"]
    info = parts["info"]
    weeks = _weeks(ref)
    scale = float(bundle.get("weight_scale", 1))

    w_all = _weights(u, "w_all")
    in_geo = geography_mask(bundle, u, spec.geography)
    universe = in_geo & parts["covered"] & (w_all > 0)

    poor = universe & (compare < line_u)
    deep = universe & (2 * compare < line_u)
    near = universe & (compare < 2 * line_u)
    # Shares of a line mean nothing at a line of zero or less, so the gap,
    # deep and near measures are then not reported. An energy burden has no
    # such line: a household with no energy spending is simply not burdened.
    positive = line_u > 0
    ratios = spec.threshold_structure == "expenditure_share" or bool(
        np.all(positive[universe])
    )
    gap = np.where(
        poor & positive,
        np.clip(
            (line_u - np.maximum(compare, 0.0))
            / np.where(positive, line_u, 1.0),
            0.0,
            1.0,
        ),
        0.0,
    )

    def weight(name: str) -> Optional[np.ndarray]:
        w = _weights(u, name)
        return None if w is None else np.where(universe, w, 0)

    def pct(w: Optional[np.ndarray], flag=poor) -> Optional[float]:
        if w is None:
            return None
        total = float(np.sum(w))
        if total <= 0:
            return None
        return float(np.sum(w * flag) / total * PERCENT)

    def thousands(w: np.ndarray, flag=None) -> float:
        total = np.sum(w if flag is None else w * flag)
        return float(total / scale / THOUSAND)

    w_head = weight(UNIVERSE_WEIGHTS[spec.universe])
    w_child = weight("w_child")

    breakdowns: Dict[str, Dict[str, Any]] = {}
    for key, kind, column in BREAKDOWNS:
        labels = list(bundle.get("codes", {}).get(kind, ()))
        # DWP classes people by the family type of their own benefit unit
        # and poverty by the household's income, so a household measure
        # takes the first from the benefit-unit table.
        members, w_name = u, UNIVERSE_WEIGHTS[spec.universe]
        owner = None
        if (
            key == "by_family_type"
            and spec.unit == "household"
            and bundle.get("benefit_unit")
        ):
            members = bundle["benefit_unit"]
            owner = np.asarray(members["hh"], dtype=np.int64)
        if column not in members or not labels:
            breakdowns[key] = {}
            continue
        codes = np.asarray(members[column])
        in_u = universe if owner is None else universe[owner]
        poor_u = poor if owner is None else poor[owner]
        w_u = np.where(in_u, _weights(members, w_name), 0)
        cells = {}
        for code, label in enumerate(labels):
            member = (codes == code) & in_u
            w_cell = np.where(member, w_u, 0)
            cells[label] = {
                "pct": pct(w_cell, poor_u),
                "poor_thousands": thousands(w_cell, poor_u),
                "universe_thousands": thousands(w_cell),
                "n_units": int(np.sum(member))
                if owner is None
                else int(len(np.unique(owner[member]))),
            }
        breakdowns[key] = cells

    covered_share = None
    if spec.threshold_structure == "budget_standard":
        w_geo = np.where(in_geo & (w_all > 0), w_all, 0)
        total = float(np.sum(w_geo))
        covered_share = (
            float(np.sum(w_geo * parts["covered"]) / total)
            if total > 0
            else None
        )

    preset_notes = _preset_notices(spec, ref)
    median = _finite(info.get("median"))
    line = _finite(info.get("line"))
    result: Dict[str, Any] = {
        "measure": spec.name,
        "reference_year": int(bundle["year"]),
        "fiscal_year_label": bundle.get("fiscal_year_label"),
        "synthetic": bool(bundle.get("synthetic", False)),
        "n_units": int(np.sum(universe)),
        "approximation": spec.is_approximation or bool(preset_notes),
        "notices": _notices_for(
            bundle, spec, ref, preset_notes, parts["notices"]
        ),
        "universe": spec.universe,
        "line_mode": parts["line_mode"],
        "line_source": info.get("line_source"),
        "line_from": info.get("line_from"),
        "median_years": info.get("median_years"),
        "median_annual": None if median is None else float(median),
        "line_annual": None if line is None else float(line),
        "median_week": None if median is None else float(median) / weeks,
        "line_week": None if line is None else float(line) / weeks,
        "headline_pct": pct(w_head),
        "all_pct": pct(weight("w_all")),
        "child_pct": pct(w_child),
        "working_age_pct": pct(weight("w_wa")),
        "pensioner_pct": pct(weight("w_pen")),
        "poor_thousands": thousands(w_head, poor),
        "child_poor_thousands": thousands(w_child, poor),
        "universe_thousands": thousands(w_head),
        "deep_50_pct": pct(w_head, deep) if ratios else None,
        "near_200_pct": pct(w_head, near) if ratios else None,
        "fgt1_pct": pct(w_head, gap) if ratios else None,
        "fgt2_pct": pct(w_head, gap * gap) if ratios else None,
        **breakdowns,
        "disabled_household_pct": pct(weight("w_dis")),
        "in_work_pct": pct(weight("w_inwork")),
        "covered_share": covered_share,
    }
    if return_units:
        result["unit_results"] = {
            "resources": parts["res"],
            "factor": parts["factor"],
            "threshold": parts["threshold"],
            "poor": poor,
            "in_universe": universe,
        }
    return result


def evaluate_uk_inflation_index_sweep(
    bundle: Mapping,
    preset: UKPovertyMeasure | str = "hbai_absolute_fye2011_bhc",
    *,
    index_names: Optional[Sequence[str]] = None,
    anchor: Optional[str] = None,
    ref: Optional[Mapping] = None,
    bundles_by_year: Optional[Mapping[int, Mapping]] = None,
) -> List[Dict[str, Any]]:
    """Evaluate an anchored spec under each inflation index.

    Mirrors the US sweep: one row per index, each the full result plus
    ``inflation_index``. The spec must be anchored (``fye2025``,
    ``fye2011`` or ``bundle_year``), or ``anchor`` must say which anchor
    to use; under a contemporary line the index changes nothing.
    """
    ref = _ref(ref)
    base = _resolve_spec(preset, ref)
    if anchor is not None:
        base = replace(base, anchor=anchor)
    if base.anchor == "contemporary":
        raise ValueError(
            "An inflation index sweep needs an anchored line; pass anchor="
            "'fye2025', 'fye2011' or 'bundle_year'."
        )
    selected = (
        list(index_names)
        if index_names is not None
        else list(ref["inflation_indices"])
    )
    rows = []
    for index in selected:
        spec = replace(
            base,
            name=f"{base.name}_{index}",
            label=f"{base.label}, uprated by {index}",
            inflation_index=index,
        )
        row = evaluate_uk_measure(
            bundle, spec, ref=ref, bundles_by_year=bundles_by_year
        )
        row["inflation_index"] = index
        rows.append(row)
    return rows


__all__ = [
    "INCOME_FLAGS",
    "compute_uk_resources",
    "compute_uk_thresholds",
    "equivalence_factors",
    "evaluate_uk_inflation_index_sweep",
    "evaluate_uk_measure",
    "geography_mask",
    "uk_index_ratio",
    "weighted_median",
]
