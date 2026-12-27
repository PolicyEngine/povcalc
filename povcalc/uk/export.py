"""UK code generators, browser reference tables and the aggregate summary.

- ``generate_uk_python_snippet(spec, year)``: a runnable ``povcalc.uk``
  snippet that rebuilds ``spec`` from its preset and names every field that
  differs from the grammar's defaults.
- ``generate_uk_stata_do(spec, year)``: a Stata ``.do`` for the official
  HBAI presets against the UK Data Service HBAI dataset (SN 5828); any other
  spec is refused, as the US browser's export refusal does.
- ``build_uk_web_reference()``: the reference tables the browser engine
  reads (``web/public/data/uk/reference.json``).
- ``build_uk_summary(bundles)``: aggregate results for every preset,
  decomposition and index sweep (``web/public/data/uk/summary.json``), with
  small breakdown cells withheld under ``policyengine.disclosure`` rules.

No policy value is written here: shares, lines and indices come from the
reference JSON (``load_uk_reference()``) or an injected ``ref``.
"""

from __future__ import annotations

import datetime
import math
from dataclasses import MISSING, asdict, fields
from typing import Callable, Dict, Iterable, List, Mapping, Optional

import numpy as np

from . import decompose as _dec

SUMMARY_SCHEMA = "povcalc-uk-summary/1"
REFERENCE_SCHEMA = "povcalc-uk-reference/1"
#: Result keys that are breakdown tables, with the bundle code column and
#: ``codes`` list each is keyed by.
BREAKDOWNS: Dict[str, tuple] = {
    "by_country": ("country", "country"),
    "by_region": ("region", "region"),
    "by_tenure": ("tenure", "tenure"),
    "by_family_type": ("famtype", "famtype"),
    "by_work_status": ("work", "work"),
}
#: Presets with an official HBAI definition that the HBAI dataset
#: reproduces, so a Stata export is offered for them.
STATA_PRESETS = (
    "hbai_relative_bhc",
    "hbai_relative_ahc",
    "hbai_relative_bhc_40",
    "hbai_relative_bhc_50",
    "hbai_relative_bhc_70",
    "hbai_relative_ahc_40",
    "hbai_relative_ahc_50",
    "hbai_relative_ahc_70",
    "hbai_absolute_bhc",
    "hbai_absolute_ahc",
    "hbai_absolute_fye2011_bhc",
    "hbai_absolute_fye2011_ahc",
)
STATA_REFUSAL = (
    "Stata export is offered only for the official HBAI presets ({names}), "
    "unchanged; the HBAI dataset does not hold the components to rebuild "
    "{name!r}. Use the Python snippet instead."
)
WITHHELD = "withheld"
REPORTED = "reported"
APPROXIMATE = "approximate"


# ---------------------------------------------------------------- helpers


def _reference(ref: Optional[dict]) -> dict:
    if ref is not None:
        return ref
    from .reference import load_uk_reference

    return load_uk_reference()


def _presets(presets: Optional[Mapping], ref: Optional[dict] = None):
    if presets is not None:
        return presets
    from .spec import UK_PRESETS, build_uk_presets

    if ref is not None and "methods" in ref:
        return build_uk_presets(ref["methods"])
    return UK_PRESETS


def _bundle_years() -> tuple:
    from .spec import UK_BUNDLE_YEARS

    return tuple(UK_BUNDLE_YEARS)


def _method_entries(ref: Mapping) -> Dict[str, object]:
    out = {}
    for key, entry in (ref.get("methods") or {}).items():
        value = entry.get("value") if isinstance(entry, Mapping) else entry
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = value
    return out


def _defining_diff(spec, other) -> List[str]:
    return [
        f.name
        for f in fields(spec)
        if f.name not in ("name", "label")
        and getattr(spec, f.name) != getattr(other, f.name)
    ]


def _grammar_defaults(spec) -> Dict[str, object]:
    """Field defaults of the spec's class, factories included."""
    out = {}
    for f in fields(spec):
        if f.default is not MISSING:
            out[f.name] = f.default
        elif f.default_factory is not MISSING:
            out[f.name] = f.default_factory()
    return out


def non_default_fields(spec) -> List[str]:
    """Defining fields of ``spec`` that differ from the grammar defaults."""
    defaults = _grammar_defaults(spec)
    return [
        f.name
        for f in fields(spec)
        if f.name not in ("name", "label")
        and f.name in defaults
        and getattr(spec, f.name) != defaults[f.name]
    ]


def _base_preset(spec, presets: Mapping) -> Optional[str]:
    for key in (getattr(spec, "base_preset", None), spec.name):
        if key and key in presets:
            return key
    return None


# --------------------------------------------------------------- Python


