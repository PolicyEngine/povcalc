import {
  defaultSpecForPreset,
  snapGrossIncomeLimit,
  usesCensusCorrectedThreshold,
  usesHarmonizedCe,
} from "../engine/povEngine.js";

// The CPS ASEC reference years the app evaluates.
export const YEARS = Object.freeze([
  2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025,
]);

const EARLIER_METHOD = "As published by Census, earlier method";

// Keep the same values in shared links even when the 2018 label differs.
export function ceShareOptions(refData, spec, year) {
  const current = refData.methods.ce_reference_share.value;
  const earlier = year === 2018 && usesCensusCorrectedThreshold(
    withCeShare(spec, String(current), refData), refData, year,
  );
  // Older reference files only carry the default share.
  const shares = refData.ce_components.nas_reference_shares ??
    [0.78, 0.79, 0.8, 0.81, 0.82, 0.83];
  return [
    { value: "census", label: "As published by Census" },
    ...shares.map((share) => ({
      value: String(share),
      label: earlier && share === current
        ? EARLIER_METHOD
        : `${Math.round(share * 100)}%${share === current ? " (BLS share)" : ""}`,
    })),
  ];
}

export function ceShareValue(spec, refData) {
  return usesHarmonizedCe(spec, refData.methods) ? String(spec.ce_reference_share) : "census";
}

export function ceShareLabel(spec, refData, year) {
  if (ceShareValue(spec, refData) === "census") return "As published by Census";
  const base = spec.anchor_year ?? year;
  const share = `${Math.round(spec.ce_reference_share * 100)}%`;
  if (usesCensusCorrectedThreshold(spec, refData, year)) {
    if (base === 2018) return EARLIER_METHOD;
    return `${share}, ${base <= 2024 ? "Census's corrected thresholds" : "as published by Census"}`;
  }
  return `${share}, ${base === 2018 ? "reconstructed components" : "BLS corrected tables"}`;
}

export function withCeShare(spec, value, refData) {
  if (value === ceShareValue(spec, refData)) return spec;
  if (value !== "census") {
    return { ...spec, ce_reference_share: Number(value), harmonize_ce_methodology: true };
  }
  // Either fixed-band omission would force the component calculation.
  const base = defaultSpecForPreset("spm", refData);
  return {
    ...spec,
    ce_reference_share: base.ce_reference_share,
    harmonize_ce_methodology: false,
    other_needs_multiplier: base.other_needs_multiplier,
    ce_include_inkind: true,
    ce_include_internet: true,
  };
}

export const CE_SHARE_INFO = {
  title: "Share of median spending",
  concept: "The 1995 NAS Panel suggested 78% to 83% of median spending on food, clothing and shelter including utilities for families with two adults and two children (Citro and Michael, 1995, p. 57). BLS currently uses 82%.",
  method: "“As published by Census” uses the thresholds Census first published each year. With the standard SPM settings, the corrected series uses Census's earlier method in 2018, its corrected thresholds for 2019–2024 and its original thresholds for 2025. BLS uses 82% for 2019 Revised–2025. For custom baskets, povcalc uses mean spending in the 47th–53rd percentile band from those BLS tables. For 2018, it reconstructs components to approximate BLS's earlier thresholds. Other percentages test how the choice affects the rate.",
};

export const ANCHOR_INFO = {
  title: "Base-year anchoring",
  concept: "An anchored threshold moves with prices only. The SPM's own thresholds reflect spending on necessities as well as prices. BLS uses prices to express each year’s spending in threshold-year dollars.",
  method: "povcalc multiplies the base-year threshold by the ratio of the selected price index in the current year to its value in the base year. For health insurance, it first converts both need and gross benefit to base-year prices using the average benchmark premium. It then applies the same inflation adjustment to both. Premiums paid and other medical costs stay in the year shown.",
};

// Where the HIPM's health insurance need for people without Medicare comes from.
export const HIPM_PREMIUMS =
  "For people whose main coverage is not Medicare, povcalc uses the second-lowest-cost silver plan in their rating area, from CMS’s plan files. Where the public file hides the county, it uses the most expensive of those plans in the metropolitan area or, failing that, in the state, as Census does.";

