"""UK poverty specification grammar and named presets.

``UKPovertyMeasure`` mirrors the US :class:`povcalc.spec.PovertyMeasure`: it
has no measure-named fields, and every published UK low-income measure
(HBAI relative and absolute, the Child Poverty Act 2010 and Child Poverty
(Scotland) Act 2017 measures, SMC-style, MIS and destitution comparisons,
energy burden) is a point in one space of atomic choices:

1. Unit and universe (household or benefit unit; reporting group;
   geography)
2. Resources (each HBAI income component, each direct tax and deduction,
   housing and other costs)
3. Threshold (share of a median, a budget standard, or an expenditure
   share; anchor; median source and geography; smoothing; inflation index;
   equivalence scale)
4. Data provenance (PolicyEngine-modelled or FRS-reported benefits)

No policy or statistical value is written here. Median shares, budget
shares and the energy burden limit come from ``povcalc/uk/data/methods.json``
through :func:`povcalc.uk.reference.load_uk_reference`, or from a ``ref``
dictionary passed in (tests and the browser use the same keys).
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from functools import lru_cache
from typing import Any, Dict, Iterator, Optional

#: ``policyengine-uk`` periods with a unit bundle (period 2024 = FYE 2025).
UK_BUNDLE_YEARS = (2024, 2025, 2026)

UNITS = ("household", "benefit_unit")
UNIVERSES = ("all", "children", "working_age", "pensioners")
NATIONS = ("england", "scotland", "wales", "northern_ireland")
#: ITL1 regions, as the ``Region`` enum names in ``policyengine-uk``.
REGIONS = (
    "NORTH_EAST",
    "NORTH_WEST",
    "YORKSHIRE",
    "EAST_MIDLANDS",
    "WEST_MIDLANDS",
    "EAST_OF_ENGLAND",
    "LONDON",
    "SOUTH_EAST",
    "SOUTH_WEST",
    "WALES",
    "SCOTLAND",
    "NORTHERN_IRELAND",
)
GEOGRAPHIES = ("uk", *NATIONS, *REGIONS)
HOUSING_COSTS = ("none", "hbai", "hbai_plus_mortgage_capital")
THRESHOLD_STRUCTURES = ("median_share", "budget_standard", "expenditure_share")
ANCHORS = ("contemporary", "fye2025", "fye2011", "bundle_year")
MEDIAN_SOURCES = ("model", "published")
MEDIAN_GEOGRAPHIES = ("uk", "same_as_geography")
SMOOTHING_YEARS = (1, 3)
INFLATION_INDICES = ("hbai_deflator", "cpi", "cpih", "rpi", "hci", "awe")
EQUIVALENCE_SCALES = (
    "modified_oecd",
    "modified_oecd_bhc",
    "modified_oecd_ahc",
    "oecd_original",
    "square_root",
    "per_capita",
    "none",
    "smc",
)
MODIFIED_OECD_SCALES = (
    "modified_oecd",
    "modified_oecd_bhc",
    "modified_oecd_ahc",
)
BUDGET_STANDARDS = ("mis", "destitution")
BENEFIT_SOURCES = ("policyengine", "reported")

#: The allowed values of each string field, checked in ``__post_init__``.
CHOICES: Dict[str, tuple] = {
    "unit": UNITS,
    "universe": UNIVERSES,
    "geography": GEOGRAPHIES,
    "housing_costs": HOUSING_COSTS,
    "threshold_structure": THRESHOLD_STRUCTURES,
    "anchor": ANCHORS,
    "median_source": MEDIAN_SOURCES,
    "median_geography": MEDIAN_GEOGRAPHIES,
    "inflation_index": INFLATION_INDICES,
    "equivalence_scale": EQUIVALENCE_SCALES,
    "budget_standard": BUDGET_STANDARDS,
    "benefit_source": BENEFIT_SOURCES,
}

#: Income-component flags (axes 2a to 2c). All True in HBAI.
INCOME_FLAGS = (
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
    "include_council_tax_support",
    "include_inkind_benefits",
    "deduct_income_tax",
    "deduct_national_insurance",
    "deduct_council_tax",
    "deduct_pension_contributions",
    "deduct_student_loan_repayments",
    "deduct_maintenance_paid",
)
#: State support flags (axis 2b), switched off by ``pre_tax_benefit``.
STATE_SUPPORT_FLAGS = tuple(
    flag
    for flag in INCOME_FLAGS
    if flag.startswith("include_")
    and flag
    not in (
        "include_employment_income",
        "include_self_employment_income",
        "include_investment_income",
        "include_private_pension_income",
        "include_private_transfers",
    )
)
DEDUCTION_FLAGS = tuple(f for f in INCOME_FLAGS if f.startswith("deduct_"))

#: ``methods.json`` keys the presets read. Each value carries its source
#: there; the grammar holds none of them.
PRESET_METHOD_KEYS = {
    "headline": "headline_median_share",
    "share_40": "deep_median_share_40",
    "share_50": "deep_median_share_50",
    "share_70": "broad_median_share_70",
    "smc_share": "smc_median_share",
    "smc_smoothing": "smc_smoothing_years",
    "mis_75": "mis_below_75_budget_share",
    "energy_burden": "energy_burden_share",
}

#: Presets evaluated against another preset's line (Appendix A).
UK_PRESET_FIXED_LINE_FROM = {"pre_tax_benefit": "hbai_relative_bhc"}

#: Presets whose line comes from their own spec with some fields changed.
#: LILEE sets its line on income after housing costs but before energy: the
#: income threshold is a share of the median of that income plus the
#: household's own required fuel cost (DESNZ, Fuel poverty methodology
#: handbook 2026, section 6.1, steps 1 to 6). Taking energy off income and
#: comparing with the pre-energy line is the same test.
UK_PRESET_LINE_OVERRIDES = {
    "lilee_low_income_leg": {"deduct_energy_costs": False},
}

#: Fields that choose who is reported on, not where the line sits.
#: ``geography`` is one of them only while the median is UK-wide.
REPORTING_FIELDS = ("universe", "geography")

#: Presets whose result is an approximation for a reason the fields alone
#: do not show, with the notice the result carries. The engine applies a
#: notice only to a spec whose fields equal the preset's (see
#: :meth:`UKPovertyMeasure.matching_preset`).
UK_PRESET_APPROXIMATIONS = {
    "cpa2010_combined_low_income": (
        "Low-income leg only. The statutory measure also requires material "
        "deprivation, which the data do not hold."
    ),
    "scotland2017_combined_low_income": (
        "Low-income leg only. The statutory measure also requires material "
        "deprivation, which the data do not hold."
    ),
    "destitution_income": (
        "Income criterion of destitution only. JRF's definition also counts "
        "lacking essentials, which no household survey reproduces."
    ),
    "smc_style": (
        "The Social Metrics Commission also counts people in overcrowded "
        "homes and people sleeping rough differently, and treats unrelated "
        "people in one household as separate sharing units. This version "
        "does none of these: everyone in a household shares."
    ),
    "lilee_low_income_leg": (
        "Low-income leg only: LILEE also requires an energy efficiency "
        "rating of band D or below. LILEE covers England; this line uses a "
        "UK median. LILEE deducts required fuel costs, equivalised with "
        "their own factors, where this deducts imputed spending on the "
        "income scale. LILEE's housing costs are rent and mortgage payments "
        "only, where this also deducts water, insurance and service charges."
    ),
}


#: Text shown beside a published statistic that is defined differently from
#: the preset it is filed under, in place of any gap.
NOT_COMPARABLE_MATERIAL_DEPRIVATION = (
    "Not comparable: Microcosm UK has no material deprivation items"
)

#: Presets whose own published statistic is not what povcalc computes. The
#: published combined low income and material deprivation rate is context
#: only (never a gap, never a target gap). ``low_income_series`` names the
#: preset whose published series is the comparable low-income leg (the
#: same spec apart from ``universe``; tests/uk/test_uk_spec.py checks it),
#: or None when no such series is pinned.
UK_PRESET_PUBLISHED_COMPARISON = {
    "cpa2010_combined_low_income": {
        "low_income_series": "hbai_relative_bhc_70",
        "context_label": NOT_COMPARABLE_MATERIAL_DEPRIVATION,
        "comparable_note": (
            "Compared with the published low-income series at 70% of "
            "median before housing costs (the measure's low-income leg)."
        ),
    },
    "scotland2017_combined_low_income": {
        "low_income_series": None,
        "context_label": NOT_COMPARABLE_MATERIAL_DEPRIVATION,
        "comparable_note": None,
    },
}


def _shown(value: object) -> str:
    """``repr(value)`` cut to 40 characters."""
    try:
        text = repr(value)
    except ValueError:
        return f"an int of {value.bit_length()} bits"
    return text if len(text) <= 40 else f"{text[:37]}..."


def _validate_threshold_multiplier(value: object) -> float:
    """Return ``value`` as a float, or raise if it is not a number >= 0.

    Same rule and wording as the US grammar, re-implemented so the UK
    package imports nothing from the US modules.
    """
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(
            f"threshold_multiplier must be a number; got {_shown(value)}."
        )
    try:
        multiplier = float(value)
    except OverflowError:
        multiplier = math.inf
    if not math.isfinite(multiplier) or value < 0:
        raise ValueError(
            "threshold_multiplier must be finite and nonnegative; "
            f"got {_shown(value)}."
        )
    return multiplier


def _validate_positive(name: str, value: object, upper=None) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a number; got {_shown(value)}.")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(
            f"{name} must be finite and positive; got {_shown(value)}."
        )
    if upper is not None and number > upper:
        raise ValueError(f"{name} must be at most {upper}; got {number}.")
    return number


def method_value(methods: Mapping, key: str) -> Any:
    """Return ``methods[key]``, unwrapping a ``{"value": ...}`` record."""
    if key not in methods:
        raise KeyError(
            f"methods has no {key!r} entry; povcalc/uk/data/methods.json "
            "(piece 2) must record it with a source."
        )
    entry = methods[key]
    if isinstance(entry, Mapping):
        return entry["value"]
    return entry


@lru_cache(maxsize=1)
def _packaged_methods() -> Optional[dict]:
    """The packaged ``methods`` table, or None if it is not installed."""
    try:
        from .reference import load_uk_reference
    except ImportError:
        return None
    try:
        return load_uk_reference()["methods"]
    except (OSError, KeyError, ValueError):
        return None


def _packaged_method(key: str) -> Optional[float]:
    methods = _packaged_methods()
    if methods is None or key not in methods:
        return None
    return method_value(methods, key)


def _default_median_share() -> Optional[float]:
    return _packaged_method(PRESET_METHOD_KEYS["headline"])


def _default_expenditure_share_limit() -> Optional[float]:
    return _packaged_method(PRESET_METHOD_KEYS["energy_burden"])


@dataclass(frozen=True)
class UKPovertyMeasure:
    """Declarative, measure-agnostic specification for a UK poverty measure.

    ``median_share`` and ``expenditure_share_limit`` default to the headline
    share and the energy burden limit in ``methods.json``. When that file
    is not installed they default to None, which the engine reads as "the
    value in the ``ref`` passed to it".
    """

    name: str
    label: str
    # Axis 1: unit and universe
    unit: str = "household"
    universe: str = "all"
    geography: str = "uk"
    # Axis 2a: market and private income (all True in HBAI)
    include_employment_income: bool = True
    include_self_employment_income: bool = True
    include_investment_income: bool = True
    include_private_pension_income: bool = True
    include_private_transfers: bool = True
    # Axis 2b: state support (all True in HBAI)
    include_state_pension: bool = True
    include_universal_credit: bool = True
    include_legacy_means_tested: bool = True
    include_pension_credit: bool = True
    include_child_benefit: bool = True
    include_scottish_child_payment: bool = True
    include_disability_benefits: bool = True
    include_carer_benefits: bool = True
    include_contributory_benefits: bool = True
    include_other_benefits: bool = True
    include_council_tax_support: bool = True
    include_inkind_benefits: bool = True
    # Axis 2c: direct taxes and other HBAI deductions (all True in HBAI)
    deduct_income_tax: bool = True
    deduct_national_insurance: bool = True
    deduct_council_tax: bool = True
    deduct_pension_contributions: bool = True
    deduct_student_loan_repayments: bool = True
    deduct_maintenance_paid: bool = True
    reset_negative_bhc_to_zero: bool = True
    # Axis 2d: costs
    housing_costs: str = "none"
    deduct_childcare: bool = False
    deduct_energy_costs: bool = False
    add_liquid_assets: bool = False
    # Axis 3: threshold
    threshold_structure: str = "median_share"
    median_share: Optional[float] = field(
        default_factory=_default_median_share
    )
    anchor: str = "contemporary"
    anchor_year: Optional[int] = None
    median_source: str = "model"
    median_geography: str = "uk"
    median_smoothing_years: int = 1
    inflation_index: str = "hbai_deflator"
    equivalence_scale: str = "modified_oecd"
    budget_standard: str = "mis"
    budget_share: float = 1.0
    expenditure_share_limit: Optional[float] = field(
        default_factory=_default_expenditure_share_limit
    )
    threshold_multiplier: float = 1.0
    # Axis 4: data provenance
    benefit_source: str = "policyengine"

    def __post_init__(self) -> None:
        multiplier = _validate_threshold_multiplier(self.threshold_multiplier)
        if type(self.threshold_multiplier) not in (int, float):
            object.__setattr__(self, "threshold_multiplier", multiplier)
        for name, allowed in CHOICES.items():
            value = getattr(self, name)
            if value not in allowed:
                raise ValueError(
                    f"{name}={_shown(value)} is not one of {list(allowed)}."
                )
        for name in (*INCOME_FLAGS, "reset_negative_bhc_to_zero"):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{name} must be True or False.")
        for name in ("deduct_childcare", "deduct_energy_costs"):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{name} must be True or False.")
        if not isinstance(self.add_liquid_assets, bool):
            raise ValueError("add_liquid_assets must be True or False.")
        if self.median_share is not None:
            share = _validate_positive("median_share", self.median_share, 2)
            object.__setattr__(self, "median_share", share)
        budget = _validate_positive("budget_share", self.budget_share)
        object.__setattr__(self, "budget_share", budget)
        if self.expenditure_share_limit is not None:
            limit = _validate_positive(
                "expenditure_share_limit", self.expenditure_share_limit, 1
            )
            object.__setattr__(self, "expenditure_share_limit", limit)
        smoothing = self.median_smoothing_years
        if isinstance(smoothing, bool) or smoothing not in SMOOTHING_YEARS:
            raise ValueError(
                f"median_smoothing_years must be one of {SMOOTHING_YEARS}; "
                f"got {_shown(smoothing)}."
            )
        # A JSON 3.0 is stored as 3, so year arithmetic stays integral.
        smoothing = int(smoothing)
        object.__setattr__(self, "median_smoothing_years", smoothing)
        if self.anchor == "bundle_year":
            if (
                isinstance(self.anchor_year, bool)
                or self.anchor_year not in UK_BUNDLE_YEARS
            ):
                raise ValueError(
                    "anchor='bundle_year' requires anchor_year among the "
                    f"bundle years {list(UK_BUNDLE_YEARS)}; got "
                    f"{_shown(self.anchor_year)}."
                )
        elif self.anchor_year is not None:
            raise ValueError(
                "anchor_year applies only to anchor='bundle_year'; got "
                f"anchor={self.anchor!r}."
            )
        if smoothing != 1 and not (
            self.anchor == "contemporary" and self.median_source == "model"
        ):
            raise ValueError(
                "median_smoothing_years applies only to a contemporary "
                "model median (anchor='contemporary', median_source='model')."
            )
        if self.median_source == "published":
            problems = self.published_median_problems
            if problems:
                raise ValueError(
                    "median_source='published' needs an HBAI-comparable "
                    "income definition, so the published median describes "
                    "the income compared with it: " + "; ".join(problems)
                )

    # ------------------------------------------------------------------
    @property
    def published_median_problems(self) -> list[str]:
        """Reasons the published HBAI median does not fit this spec."""
        problems = []
        defaults = {f.name: f.default for f in fields(self)}
        for name in (
            *INCOME_FLAGS,
            "reset_negative_bhc_to_zero",
            "deduct_childcare",
            "deduct_energy_costs",
            "add_liquid_assets",
        ):
            if getattr(self, name) != defaults[name]:
                problems.append(f"{name} differs from HBAI")
        if self.unit != "household":
            problems.append("unit must be 'household'")
        if self.housing_costs not in ("none", "hbai"):
            problems.append("housing_costs must be 'none' or 'hbai'")
        if self.equivalence_scale not in MODIFIED_OECD_SCALES:
            problems.append("equivalence_scale must be modified OECD")
        elif self.equivalence_scale != "modified_oecd":
            forced = self.equivalence_scale.removeprefix("modified_oecd_")
            if forced != self.housing_variant:
                problems.append(
                    "the modified OECD variant must match housing_costs"
                )
        if self.median_geography != "uk":
            problems.append("median_geography must be 'uk'")
        return problems

    @property
    def housing_variant(self) -> str:
        """``"bhc"`` before housing costs, ``"ahc"`` after (any kind)."""
        return "bhc" if self.housing_costs == "none" else "ahc"

    @property
    def scale_variant(self) -> str:
        """Which BHC/AHC companion of a scale the engine reads."""
        if self.equivalence_scale == "modified_oecd_bhc":
            return "bhc"
        if self.equivalence_scale == "modified_oecd_ahc":
            return "ahc"
        return self.housing_variant

    @property
    def base_preset(self) -> str:
        """The preset name this spec came from (``_custom`` removed)."""
        return self.name.removesuffix("_custom")

    @property
    def uses_hbai_income(self) -> bool:
        """True when every axis 2a to 2c flag is at its HBAI value."""
        return all(getattr(self, flag) for flag in INCOME_FLAGS)

    @property
    def approximation_notices(self) -> list[str]:
        """Why a result under this spec is an approximation (empty if not)."""
        notes = []
        if self.equivalence_scale == "smc":
            notes.append("SMC-style equivalence scale (approximation).")
        if self.add_liquid_assets:
            notes.append("Liquid assets count as resources (approximation).")
        if self.housing_costs == "hbai_plus_mortgage_capital":
            notes.append(
                "Housing costs include mortgage capital repayment "
                "(approximation)."
            )
        if self.threshold_structure == "budget_standard":
            notes.append(
                f"{self.budget_standard.upper()} budget-standard comparison "
                "on modelled incomes and household types (approximation)."
            )
        if self.threshold_structure == "expenditure_share":
            notes.append(
                "Energy burden from imputed actual energy spending, not "
                "required fuel costs (approximation)."
            )
        if self.deduct_energy_costs:
            notes.append(
                "Income after imputed actual energy spending (LILEE "
                "low-income leg approximation)."
            )
        return notes

    @property
    def is_approximation(self) -> bool:
        """True if the fields alone make this an approximation.

        Preset-level approximations (:data:`UK_PRESET_APPROXIMATIONS`)
        need the preset table; the engine adds them through
        :meth:`matching_preset`.
        """
        return bool(self.approximation_notices)

    def matching_preset(self, presets: Mapping) -> Optional[str]:
        """The preset this spec equals in every field but name and label.

        Behaviour attached to a preset (a fixed line, a preset-level
        approximation notice) follows its fields, not its name, so a spec
        derived from a preset with ``dataclasses.replace`` and changed in
        any field no longer carries it.
        """
        key = self.base_preset
        preset = presets.get(key)
        if preset is None:
            return None
        same = replace(self, name=preset.name, label=preset.label) == preset
        return key if same else None

    def line_spec(self, presets: Mapping) -> Optional["UKPovertyMeasure"]:
        """The spec whose own line this spec is held at, or None.

        A preset held at another line keeps it when only the reporting
        group or, with a UK median, the reporting geography changes: those
        choose who is counted, not where the line sits. Changing any other
        field lets the line float.
        """
        key = self.base_preset
        preset = presets.get(key)
        source = UK_PRESET_FIXED_LINE_FROM.get(key)
        overrides = UK_PRESET_LINE_OVERRIDES.get(key)
        if preset is None or (source is None and overrides is None):
            return None
        reporting = {"universe": preset.universe}
        if self.median_geography == "uk":
            reporting["geography"] = preset.geography
        same = replace(self, name=preset.name, label=preset.label, **reporting)
        if same != preset:
            return None
        if source is not None:
            return presets[source]
        return replace(
            preset,
            name=f"{key}_line",
            label=f"Line of {preset.label}",
            **overrides,
        )

    @classmethod
    def from_preset(
        cls,
        preset: str = "hbai_relative_bhc",
        *,
        name: Optional[str] = None,
        label: Optional[str] = None,
        ref: Optional[Mapping] = None,
        **overrides,
    ) -> "UKPovertyMeasure":
        """Start from a named preset in :data:`UK_PRESETS` and override.

        With ``ref`` the presets are built from ``ref["methods"]`` instead
        of the packaged ``methods.json``.
        """
        presets = (
            UK_PRESETS if ref is None else build_uk_presets(ref["methods"])
        )
        if preset not in presets:
            raise ValueError(
                f"Unknown preset {preset!r}; choose from {sorted(presets)}"
            )
        spec = presets[preset]
        kw = dict(overrides)
        if name is not None:
            kw["name"] = name
        elif overrides:
            kw["name"] = f"{preset}_custom"
        if label is not None:
            kw["label"] = label
        elif overrides:
            kw["label"] = f"Custom ({spec.label})"
        return replace(spec, **kw)


# ----------------------------------------------------------------------
# Presets (Appendix A of the design)
# ----------------------------------------------------------------------

_AHC = {"housing_costs": "hbai"}


def _preset_overrides(methods: Mapping) -> Dict[str, tuple[str, dict]]:
    """Return ``{key: (label, overrides)}`` with shares read from methods."""

    def m(key: str):
        return method_value(methods, PRESET_METHOD_KEYS[key])

    headline = m("headline")
    shares = {"40": m("share_40"), "50": m("share_50"), "70": m("share_70")}
    energy = m("energy_burden")
    base = {"median_share": headline, "expenditure_share_limit": energy}
    table: Dict[str, tuple[str, dict]] = {
        "hbai_relative_bhc": (
            "HBAI relative low income, before housing costs",
            {},
        ),
        "hbai_relative_ahc": (
            "HBAI relative low income, after housing costs",
            dict(_AHC),
        ),
        "hbai_absolute_bhc": (
            "HBAI absolute low income (FYE 2025 reference), before housing "
            "costs",
            {"anchor": "fye2025"},
        ),
        "hbai_absolute_ahc": (
            "HBAI absolute low income (FYE 2025 reference), after housing "
            "costs",
            {"anchor": "fye2025", **_AHC},
        ),
        "hbai_absolute_fye2011_bhc": (
            "Absolute low income (FYE 2011 reference), before housing costs",
            {"anchor": "fye2011"},
        ),
        "hbai_absolute_fye2011_ahc": (
            "Absolute low income (FYE 2011 reference), after housing costs",
            {"anchor": "fye2011", **_AHC},
        ),
    }
    for suffix, share in shares.items():
        table[f"hbai_relative_bhc_{suffix}"] = (
            f"Relative low income at {share:.0%} of median, before housing "
            "costs",
            {"median_share": share},
        )
        table[f"hbai_relative_ahc_{suffix}"] = (
            f"Relative low income at {share:.0%} of median, after housing "
            "costs",
            {"median_share": share, **_AHC},
        )
    children = {"universe": "children"}
    scotland = {"universe": "children", "geography": "scotland", **_AHC}
    table.update(
        {
            "cpa2010_relative": (
                "Child Poverty Act 2010: relative low income (children)",
                dict(children),
            ),
            "cpa2010_absolute": (
                "Child Poverty Act 2010: absolute low income, FYE 2011 "
                "anchor (children)",
                {**children, "anchor": "fye2011"},
            ),
            "cpa2010_combined_low_income": (
                "Child Poverty Act 2010: combined low income and material "
                "deprivation, low-income leg only (children)",
                {**children, "median_share": shares["70"]},
            ),
            "scotland2017_relative": (
                "Child Poverty (Scotland) Act 2017: relative poverty "
                "(children, Scotland)",
                dict(scotland),
            ),
            "scotland2017_absolute": (
                "Child Poverty (Scotland) Act 2017: absolute poverty, FYE "
                "2011 anchor (children, Scotland)",
                {**scotland, "anchor": "fye2011"},
            ),
            "scotland2017_combined_low_income": (
                "Child Poverty (Scotland) Act 2017: combined low income and "
                "material deprivation, low-income leg only (children, "
                "Scotland)",
                {**scotland, "median_share": shares["70"]},
            ),
            "smc_style": (
                "Social Metrics Commission-style measure (approximation)",
                {
                    "housing_costs": "hbai_plus_mortgage_capital",
                    "deduct_childcare": True,
                    "include_disability_benefits": False,
                    "add_liquid_assets": True,
                    "equivalence_scale": "smc",
                    "median_share": m("smc_share"),
                    "median_smoothing_years": m("smc_smoothing"),
                },
            ),
            "mis_below": (
                "Below the Minimum Income Standard (approximation)",
                {
                    "threshold_structure": "budget_standard",
                    "budget_standard": "mis",
                    "deduct_childcare": True,
                    "equivalence_scale": "none",
                    **_AHC,
                },
            ),
            "mis_below_75": (
                f"Below {m('mis_75'):.0%} of the Minimum Income Standard "
                "(approximation)",
                {
                    "threshold_structure": "budget_standard",
                    "budget_standard": "mis",
                    "budget_share": m("mis_75"),
                    "deduct_childcare": True,
                    "equivalence_scale": "none",
                    **_AHC,
                },
            ),
            "destitution_income": (
                "Income below the destitution threshold, income criterion "
                "only (approximation)",
                {
                    "threshold_structure": "budget_standard",
                    "budget_standard": "destitution",
                    "equivalence_scale": "none",
                    **_AHC,
                },
            ),
            "energy_burden_10pct": (
                "Energy cost burden above the expenditure-share limit "
                "(approximation)",
                {"threshold_structure": "expenditure_share"},
            ),
            "lilee_low_income_leg": (
                "LILEE low-income leg: income after housing and energy costs "
                "below the line (approximation)",
                {
                    "housing_costs": "hbai_plus_mortgage_capital",
                    "include_disability_benefits": False,
                    "deduct_energy_costs": True,
                },
            ),
            "pre_tax_benefit": (
                "Market-income poverty: no state support or direct taxes, "
                "at the HBAI relative BHC line",
                {
                    **{flag: False for flag in STATE_SUPPORT_FLAGS},
                    **{flag: False for flag in DEDUCTION_FLAGS},
                },
            ),
        }
    )
    return {
        key: (label, {**base, **overrides})
        for key, (label, overrides) in table.items()
    }


def build_uk_presets(methods: Mapping) -> Dict[str, UKPovertyMeasure]:
    """Build every UK preset from a ``methods`` table (see A2.3)."""
    return {
        key: UKPovertyMeasure(name=key, label=label, **overrides)
        for key, (label, overrides) in _preset_overrides(methods).items()
    }


class _LazyPresets(Mapping):
    """``UK_PRESETS`` built on first use from the packaged methods table,
    so the package imports before ``methods.json`` exists."""

    def __init__(self) -> None:
        self._presets: Optional[Dict[str, UKPovertyMeasure]] = None

    def _load(self) -> Dict[str, UKPovertyMeasure]:
        if self._presets is None:
            methods = _packaged_methods()
            if methods is None:
                raise RuntimeError(
                    "UK_PRESETS needs povcalc/uk/data/methods.json through "
                    "povcalc.uk.reference.load_uk_reference(); use "
                    "build_uk_presets(ref['methods']) to supply one."
                )
            self._presets = build_uk_presets(methods)
        return self._presets

    def __getitem__(self, key: str) -> UKPovertyMeasure:
        return self._load()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._load())

    def __len__(self) -> int:
        return len(self._load())

    def __repr__(self) -> str:
        return (
            "UK_PRESETS(lazy)"
            if self._presets is None
            else repr(self._presets)
        )


#: Named presets, built from ``methods.json`` on first access.
UK_PRESETS: Mapping[str, UKPovertyMeasure] = _LazyPresets()

#: Preset keys, available without ``methods.json``.
UK_PRESET_KEYS = tuple(
    _preset_overrides({key: 1 for key in PRESET_METHOD_KEYS.values()}).keys()
)
