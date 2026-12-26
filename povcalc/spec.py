"""Measure-agnostic poverty specification grammar and named presets.

Every replicated US poverty measure (OPM, OPM+, SPM, Consistent 2026-Methodology
SPM, Anchored SPM, Census NGA, No-MOOP, HHS FPL, HIPM, and arbitrary custom
hybrids) is represented as a point in one orthogonal specification space with
zero measure-named fields:

1. Atomic sharing-unit & universe rules (related subfamilies, cohabiting
   partners, foster children, unrelated children <15, whole households)
2. Resources (cash programs, in-kind transfers, taxes, refundable credits,
   nondiscretionary expenses, health-insurance benefits) plus explicit tax
   model and transfer source provenance (Census Tax Model, NBER TAXSIM,
   PolicyEngine US; CPS ASEC reported receipt, reported dollars only, or
   PolicyEngine US)
3. Modular thresholds (Orshansky 48-cell matrix, BLS CE FCSUti component
   basket with a configurable share of median spending and other-needs
   multiplier, or HHS linear guideline; health-insurance
   need, geographic adjustment, housing tenure split, equivalence scale,
   anchoring + 23 BLS/BEA inflation indices plus BLS's posted FCSUti price
   index and an approximate FCSUti composite, and threshold multiplier)
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from typing import Dict, Optional

from .reference import (
    CE_CHOICE_FIELDS,
    CE_OTHER_NEEDS_MULTIPLIER,
    CE_REFERENCE_SHARE,
    REFERENCE_YEARS,
    ce_choice_options,
    load_pe_parameters,
)

# BLS's choices: five years of CE interviews ending in the first quarter of
# the threshold year, the FCSUti price index (in spm-calculator's
# replication, its composite of CPI-U components), consumer units with
# children, the 47th to 53rd percentiles and one band shared by the three
# tenure groups.
CE_CHOICE_DEFAULT_KEY = "5|1|fcsuti|with_children|47_53|pooled_band"

# Presets store a single multiplier. Use the latest supported guideline year.
_SNAP_GROSS_LIMIT = load_pe_parameters()["values"][
    "gov.usda.snap.income.limit.gross"
][str(REFERENCE_YEARS[-1])]


def _shown(value: object) -> str:
    """``repr(value)`` cut to 40 characters; an int too long to print
    is described by its size."""
    try:
        text = repr(value)
    except ValueError:
        return f"an int of {value.bit_length()} bits"
    return text if len(text) <= 40 else f"{text[:37]}..."


def _validate_threshold_multiplier(value: object) -> float:
    """Return ``value`` as a float, or raise if it is not a number >= 0.

    A negative or nonfinite multiplier gives negative or meaningless
    thresholds, so every engine and exporter refuses one (#28).
    """
    # bool is an int subclass, and a string would reach the exports as text.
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


@dataclass(frozen=True)
class PovertyMeasure:
    """Declarative, measure-agnostic specification for any poverty measure."""

    name: str
    label: str
    # Axis 1: Atomic sharing-unit & universe rules
    pool_related_subfamilies: bool = True
    pool_cohabiting_partners: bool = False
    pool_foster_children: bool = False
    pool_unrelated_children_under_15: bool = False
    pool_household: bool = False
    exclude_unrelated_children_under_15: bool = True
    # Axis 2a: Cash income sources (all True in standard money income)
    include_social_security: bool = True
    include_ssi: bool = True
    include_tanf: bool = True
    include_unemployment_insurance: bool = True
    include_workers_comp: bool = True
    include_child_support_received: bool = True
    # Axis 2b: In-kind transfers
    include_snap: bool = False
    include_housing_subsidies: bool = False
    include_school_lunch: bool = False
    include_liheap: bool = False
    include_wic: bool = False
    include_broadband_subsidies: bool = False
    # Axis 2c: Taxes & refundable credits (work on ANY sharing unit!)
    include_federal_income_tax: bool = False
    include_eitc: bool = False
    include_refundable_ctc: bool = False
    include_other_refundable_credits: bool = False  # 2020-21 EIP + 2021 CDCC
    include_state_income_tax: bool = False
    include_payroll_tax: bool = False
    # Axis 2d: Nondiscretionary expenses
    deduct_work_and_childcare: bool = False
    cap_work_and_childcare: bool = True
    deduct_medical_oop: bool = False
    deduct_child_support_paid: bool = False
    # Axis 2e: Health-insurance resource flow (HIPM)
    include_health_insurance_benefit: bool = False
    # Axis 2f: Tax model & transfer data source
    tax_model: str = "census_tax_model"
    # "census_tax_model" | "taxsim" | "policyengine"
    transfer_source: str = "reported_receipt"
    # "reported_receipt" (CPS ASEC reported receipt + Census valuation of yes/no in-kind)
    # | "reported_dollars_only" (cash + HFDVAL SNAP + HENGVAL LIHEAP; $0 for yes/no in-kind)
    # | "policyengine" (PolicyEngine US microsimulation overlay)
    # Axis 3: Modular threshold construction
    threshold_structure: str = "orshansky_food_multiplier"
    # "orshansky_food_multiplier" | "component_basket" | "administrative_guideline"
    # Retain the original constructor slots for previously exported scripts.
    ce_include_clothing: bool = dataclass_field(default=True, repr=False)
    ce_include_telephone: bool = dataclass_field(default=True, repr=False)
    # The published variants subtract components from the original band
    # means without reranking consumer units.
    ce_include_internet: bool = True
    ce_include_inkind: bool = True
    # BLS uses 82%. Other shares test the 1995 NAS Panel's 78%–83% range.
    ce_reference_share: float = CE_REFERENCE_SHARE
    # At BLS's share with the rest of the SPM's method, use the thresholds
    # Census published with BLS's correction (2019 to 2024) or its original
    # ones (2018 and 2025). Otherwise use BLS's corrected tables, or for 2018
    # components reconstructed to approximate the earlier thresholds.
    harmonize_ce_methodology: bool = False
    other_needs_multiplier: float = CE_OTHER_NEEDS_MULTIPLIER
    # Multiplier for non-basket necessities (1.20 = 20% allowance; 1.15-1.25 NAS range)
    include_health_insurance_need: bool = False
    geographic_adjustment: str = "none"
    # "none" | "acs_rent_index" | "alaska_hawaii"
    housing_tenure_split: bool = False
    equivalence_scale: str = "orshansky_48cell"
    # "orshansky_48cell" | "three_parameter" | "nas_two_parameter"
    # | "linear_per_person" | "hhs_guideline" (administrative guidelines)
    # Citro and Michael, Measuring Poverty: A New Approach (1995).
    nas_child_weight: float = 0.70  # p in (A + p*K)^f
    nas_economy_scale: float = 0.70  # f in (A + p*K)^f
    anchor_year: Optional[int] = None
    inflation_index: str = "cpi_u"
    # Scales the non-health threshold; a health insurance need is added whole.
    threshold_multiplier: float = 1.0
    # The CE threshold choices BLS makes, kept last so positional calls
    # written before they existed still work. Away from BLS's choices, the
    # component basket scales its base threshold by spm-calculator's ratio
    # for the chosen cell (reference.load_ce_choice_ratios).
    # Years of CE interviews: 5 | 3 | 1.
    ce_years: int = 5
    # Where the window ends: 1, in Q1 of the threshold year (BLS); 2, in Q1
    # of the year before; 0, in Q1 of the year after.
    ce_lag: int = 1
    # Index bringing each CE year to the threshold year: "fcsuti" | "cpi_u".
    ce_price_index: str = "fcsuti"
    # "with_children" | "two_children" | "all_units"
    ce_sample: str = "with_children"
    # Percentile band: "47_53" | "45_55" | "40_60" | "30_36".
    ce_band: str = "47_53"
    # "pooled_band" | "own_band" | "rent_free_renters" | "rent_free_owners"
    ce_tenure: str = "pooled_band"

    def __post_init__(self) -> None:
        for option in ("ce_include_clothing", "ce_include_telephone"):
            if not getattr(self, option):
                raise ValueError(
                    f"{option}=False is no longer available because dropping "
                    "an item changes which consumer units BLS's band covers."
                )
        multiplier = _validate_threshold_multiplier(self.threshold_multiplier)
        if type(self.threshold_multiplier) not in (int, float):
            # A numpy scalar or fraction would reach the Python export as
            # code that does not run, so store it as a plain float.
            object.__setattr__(self, "threshold_multiplier", multiplier)
        if self.pool_household and (
            not self._pools_spm_members
            or self.exclude_unrelated_children_under_15
        ):
            raise ValueError(
                "pool_household requires pool_related_subfamilies, "
                "pool_cohabiting_partners, pool_foster_children, and "
                "pool_unrelated_children_under_15 to be true and "
                "exclude_unrelated_children_under_15 to be false."
            )
        if self.uses_ce_choices:
            if self.threshold_structure != "component_basket":
                raise ValueError(
                    "CE threshold choices apply only to the component_basket "
                    "threshold structure."
                )
            options = ce_choice_options()
            for field, key in CE_CHOICE_FIELDS:
                value = str(getattr(self, field))
                if value not in options[key]:
                    raise ValueError(
                        f"{field}={getattr(self, field)!r} is not one of "
                        f"{list(options[key])}."
                    )

    @property
    def ce_choice_key(self) -> str:
        """Return the CE choice cell key, e.g. ``5|1|fcsuti|...``."""
        return "|".join(
            str(getattr(self, field)) for field, _ in CE_CHOICE_FIELDS
        )

    @property
    def uses_ce_choices(self) -> bool:
        """True if any CE threshold choice differs from BLS's."""
        return self.ce_choice_key != CE_CHOICE_DEFAULT_KEY

    @classmethod
    def from_preset(
        cls,
        preset: str = "spm",
        *,
        name: Optional[str] = None,
        label: Optional[str] = None,
        **overrides,
    ) -> "PovertyMeasure":
        """Start from any named preset in :data:`PRESETS` and override fields."""
        if preset not in PRESETS:
            raise ValueError(
                f"Unknown preset {preset!r}; choose from {sorted(PRESETS)}"
            )
        spec = PRESETS[preset]
        kw = dict(overrides)
        # Like the browser, a non-HHS structure gets the linear scale.
        if (
            spec.equivalence_scale == "hhs_guideline"
            and kw.get("threshold_structure", spec.threshold_structure)
            != "administrative_guideline"
        ):
            kw.setdefault("equivalence_scale", "linear_per_person")
        if name is not None:
            kw["name"] = name
        elif overrides:
            kw["name"] = f"{preset}_custom"
        if label is not None:
            kw["label"] = label
        elif overrides:
            kw["label"] = f"Custom ({spec.label})"
        return replace(spec, **kw)

    @property
    def effective_equivalence_scale(self) -> str:
        """Return the equivalence scale the engines read for this spec.

        The HHS guideline scale only has meaning inside the HHS guideline
        structure. Under any other threshold structure this returns the
        linear per-person scale, which the component basket applies; the
        Orshansky structure uses its family matrix whatever the scale. So a
        spec built with ``dataclasses.replace`` or from browser URL state
        gives the same thresholds as one built with :meth:`from_preset`.
        """
        if (
            self.equivalence_scale == "hhs_guideline"
            and self.threshold_structure != "administrative_guideline"
        ):
            return "linear_per_person"
        return self.equivalence_scale

    @property
    def is_related_family_unit(self) -> bool:
        return (
            self.pool_related_subfamilies
            and not self.pool_cohabiting_partners
            and not self.pool_foster_children
            and not self.pool_unrelated_children_under_15
        )

    @property
    def is_full_cohabiting_unit(self) -> bool:
        return not self.is_household_unit and self._pools_spm_members

    @property
    def is_household_unit(self) -> bool:
        return self.pool_household

    @property
    def uses_spm_unit_columns(self) -> bool:
        return self.is_full_cohabiting_unit or self.is_household_unit

    @property
    def _pools_spm_members(self) -> bool:
        return (
            self.pool_related_subfamilies
            and self.pool_cohabiting_partners
            and self.pool_foster_children
            and self.pool_unrelated_children_under_15
        )

    @property
    def uses_any_tax(self) -> bool:
        return any(
            (
                self.include_federal_income_tax,
                self.include_eitc,
                self.include_refundable_ctc,
                self.include_other_refundable_credits,
                self.include_state_income_tax,
                self.include_payroll_tax,
            )
        )

    @property
    def uses_any_inkind_transfer(self) -> bool:
        return any(
            (
                self.include_snap,
                self.include_housing_subsidies,
                self.include_school_lunch,
                self.include_liheap,
                self.include_wic,
                self.include_broadband_subsidies,
            )
        )

    @property
    def requires_cohabiting_unit_columns(self) -> bool:
        """True if any active component uses Census cohabiting-unit-only columns."""
        needs_census_inkind = (
            self.transfer_source == "reported_receipt"
            and self.uses_any_inkind_transfer
        )
        return any(
            (
                needs_census_inkind,
                self.deduct_work_and_childcare,
                self.deduct_child_support_paid,
            )
        )


def _after_tax_inkind_kwargs(**overrides) -> Dict[str, object]:
    """Shared atomic defaults for modern after-tax + in-kind poverty measures."""
    base: Dict[str, object] = {
        "pool_related_subfamilies": True,
        "pool_cohabiting_partners": True,
        "pool_foster_children": True,
        "pool_unrelated_children_under_15": True,
        "exclude_unrelated_children_under_15": False,
        "include_snap": True,
        "include_housing_subsidies": True,
        "include_school_lunch": True,
        "include_liheap": True,
        "include_wic": True,
        "include_broadband_subsidies": True,
        "include_federal_income_tax": True,
        "include_eitc": True,
        "include_refundable_ctc": True,
        "include_other_refundable_credits": True,
        "include_state_income_tax": True,
        "include_payroll_tax": True,
        "deduct_work_and_childcare": True,
        "deduct_medical_oop": True,
        "deduct_child_support_paid": True,
        "tax_model": "census_tax_model",
        "transfer_source": "reported_receipt",
        "threshold_structure": "component_basket",
        "ce_include_internet": True,
        "ce_include_inkind": True,
        "geographic_adjustment": "acs_rent_index",
        "housing_tenure_split": True,
        "equivalence_scale": "three_parameter",
    }
    base.update(overrides)
    return base


#: Named researcher presets expressed purely in atomic, measure-agnostic fields.
PRESETS: Dict[str, PovertyMeasure] = {
    "opm": PovertyMeasure(
        name="opm",
        label="Official Poverty Measure (OPM)",
    ),
    "opm_deep_50pct": PovertyMeasure(
        name="opm_deep_50pct",
        label="Deep OPM Poverty (50% of OPM)",
        threshold_multiplier=0.5,
    ),
    "opm_200pct": PovertyMeasure(
        name="opm_200pct",
        label="200% of OPM Threshold",
        threshold_multiplier=2.0,
    ),
    "opm_pce_from_2021": PovertyMeasure(
        name="opm_pce_from_2021",
        label="OPM Uprated by BEA PCE (from 2021)",
        anchor_year=2021,
        inflation_index="pce",
    ),
    "opm_ccpi_from_2021": PovertyMeasure(
        name="opm_ccpi_from_2021",
        label="OPM Uprated by Chained CPI-U (from 2021)",
        anchor_year=2021,
        inflation_index="c_cpi_u",
    ),
    "opm_plus": PovertyMeasure(
        name="opm_plus",
        label="OPM+ (Cash + In-Kind Transfers vs. Orshansky Threshold, 2021 base, CPI-U)",
        pool_related_subfamilies=True,
        pool_cohabiting_partners=True,
        pool_foster_children=True,
        pool_unrelated_children_under_15=True,
        exclude_unrelated_children_under_15=False,
        include_snap=True,
        include_housing_subsidies=True,
        include_school_lunch=True,
        include_liheap=True,
        include_wic=True,
        include_broadband_subsidies=True,
        transfer_source="reported_receipt",
        threshold_structure="orshansky_food_multiplier",
        geographic_adjustment="none",
        equivalence_scale="orshansky_48cell",
        anchor_year=2021,
        inflation_index="cpi_u",
    ),
    "spm": PovertyMeasure(
        name="spm",
        label="Supplemental Poverty Measure (SPM)",
        **_after_tax_inkind_kwargs(),
    ),
    "spm_consistent_2026": PovertyMeasure(
        name="spm_consistent_2026",
        label="Consistent 2026-Methodology SPM (0.82-Share FCSUti, 2019R–2025)",
        **_after_tax_inkind_kwargs(harmonize_ce_methodology=True),
    ),
    "spm_deep_50pct": PovertyMeasure(
        name="spm_deep_50pct",
        label="Deep SPM Poverty (50% of SPM)",
        **_after_tax_inkind_kwargs(threshold_multiplier=0.5),
    ),
    "spm_200pct": PovertyMeasure(
        name="spm_200pct",
        label="Near-Poverty SPM (200% of SPM)",
        **_after_tax_inkind_kwargs(threshold_multiplier=2.0),
    ),
    "spm_anchored_2019_cpi_u": PovertyMeasure(
        name="spm_anchored_2019_cpi_u",
        label="Anchored SPM (2019 Pre-Pandemic Base, CPI-U Uprated)",
        **_after_tax_inkind_kwargs(anchor_year=2019, inflation_index="cpi_u"),
    ),
    "spm_anchored_2019_pce": PovertyMeasure(
        name="spm_anchored_2019_pce",
        label="Anchored SPM (2019 Pre-Pandemic Base, BEA PCE Uprated)",
        **_after_tax_inkind_kwargs(anchor_year=2019, inflation_index="pce"),
    ),
    "spm_anchored_2021_cpi_u": PovertyMeasure(
        name="spm_anchored_2021_cpi_u",
        label="Anchored SPM (2021 Base, CPI-U Uprated)",
        **_after_tax_inkind_kwargs(anchor_year=2021, inflation_index="cpi_u"),
    ),
    "spm_anchored_2021_c_cpi_u": PovertyMeasure(
        name="spm_anchored_2021_c_cpi_u",
        label="Anchored SPM (2021 Base, Chained CPI-U Uprated)",
        **_after_tax_inkind_kwargs(
            anchor_year=2021, inflation_index="c_cpi_u"
        ),
    ),
    "spm_anchored_2021_pce": PovertyMeasure(
        name="spm_anchored_2021_pce",
        label="Anchored SPM (2021 Base, BEA PCE Uprated)",
        **_after_tax_inkind_kwargs(anchor_year=2021, inflation_index="pce"),
    ),
    "spm_no_geoadj": PovertyMeasure(
        name="spm_no_geoadj",
        label="SPM Without Geographic Adjustment (Census NGA)",
        **_after_tax_inkind_kwargs(geographic_adjustment="none"),
    ),
    "spm_no_moop": PovertyMeasure(
        name="spm_no_moop",
        label="SPM Excluding Medical Out-of-Pocket Expenses",
        **_after_tax_inkind_kwargs(deduct_medical_oop=False),
    ),
    "spm_no_tenure": PovertyMeasure(
        name="spm_no_tenure",
        label="SPM Without Housing Tenure Split",
        **_after_tax_inkind_kwargs(housing_tenure_split=False),
    ),
    "spm_nas_scale": PovertyMeasure(
        name="spm_nas_scale",
        label="SPM with 1995 NAS Equivalence Scale (A + 0.7K)^0.7",
        **_after_tax_inkind_kwargs(
            equivalence_scale="nas_two_parameter",
            nas_child_weight=0.70,
            nas_economy_scale=0.70,
        ),
    ),
    "spm_ce_cash_only": PovertyMeasure(
        name="spm_ce_cash_only",
        label="SPM Without In-Kind Benefits in CE Threshold",
        **_after_tax_inkind_kwargs(ce_include_inkind=False),
    ),
    "spm_ce_no_internet": PovertyMeasure(
        name="spm_ce_no_internet",
        label="SPM Without Home Internet in CE Threshold",
        **_after_tax_inkind_kwargs(ce_include_internet=False),
    ),
    "spm_reported_transfers": PovertyMeasure(
        name="spm_reported_transfers",
        label="SPM with Reported Dollar Transfers Only (No Census-Valued In-Kind)",
        **_after_tax_inkind_kwargs(transfer_source="reported_dollars_only"),
    ),
    "hipm": PovertyMeasure(
        name="hipm",
        label="Health-Inclusive Poverty Measure (public-use HIPM approximation: CE Basket + ACA SLCSP/CMS Medicare Health)",
        **_after_tax_inkind_kwargs(
            deduct_medical_oop=False,
            include_health_insurance_benefit=True,
            include_health_insurance_need=True,
        ),
    ),
    "fpl_100pct": PovertyMeasure(
        name="fpl_100pct",
        label="100% HHS Federal Poverty Guidelines (FPL, AK/HI Adjusted)",
        threshold_structure="administrative_guideline",
        geographic_adjustment="alaska_hawaii",
        housing_tenure_split=False,
        equivalence_scale="hhs_guideline",
        threshold_multiplier=1.0,
    ),
    "fpl_130pct_snap": PovertyMeasure(
        name="fpl_130pct_snap",
        label=f"{_SNAP_GROSS_LIMIT:.0%} HHS FPL (SNAP Gross Income Guideline)",
        threshold_structure="administrative_guideline",
        geographic_adjustment="alaska_hawaii",
        equivalence_scale="hhs_guideline",
        threshold_multiplier=_SNAP_GROSS_LIMIT,
    ),
    "fpl_138pct_medicaid": PovertyMeasure(
        name="fpl_138pct_medicaid",
        label="138% HHS FPL (ACA Medicaid Guideline)",
        threshold_structure="administrative_guideline",
        geographic_adjustment="alaska_hawaii",
        equivalence_scale="hhs_guideline",
        threshold_multiplier=1.38,
    ),
    "fpl_200pct": PovertyMeasure(
        name="fpl_200pct",
        label="200% HHS Federal Poverty Guidelines (FPL, AK/HI Adjusted)",
        threshold_structure="administrative_guideline",
        geographic_adjustment="alaska_hawaii",
        equivalence_scale="hhs_guideline",
        threshold_multiplier=2.0,
    ),
}
