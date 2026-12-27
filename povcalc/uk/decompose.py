"""Decompositions of UK poverty measures on a unit bundle.

Provides, each as a function of ``(bundle, *, ref, bundles_by_year,
evaluate, line_mode)``:

1. ``compute_bhc_to_ahc_bridge``: sequential waterfall from relative BHC to
   relative AHC poverty (deduct housing costs, switch to the AHC companion
   scale, recompute the median), exact at both ends.
2. ``compute_shapley_hbai_to_smc``: exact Shapley attribution of the gap
   between the SMC-style measure and HBAI relative AHC poverty over six
   factors (64 coalitions).
3. ``compute_tax_benefit_waterfall``: fixed-line sequence from market income
   to HBAI net income, exact at both ends.
4. ``compute_uk_marginal_element_effects``: the effect of removing each
   income or deduction group alone, under fixed and floating lines.
5. ``compute_uk_trend_divergence``: change in relative versus absolute
   poverty between two bundle years, split into income growth and line
   movement.

Every function evaluates measures through ``evaluate``, which defaults to
``povcalc.uk.engine.evaluate_uk_measure`` and is injectable for tests. Specs
are built from the presets with ``dataclasses.replace``; no policy value is
held here. Values stay unrounded so the exactness checks are exact.
"""

from __future__ import annotations

import math
from dataclasses import fields, replace
from functools import wraps
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

DECOMP_GROUPS: Tuple[str, ...] = (
    "all",
    "child",
    "working_age",
    "pensioner",
)
LINE_MODES: Tuple[str, ...] = ("fixed", "floating")
# Fields that name a spec rather than define it.
_NAME_FIELDS = frozenset({"name", "label"})

# Order of the tax-benefit waterfall: private income first, then State
# Pension, each benefit group, council tax support, then each tax and
# deduction, then the HBAI zero reset. Fields that differ between the start
# and end presets but are not listed follow in field order.
WATERFALL_ORDER: Tuple[str, ...] = (
    "include_employment_income",
    "include_self_employment_income",
    "include_investment_income",
    "include_private_pension_income",
    "include_private_transfers",
    "include_state_pension",
    "include_universal_credit",
    "include_legacy_means_tested",
    "include_pension_credit",
    "include_child_benefit",
    "include_scottish_child_payment",
    "include_disability_benefits",
    "include_carer_benefits",
    "include_contributory_benefits",
    "include_other_benefits",
    "include_inkind_benefits",
    "include_council_tax_support",
    "deduct_income_tax",
    "deduct_national_insurance",
    "deduct_council_tax",
    "deduct_pension_contributions",
    "deduct_student_loan_repayments",
    "deduct_maintenance_paid",
    "reset_negative_bhc_to_zero",
    "benefit_source",
)

FLAG_LABELS: Dict[str, str] = {
    "include_employment_income": "Employment income",
    "include_self_employment_income": "Self-employment income (net of losses)",
    "include_investment_income": "Investment and property income",
    "include_private_pension_income": "Private pensions",
    "include_private_transfers": "Maintenance and private transfers",
    "include_state_pension": "State Pension",
    "include_universal_credit": "Universal Credit",
    "include_legacy_means_tested": "Legacy means-tested benefits",
    "include_pension_credit": "Pension Credit",
    "include_child_benefit": "Child Benefit",
    "include_scottish_child_payment": "Scottish Child Payment",
    "include_disability_benefits": "Extra-costs disability benefits",
    "include_carer_benefits": "Carer benefits",
    "include_contributory_benefits": "Contributory and statutory benefits",
    "include_other_benefits": "Other benefits and one-off payments",
    "include_council_tax_support": "Council tax support",
    "include_inkind_benefits": "In-kind benefits",
    "deduct_income_tax": "Income tax",
    "deduct_national_insurance": "National Insurance",
    "deduct_council_tax": "Council tax and domestic rates",
    "deduct_pension_contributions": "Pension contributions",
    "deduct_student_loan_repayments": "Student loan repayments",
    "deduct_maintenance_paid": "Maintenance paid",
    "reset_negative_bhc_to_zero": "Reset negative incomes to zero (HBAI)",
    "benefit_source": "Benefit source",
}