def _value_expr(value, methods: Mapping[str, object]) -> str:
    """Python source for an override value, reading methods.json values."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        for key, ref_value in methods.items():
            if float(ref_value) == float(value):
                return f'methods["{key}"]["value"]'
    return repr(value)


def generate_uk_python_snippet(
    spec,
    year: int,
    *,
    ref: Optional[dict] = None,
    presets: Optional[Mapping] = None,
    ref_source: Optional[str] = None,
) -> str:
    """Return a runnable Python snippet that evaluates ``spec`` in ``year``.

    The spec is rebuilt with ``UKPovertyMeasure.from_preset`` from its base
    preset with only the differing fields overridden; a number that equals
    a ``methods.json`` value is read from there, so the snippet carries no
    policy value. A comment names every field that differs from the
    grammar's defaults. Raises ``ValueError`` for a year without a bundle.

    With a ``ref`` other than the packaged tables, the snippet evaluates
    against that ``ref`` too. ``ref_source`` is the Python expression that
    loads it; the synthetic fixture's own tables need none, since they
    travel in the synthetic bundle.
    """
    if ref is not None and ref_source is None and ref != _reference(None):
        if ref.get("synthetic") is not True:
            raise ValueError(
                "The snippet must load the reference tables you passed: "
                "give ref_source, the Python expression that does."
            )
        ref_source = 'bundle["fixture_ref"]'
    years = _bundle_years()
    if year not in years:
        raise ValueError(f"No UK bundle for {year}; choose from {list(years)}")
    ref_l = _reference(ref)
    table = _presets(presets, ref)
    methods = _method_entries(ref_l)
    base = _base_preset(spec, table)
    if base is None:
        overrides = non_default_fields(spec)
        head = "UKPovertyMeasure("
        args = [f"name={spec.name!r}", f"label={spec.label!r}"]
    else:
        overrides = _defining_diff(spec, table[base])
        head = f"UKPovertyMeasure.from_preset({base!r}"
        args = [] if ref_source is None else ["ref=ref"]
    args += [
        f"{name}={_value_expr(getattr(spec, name), methods)}"
        for name in overrides
    ]
    if base is None:
        call = head + ", ".join(args) + ")"
    else:
        call = head + "".join(f", {a}" for a in args) + ")"
    uses_methods = "methods[" in call
    needs_years = getattr(spec, "anchor", None) == "bundle_year" or (
        getattr(spec, "median_smoothing_years", 1) != 1
    )
    held_at = spec.line_spec(table)
    changed = non_default_fields(spec)

    lines = [
        "from povcalc.uk import (",
        "    UK_BUNDLE_YEARS,",
        "    UKPovertyMeasure,",
        "    evaluate_uk_measure,",
        "    load_uk_bundle,",
        "    verify_uk_bundle_identities,",
        ")",
    ]
    if uses_methods and ref_source is None:
        lines.append("from povcalc.uk.reference import load_uk_reference")
    lines += [
        "",
        f"bundle = load_uk_bundle({year})",
        "print(verify_uk_bundle_identities(bundle))",
    ]
    kwargs = []
    if needs_years:
        lines.append(
            "bundles = {y: load_uk_bundle(y) for y in UK_BUNDLE_YEARS}"
        )
        kwargs.append("bundles_by_year=bundles")
    if ref_source is not None:
        lines.append(f"ref = {ref_source}")
        kwargs.append("ref=ref")
    if uses_methods:
        lines.append(
            'methods = load_uk_reference()["methods"]'
            if ref_source is None
            else 'methods = ref["methods"]'
        )
    lines += [
        "",
        "# Fields that differ from the UKPovertyMeasure defaults: "
        + (", ".join(changed) if changed else "none"),
        f"spec = {call}",
    ]
    if held_at is not None:
        lines.append(
            "# evaluate_uk_measure holds this measure at the line of "
            f"{held_at.name}."
        )
    lines += [
        "result = evaluate_uk_measure("
        + ", ".join(["bundle", "spec", *kwargs])
        + ")",
        "print(result)",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- Stata


def _stata_variables(ref: Mapping) -> Dict[str, str]:
    """HBAI dataset variable names, from the reference data when recorded.

    The defaults are the SN 5828 harmonised benefit-unit dataset's names as
    listed in the pinned variables guide
    (data/uk_benchmark_sources/ukds_sn5828/5828_hbai_2425_harmonised_dataset
    _variables_guide.xlsx, "BU Level Datasets Variable List").
    """
    recorded = ref.get("hbai_dataset_variables") or {}
    names = {
        "income_bhc": "S_OE_BHC",
        "income_ahc": "S_OE_AHC",
        "weight_all": "GS_NEWPP",
        "weight_child": "GS_NEWCH",
        "weight_working_age": "GS_NEWWA",
        "weight_pensioner": "GS_NEWPN",
    }
    for key, value in recorded.items():
        if isinstance(value, Mapping):
            value = value.get("value", value.get("name"))
        if isinstance(value, str):
            names[key] = value
    return names


def _published_line_week(ref: Mapping, anchor: str, year: int, hc: str):
    lines = ref["medians_and_lines"]["absolute_line_week"][anchor][hc]
    key = str(year)
    if key not in lines:
        raise ValueError(f"No published {anchor} {hc} line for {year}.")
    value = lines[key]
    return value["value"] if isinstance(value, Mapping) else value


def generate_uk_stata_do(
    spec,
    year: int,
    *,
    ref: Optional[dict] = None,
    presets: Optional[Mapping] = None,
) -> str:
    """Emit a Stata ``.do`` for an official HBAI preset in ``year``.

    The relative measures compute the person-weighted median with the
    engine's inverse-CDF convention; the absolute ones compare with the
    published line, written into the file from the reference data. Raises
    ``ValueError`` with a refusal message for any other spec.
    """
    years = _bundle_years()
    if year not in years:
        raise ValueError(f"No UK bundle for {year}; choose from {list(years)}")
    ref_l = _reference(ref)
    table = _presets(presets, ref)
    base = _base_preset(spec, table)
    if (
        base not in STATA_PRESETS
        or _defining_diff(spec, table[base])
        or spec.name != base
    ):
        raise ValueError(
            STATA_REFUSAL.format(
                names=", ".join(STATA_PRESETS), name=spec.name
            )
        )
    hc = "bhc" if spec.housing_costs == "none" else "ahc"
    published = ref_l["medians_and_lines"].get("published_median_week", {})
    if str(year) not in published.get(hc, {}):
        raise ValueError(
            f"No HBAI data year for policyengine-uk period {year}: Stata "
            "export covers years with a published HBAI median "
            f"({sorted(published.get(hc, {}))})."
        )
    var = _stata_variables(ref_l)
    income = var[f"income_{hc}"]
    out = [
        f"* povcalc UK: {spec.label}",
        f"* Preset {base}, policyengine-uk period {year} (FYE {year + 1}).",
        "* Run on the UK Data Service HBAI harmonised benefit-unit dataset",
        "* (SN 5828) under your own licence, keeping only the FYE "
        f"{year + 1} rows.",
        "* Variable names follow the SN 5828 variables guide. Incomes are",
        "* weekly, equivalised and deflated to the dataset's price base;",
        "* an absolute line applies as written only in that base year.",
        "",
        f"local inc {income}",
        f"local w {var['weight_all']}",
        f"local wch {var['weight_child']}",
        f"local wwa {var['weight_working_age']}",
        f"local wpn {var['weight_pensioner']}",
        "",
    ]
    if spec.anchor == "contemporary":
        share = spec.median_share
        out += [
            "* Person-weighted median, inverse CDF without interpolation:",
            "* the smallest income whose cumulative weight share reaches 1/2.",
            "preserve",
            "keep if `w' > 0 & !missing(`inc')",
            "sort `inc'",
            "gen double _cw = sum(`w')",
            "quietly summarize `w'",
            "gen byte _past = (2 * _cw >= r(sum))",
            "quietly summarize `inc' if _past",
            "scalar median_week = r(min)",
            "restore",
            f"scalar share = {share!r}",
            "scalar line_week = share * median_week",
        ]
    else:
        line = _published_line_week(ref_l, spec.anchor, year, hc)
        out += [
            f"* Published {spec.anchor} absolute line, {hc.upper()}, weekly.",
            f"scalar line_week = {line!r}",
        ]
    if spec.threshold_multiplier != 1.0:
        out.append(
            f"scalar line_week = line_week * {spec.threshold_multiplier!r}"
        )
    out += [
        "gen byte poor = (`inc' < line_week) if !missing(`inc')",
        "foreach v in w wch wwa wpn {",
        "    quietly summarize poor [aw=``v''] if ``v'' > 0",
        '    display "`v\' rate (%): " %6.2f 100 * r(mean)',
        "}",
        "",
    ]
    return "\n".join(out)


# ------------------------------------------------------- web reference


def _jsonable(value):
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def build_uk_web_reference(
    *,
    ref: Optional[dict] = None,
    presets: Optional[Mapping] = None,
    published_bundles: Iterable = (),
    synthetic: bool = True,
) -> dict:
    """Reference tables for the browser: ``load_uk_reference()`` plus the
    bundle years, the presets as plain objects and the published bundles.

    ``published_bundles`` stays empty unless real bundles are cleared for
    publication or written to the local demo folder (A1.5); with none the
    app runs on published aggregates plus the synthetic bundles.
    """
    ref_l = _reference(ref)
    table = _presets(presets, ref)
    from .spec import (
        UK_PRESET_APPROXIMATIONS,
        UK_PRESET_FIXED_LINE_FROM,
        UK_PRESET_LINE_OVERRIDES,
        UK_PRESET_PUBLISHED_COMPARISON,
    )

    out = dict(_jsonable(ref_l))
    out.update(
        {
            "schema": REFERENCE_SCHEMA,
            "country": "uk",
            "synthetic": bool(synthetic),
            "bundle_years": list(_bundle_years()),
            "published_bundles": _jsonable(list(published_bundles)),
            "presets": {
                key: _jsonable(asdict(spec)) for key, spec in table.items()
            },
            "preset_fixed_line_from": dict(UK_PRESET_FIXED_LINE_FROM),
            "preset_line_overrides": _jsonable(UK_PRESET_LINE_OVERRIDES),
            "preset_approximations": dict(UK_PRESET_APPROXIMATIONS),
            "preset_published_comparison": _jsonable(
                {k: dict(v) for k, v in UK_PRESET_PUBLISHED_COMPARISON.items()}
            ),
        }
    )
    return out


# --------------------------------------------------------- disclosure


DisclosureRule = Callable[[np.ndarray, np.ndarray, np.ndarray], tuple]


def policyengine_disclosure_rule() -> DisclosureRule:
    """Cell rule of ``policyengine.disclosure`` for a people-weighted share.

    A share cell has two sides (poor and not poor); each non-empty side must
    rest on enough distinct source households and must not be dominated by
    one, with the default (floor) ``DisclosureSettings``. A household sits
    in one cell of most breakdowns, so the n_eff rule does not apply; it
    does (``shared=True``) to family types, where a household's benefit
    units can fall in different cells.
    Returns ``rule(weights, poor, sources) -> (tier, private_reason, band)``.
    Raises ``ImportError`` without ``policyengine``.
    """
    from policyengine.disclosure import DisclosureSettings
    from policyengine.disclosure.schema import FAMILY_GAINING
    from policyengine.disclosure.support import (
        binding_support,
        cell_tier,
        family_supports,
        support_band,
    )

    settings = DisclosureSettings()

    def rule(weights, poor, sources, shared=False):
        sides = family_supports(
            np.asarray(weights, dtype=np.float64),
            np.asarray(poor, dtype=np.float64),
            np.asarray(sources),
            FAMILY_GAINING,
        )
        tier, reason = cell_tier(
            sides, settings, one_area_per_record=not shared, noise=False
        )
        band = support_band(
            binding_support(sides), one_area_per_record=not shared
        )
        return tier, reason, band

    rule.takes_shared = True  # type: ignore[attr-defined]

    rule.description = (  # type: ignore[attr-defined]
        "policyengine.disclosure cell rules (DisclosureSettings defaults: "
        f"min_sources={settings.min_sources}, "
        f"max_top_share={settings.max_top_share}), both sides of each share"
    )
    return rule


def _source_ids(bundle: Mapping, unit: str = "household") -> tuple:
    """Source household id per unit, or the bundle row when none is held.

    Clones of one survey household count once under the disclosure rules;
    a bundle without source ids counts each row as its own household.
    """
    hh = bundle["household"]
    ids, basis = None, "bundle_row"
    for key in ("source_household_id", "src"):
        if key in hh:
            ids, basis = np.asarray(hh[key]), key
            break
    if ids is None:
        ids = np.arange(len(hh["w_all"]))
    if unit == "benefit_unit":
        ids = ids[np.asarray(bundle["benefit_unit"]["hh"], dtype=np.int64)]
    return ids, basis


#: Result keys blanked when a geography-restricted headline is withheld.
HEADLINE_KEYS = (
    "headline_pct",
    "all_pct",
    "child_pct",
    "working_age_pct",
    "pensioner_pct",
    "poor_thousands",
    "child_poor_thousands",
    "universe_thousands",
    "deep_50_pct",
    "near_200_pct",
    "fgt1_pct",
    "fgt2_pct",
    "disabled_household_pct",
    "in_work_pct",
)
UNIVERSE_WEIGHT_COLUMNS = {
    "all": "w_all",
    "children": "w_child",
    "working_age": "w_wa",
    "pensioners": "w_pen",
}


def suppress_breakdowns(
    result: dict,
    bundle: Mapping,
    spec,
    rule: DisclosureRule,
) -> dict:
    """Withhold cells that fail ``rule``, in place, from ``unit_results``.

    Checks every breakdown cell and, for a spec restricted to a nation or
    region, the headline itself. A withheld cell's values become None. When
    exactly one cell of a table is withheld, the next smallest is withheld
    too (``secondary``), so it cannot be recovered from the total. Each
    shown cell carries its tier and support band in place of the exact
    unit count; exact counts are not published.
    """
    unit = getattr(spec, "unit", "household")
    u = bundle[unit]
    units = result.get("unit_results") or {}
    poor = units.get("poor")
    universe = units.get("in_universe")
    sources, basis = _source_ids(bundle, unit)
    w_col = UNIVERSE_WEIGHT_COLUMNS.get(
        getattr(spec, "universe", "all"), "w_all"
    )
    record: dict = {"support_basis": basis, "tables": {}}
    if poor is None or universe is None or w_col not in u:
        weights = None
    else:
        poor = np.asarray(poor, dtype=bool)
        universe = np.asarray(universe, dtype=bool)
        weights = np.where(universe, np.asarray(u[w_col], float), 0.0)

    def check(mask):
        return rule(weights[mask], poor[mask].astype(float), sources[mask])

    # The engine classes people by the family type of their own benefit
    # unit in a household measure, so its cells are checked unit by unit.
    bu = bundle.get("benefit_unit")
    by_unit = None
    if weights is not None and unit == "household" and bu:
        owner = np.asarray(bu["hh"], dtype=np.int64)
        by_unit = {
            "table": bu,
            "universe": universe[owner],
            "weights": np.where(
                universe[owner], np.asarray(bu[w_col], float), 0.0
            ),
            "poor": poor[owner],
            "sources": sources[owner],
        }

    def check_units(mask):
        args = (
            by_unit["weights"][mask],
            by_unit["poor"][mask].astype(float),
            by_unit["sources"][mask],
        )
        if getattr(rule, "takes_shared", False):
            return rule(*args, shared=True)
        return rule(*args)

    if getattr(spec, "geography", "uk") != "uk":
        if weights is None:
            tier, reason, band = WITHHELD, "unchecked", None
        else:
            tier, reason, band = check(universe)
        record["headline"] = _public_cell(tier, reason, band)
        if tier == WITHHELD:
            for key in HEADLINE_KEYS:
                if key in result:
                    result[key] = None
    for table_key, (column, codes_key) in BREAKDOWNS.items():
        table = result.get(table_key)
        if not isinstance(table, Mapping) or not table:
            continue
        labels = list((bundle.get("codes") or {}).get(codes_key, ()))
        cells: Dict[str, dict] = {}
        sizes: Dict[str, int] = {}
        for key in table:
            if weights is None or column not in u or key not in labels:
                cells[key] = {"tier": WITHHELD, "reason": "unchecked"}
                sizes[key] = 0
                continue
            if table_key == "by_family_type" and by_unit is not None:
                member = (
                    np.asarray(bu[column]) == labels.index(key)
                ) & by_unit["universe"]
                tier, reason, band = check_units(member)
            else:
                member = (
                    np.asarray(u[column]) == labels.index(key)
                ) & universe
                tier, reason, band = check(member)
            cells[key] = {"tier": tier, "reason": reason, "band": band}
            sizes[key] = int(member.sum())
        withheld = [k for k, c in cells.items() if c["tier"] == WITHHELD]
        shown = [
            k
            for k, c in cells.items()
            if c["tier"] != WITHHELD and sizes[k] > 0
        ]
        if len(withheld) == 1 and shown:
            k2 = min(shown, key=lambda k: (sizes[k], k))
            cells[k2].update(tier=WITHHELD, reason="secondary")
        for key, cell in cells.items():
            value = table[key]
            if isinstance(value, Mapping):
                value = {k: v for k, v in value.items() if k != "n_units"}
            if cell["tier"] == WITHHELD:
                value = _blank(value)
            if isinstance(value, dict):
                value["tier"] = cell["tier"]
                value["support_band"] = (
                    cell.get("band") if cell["tier"] != WITHHELD else None
                )
            table[key] = value
        record["tables"][table_key] = {
            k: _public_cell(c["tier"], c.get("reason"), c.get("band"))
            for k, c in cells.items()
        }
    result["disclosure"] = record
    return result


#: The reasons a published table may show (policyengine.disclosure keeps
#: finer reasons private, since they tell a reader which cells are
#: secondary).
PUBLIC_REASONS = {APPROXIMATE: "thin_support", WITHHELD: "disclosure_control"}


def _public_cell(tier, reason, band) -> dict:
    """A cell's tier with only the public reason and, if shown, its band."""
    return {
        "tier": tier,
        "reason": PUBLIC_REASONS.get(tier),
        "band": None if tier == WITHHELD else band,
    }


