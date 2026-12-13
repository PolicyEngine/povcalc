import {
  defaultSpecForPreset,
  snapGrossIncomeLimit,
} from "../engine/povEngine.js";

// The CPS ASEC reference years the app evaluates.
export const YEARS = Object.freeze([
  2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025,
]);

// Research variants that apply only to CPS ASEC.
export const CPS_ONLY_VARIANTS = new Set([
  "spm_reported_transfers",
  "spm_taxsim",
  "spm_pe_tax",
  "spm_pe_all",
]);

// The research variants the wizard offers and shared links may name.
export const VARIANT_PRESETS = {
  opm_plus: {
    label: "OPM+ (Cash + In-Kind vs. Orshansky, 2021 base, CPI-U)",
    apply: (refData) => ({
      ...defaultSpecForPreset("opm", refData),
      anchor_year: 2021,
      inflation_index: "cpi_u",
      pool_cohabiting_partners: true,
      pool_foster_children: true,
      pool_unrelated_children_under_15: true,
      exclude_unrelated_children_under_15: false,
      include_snap: true,
      include_housing_subsidies: true,
      include_school_lunch: true,
      include_liheap: true,
      include_wic: true,
      include_broadband_subsidies: true,
    }),
  },
  spm_consistent_2026: {
    label: "Consistent 2026-Methodology SPM (0.82-share, 2019R–2025)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      harmonize_ce_methodology: true,
    }),
  },
  spm_deep_50pct: {
    label: "Deep SPM Poverty (50% of SPM)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      threshold_multiplier: 0.5,
    }),
  },
  spm_200pct: {
    label: "Near-Poverty SPM (200% of SPM)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      threshold_multiplier: 2.0,
    }),
  },
  opm_deep_50pct: {
    label: "Deep OPM Poverty (50% of OPM)",
    apply: (refData) => ({
      ...defaultSpecForPreset("opm", refData),
      threshold_multiplier: 0.5,
    }),
  },
  opm_200pct: {
    label: "Near-Poverty OPM (200% of OPM)",
    apply: (refData) => ({
      ...defaultSpecForPreset("opm", refData),
      threshold_multiplier: 2.0,
    }),
  },
  spm_anchored_2019_cpi_u: {
    label: "Anchored SPM (2019 base, CPI-U)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      anchor_year: 2019,
      inflation_index: "cpi_u",
    }),
  },
  spm_anchored_2019_pce: {
    label: "Anchored SPM (2019 base, BEA PCE)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      anchor_year: 2019,
      inflation_index: "pce",
    }),
  },
  spm_anchored_cpi_u: {
    label: "Anchored SPM (2021 base, CPI-U)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      anchor_year: 2021,
      inflation_index: "cpi_u",
    }),
  },
  spm_anchored_pce: {
    label: "Anchored SPM (2021 base, BEA PCE)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      anchor_year: 2021,
      inflation_index: "pce",
    }),
  },
  spm_no_geoadj: {
    label: "SPM without geographic adj. (NGA)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      geographic_adjustment: "none",
    }),
  },
  spm_no_moop: {
    label: "SPM excluding medical expenses",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      deduct_medical_oop: false,
    }),
  },
  fpl_130: {
    label: "HHS FPL (SNAP gross)",
    apply: (refData) => ({
      ...defaultSpecForPreset("fpl", refData),
      threshold_multiplier: snapGrossIncomeLimit(refData, YEARS.at(-1)),
    }),
  },
  fpl_200: {
    label: "200% HHS FPL (AK/HI adjusted)",
    apply: (refData) => ({
      ...defaultSpecForPreset("fpl", refData),
      threshold_multiplier: 2.0,
    }),
  },
  spm_nas: {
    label: "SPM with 1995 NAS equivalence scale",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      equivalence_scale: "nas_two_parameter",
    }),
  },
  spm_ce_cash_only: {
    label: "SPM without in-kind in CE threshold",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      ce_include_inkind: false,
    }),
  },
  spm_ce_no_internet: {
    label: "SPM without internet in CE threshold",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      ce_include_internet: false,
    }),
  },
  spm_reported_transfers: {
    label: "SPM with reported dollar transfers only",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      transfer_source: "reported_dollars_only",
    }),
  },
  spm_taxsim: {
    label: "SPM with NBER TAXSIM 35 taxes",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      tax_model: "taxsim",
    }),
  },
  spm_pe_tax: {
    label: "SPM with PolicyEngine US taxes (2021–2025)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      tax_model: "policyengine",
    }),
  },
  spm_pe_all: {
    label: "SPM with PolicyEngine US taxes & transfers (2024–2025)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      tax_model: "policyengine",
      transfer_source: "policyengine",
    }),
  },
};
