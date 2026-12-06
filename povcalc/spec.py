"""Composable poverty measure specification grammar and presets.

Every poverty measure is defined declaratively across four orthogonal axes:
1. Unit & universe (OPM family vs. SPM unit; OPM universe vs. full ASEC)
2. Resources (cash sub-sources, in-kind transfers, taxes, refundable credits,
   nondiscretionary expenses, Pilot PPM health benefit & homeowner flow)
3. Thresholds (OPM 48-cell, SPM FCSUti, HHS FPL, or Pilot PPM policy standard,
   with toggles for geographic adjustment, housing tenure, equivalence scale,
   anchoring + 24 BLS/BEA inflation indices, and multiplier)
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Dict, Optional


@dataclass(frozen=True)
class PovertyMeasure:
    """Declarative specification for any US poverty measure."""

    name: str
    label: str
    # Axis 1: Unit & universe
    unit: str = "opm"  # "opm" | "spm"
    universe: str = "opm"  # "opm" (POV_UNIV==1) | "all"
    # Axis 2a: Cash income sub-toggles (all True in standard OPM & SPM)
    include_ss: bool = True
    include_ssi: bool = True
    include_tanf: bool = True
    include_ui: bool = True
    include_wc: bool = True
    include_csp_received: bool = True
    # Axis 2b: In-kind transfers (defined at SPM unit level)
    include_snap: bool = False
    include_housing: bool = False
    include_school_lunch: bool = False
    include_liheap: bool = False
    include_wic: bool = False
    include_broadband: bool = False
    # Axis 2c: Taxes & refundable credits (defined at SPM unit level)
    include_fedtax_bc: bool = False
    include_eitc: bool = False
    include_actc: bool = False
    include_other_credits: bool = False  # 2021 ARPA EIP + refundable CDCC
    include_sttax: bool = False
    include_fica: bool = False
    # Axis 2d: Nondiscretionary expenses
    include_work_cc: bool = False
    work_cc_capped: bool = True
    include_moop: bool = False
    include_child_support_paid: bool = False
    # Axis 2e: Pilot Principal Poverty Measure (PPM) resource additions
    include_ppm_health_benefit: bool = False
    include_ppm_homeowner_flow: bool = False
    ppm_owner_mortgage_flow_share: float = 0.15
    ppm_owner_nomort_flow_share: float = 0.70
    # Axis 3: Threshold construction
    threshold_base: str = "opm"  # "opm" | "spm" | "fpl" | "ppm"
    geographic_adjustment: bool = True  # False => Census NGA (no geoadj)
    tenure_adjustment: bool = True  # False => unified renter/base SPM threshold
    equivalence_scale: str = "default"  # "default" | "spm" | "nas"
    nas_child_weight: float = 0.70  # p in (A + p*K)^f
    nas_economy_scale: float = 0.70  # f in (A + p*K)^f
    anchor_year: Optional[int] = None
    inflation_index: str = "cpi_u"
    multiplier: float = 1.0

    @classmethod
    def from_base(
        cls,
        base: str = "spm",
        *,
        name: Optional[str] = None,
        label: Optional[str] = None,
        **overrides,
    ) -> "PovertyMeasure":
        """Start from 'opm', 'spm', 'fpl', or 'ppm' and override any toggle."""
        base_map = {
            "opm": PRESETS["opm"],
            "spm": PRESETS["spm"],
            "fpl": PRESETS["fpl_100pct"],
            "ppm": PRESETS["ppm_pilot"],
        }
        if base not in base_map:
            raise ValueError(
                f"Unknown base {base!r}; choose from {sorted(base_map)}"
            )
        spec = base_map[base]
        kw = dict(overrides)
        if name is not None:
            kw["name"] = name
        elif overrides:
            kw["name"] = f"{base}_custom"
        if label is not None:
            kw["label"] = label
        elif overrides:
            kw["label"] = f"Custom ({base.upper()} base)"
        return replace(spec, **kw)

    @property
    def uses_spm_only_resources(self) -> bool:
        return any(
            (
                self.include_snap,
                self.include_housing,
                self.include_school_lunch,
                self.include_liheap,
                self.include_wic,
                self.include_broadband,
                self.include_fedtax_bc,
                self.include_eitc,
                self.include_actc,
                self.include_other_credits,
                self.include_sttax,
                self.include_fica,
                self.include_work_cc,
                self.include_moop,
                self.include_child_support_paid,
                self.include_ppm_health_benefit,
                self.include_ppm_homeowner_flow,
            )
        )


def _spm_kwargs(**overrides) -> Dict[str, object]:
    base: Dict[str, object] = {
        "unit": "spm",
        "universe": "all",
        "include_snap": True,
        "include_housing": True,
        "include_school_lunch": True,
        "include_liheap": True,
        "include_wic": True,
        "include_broadband": True,
        "include_fedtax_bc": True,
        "include_eitc": True,
        "include_actc": True,
        "include_other_credits": True,
        "include_sttax": True,
        "include_fica": True,
        "include_work_cc": True,
        "include_moop": True,
        "include_child_support_paid": True,
        "threshold_base": "spm",
        "geographic_adjustment": True,
        "tenure_adjustment": True,
    }
    base.update(overrides)
    return base


#: Built-in researcher presets (OPM, OPM+, SPM, Census experimental variants, FPL, Pilot PPM).
PRESETS: Dict[str, PovertyMeasure] = {
    "opm": PovertyMeasure(
        name="opm",
        label="Official Poverty Measure (OPM)",
        unit="opm",
        universe="opm",
        threshold_base="opm",
    ),
    "opm_deep_50pct": PovertyMeasure(
        name="opm_deep_50pct",
        label="Deep OPM Poverty (50% of OPM)",
        unit="opm",
        universe="opm",
        threshold_base="opm",
        multiplier=0.5,
    ),
    "opm_200pct": PovertyMeasure(
        name="opm_200pct",
        label="200% of OPM Threshold (for comparison with 200% FPL)",
        unit="opm",
        universe="opm",
        threshold_base="opm",
        multiplier=2.0,
    ),
    "opm_pce_from_2021": PovertyMeasure(
        name="opm_pce_from_2021",
        label="OPM Uprated by BEA PCE (from 2021)",
        unit="opm",
        universe="opm",
        threshold_base="opm",
        anchor_year=2021,
        inflation_index="pce",
    ),
    "opm_ccpi_from_2021": PovertyMeasure(
        name="opm_ccpi_from_2021",
        label="OPM Uprated by Chained CPI-U (from 2021)",
        unit="opm",
        universe="opm",
        threshold_base="opm",
        anchor_year=2021,
        inflation_index="c_cpi_u",
    ),
    "opm_plus": PovertyMeasure(
        name="opm_plus",
        label="OPM+ (SPM Units, Cash + In-Kind Transfers vs. OPM Threshold)",
        unit="spm",
        universe="all",
        include_snap=True,
        include_housing=True,
        include_school_lunch=True,
        include_liheap=True,
        include_wic=True,
        include_broadband=True,
        threshold_base="opm",
    ),
    "spm": PovertyMeasure(
        name="spm",
        label="Supplemental Poverty Measure (SPM)",
        **_spm_kwargs(),
    ),
    "spm_anchored_2021_cpi_u": PovertyMeasure(
        name="spm_anchored_2021_cpi_u",
        label="Anchored SPM (2021 Base, CPI-U Uprated)",
        **_spm_kwargs(anchor_year=2021, inflation_index="cpi_u"),
    ),
    "spm_anchored_2021_c_cpi_u": PovertyMeasure(
        name="spm_anchored_2021_c_cpi_u",
        label="Anchored SPM (2021 Base, Chained CPI-U Uprated)",
        **_spm_kwargs(anchor_year=2021, inflation_index="c_cpi_u"),
    ),
    "spm_anchored_2021_pce": PovertyMeasure(
        name="spm_anchored_2021_pce",
        label="Anchored SPM (2021 Base, BEA PCE Uprated)",
        **_spm_kwargs(anchor_year=2021, inflation_index="pce"),
    ),
    "spm_no_geoadj": PovertyMeasure(
        name="spm_no_geoadj",
        label="SPM Without Geographic Adjustment (Census NGA Variant)",
        **_spm_kwargs(geographic_adjustment=False),
    ),
    "spm_no_moop": PovertyMeasure(
        name="spm_no_moop",
        label="SPM Excluding Medical Out-of-Pocket Expenses (No-MOOP)",
        **_spm_kwargs(include_moop=False),
    ),
    "spm_no_tenure": PovertyMeasure(
        name="spm_no_tenure",
        label="SPM Without Housing Tenure Split (Unified Renter Base)",
        **_spm_kwargs(tenure_adjustment=False),
    ),
    "spm_nas_scale": PovertyMeasure(
        name="spm_nas_scale",
        label="SPM with 1995 NAS Equivalence Scale (A + 0.7K)^0.7",
        **_spm_kwargs(
            equivalence_scale="nas",
            nas_child_weight=0.70,
            nas_economy_scale=0.70,
        ),
    ),
    "fpl_100pct": PovertyMeasure(
        name="fpl_100pct",
        label="100% HHS Federal Poverty Guidelines (FPL, AK/HI Adjusted)",
        unit="opm",
        universe="opm",
        threshold_base="fpl",
        multiplier=1.0,
    ),
    "fpl_130pct_snap": PovertyMeasure(
        name="fpl_130pct_snap",
        label="130% HHS FPL (SNAP Gross Income Guideline, AK/HI Adjusted)",
        unit="opm",
        universe="opm",
        threshold_base="fpl",
        multiplier=1.3,
    ),
    "fpl_138pct_medicaid": PovertyMeasure(
        name="fpl_138pct_medicaid",
        label="138% HHS FPL (ACA Medicaid Guideline, AK/HI Adjusted)",
        unit="opm",
        universe="opm",
        threshold_base="fpl",
        multiplier=1.38,
    ),
    "fpl_200pct": PovertyMeasure(
        name="fpl_200pct",
        label="200% HHS Federal Poverty Guidelines (FPL, AK/HI Adjusted)",
        unit="opm",
        universe="opm",
        threshold_base="fpl",
        multiplier=2.0,
    ),
    "ppm_pilot": PovertyMeasure(
        name="ppm_pilot",
        label="Pilot Principal Poverty Measure (PPM: TFP + FMR + ACA/Medicare + Homeowner Flow)",
        unit="spm",
        universe="all",
        include_snap=True,
        include_housing=True,
        include_school_lunch=True,
        include_liheap=True,
        include_wic=True,
        include_broadband=True,
        include_fedtax_bc=True,
        include_eitc=True,
        include_actc=True,
        include_other_credits=True,
        include_sttax=True,
        include_fica=True,
        include_work_cc=True,
        include_moop=False,  # PPM replaces raw SPM MOOP with HIN/HIB + capped non-premium MOOP
        include_child_support_paid=True,
        include_ppm_health_benefit=True,
        include_ppm_homeowner_flow=True,
        threshold_base="ppm",
        geographic_adjustment=True,
        tenure_adjustment=False,
    ),
}
