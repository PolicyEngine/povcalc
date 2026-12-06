"""Measure-agnostic poverty specification grammar and named presets.

Every US poverty measure (OPM, OPM+, SPM, Anchored SPM, Census NGA, No-MOOP,
HHS FPL, HIPM, Pilot PPM, and custom hybrids) is represented as a point in
one orthogonal specification space with zero measure-named fields:

1. Atomic sharing-unit & universe rules (related subfamilies, cohabiting
   partners, foster children, unrelated children <15)
2. Resources (cash programs, in-kind transfers, taxes, refundable credits,
   nondiscretionary expenses, health-insurance benefits, homeowner net flows)
3. Thresholds (basket, health-insurance need, geographic adjustment, housing
   tenure split, equivalence scale, anchoring + 24 BLS/BEA inflation indices,
   and threshold multiplier)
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
    # Axis 2b: In-kind transfers (published at cohabiting-unit level in ASEC)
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
    # Axis 3: Threshold construction
    threshold_basket: str = "orshansky_food"
    # "orshansky_food" | "consumer_expenditure_fcsuti" | "hhs_administrative" | "policy_standards"
    include_health_insurance_need: bool = False
    geographic_adjustment: str = "none"
    # "none" | "acs_rent_index" | "alaska_hawaii"
    housing_tenure_split: bool = False
    equivalence_scale: str = "orshansky_48cell"
    # "orshansky_48cell" | "three_parameter" | "linear_per_person" | "nas_two_parameter"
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
    def requires_cohabiting_unit_columns(self) -> bool:
        """True if any component is reported only at cohabiting-unit level in ASEC."""
        return any(
            (
                self.include_snap,
                self.include_housing_subsidies,
                self.include_school_lunch,
                self.include_liheap,
                self.include_wic,
                self.include_broadband_subsidies,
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
        "threshold_basket": "consumer_expenditure_fcsuti",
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
        anchor_year=2021,
        inflation_index="cpi_u",
    ),
    "opm_deep_50pct": PovertyMeasure(
        name="opm_deep_50pct",
        label="Deep OPM Poverty (50% of OPM)",
        anchor_year=2021,
        inflation_index="cpi_u",
        threshold_multiplier=0.5,
    ),
    "opm_200pct": PovertyMeasure(
        name="opm_200pct",
        label="200% of OPM Threshold",
        anchor_year=2021,
        inflation_index="cpi_u",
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
        threshold_basket="orshansky_food",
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
        threshold_basket="hhs_administrative",
        geographic_adjustment="alaska_hawaii",
        housing_tenure_split=False,
        equivalence_scale="linear_per_person",
        threshold_multiplier=1.0,
    ),
    "fpl_130pct_snap": PovertyMeasure(
        name="fpl_130pct_snap",
        label="130% HHS FPL (SNAP Gross Income Guideline)",
        threshold_basket="hhs_administrative",
        geographic_adjustment="alaska_hawaii",
        equivalence_scale="linear_per_person",
        threshold_multiplier=1.3,
    ),
    "fpl_138pct_medicaid": PovertyMeasure(
        name="fpl_138pct_medicaid",
        label="138% HHS FPL (ACA Medicaid Guideline)",
        threshold_basket="hhs_administrative",
        geographic_adjustment="alaska_hawaii",
        equivalence_scale="linear_per_person",
        threshold_multiplier=1.38,
    ),
    "fpl_200pct": PovertyMeasure(
        name="fpl_200pct",
        label="200% HHS Federal Poverty Guidelines (FPL, AK/HI Adjusted)",
        threshold_basket="hhs_administrative",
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
            threshold_basket="policy_standards",
            include_health_insurance_need=True,
            geographic_adjustment="acs_rent_index",
            housing_tenure_split=False,
            equivalence_scale="three_parameter",
        ),
    ),
}
