"""Measure-agnostic poverty specification grammar and named presets.

Every US poverty measure (OPM, OPM+, SPM, Anchored SPM, Census NGA, No-MOOP,
HHS FPL, HIPM, Pilot PPM, and arbitrary custom hybrids) is represented as a
point in one orthogonal specification space with zero measure-named fields:

1. Atomic sharing-unit & universe rules (related subfamilies, cohabiting
   partners, foster children, unrelated children <15)
2. Resources (cash programs, in-kind transfers, taxes, refundable credits,
   nondiscretionary expenses, health-insurance benefits, homeowner net flows)
   plus explicit tax model and transfer source provenance (Census Tax Model,
   NBER TAXSIM, PolicyEngine US; CPS ASEC reported receipt, reported dollars
   only, or PolicyEngine US)
3. Modular thresholds (structure, food standard, housing standard, CE clothing/
   telephone/internet/in-kind toggles, CE expenditure-band share, other-needs
   multiplier, health-insurance need, geographic adjustment, housing tenure
   split, equivalence scale, anchoring + 24 BLS/BEA inflation indices, and
   threshold multiplier)
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Dict, Optional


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
    include_other_refundable_credits: bool = False  # 2021 ARPA EIP + CDCC
    include_state_income_tax: bool = False
    include_payroll_tax: bool = False
    # Axis 2d: Nondiscretionary expenses
    deduct_work_and_childcare: bool = False
    cap_work_and_childcare: bool = True
    deduct_medical_oop: bool = False
    deduct_child_support_paid: bool = False
    # Axis 2e: Health-insurance & homeowner resource flows
    include_health_insurance_benefit: bool = False
    include_homeowner_net_flow: bool = False
    homeowner_mortgage_flow_share: float = 0.15
    homeowner_free_and_clear_flow_share: float = 0.70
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
    food_standard: str = "ce_expenditures"
    # "ce_expenditures" | "usda_tfp"
    housing_standard: str = "ce_expenditures"
    # "ce_expenditures" | "hud_fmr"
    ce_include_clothing: bool = True
    ce_include_telephone: bool = True
    ce_include_internet: bool = True
    ce_include_inkind: bool = True
    ce_reference_share: float = 0.82
    # Share of BLS CE 47th-53rd pct band (0.82 current BLS; 0.83 pre-2026; ~0.86 legacy p33)
    harmonize_ce_methodology: bool = False
    # If True, use harmonized July 2026 BLS 0.82-share FCSUti CE thresholds directly across all years (2019R-2025)
    other_needs_multiplier: float = 1.20
    # Multiplier for non-basket necessities (1.20 = 20% allowance; 1.15-1.25 NAS range)
    include_health_insurance_need: bool = False
    geographic_adjustment: str = "none"
    # "none" | "acs_rent_index" | "alaska_hawaii"
    housing_tenure_split: bool = False
    equivalence_scale: str = "orshansky_48cell"
    # "orshansky_48cell" | "three_parameter" | "nas_two_parameter" | "linear_per_person"
    nas_child_weight: float = 0.70  # p in (A + p*K)^f
    nas_economy_scale: float = 0.70  # f in (A + p*K)^f
    anchor_year: Optional[int] = None
    inflation_index: str = "cpi_u"
    threshold_multiplier: float = 1.0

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
    def is_related_family_unit(self) -> bool:
        return (
            self.pool_related_subfamilies
            and not self.pool_cohabiting_partners
            and not self.pool_foster_children
            and not self.pool_unrelated_children_under_15
        )

    @property
    def is_full_cohabiting_unit(self) -> bool:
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
        "food_standard": "ce_expenditures",
        "housing_standard": "ce_expenditures",
        "ce_include_clothing": True,
        "ce_include_telephone": True,
        "ce_include_internet": True,
        "ce_include_inkind": True,
        "ce_reference_share": 0.82,
        "other_needs_multiplier": 1.20,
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
        label="OPM+ (Cash + In-Kind Transfers vs. Orshansky Threshold)",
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
        **_after_tax_inkind_kwargs(anchor_year=2021, inflation_index="c_cpi_u"),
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
        label="SPM Without Home Internet in CE Threshold (Pre-2021 Basket)",
        **_after_tax_inkind_kwargs(ce_include_internet=False),
    ),
    "spm_reported_transfers": PovertyMeasure(
        name="spm_reported_transfers",
        label="SPM with Reported Dollar Transfers Only (No Census-Valued In-Kind)",
        **_after_tax_inkind_kwargs(transfer_source="reported_dollars_only"),
    ),
    "spm_usda_tfp_food": PovertyMeasure(
        name="spm_usda_tfp_food",
        label="Hybrid: USDA Thrifty Food Plan + CE Housing",
        **_after_tax_inkind_kwargs(food_standard="usda_tfp"),
    ),
    "spm_hud_fmr_housing": PovertyMeasure(
        name="spm_hud_fmr_housing",
        label="Hybrid: CE Food + HUD Fair Market Rent Housing",
        **_after_tax_inkind_kwargs(
            housing_standard="hud_fmr",
            housing_tenure_split=False,
        ),
    ),
    "hipm": PovertyMeasure(
        name="hipm",
        label="Health-Inclusive Poverty Measure (HIPM: CE Basket + ACA/Medicare Health)",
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
        equivalence_scale="linear_per_person",
        threshold_multiplier=1.0,
    ),
    "fpl_130pct_snap": PovertyMeasure(
        name="fpl_130pct_snap",
        label="130% HHS FPL (SNAP Gross Income Guideline)",
        threshold_structure="administrative_guideline",
        geographic_adjustment="alaska_hawaii",
        equivalence_scale="linear_per_person",
        threshold_multiplier=1.3,
    ),
    "fpl_138pct_medicaid": PovertyMeasure(
        name="fpl_138pct_medicaid",
        label="138% HHS FPL (ACA Medicaid Guideline)",
        threshold_structure="administrative_guideline",
        geographic_adjustment="alaska_hawaii",
        equivalence_scale="linear_per_person",
        threshold_multiplier=1.38,
    ),
    "fpl_200pct": PovertyMeasure(
        name="fpl_200pct",
        label="200% HHS Federal Poverty Guidelines (FPL, AK/HI Adjusted)",
        threshold_structure="administrative_guideline",
        geographic_adjustment="alaska_hawaii",
        equivalence_scale="linear_per_person",
        threshold_multiplier=2.0,
    ),
    "ppm_pilot": PovertyMeasure(
        name="ppm_pilot",
        label="Pilot Principal Poverty Measure (TFP + FMR + ACA/Medicare + Homeowner Flow)",
        **_after_tax_inkind_kwargs(
            deduct_medical_oop=False,
            include_health_insurance_benefit=True,
            include_homeowner_net_flow=True,
            threshold_structure="component_basket",
            food_standard="usda_tfp",
            housing_standard="hud_fmr",
            ce_include_clothing=True,
            ce_include_telephone=True,
            ce_include_internet=True,
            other_needs_multiplier=1.20,
            include_health_insurance_need=True,
            geographic_adjustment="acs_rent_index",
            housing_tenure_split=False,
            equivalence_scale="three_parameter",
        ),
    ),
}