def _blank(value):
    if isinstance(value, Mapping):
        return {k: None for k in value}
    return None


# --------------------------------------------------------------- summary


def _strip(result: Mapping) -> dict:
    return {k: v for k, v in result.items() if k != "unit_results"}


def _headline_rows(rows):
    """Sweep rows without unit results or breakdown tables, which the
    disclosure check does not cover."""
    if not isinstance(rows, list):
        return rows
    return [
        {
            k: v
            for k, v in row.items()
            if k != "unit_results" and k not in BREAKDOWNS
        }
        for row in rows
    ]


def _bundle_meta(bundle: Mapping) -> dict:
    keys = (
        "schema",
        "year",
        "fiscal_year_label",
        "dataset",
        "release",
        "build",
        "policyengine_uk_version",
        "synthetic",
        "calculated_only",
        "base_year",
    )
    return {k: bundle.get(k) for k in keys if k in bundle}


#: Index sweeps written to the summary: anchor -> preset key prefix (the
#: basis ``bhc``/``ahc`` completes the key).
SWEEP_PRESETS = {
    "fye2025": "hbai_absolute_",
    "fye2011": "hbai_absolute_fye2011_",
}
#: Gate lists longer than this are summarised by their length.
GATE_LIST_LIMIT = 12


def summarise_compatibility_gate(gate: Optional[Mapping]) -> Optional[dict]:
    """The step 0 compatibility gate record for display: scalars and short
    lists as they are, long lists as their length, and the aggregate checks
    as counts (no pound values; the build record already omits them)."""
    if not isinstance(gate, Mapping):
        return None
    out: Dict[str, object] = {}
    for key, value in gate.items():
        if key == "aggregates" and isinstance(value, Mapping):
            entries = [v for v in value.values() if isinstance(v, Mapping)]
            gaps = [
                abs(float(v["relative_gap"]))
                for v in entries
                if isinstance(v.get("relative_gap"), (int, float))
            ]
            out["aggregates_checked"] = len(entries)
            out["aggregates_within_tolerance"] = sum(
                1 for v in entries if v.get("within_tolerance") is True
            )
            out["aggregates_max_abs_relative_gap"] = (
                max(gaps) if gaps else None
            )
        elif isinstance(value, list):
            if len(value) > GATE_LIST_LIMIT:
                out[f"{key}_count"] = len(value)
            else:
                out[key] = list(value)
        elif isinstance(value, Mapping):
            scalar = all(
                v is None or isinstance(v, (str, int, float, bool))
                for v in value.values()
            )
            if scalar and len(value) <= GATE_LIST_LIMIT:
                out[key] = dict(value)
            else:
                out[f"{key}_count"] = len(value)
        else:
            out[key] = value
    return _jsonable(out)