# The six Shapley players of the HBAI -> SMC-style gap, each a set of spec
# fields. The values come from the smc_style preset; any field on which the
# two presets differ must belong to exactly one player.
SMC_FACTORS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("childcare", "Childcare costs deducted", ("deduct_childcare",)),
    (
        "disability_costs",
        "Extra-costs disability benefits excluded",
        ("include_disability_benefits",),
    ),
    ("liquid_assets", "Liquid assets added", ("add_liquid_assets",)),
    (
        "mortgage_capital",
        "Mortgage capital repayments deducted",
        ("housing_costs",),
    ),
    (
        "threshold",
        "Threshold share and median smoothing",
        ("median_share", "median_smoothing_years"),
    ),
    ("equivalence_scale", "SMC equivalence scale", ("equivalence_scale",)),
)

Evaluate = Callable[..., dict]


def _null_empty_groups(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        return _nulls(fn(*args, **kwargs))

    return wrapper


# ---------------------------------------------------------------- helpers


def _evaluator(evaluate: Optional[Evaluate]) -> Evaluate:
    if evaluate is not None:
        return evaluate
    from .engine import evaluate_uk_measure

    return evaluate_uk_measure


def _presets(
    presets: Optional[Mapping[str, object]], ref: Optional[Mapping] = None
) -> Mapping:
    """The presets passed, else those of ``ref``'s own methods table."""
    if presets is not None:
        return presets
    from .spec import UK_PRESETS, build_uk_presets

    if ref is not None and "methods" in ref:
        return build_uk_presets(ref["methods"])
    return UK_PRESETS


def _reference(ref: Optional[dict]) -> dict:
    if ref is not None:
        return ref
    from .reference import load_uk_reference

    return load_uk_reference()


def _check_line_mode(line_mode: str, allowed: Sequence[str]) -> None:
    if line_mode not in allowed:
        raise ValueError(
            f"line_mode must be one of {list(allowed)}, got {line_mode!r}"
        )


def _method_value(ref: dict, key: str):
    entry = ref["methods"][key]
    return entry["value"] if isinstance(entry, Mapping) else entry


def line_annual(result: Mapping, ref: dict) -> float:
    """Annual line for the reference household of an evaluated result.

    Prefers an unrounded annual line when the engine reports one, so that a
    fixed line equals the floating one exactly; otherwise converts
    ``line_week`` with the methods JSON's weeks per year.
    """
    for key in ("line_annual", "line"):
        if key in result and result[key] is not None:
            return float(result[key])
    return float(result["line_week"]) * float(
        _method_value(ref, "weeks_per_year")
    )


def rates(result: Mapping) -> Dict[str, float]:
    """Headline rates (percent) by decomposition group; NaN for a group
    with nobody in it, which :func:`_nulls` turns into None on return."""
    out = {}
    for g in DECOMP_GROUPS:
        value = result[f"{g}_pct"]
        out[g] = float("nan") if value is None else float(value)
    return out


def _nulls(value):
    """``value`` with every NaN as None, so an empty group has no figure."""
    if isinstance(value, dict):
        return {k: _nulls(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_nulls(v) for v in value]
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def _counts(result: Mapping) -> Dict[str, float]:
    out = {}
    for key in ("poor_thousands", "child_poor_thousands"):
        if key in result and result[key] is not None:
            out[key] = float(result[key])
    return out


def _delta(a: Mapping[str, float], b: Mapping[str, float]) -> Dict:
    return {k: float(a[k]) - float(b[k]) for k in a if k in b}


def _spec_diff(start, end) -> List[str]:
    """Names of the defining fields on which two specs differ."""
    return [
        f.name
        for f in fields(start)
        if f.name not in _NAME_FIELDS
        and getattr(start, f.name) != getattr(end, f.name)
    ]


def _same_definition(a, b) -> bool:
    return not _spec_diff(a, b)


def _rename(spec, name: str):
    return replace(spec, name=name, label=name)


def _step(key, label, result, prev, extra=None) -> dict:
    r = rates(result)
    entry = {"key": key, "label": label}
    entry.update({f"{g}_pct": r[g] for g in DECOMP_GROUPS})
    entry.update(_counts(result))
    for g in DECOMP_GROUPS:
        entry[f"delta_{g}_pp"] = (
            0.0 if prev is None else r[g] - float(prev[f"{g}_pct"])
        )
    entry["line_week"] = result.get("line_week")
    entry["approximation"] = bool(result.get("approximation", False))
    if extra:
        entry.update(extra)
    return entry


def _end_diff(final: Mapping, target_result: Mapping) -> Dict[str, float]:
    t = rates(target_result)
    return {g: float(final[f"{g}_pct"]) - t[g] for g in DECOMP_GROUPS}


# ------------------------------------------------------------ BHC -> AHC


@_null_empty_groups
def compute_bhc_to_ahc_bridge(
    bundle: dict,
    *,
    ref: Optional[dict] = None,
    bundles_by_year: Optional[dict] = None,
    evaluate: Optional[Evaluate] = None,
    line_mode: str = "floating",
    presets: Optional[Mapping] = None,
    start: str = "hbai_relative_bhc",
    end: str = "hbai_relative_ahc",
) -> dict:
    """Sequential bridge from relative BHC to relative AHC poverty.

    Steps: (1) deduct the HBAI housing costs, keeping the BHC scale and the
    BHC line; (2) switch to the AHC companion scale, keeping the BHC line;
    (3) recompute the median on the AHC distribution. With
    ``line_mode="floating"`` (default) step 3 ends exactly at the ``end``
    preset; with ``"fixed"`` step 3 is omitted and the bridge ends at AHC
    resources measured against the BHC line.
    """
    _check_line_mode(line_mode, LINE_MODES)
    ev = _evaluator(evaluate)
    table = _presets(presets, ref)
    ref_l = _reference(ref)
    base, target = table[start], table[end]
    kw = {"ref": ref, "bundles_by_year": bundles_by_year}

    base_res = ev(bundle, base, **kw)
    target_res = ev(bundle, target, **kw)
    line = line_annual(base_res, ref_l)

    s1 = _rename(
        replace(
            base,
            housing_costs=target.housing_costs,
            equivalence_scale="modified_oecd_bhc",
        ),
        f"{start}_bridge_housing_costs",
    )
    s2 = _rename(
        replace(s1, equivalence_scale="modified_oecd_ahc"),
        f"{start}_bridge_ahc_scale",
    )
    steps_spec = [
        ("bhc_relative", "1. Relative low income, before housing costs", None),
        ("deduct_housing_costs", "2. Deduct HBAI housing costs", s1),
        ("ahc_scale", "3. Switch to the AHC equivalence scale", s2),
    ]
    if line_mode == "floating":
        s3 = _rename(
            replace(s2, equivalence_scale=target.equivalence_scale),
            f"{start}_bridge_ahc_median",
        )
        if not _same_definition(s3, target):
            raise ValueError(
                f"Bridge end differs from {end} on {_spec_diff(s3, target)}"
            )
        steps_spec.append(
            (
                "ahc_median",
                "4. Recompute the median on after-housing-costs incomes",
                s3,
            )
        )

    steps = []
    prev = None
    for key, label, spec in steps_spec:
        if spec is None:
            res = base_res
            mode = "floating"
        elif key == "ahc_median":
            res = ev(bundle, spec, **kw)
            mode = "floating"
        else:
            res = ev(bundle, spec, fixed_line=line, **kw)
            mode = "fixed"
        entry = _step(key, label, res, prev, {"line_mode": mode})
        steps.append(entry)
        prev = entry

    out = {
        "reference_year": bundle.get("year"),
        "line_mode": line_mode,
        "start": start,
        "end": end,
        "start_line_annual": line,
        "start_diff_pp": _end_diff(steps[0], base_res),
        "steps": steps,
        "total_change_pp": _delta(
            {g: steps[-1][f"{g}_pct"] for g in DECOMP_GROUPS},
            {g: steps[0][f"{g}_pct"] for g in DECOMP_GROUPS},
        ),
    }
    if line_mode == "floating":
        out["end_diff_pp"] = _end_diff(steps[-1], target_res)
    return out


# ------------------------------------------------------- Shapley HBAI->SMC


def exact_shapley(n_players: int, value: Callable[[int], object]) -> list:
    """Exact Shapley values for ``n_players`` from a coalition value function.

    ``value(mask)`` returns a number or a NumPy-compatible vector for the
    coalition whose members are the set bits of ``mask``.
    """
    n_coalitions = 1 << n_players
    v = [value(mask) for mask in range(n_coalitions)]
    fact = [math.factorial(k) for k in range(n_players + 1)]
    out = []
    for i in range(n_players):
        bit = 1 << i
        total = None
        for mask in range(n_coalitions):
            if mask & bit:
                continue
            size = bin(mask).count("1")
            wt = fact[size] * fact[n_players - size - 1] / fact[n_players]
            term = _scale(_sub(v[mask | bit], v[mask]), wt)
            total = term if total is None else _add(total, term)
        out.append(total)
    return out


def _sub(a, b):
    if isinstance(a, Mapping):
        return {k: a[k] - b[k] for k in a}
    return a - b


def _add(a, b):
    if isinstance(a, Mapping):
        return {k: a[k] + b[k] for k in a}
    return a + b


def _scale(a, w):
    if isinstance(a, Mapping):
        return {k: a[k] * w for k in a}
    return a * w


@_null_empty_groups
def compute_shapley_hbai_to_smc(
    bundle: dict,
    *,
    ref: Optional[dict] = None,
    bundles_by_year: Optional[dict] = None,
    evaluate: Optional[Evaluate] = None,
    line_mode: str = "floating",
    presets: Optional[Mapping] = None,
    start: str = "hbai_relative_ahc",
    end: str = "smc_style",
    factors: Optional[Sequence[Tuple[str, str, Tuple[str, ...]]]] = None,
) -> dict:
    """Exact Shapley attribution of ``end − start`` over the factors.

    Each coalition is the ``start`` preset with the coalition's fields set to
    the ``end`` preset's values, evaluated with its own (floating) line. The
    empty coalition is ``start`` and the full one is ``end``, so the values
    sum to the gap to floating-point precision. Only the floating line is
    supported: a fixed line cannot end at a measure with its own threshold.
    """
    _check_line_mode(line_mode, ("floating",))
    ev = _evaluator(evaluate)
    table = _presets(presets, ref)
    players = tuple(SMC_FACTORS if factors is None else factors)
    base, target = table[start], table[end]
    kw = {"ref": ref, "bundles_by_year": bundles_by_year}

    diff = set(_spec_diff(base, target))
    claimed = [f for _, _, flds in players for f in flds]
    if len(claimed) != len(set(claimed)):
        raise ValueError("A spec field belongs to more than one factor.")
    unassigned = sorted(diff - set(claimed))
    if unassigned:
        raise ValueError(
            f"{start} and {end} also differ on {unassigned}, which no "
            "factor covers."
        )

    results: Dict[int, dict] = {}

    def value(mask: int) -> Dict[str, float]:
        if mask == 0:
            res = ev(bundle, base, **kw)
        elif mask == (1 << len(players)) - 1:
            res = ev(bundle, target, **kw)
        else:
            changes = {
                f: getattr(target, f)
                for i, (_, _, flds) in enumerate(players)
                if mask & (1 << i)
                for f in flds
            }
            spec = _rename(replace(base, **changes), f"{start}_shapley_{mask}")
            res = ev(bundle, spec, **kw)
        results[mask] = res
        return rates(res)

    shap = exact_shapley(len(players), value)
    full = (1 << len(players)) - 1
    start_r, end_r = rates(results[0]), rates(results[full])
    gap = {g: end_r[g] - start_r[g] for g in DECOMP_GROUPS}
    components = []
    for i, (key, label, flds) in enumerate(players):
        components.append(
            {
                "key": key,
                "label": label,
                "fields": list(flds),
                **{f"{g}_pp": float(shap[i][g]) for g in DECOMP_GROUPS},
            }
        )
    residual = {
        g: gap[g] - sum(c[f"{g}_pp"] for c in components)
        for g in DECOMP_GROUPS
    }
    return {
        "reference_year": bundle.get("year"),
        "line_mode": line_mode,
        "start": start,
        "end": end,
        "n_coalitions": len(results),
        "start_pct": start_r,
        "end_pct": end_r,
        "total_gap_pp": gap,
        "efficiency_residual_pp": residual,
        "approximation": bool(results[full].get("approximation", False)),
        # The years the end measure's median averages, and why its result is
        # an approximation, so a short window shows beside the split.
        "median_years": results[full].get("median_years"),
        "notices": list(results[full].get("notices") or []),
        "components": components,
    }


# -------------------------------------------------- tax-benefit waterfall


def _ordered_diff(start_spec, end_spec) -> List[str]:
    diff = _spec_diff(start_spec, end_spec)
    listed = [f for f in WATERFALL_ORDER if f in diff]
    return listed + [f for f in diff if f not in WATERFALL_ORDER]


@_null_empty_groups
def compute_tax_benefit_waterfall(
    bundle: dict,
    *,
    ref: Optional[dict] = None,
    bundles_by_year: Optional[dict] = None,
    evaluate: Optional[Evaluate] = None,
    line_mode: str = "fixed",
    presets: Optional[Mapping] = None,
    start: str = "pre_tax_benefit",
    end: str = "hbai_relative_bhc",
) -> dict:
    """Sequence from market income (``start``) to HBAI net income (``end``).

    The steps restore, one at a time and in :data:`WATERFALL_ORDER`, every
    field on which the two presets differ. With ``line_mode="fixed"``
    (default) every step uses the ``end`` measure's line, as the
    ``pre_tax_benefit`` preset does; with ``"floating"`` each step recomputes
    its own median. Either way the last step equals ``end`` exactly
    (``end_diff_pp``), and the first equals ``start`` evaluated under the
    same line mode (``start_diff_pp``).
    """
    _check_line_mode(line_mode, LINE_MODES)
    ev = _evaluator(evaluate)
    table = _presets(presets, ref)
    ref_l = _reference(ref)
    start_spec, end_spec = table[start], table[end]
    kw = {"ref": ref, "bundles_by_year": bundles_by_year}

    end_res = ev(bundle, end_spec, **kw)
    line = line_annual(end_res, ref_l)
    line_kw = {"fixed_line": line} if line_mode == "fixed" else {}

    if line_mode == "floating":
        # Renamed so an engine that holds a preset at another preset's line
        # (pre_tax_benefit) lets this step float.
        start_spec = _rename(start_spec, f"{start}_waterfall_0")
    start_res = ev(bundle, start_spec, **line_kw, **kw)
    steps = [
        _step(
            "market_income",
            "Market income (before taxes and state support)",
            start_res,
            None,
            {"field": None},
        )
    ]
    prev = steps[0]
    cur = start_spec
    for i, field_name in enumerate(_ordered_diff(start_spec, end_spec), 1):
        cur = _rename(
            replace(cur, **{field_name: getattr(end_spec, field_name)}),
            f"{start}_waterfall_{i}",
        )
        res = ev(bundle, cur, **line_kw, **kw)
        direction = (
            "subtraction" if field_name.startswith("deduct_") else "addition"
        )
        entry = _step(
            field_name.removeprefix("include_").removeprefix("deduct_"),
            FLAG_LABELS.get(field_name, field_name),
            res,
            prev,
            {"field": field_name, "direction": direction},
        )
        steps.append(entry)
        prev = entry

    if not _same_definition(cur, end_spec):
        raise AssertionError("Waterfall did not reach the end preset.")
    return {
        "reference_year": bundle.get("year"),
        "line_mode": line_mode,
        "start": start,
        "end": end,
        "line_annual": line,
        "line_week": end_res.get("line_week"),
        "start_diff_pp": _end_diff(steps[0], start_res),
        # The fixed line is the end measure's own line, so the last step
        # equals the end measure in either mode.
        "end_diff_pp": _end_diff(steps[-1], end_res),
        "steps": steps,
    }


# ------------------------------------------------ marginal element effects


def _component_flags(ref: dict, spec) -> List[Tuple[str, List[str], int]]:
    """Spec flags behind the bundle's column groups, in first-seen order."""
    groups = ref["component_groups"]
    if isinstance(groups, Mapping) and "groups" in groups:
        groups = groups["groups"]
    order: List[str] = []
    cols: Dict[str, List[str]] = {}
    signs: Dict[str, List[int]] = {}
    for col, info in groups.items():
        if not isinstance(info, Mapping):
            continue
        flag = info.get("flag")
        if not flag or not hasattr(spec, flag):
            continue
        if flag not in cols:
            order.append(flag)
            cols[flag] = []
            signs[flag] = []
        cols[flag].append(col)
        signs[flag].append(int(info.get("sign", 1)))
    return [(f, cols[f], max(signs[f], key=abs)) for f in order]


@_null_empty_groups
def compute_uk_marginal_element_effects(
    bundle: dict,
    *,
    ref: Optional[dict] = None,
    bundles_by_year: Optional[dict] = None,
    evaluate: Optional[Evaluate] = None,
    line_mode: str = "both",
    presets: Optional[Mapping] = None,
    base: str = "hbai_relative_ahc",
) -> dict:
    """Effect of removing each income or deduction group alone.

    ``effect_<group>_pp`` is the base rate minus the rate without the
    element, as the US marginal effects (Census Table 5) report it: negative
    for an income that keeps people above the line, positive for a deduction.
    ``line_mode`` is ``"fixed"`` (the base line), ``"floating"`` (the line
    recomputed without the element) or ``"both"`` (default).
    """
    _check_line_mode(line_mode, (*LINE_MODES, "both"))
    modes = LINE_MODES if line_mode == "both" else (line_mode,)
    ev = _evaluator(evaluate)
    table = _presets(presets, ref)
    ref_l = _reference(ref)
    base_spec = table[base]
    kw = {"ref": ref, "bundles_by_year": bundles_by_year}
    base_res = ev(bundle, base_spec, **kw)
    line = line_annual(base_res, ref_l)
    base_rates = rates(base_res)
    base_counts = _counts(base_res)

    elements = []
    for flag, cols, sign in _component_flags(ref_l, base_spec):
        if getattr(base_spec, flag) is not True:
            continue
        spec = _rename(
            replace(base_spec, **{flag: False}), f"{base}_no_{flag}"
        )
        row = {
            "key": flag.removeprefix("include_").removeprefix("deduct_"),
            "label": FLAG_LABELS.get(flag, flag),
            "field": flag,
            "columns": cols,
            "direction": "subtraction" if sign < 0 else "addition",
        }
        for mode in modes:
            extra = {"fixed_line": line} if mode == "fixed" else {}
            res = ev(bundle, spec, **extra, **kw)
            r = rates(res)
            c = _counts(res)
            row[mode] = {
                **{
                    f"effect_{g}_pp": base_rates[g] - r[g]
                    for g in DECOMP_GROUPS
                },
                **{
                    f"effect_{k}": base_counts[k] - c[k]
                    for k in base_counts
                    if k in c
                },
            }
        elements.append(row)
    return {
        "reference_year": bundle.get("year"),
        "base": base,
        "line_modes": list(modes),
        "base_pct": base_rates,
        "base_line_annual": line,
        "elements": elements,
    }


# -------------------------------------------------------- trend divergence


def _two_factor(r00, r10, r01, r11) -> Tuple[Dict, Dict]:
    """Shapley split of ``r11 − r00`` into income (first) and line factors.

    ``rIL``: I = 1 uses the later incomes, L = 1 the later line.
    """
    income = {
        g: ((r10[g] - r00[g]) + (r11[g] - r01[g])) / 2 for g in DECOMP_GROUPS
    }
    line = {
        g: ((r01[g] - r00[g]) + (r11[g] - r10[g])) / 2 for g in DECOMP_GROUPS
    }
    return income, line


@_null_empty_groups
def compute_uk_trend_divergence(
    bundle: dict,
    *,
    ref: Optional[dict] = None,
    bundles_by_year: Optional[dict] = None,
    evaluate: Optional[Evaluate] = None,
    line_mode: str = "floating",
    presets: Optional[Mapping] = None,
    from_year: Optional[int] = None,
    relative: str = "hbai_relative_bhc",
    absolute: str = "hbai_absolute_bhc",
) -> dict:
    """Change in relative versus absolute poverty from ``from_year`` to
    ``bundle["year"]``.

    Each measure's change is split exactly (two-factor Shapley) into income
    growth (later incomes against a fixed nominal line) and line movement
    (the measure's own line moving from its earlier to its later nominal
    value). Each measure uses its own floating line in each year.
    """
    _check_line_mode(line_mode, ("floating",))
    if not bundles_by_year:
        raise ValueError("Trend divergence needs bundles_by_year.")
    ev = _evaluator(evaluate)
    table = _presets(presets, ref)
    ref_l = _reference(ref)
    to_year = int(bundle["year"])
    years = sorted(int(y) for y in bundles_by_year)
    if from_year is None:
        from_year = years[0]
    from_year = int(from_year)
    if from_year == to_year:
        raise ValueError("from_year must differ from the bundle year.")
    b0 = bundles_by_year.get(from_year, bundles_by_year.get(str(from_year)))
    if b0 is None:
        raise ValueError(f"No bundle for {from_year} in bundles_by_year.")
    b1 = bundle
    kw = {"ref": ref, "bundles_by_year": bundles_by_year}

    out_measures = {}
    for key, preset in (("relative", relative), ("absolute", absolute)):
        spec = table[preset]
        res0 = ev(b0, spec, **kw)
        res1 = ev(b1, spec, **kw)
        l0, l1 = line_annual(res0, ref_l), line_annual(res1, ref_l)
        r00, r11 = rates(res0), rates(res1)
        r10 = rates(ev(b1, spec, fixed_line=l0, **kw))
        r01 = rates(ev(b0, spec, fixed_line=l1, **kw))
        income, line_mv = _two_factor(r00, r10, r01, r11)
        out_measures[key] = {
            "preset": preset,
            "from_pct": r00,
            "to_pct": r11,
            "change_pp": {g: r11[g] - r00[g] for g in DECOMP_GROUPS},
            "income_growth_pp": income,
            "line_movement_pp": line_mv,
            "from_line_week": res0.get("line_week"),
            "to_line_week": res1.get("line_week"),
        }
    rel, ab = out_measures["relative"], out_measures["absolute"]
    return {
        "from_year": from_year,
        "to_year": to_year,
        "line_mode": line_mode,
        "relative": rel,
        "absolute": ab,
        "divergence_pp": {
            g: rel["change_pp"][g] - ab["change_pp"][g] for g in DECOMP_GROUPS
        },
        "divergence_income_growth_pp": {
            g: rel["income_growth_pp"][g] - ab["income_growth_pp"][g]
            for g in DECOMP_GROUPS
        },
        "divergence_line_movement_pp": {
            g: rel["line_movement_pp"][g] - ab["line_movement_pp"][g]
            for g in DECOMP_GROUPS
        },
    }