export const HIPM_METHOD =
  "This is povcalc's public-use approximation of Census's HIPM. " + HIPM_PREMIUMS +
  " The need uses age in the year before the survey, with family tiers in New York and Vermont and a federal 3-child (<21) cap per tax unit elsewhere. For people whose main coverage is Medicare, the need is average Medicare spending per person." +
  " For people with more than one kind of coverage, the rules follow the main one unless noted. The benefit equals the need for employer coverage, Medicare, full-year Medicaid and veterans’ coverage. It is half the need for part-year Medicaid, the premium tax credit for people who buy coverage directly and qualify, and zero for other direct buyers and uninsured people." +
  " Premiums count up to the value of coverage. For Medicare alone we count only Part B. For direct buyers the credit already accounts for their contribution." +
  " Other medical costs count up to the benchmark plan’s limit, which can be lower for low-income direct buyers and veterans without employer coverage or TRICARE in the household. With Medicaid, including people who also have Medicare, premiums and other costs are each capped at 5% of household income. With Medicare alone, other costs count in full. Census's papers leave some rules open, including which Medicare premiums to count." +
  " The deep-poverty and below-200% lines and the threshold multiplier scale only the non-health part of the threshold and add the full need. Census publishes no HIPM poverty gap. povcalc measures it as a share of the non-health part.";

export const ANCHORED_SUBSIDIES =
  "A base year changes the threshold. If the measure counts health insurance, the need and gross benefit move together. Housing subsidies and all other resources stay as they are without a base year.";

export const HOUSING_SUBSIDY_INFO = {
  title: "Housing subsidies",
  method: "Census caps each housing subsidy at the housing part of its own threshold minus the tenant's payment. The SPM on corrected thresholds uses the subsidies Census published with its correction for 2019 to 2024, and Census's original ones for 2018 and 2025. For other thresholds built from CE spending, povcalc estimates the tenant's payment from income and deductions. If you change the corrected basket for 2019 to 2024, the estimate starts from Census's corrected subsidy for SPM units and whole households using reported receipt. With PolicyEngine's transfers it starts from Census's original subsidy. It lowers a subsidy only if it exceeds the new cap, and by no more than the drop in the housing amount. It can't raise a subsidy when the cap rises, because the public file leaves out the uncapped benefit. HHS guideline and official poverty thresholds keep Census's subsidies. " + ANCHORED_SUBSIDIES,
};

function anchoredSpm(year, index) {
  const prices = index === "cpi_u" ? "CPI-U" : "BEA PCE";
  return {
    label: `Anchored SPM (${year} base, ${prices} prices only)`,
    description: `povcalc adjusts the ${year} SPM threshold for price changes alone using ${prices}. ${ANCHORED_SUBSIDIES}`,
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      anchor_year: year,
      inflation_index: index,
    }),
  };
}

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
    label: "Harmonized SPM (2019 Revised–2025, earlier method in 2018)",
    description: "The SPM on corrected thresholds. The Bureau of Labor Statistics (BLS) corrected its 2019 to 2024 thresholds in July 2026. For those years this measure uses the thresholds and resources, including housing subsidies, that Census published with the correction. In 2018 and 2025 it equals the SPM. For all people in 2019 to 2024, its rates come within 0.1 percentage points of Census's corrected ones.",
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
  spm_anchored_2019_cpi_u: anchoredSpm(2019, "cpi_u"),
  spm_anchored_2019_pce: anchoredSpm(2019, "pce"),
  spm_anchored_cpi_u: anchoredSpm(2021, "cpi_u"),
  spm_anchored_pce: anchoredSpm(2021, "pce"),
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
    label: "SPM without imputed in-kind benefits in the CE threshold (fixed band)",
    apply: (refData) => ({
      ...defaultSpecForPreset("spm", refData),
      ce_include_inkind: false,
    }),
  },
  spm_ce_no_internet: {
    label: "SPM without home internet in the CE threshold (fixed band)",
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