def _try(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (KeyError, ValueError, NotImplementedError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def build_uk_summary(
    bundles: Mapping,
    *,
    ref: Optional[dict] = None,
    presets: Optional[Mapping] = None,
    evaluate: Optional[Callable] = None,
    sweep: Optional[Callable] = None,
    disclosure: Optional[DisclosureRule] = None,
    synthetic: Optional[bool] = None,
    generated_on: Optional[str] = None,
) -> dict:
    """Aggregate results for every bundle year (no unit rows).

    ``bundles`` maps year to unit bundle. ``evaluate`` and ``sweep`` default
    to the engine's ``evaluate_uk_measure`` and
    ``evaluate_uk_inflation_index_sweep``; ``disclosure`` defaults to
    :func:`policyengine_disclosure_rule`. When ``policyengine`` is missing,
    a synthetic summary records that the check did not run, and a real one
    raises.
    """
    if not bundles:
        raise ValueError("build_uk_summary needs at least one bundle.")
    by_year = {int(y): b for y, b in bundles.items()}
    flags = {bool(b.get("synthetic", False)) for b in by_year.values()}
    if len(flags) != 1:
        raise ValueError("Bundles mix synthetic and real data.")
    data_synthetic = flags.pop()
    if synthetic is None:
        synthetic = data_synthetic
    if not data_synthetic:
        without = [
            y for y, b in by_year.items() if _source_ids(b)[1] == "bundle_row"
        ]
        if without:
            raise ValueError(
                f"The real bundles for {sorted(without)} do not say which "
                "survey household each row was copied from, so disclosure "
                "control would count every copy as its own household. "
                "Rebuild them with scripts/uk/build_uk_bundles.py."
            )
    if synthetic != data_synthetic:
        raise ValueError(
            f"synthetic={synthetic} but the bundles have "
            f"synthetic={data_synthetic}."
        )
    ev = evaluate
    if ev is None:
        from .engine import evaluate_uk_measure as ev
    if sweep is None:
        try:
            from .engine import evaluate_uk_inflation_index_sweep as sweep
        except ImportError:
            sweep = None
    disclosure_note = None
    if disclosure is None:
        try:
            disclosure = policyengine_disclosure_rule()
        except ImportError as exc:
            if not synthetic:
                raise ImportError(
                    "A real-data summary needs policyengine.disclosure "
                    "(pip install 'policyengine[uk]')."
                ) from exc
            disclosure_note = (
                "Not checked: policyengine is not installed (synthetic data)."
            )
    table = _presets(presets, ref)
    kw = {"ref": ref, "bundles_by_year": by_year}
    years = sorted(by_year)
    out_presets: Dict[str, dict] = {}
    bridges, shapleys, waterfalls, marginals, sweeps = {}, {}, {}, {}, {}
    for year in years:
        bundle = by_year[year]
        res_year: Dict[str, dict] = {}
        for key in table:
            spec = table[key]
            try:
                res = ev(bundle, spec, return_units=True, **kw)
            except (KeyError, ValueError, NotImplementedError) as exc:
                res_year[key] = {"error": f"{type(exc).__name__}: {exc}"}
                continue
            if disclosure is not None:
                suppress_breakdowns(res, bundle, spec, disclosure)
            else:
                res["disclosure"] = {"note": disclosure_note}
            res_year[key] = _jsonable(_strip(res))
        out_presets[str(year)] = res_year
        dkw = {"presets": table, "evaluate": ev, **kw}
        bridges[str(year)] = _try(
            _dec.compute_bhc_to_ahc_bridge, bundle, **dkw
        )
        shapleys[str(year)] = _try(
            _dec.compute_shapley_hbai_to_smc, bundle, **dkw
        )
        waterfalls[str(year)] = _try(
            _dec.compute_tax_benefit_waterfall, bundle, **dkw
        )
        marginals[str(year)] = {
            hc: _try(
                _dec.compute_uk_marginal_element_effects,
                bundle,
                base=f"hbai_relative_{hc}",
                **dkw,
            )
            for hc in ("bhc", "ahc")
        }
        if sweep is not None:
            # {anchor: {basis: {year: rows}}}, the shape the browser reads.
            for anchor, prefix in SWEEP_PRESETS.items():
                for basis in ("bhc", "ahc"):
                    key = f"{prefix}{basis}"
                    if key not in table:
                        continue
                    rows = _headline_rows(
                        _try(sweep, bundle, preset=table[key], **kw)
                    )
                    sweeps.setdefault(anchor, {}).setdefault(basis, {})[
                        str(year)
                    ] = rows
    trends = {}
    for to_year in years[1:]:
        trends[f"{years[0]}_to_{to_year}"] = {
            hc: _try(
                _dec.compute_uk_trend_divergence,
                by_year[to_year],
                from_year=years[0],
                relative=f"hbai_relative_{hc}",
                absolute=f"hbai_absolute_{hc}",
                presets=table,
                evaluate=ev,
                **kw,
            )
            for hc in ("bhc", "ahc")
        }
    first = by_year[years[0]]
    return _jsonable(
        {
            "schema": SUMMARY_SCHEMA,
            "country": "uk",
            "synthetic": bool(synthetic),
            "generated_by": "scripts/uk/build_uk_artifacts.py",
            "generated_on": generated_on or datetime.date.today().isoformat(),
            "bundle_years": years,
            "fiscal_year_labels": {
                str(y): by_year[y].get("fiscal_year_label") for y in years
            },
            "bundles": {str(y): _bundle_meta(by_year[y]) for y in years},
            "versions": {
                "policyengine_uk": first.get("policyengine_uk_version"),
                "dataset": first.get("dataset"),
                "release": first.get("release"),
                "build": first.get("build"),
            },
            "bundle_audits": {str(y): by_year[y].get("audit") for y in years},
            "disclosure": {
                "rule": getattr(disclosure, "description", None)
                if disclosure is not None
                else None,
                "note": disclosure_note,
                "secondary": (
                    "When one cell of a breakdown is withheld, the next "
                    "smallest is withheld too."
                ),
            },
            "presets": out_presets,
            "bhc_to_ahc_bridges": bridges,
            "shapley_hbai_to_smc": shapleys,
            "tax_benefit_waterfalls": waterfalls,
            "marginal_element_effects": marginals,
            "trend_divergence": trends,
            "inflation_sweeps": sweeps,
        }
    )


# ------------------------------------------------------------ benchmarks

#: Benchmark group names and the result key each is compared with.
BENCHMARK_GROUPS = {
    "all": "all_pct",
    "all_people": "all_pct",
    "people": "all_pct",
    "individuals": "all_pct",
    "children": "child_pct",
    "child": "child_pct",
    "working_age": "working_age_pct",
    "working_age_adults": "working_age_pct",
    "pensioners": "pensioner_pct",
    "pensioner": "pensioner_pct",
}
#: methods.json keys of the tier-2 review thresholds (section 3.6).
REVIEW_THRESHOLD_KEYS = {
    "overall_pp": "benchmark_review_overall_pp",
    "group_pp": "benchmark_review_group_pp",
    "breakdown_pp": "benchmark_review_breakdown_pp",
    "median_share": "benchmark_review_median_share",
}
#: Preset universe -> the benchmark group its headline rate is.
UNIVERSE_GROUPS = {
    "children": "children",
    "working_age": "working_age",
    "pensioners": "pensioners",
}


#: Result tables searched for a published breakdown category, in order
#: (HBAI's regional table also lists the nations).
BREAKDOWN_TABLES = {
    "region": ("by_region", "by_country"),
    "country": ("by_country",),
    "tenure": ("by_tenure",),
    "family_type": ("by_family_type",),
    "work_status": ("by_work_status",),
}
#: Published categories that combine several bundle codes.
COMBINED_CODES = {"SOCIAL_RENTED": ("RENT_FROM_COUNCIL", "RENT_FROM_HA")}


def _breakdown_model(result: Mapping, breakdown: str, code) -> Optional[float]:
    """The model rate (percent) for one published breakdown category, or
    None when the result has no matching, reportable entry."""
    if not code:
        return None
    codes = COMBINED_CODES.get(str(code), (str(code),))
    for table_key in BREAKDOWN_TABLES.get(str(breakdown), ()):
        table = result.get(table_key)
        if not isinstance(table, Mapping):
            continue
        entries = [table.get(c) for c in codes]
        if not all(isinstance(e, Mapping) for e in entries):
            continue
        if len(entries) == 1:
            pct = entries[0].get("pct")
            return None if pct is None else float(pct)
        poor = [e.get("poor_thousands") for e in entries]
        universe = [e.get("universe_thousands") for e in entries]
        if None in poor or None in universe or not sum(universe):
            return None
        return float(sum(poor)) / float(sum(universe)) * 100
    return None


def _breakdown_tier(result: Mapping, breakdown: str, code) -> Optional[str]:
    """``"approximate"`` when a compared category rests on thin support."""
    codes = COMBINED_CODES.get(str(code), (str(code),))
    for table_key in BREAKDOWN_TABLES.get(str(breakdown), ()):
        table = result.get(table_key) or {}
        tiers = [(table.get(c) or {}).get("tier") for c in codes]
        if any(tiers):
            return APPROXIMATE if APPROXIMATE in tiers else REPORTED
    return None


#: Years in DWP's regional averages (HBAI Stat-Xplore user guide, 15.4).
REGIONAL_AVERAGE_YEARS = 3
REGIONAL_CONTEXT_LABEL = (
    "Not compared: DWP publishes a three-year average for regions and "
    "nations, and the model does not hold all three years"
)
#: Published year in which the absolute line is the relative line, so the two
#: published rates are equal by construction.
ABSOLUTE_TO_RELATIVE = {
    "hbai_absolute_bhc": "hbai_relative_bhc",
    "hbai_absolute_ahc": "hbai_relative_ahc",
}


def _record_year(record: Mapping) -> Optional[int]:
    for key in ("year", "pe_year", "policyengine_year"):
        if key in record:
            try:
                return int(record[key])
            except (TypeError, ValueError):
                return None
    period = str(record.get("period", ""))
    digits = "".join(ch if ch.isdigit() else " " for ch in period).split()
    if period.upper().startswith("FYE") and digits:
        # FYE 2025 is policyengine-uk period 2024.
        return int(digits[0]) - 1
    return None


def _benchmark_records(node) -> Iterable[Mapping]:
    if isinstance(node, Mapping):
        if "value" in node and ("measure" in node or "preset" in node):
            yield node
            return
        for value in node.values():
            yield from _benchmark_records(value)
    elif isinstance(node, list):
        for value in node:
            yield from _benchmark_records(value)


def _median_records(ref: Mapping) -> List[dict]:
    """Published HBAI medians as benchmark records for the relative
    presets (``median_week``)."""
    ml = ref.get("medians_and_lines") or {}
    medians = ml.get("published_median_week") or {}
    sources = ml.get("published_median_week_sources") or {}
    out = []
    for hc, by_year in medians.items():
        for year, value in by_year.items():
            src = (sources.get(hc) or {}).get(str(year)) or {}
            out.append(
                {
                    "preset": f"hbai_relative_{hc}",
                    "group": "median",
                    "year": int(year),
                    "value": value["value"]
                    if isinstance(value, Mapping)
                    else value,
                    "unit": "gbp_per_week",
                    "source_title": src.get("source_title"),
                    "source_url": src.get("source_url"),
                }
            )
    return out


def _thresholds(ref: Mapping, thresholds: Optional[Mapping]):
    if thresholds is not None:
        return dict(thresholds), "argument"
    methods = ref.get("methods") or {}
    out = {}
    for short, key in REVIEW_THRESHOLD_KEYS.items():
        if key in methods:
            entry = methods[key]
            out[short] = (
                entry["value"] if isinstance(entry, Mapping) else entry
            )
    return (out, "methods.json") if out else ({}, None)


def _universe_group(spec) -> Optional[str]:
    """The benchmark group a preset's headline rate describes, or None for
    an all-people preset."""
    return UNIVERSE_GROUPS.get(str(getattr(spec, "universe", "all")))


def build_uk_benchmark_comparison(
    summary: Mapping,
    *,
    ref: Optional[dict] = None,
    presets: Optional[Mapping] = None,
    explanations: Optional[Mapping[str, str]] = None,
    thresholds: Optional[Mapping[str, float]] = None,
) -> dict:
    """Tier-2 table: model value, published value and gap for each cell.

    Published records come from ``ref["benchmarks"]``: any record with a
    ``value``, a ``measure`` (or ``preset``) naming a preset, a ``group``
    and a year or FYE period. Median records (``group`` ``"median"``)
    compare with the preset's ``median_week`` as a relative gap. A cell is
    flagged when its gap exceeds the review thresholds in ``methods.json``
    (all-people rate, person-group rate, breakdown category, median
    share); flagged cells take their written explanation from
    ``explanations`` (keyed by cell id).

    Presets in :data:`~povcalc.uk.spec.UK_PRESET_PUBLISHED_COMPARISON`
    compute only the low-income leg of a statutory measure. Their own
    published records (the combined low income and material deprivation
    rate) become context cells (``comparable`` False, no model value, no
    gap, never flagged); the comparable cell pairs the preset with the
    published series of its ``low_income_series`` preset for the preset's
    own person group.
    """
    from .spec import UK_PRESET_PUBLISHED_COMPARISON

    ref_l = _reference(ref)
    try:
        table = _presets(presets, ref_l)
    except (KeyError, ValueError):
        # A reference without the preset shares: no statutory leg cells.
        table = {}
    explanations = dict(explanations or {})
    limits, limit_source = _thresholds(ref_l, thresholds)
    presets_by_year = summary.get("presets", {})
    # Low-income series preset -> statutory presets compared through it.
    legs: Dict[str, List[str]] = {}
    for key, entry in UK_PRESET_PUBLISHED_COMPARISON.items():
        series = entry.get("low_income_series")
        if series:
            legs.setdefault(series, []).append(key)
    cells = []
    records = list(_benchmark_records(ref_l.get("benchmarks") or {}))
    records += _median_records(ref_l)

    def finish(cell, gap, limit):
        cell["review_threshold"] = limit
        cell["flagged"] = (
            None if limit is None or gap is None else abs(gap) > limit
        )
        cell["explanation"] = explanations.get(cell["id"])
        cells.append(cell)

    for record in records:
        if record.get("geography") not in (None, "UK"):
            continue
        group = str(record.get("group", "all"))
        unit = record.get("unit")
        if group != "median" and unit not in (None, "percent"):
            continue
        measure = record.get("preset", record.get("measure"))
        year = _record_year(record)
        model_year = (presets_by_year.get(str(year)) if year else None) or {}
        published = record["value"]
        if isinstance(published, Mapping):
            published = published.get("value")
        if not isinstance(published, (int, float)):
            continue
        breakdown = record.get("breakdown")
        base = {
            "group": group,
            "year": year,
            "published": float(published),
            "unit": record.get("unit"),
            "source_title": record.get("source_title"),
            "source_url": record.get("source_url"),
            "table": record.get("table"),
        }
        context = UK_PRESET_PUBLISHED_COMPARISON.get(measure)
        if context is not None:
            # The published statutory measure needs material deprivation,
            # which the model does not hold: context only, never a gap.
            if breakdown or group == "median":
                continue
            if not isinstance(model_year.get(measure), Mapping):
                continue
            cells.append(
                {
                    "id": f"{measure}|{group}|{year}|published_measure",
                    "measure": measure,
                    **base,
                    "comparable": False,
                    "context_label": context["context_label"],
                    "model": None,
                    "gap_pp": None,
                    "review_threshold": None,
                    "flagged": None,
                    "explanation": None,
                }
            )
            continue
        if not breakdown and group != "median":
            # Statutory presets compared through this low-income series.
            for leg in legs.get(measure, ()):
                leg_result = model_year.get(leg)
                spec = table.get(leg)
                if not isinstance(leg_result, Mapping) or spec is None:
                    continue
                if _universe_group(spec) != group:
                    continue
                key = BENCHMARK_GROUPS.get(group)
                model = leg_result.get(key) if key else None
                gap = (
                    None if model is None else float(model) - float(published)
                )
                finish(
                    {
                        "id": f"{leg}|{group}|{year}|low_income_leg",
                        "measure": leg,
                        **base,
                        "comparable": True,
                        "comparator_preset": measure,
                        "note": UK_PRESET_PUBLISHED_COMPARISON[leg][
                            "comparable_note"
                        ],
                        "model": model,
                        "gap_pp": gap,
                    },
                    gap,
                    limits.get(
                        "overall_pp" if key == "all_pct" else "group_pp"
                    ),
                )
        result = model_year.get(measure)
        if not isinstance(result, Mapping):
            continue
        cell_id = f"{measure}|{group}|{year}"
        if breakdown:
            # A category of a published breakdown (tenure, region, family
            # type) compares with the same category of the model result,
            # never with the overall rate.
            if group not in ("all", "all_people", "people", "individuals"):
                continue
            category = record.get("code") or record.get("category")
            cell_id += f"|{breakdown}:{category}"
        cell = {"id": cell_id, "measure": measure, **base, "comparable": True}
        if group == "median":
            model = result.get("median_week")
            gap = (
                None if model is None else float(model) / float(published) - 1
            )
            cell.update(model=model, gap_share=gap)
            limit = limits.get("median_share")
        elif breakdown:
            code = record.get("code")
            if record.get("three_year_average"):
                window = [
                    (presets_by_year.get(str(y)) or {}).get(measure)
                    for y in range(year - REGIONAL_AVERAGE_YEARS + 1, year + 1)
                ]
                rates_ = [
                    _breakdown_model(r, breakdown, code)
                    if isinstance(r, Mapping)
                    else None
                    for r in window
                ]
                if None in rates_:
                    cells.append(
                        {
                            **cell,
                            "comparable": False,
                            "context_label": REGIONAL_CONTEXT_LABEL,
                            "breakdown": breakdown,
                            "category": record.get("category"),
                            "code": code,
                            "three_year_average": True,
                            "model": None,
                            "gap_pp": None,
                            "review_threshold": None,
                            "flagged": None,
                            "explanation": None,
                        }
                    )
                    continue
                # The average of the yearly rates, as DWP computes it.
                model = sum(rates_) / len(rates_)
            else:
                model = _breakdown_model(result, breakdown, code)
            if model is None:
                continue
            gap = model - float(published)
            cell.update(
                breakdown=breakdown,
                category=record.get("category"),
                code=record.get("code"),
                three_year_average=record.get("three_year_average"),
                model=model,
                model_support=_breakdown_tier(result, breakdown, code),
                gap_pp=gap,
            )
            limit = limits.get("breakdown_pp", limits.get("group_pp"))
        else:
            key = BENCHMARK_GROUPS.get(group)
            if key is None:
                continue
            model = result.get(key)
            gap = None if model is None else float(model) - float(published)
            cell.update(model=model, gap_pp=gap)
            twin = model_year.get(ABSOLUTE_TO_RELATIVE.get(measure, ""))
            anchor = (
                (ref_l.get("medians_and_lines") or {}).get("anchor_year") or {}
            ).get("fye2025")
            if isinstance(anchor, Mapping):
                anchor = anchor.get("value")
            if (
                gap is not None
                and year == anchor
                and isinstance(twin, Mapping)
                and twin.get(key) is not None
            ):
                # In the reference year the published absolute and relative
                # lines are one line, so this gap is the relative gap plus
                # the effect of the model median differing from DWP's.
                relative_gap = float(twin[key]) - float(published)
                cell.update(
                    relative_gap_pp=relative_gap,
                    median_level_effect_pp=gap - relative_gap,
                )
            limit = limits.get(
                "overall_pp" if key == "all_pct" else "group_pp"
            )
        finish(cell, gap, limit)
    flagged = [c for c in cells if c.get("flagged")]
    return {
        "synthetic": bool(summary.get("synthetic", False)),
        "review_thresholds": limits,
        "review_threshold_source": limit_source,
        "note": None
        if limit_source
        else "Review thresholds are not recorded in methods.json; cells "
        "are reported unflagged.",
        "n_cells": sum(1 for c in cells if c.get("comparable")),
        "n_context": sum(1 for c in cells if not c.get("comparable")),
        "n_flagged": len(flagged),
        "n_flagged_unexplained": sum(
            1 for c in flagged if not c.get("explanation")
        ),
        "cells": cells,
    }
