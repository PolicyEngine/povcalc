// The named UK measures the workbench offers: the same keys as UK_PRESETS
// in povcalc/uk/spec.py. Each preset is a point in the UKPovertyMeasure
// space (design Appendix A); its spec and its label read every number from
// the UK reference data, so no share or line is written here.
import {
  UK_PRESET_KEYS,
  UK_PRESET_META,
  defaultUkSpecForPreset,
} from "../engine/ukEngine.js";

// Which panel group a preset belongs to, and its label text around the
// share or anchor the spec carries.
const PRESET_TEXT = {
  hbai_relative_bhc: ["hbai", "HBAI relative low income, before housing costs"],
  hbai_relative_ahc: ["hbai", "HBAI relative low income, after housing costs"],
  hbai_absolute_bhc: ["hbai", "HBAI absolute low income (FYE 2025 anchor), before housing costs"],
  hbai_absolute_ahc: ["hbai", "HBAI absolute low income (FYE 2025 anchor), after housing costs"],
  hbai_absolute_fye2011_bhc: ["hbai", "Absolute low income (FYE 2011 anchor), before housing costs"],
  hbai_absolute_fye2011_ahc: ["hbai", "Absolute low income (FYE 2011 anchor), after housing costs"],
  hbai_relative_bhc_40: ["hbai", "HBAI relative low income, before housing costs"],
  hbai_relative_bhc_50: ["hbai", "HBAI relative low income, before housing costs"],
  hbai_relative_bhc_70: ["hbai", "HBAI relative low income, before housing costs"],
  hbai_relative_ahc_40: ["hbai", "HBAI relative low income, after housing costs"],
  hbai_relative_ahc_50: ["hbai", "HBAI relative low income, after housing costs"],
  hbai_relative_ahc_70: ["hbai", "HBAI relative low income, after housing costs"],
  cpa2010_relative: ["statutory", "Child Poverty Act 2010: relative low income (children)"],
  cpa2010_absolute: ["statutory", "Child Poverty Act 2010: absolute low income (children)"],
  cpa2010_combined_low_income: [
    "statutory",
    "Child Poverty Act 2010: low income and material deprivation, low-income leg only (children)",
  ],
  scotland2017_relative: [
    "statutory",
    "Child Poverty (Scotland) Act 2017: relative poverty (children in Scotland)",
  ],
  scotland2017_absolute: [
    "statutory",
    "Child Poverty (Scotland) Act 2017: absolute poverty (children in Scotland)",
  ],
  scotland2017_combined_low_income: [
    "statutory",
    "Child Poverty (Scotland) Act 2017: low income and material deprivation, low-income leg only",
  ],
  smc_style: ["alternative", "Social Metrics Commission-style measure (approximation)"],
  mis_below: ["alternative", "Below the Minimum Income Standard (approximation)"],
  mis_below_75: ["alternative", "Well below the Minimum Income Standard (approximation)"],
  destitution_income: [
    "alternative",
    "Income below the JRF destitution thresholds, income criterion only (approximation)",
  ],
  energy_burden_10pct: ["alternative", "Energy cost burden (approximation)"],
  lilee_low_income_leg: ["alternative", "LILEE low-income leg (approximation)"],
  pre_tax_benefit: ["counterfactual", "Before taxes and state support, at the HBAI relative BHC line"],
};

const percent = (share) => `${Math.round(share * 100 * 10) / 10}%`;

/** The display label of a UK preset, with its share from the reference data. */
export function ukPresetLabel(key, refData) {
  const [, text] = PRESET_TEXT[key];
  const spec = defaultUkSpecForPreset(key, refData);
  if (spec.threshold_structure === "median_share" && spec.anchor === "contemporary") {
    return `${text} (${percent(spec.median_share)} of median)`;
  }
  if (spec.threshold_structure === "budget_standard") {
    return spec.budget_share === 1 ? text : `${text} (${percent(spec.budget_share)} of budget)`;
  }
  if (spec.threshold_structure === "expenditure_share") {
    return `${text} (energy spending above ${percent(spec.expenditure_share_limit)} of income)`;
  }
  return text;
}

// Presets whose results are labelled approximations (feasibility A in
// design 2.3); a test checks this list against ukSpecIsApproximation.
export const UK_APPROXIMATE_PRESETS = Object.freeze([
  "cpa2010_combined_low_income",
  "scotland2017_combined_low_income",
  "smc_style",
  "mis_below",
  "mis_below_75",
  "destitution_income",
  "energy_burden_10pct",
  "lilee_low_income_leg",
]);

export const UK_PRESETS = Object.freeze(
  Object.fromEntries(
    UK_PRESET_KEYS.map((key) => [
      key,
      Object.freeze({
        key,
        group: PRESET_TEXT[key][0],
        approximation: UK_APPROXIMATE_PRESETS.includes(key),
        fixedLineFrom: UK_PRESET_META[key]?.fixed_line_from ?? null,
        label: (refData) => ukPresetLabel(key, refData),
        apply: (refData) => defaultUkSpecForPreset(key, refData),
      }),
    ]),
  ),
);

// The preset the workbench opens on: DWP's child poverty headline is AHC.
export const UK_DEFAULT_PRESET = "hbai_relative_ahc";

// The presets the guided wizard shows first.
export const UK_TOP_PRESETS = Object.freeze([
  "hbai_relative_ahc",
  "hbai_relative_bhc",
  "hbai_absolute_ahc",
  "hbai_absolute_bhc",
  "hbai_absolute_fye2011_ahc",
  "scotland2017_relative",
  "smc_style",
  "mis_below",
]);

/** The presets of one group ("hbai", "statutory", ...), in table order. */
export function ukPresetsInGroup(group) {
  return UK_PRESET_KEYS.filter((key) => UK_PRESETS[key].group === group);
}
