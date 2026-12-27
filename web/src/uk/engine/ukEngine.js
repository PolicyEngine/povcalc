/**
 * Client-side UK poverty evaluator matching povcalc/uk/engine.py.
 *
 * Like the US engine, the specification has no measure-named fields: every
 * published UK measure is a preset over the atomic rules of design section
 * 2.1, evaluated on a columnar unit bundle (section 3.5) under the semantics
 * of section 4. Every policy or statistical number (shares, equivalence
 * weights, lines, deflators, budgets, weeks per year) comes from refData,
 * which has the shape of Amendment A2.3 (web/public/data/uk/reference.json,
 * or a fixture's fixture_ref). Floating-point operations follow the Python
 * engine's order so the two classify every unit alike.
 */
import { UK_BUNDLE_YEARS } from "../lib/ukBundleYears.js";

// ---------------------------------------------------------------------------
// Specification grammar (design 2.1)

// Axis 2a: market and private income.
const AXIS_2A_FLAGS = [
  "include_employment_income",
  "include_self_employment_income",
  "include_investment_income",
  "include_private_pension_income",
  "include_private_transfers",
];
// Axis 2b: state support.
const AXIS_2B_FLAGS = [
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
];
// Axis 2c: direct taxes and other HBAI deductions.
const AXIS_2C_FLAGS = [
  "deduct_income_tax",
  "deduct_national_insurance",
  "deduct_council_tax",
  "deduct_pension_contributions",
  "deduct_student_loan_repayments",
  "deduct_maintenance_paid",
];

/** Every flag that switches a bundle column group on or off (A2.4). */
export const UK_COMPONENT_FLAGS = Object.freeze([
  ...AXIS_2A_FLAGS,
  ...AXIS_2B_FLAGS,
  ...AXIS_2C_FLAGS,
]);
export const UK_STATE_SUPPORT_FLAGS = Object.freeze([...AXIS_2B_FLAGS]);
export const UK_DEDUCTION_FLAGS = Object.freeze([...AXIS_2C_FLAGS]);
const COMPONENT_FLAG_SET = new Set(UK_COMPONENT_FLAGS);

const COST_FLAGS = [
  "deduct_childcare",
  "deduct_energy_costs",
  "add_liquid_assets",
];

export const UK_BOOLEAN_FIELDS = Object.freeze([
  ...UK_COMPONENT_FLAGS,
  "reset_negative_bhc_to_zero",
  ...COST_FLAGS,
]);

export const UK_NATIONS = Object.freeze([
  "england",
  "scotland",
  "wales",
  "northern_ireland",
]);
// The 12 ITL1 Region enum names in policyengine-uk (design 3.4).
export const UK_REGIONS = Object.freeze([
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
]);

/** Allowed values of every enumerated field; the first is the default. */
export const UK_SPEC_ENUMS = Object.freeze({
  unit: ["household", "benefit_unit"],
  universe: ["all", "children", "working_age", "pensioners"],
  geography: ["uk", ...UK_NATIONS, ...UK_REGIONS],
  housing_costs: ["none", "hbai", "hbai_plus_mortgage_capital"],
  threshold_structure: ["median_share", "budget_standard", "expenditure_share"],
  anchor: ["contemporary", "fye2025", "fye2011", "bundle_year"],
  median_source: ["model", "published"],
  median_geography: ["uk", "same_as_geography"],
  inflation_index: ["hbai_deflator", "cpi", "cpih", "rpi", "hci", "awe"],
  equivalence_scale: [
    "modified_oecd",
    "modified_oecd_bhc",
    "modified_oecd_ahc",
    "oecd_original",
    "square_root",
    "per_capita",
    "none",
    "smc",
  ],
  budget_standard: ["mis", "destitution"],
  benefit_source: ["policyengine", "reported"],
});

// Smoothing windows the grammar allows (design 2.1).
export const UK_SMOOTHING_YEARS = Object.freeze([1, 3]);

// Domain bounds of the grammar (design 2.1): a median share in (0, 2], an
// expenditure share in (0, 1].
const MAX_MEDIAN_SHARE = 2;
const MAX_EXPENDITURE_SHARE = 1;

/**
 * The methods.json keys the presets and defaults read, the same as
 * PRESET_METHOD_KEYS in povcalc/uk/spec.py.
 */
export const UK_METHOD_KEYS = Object.freeze({
  headline: "headline_median_share",
  share_40: "deep_median_share_40",
  share_50: "deep_median_share_50",
  share_70: "broad_median_share_70",
  smc_share: "smc_median_share",
  smc_smoothing: "smc_smoothing_years",
  mis_75: "mis_below_75_budget_share",
  energy_burden: "energy_burden_share",
});

/** Read a method choice's value from refData.methods; throw if absent. */
export function ukMethodValue(refData, key) {
  const record = refData?.methods?.[key];
  const value =
    record !== null && typeof record === "object" ? record.value : record;
  if (value === undefined || value === null) {
    throw new Error(`UK reference data has no methods.${key}`);
  }
  return value;
}

const method = (refData, name) => ukMethodValue(refData, UK_METHOD_KEYS[name]);

/** The UKPovertyMeasure defaults: HBAI relative low income, BHC. */
export function ukBaseSpec(refData) {
  const spec = { name: "hbai_relative_bhc" };
  for (const [field, values] of Object.entries(UK_SPEC_ENUMS)) {
    spec[field] = values[0];
  }
  for (const flag of UK_COMPONENT_FLAGS) spec[flag] = true;
  spec.reset_negative_bhc_to_zero = true;
  for (const flag of COST_FLAGS) spec[flag] = false;
  spec.median_share = method(refData, "headline");
  spec.anchor_year = null;
  spec.median_smoothing_years = UK_SMOOTHING_YEARS[0];
  spec.budget_share = 1.0;
  spec.expenditure_share_limit = method(refData, "energy_burden");
  spec.threshold_multiplier = 1.0;
  return spec;
}

/** Every field of a UK spec, in a stable order (name first). */
export function ukSpecFields(refData) {
  return Object.keys(ukBaseSpec(refData));
}

// ---------------------------------------------------------------------------
// Presets (design 2.3 and Appendix A). Shares come from methods by key.

const AHC = { housing_costs: "hbai" };
const CHILDREN = { universe: "children" };
const SCOTTISH_CHILDREN = {
  universe: "children",
  geography: "scotland",
  ...AHC,
};
const share = (name) => (refData) => ({ median_share: method(refData, name) });
const withAhc = (overrides) => (refData) => ({
  ...overrides(refData),
  ...AHC,
});
const fixed = (overrides) => () => overrides;
const MIS = {
  threshold_structure: "budget_standard",
  budget_standard: "mis",
  deduct_childcare: true,
  equivalence_scale: "none",
  ...AHC,
};

const PRESET_OVERRIDES = {
  hbai_relative_bhc: fixed({}),
  hbai_relative_ahc: fixed(AHC),
  hbai_absolute_bhc: fixed({ anchor: "fye2025" }),
  hbai_absolute_ahc: fixed({ anchor: "fye2025", ...AHC }),
  hbai_absolute_fye2011_bhc: fixed({ anchor: "fye2011" }),
  hbai_absolute_fye2011_ahc: fixed({ anchor: "fye2011", ...AHC }),
  hbai_relative_bhc_40: share("share_40"),
  hbai_relative_ahc_40: withAhc(share("share_40")),
  hbai_relative_bhc_50: share("share_50"),
  hbai_relative_ahc_50: withAhc(share("share_50")),
  hbai_relative_bhc_70: share("share_70"),
  hbai_relative_ahc_70: withAhc(share("share_70")),
  cpa2010_relative: fixed(CHILDREN),
  cpa2010_absolute: fixed({ ...CHILDREN, anchor: "fye2011" }),
  cpa2010_combined_low_income: (refData) => ({
    ...CHILDREN,
    ...share("share_70")(refData),
  }),
  scotland2017_relative: fixed(SCOTTISH_CHILDREN),
  scotland2017_absolute: fixed({ ...SCOTTISH_CHILDREN, anchor: "fye2011" }),
  scotland2017_combined_low_income: (refData) => ({
    ...SCOTTISH_CHILDREN,
    ...share("share_70")(refData),
  }),
  smc_style: (refData) => ({
    housing_costs: "hbai_plus_mortgage_capital",
    deduct_childcare: true,
    include_disability_benefits: false,
    add_liquid_assets: true,
    equivalence_scale: "smc",
    median_share: method(refData, "smc_share"),
    median_smoothing_years: method(refData, "smc_smoothing"),
  }),
  mis_below: fixed(MIS),
  mis_below_75: (refData) => ({
    ...MIS,
    budget_share: method(refData, "mis_75"),
  }),
  destitution_income: fixed({
    threshold_structure: "budget_standard",
    budget_standard: "destitution",
    equivalence_scale: "none",
    ...AHC,
  }),
  energy_burden_10pct: fixed({ threshold_structure: "expenditure_share" }),
  lilee_low_income_leg: fixed({
    housing_costs: "hbai_plus_mortgage_capital",
    include_disability_benefits: false,
    deduct_energy_costs: true,
  }),
  pre_tax_benefit: fixed(
    Object.fromEntries(
      [...AXIS_2B_FLAGS, ...AXIS_2C_FLAGS].map((flag) => [flag, false]),
    ),
  ),
};

/** The UK preset keys, the same as UK_PRESETS in povcalc/uk/spec.py. */
export const UK_PRESET_KEYS = Object.freeze(Object.keys(PRESET_OVERRIDES));

// Presets that are approximations for a reason their fields do not show
// (UK_PRESET_APPROXIMATIONS in spec.py), presets evaluated at another
// preset's line (UK_PRESET_FIXED_LINE_FROM, Appendix A), and presets whose
// line comes from their own spec with some fields changed
// (UK_PRESET_LINE_OVERRIDES: LILEE's line is set before energy costs).
export const UK_PRESET_META = Object.freeze({
  cpa2010_combined_low_income: {
    approximation:
      "Low-income leg only. The statutory measure also requires material deprivation, which the data do not hold.",
  },
  scotland2017_combined_low_income: {
    approximation:
      "Low-income leg only. The statutory measure also requires material deprivation, which the data do not hold.",
  },
  destitution_income: {
    approximation:
      "Income criterion of destitution only. JRF's definition also counts lacking essentials, which no household survey reproduces.",
  },
  smc_style: {
    approximation:
      "The Social Metrics Commission also counts people in overcrowded homes and people sleeping rough differently, and treats unrelated people in one household as separate sharing units. This version does none of these: everyone in a household shares.",
  },
  lilee_low_income_leg: {
    approximation:
      "Low-income leg only: LILEE also requires an energy efficiency rating of band D or below. LILEE covers England; this line uses a UK median. LILEE deducts required fuel costs, equivalised with their own factors, where this deducts imputed spending on the income scale. LILEE's housing costs are rent and mortgage payments only, where this also deducts water, insurance and service charges.",
    line_overrides: { deduct_energy_costs: false },
  },
  pre_tax_benefit: { fixed_line_from: "hbai_relative_bhc" },
});

/** The spec of a named UK preset; throws for an unknown name. */
export function defaultUkSpecForPreset(preset, refData) {
  if (
    typeof preset !== "string" ||
    !Object.prototype.hasOwnProperty.call(PRESET_OVERRIDES, preset)
  ) {
    throw new RangeError(`No UK preset ${preset}`);
  }
  return {
    ...ukBaseSpec(refData),
    ...PRESET_OVERRIDES[preset](refData),
    name: preset,
  };
}

/** The preset a spec name derives from ("x" or "x_custom"), or null. */
export function ukPresetOfName(name) {
  if (typeof name !== "string") return null;
  const base = name.endsWith("_custom")
    ? name.slice(0, -"_custom".length)
    : name;
  return Object.prototype.hasOwnProperty.call(PRESET_OVERRIDES, base)
    ? base
    : null;
}

// ---------------------------------------------------------------------------
// Validation (design 2.1 rules, as notices instead of exceptions)

function hcVariant(housingCosts) {
  return housingCosts === "none" ? "bhc" : "ahc";
}

/** Why the published HBAI median does not fit ``spec`` (empty if it does). */
export function ukPublishedMedianProblems(spec) {
  const problems = [];
  for (const flag of UK_COMPONENT_FLAGS) {
    if (spec[flag] !== true) problems.push(`${flag} differs from HBAI`);
  }
  if (spec.reset_negative_bhc_to_zero !== true) {
    problems.push("reset_negative_bhc_to_zero differs from HBAI");
  }
  for (const flag of COST_FLAGS) {
    if (spec[flag] !== false) problems.push(`${flag} differs from HBAI`);
  }
  if (spec.unit !== "household") problems.push("unit must be household");
  if (spec.housing_costs !== "none" && spec.housing_costs !== "hbai") {
    problems.push("housing_costs must be none or hbai");
  }
  if (!String(spec.equivalence_scale).startsWith("modified_oecd")) {
    problems.push("equivalence_scale must be modified OECD");
  } else if (spec.equivalence_scale !== "modified_oecd") {
    const forced = spec.equivalence_scale.slice("modified_oecd_".length);
    if (forced !== hcVariant(spec.housing_costs)) {
      problems.push("the modified OECD variant must match housing_costs");
    }
  }
  if (spec.median_geography !== "uk") {
    problems.push("median_geography must be uk");
  }
  return problems;
}

function positiveNumber(value, upper) {
  if (typeof value === "boolean" || value === null || value === "") {
    return null;
  }
  const number = Number(value);
  if (!Number.isFinite(number) || number <= 0) return null;
  if (upper !== undefined && number > upper) return null;
  return number;
}

/**
 * Apply the validation rules of design 2.1 (as UKPovertyMeasure's
 * __post_init__ enforces them) to ``spec``: every invalid value falls back
 * to its default and adds a notice, as the US browser does for settings it
 * cannot evaluate. Returns ``{ spec, notices }``.
 */
export function normalizeUkSpec(spec, refData) {
  const base = ukBaseSpec(refData);
  const out = { ...base, ...(spec || {}) };
  const notices = [];
  for (const [field, values] of Object.entries(UK_SPEC_ENUMS)) {
    if (!values.includes(out[field])) {
      notices.push(
        `povcalc UK has no ${field} option ${JSON.stringify(out[field])}, so it uses ${base[field]}.`,
      );
      out[field] = base[field];
    }
  }
  for (const field of UK_BOOLEAN_FIELDS) {
    if (typeof out[field] !== "boolean") {
      notices.push(
        `${field} must be true or false, so povcalc UK uses ${base[field]}.`,
      );
      out[field] = base[field];
    }
  }
  const median = positiveNumber(out.median_share, MAX_MEDIAN_SHARE);
  if (median === null) {
    notices.push(
      `The median share must be above 0 and at most ${MAX_MEDIAN_SHARE}, so povcalc UK uses the headline share.`,
    );
    out.median_share = base.median_share;
  } else {
    out.median_share = median;
  }
  const multiplier =
    typeof out.threshold_multiplier === "boolean" ||
    out.threshold_multiplier === null ||
    out.threshold_multiplier === ""
      ? NaN
      : Number(out.threshold_multiplier);
  if (!(Number.isFinite(multiplier) && multiplier >= 0)) {
    notices.push(
      "threshold_multiplier must be finite and nonnegative, so povcalc UK uses 1.",
    );
    out.threshold_multiplier = base.threshold_multiplier;
  } else {
    out.threshold_multiplier = multiplier;
  }
  const budget = positiveNumber(out.budget_share);
  if (budget === null) {
    notices.push(
      "budget_share must be finite and positive, so povcalc UK uses the full budget.",
    );
    out.budget_share = base.budget_share;
  } else {
    out.budget_share = budget;
  }
  const limit = positiveNumber(
    out.expenditure_share_limit,
    MAX_EXPENDITURE_SHARE,
  );
  if (limit === null) {
    notices.push(
      `expenditure_share_limit must be above 0 and at most ${MAX_EXPENDITURE_SHARE}, so povcalc UK uses the energy burden share.`,
    );
    out.expenditure_share_limit = base.expenditure_share_limit;
  } else {
    out.expenditure_share_limit = limit;
  }
  const smoothing = Number(out.median_smoothing_years);
  if (
    typeof out.median_smoothing_years === "boolean" ||
    !UK_SMOOTHING_YEARS.includes(smoothing)
  ) {
    notices.push(
      `median_smoothing_years must be one of ${UK_SMOOTHING_YEARS.join(" or ")}, so povcalc UK uses ${base.median_smoothing_years}.`,
    );
    out.median_smoothing_years = base.median_smoothing_years;
  } else {
    out.median_smoothing_years = smoothing;
  }
  if (out.anchor === "bundle_year") {
    const year = Number(out.anchor_year);
    if (
      out.anchor_year === null ||
      typeof out.anchor_year === "boolean" ||
      !UK_BUNDLE_YEARS.includes(year)
    ) {
      notices.push(
        `A bundle-year anchor needs anchor_year among ${UK_BUNDLE_YEARS.join(", ")}, so povcalc UK uses the contemporary median.`,
      );
      out.anchor = "contemporary";
      out.anchor_year = null;
    } else {
      out.anchor_year = year;
    }
  } else if (out.anchor_year !== null && out.anchor_year !== undefined) {
    notices.push(
      "anchor_year applies only to a bundle-year anchor, so povcalc UK ignores it.",
    );
    out.anchor_year = null;
  } else {
    out.anchor_year = null;
  }
  if (out.median_source === "published") {
    const problems = ukPublishedMedianProblems(out);
    if (problems.length > 0) {
      notices.push(
        `The published HBAI median describes HBAI household income only (${problems.join("; ")}), so povcalc UK uses the model median.`,
      );
      out.median_source = "model";
    }
  }
  if (
    out.median_smoothing_years !== 1 &&
    !(out.anchor === "contemporary" && out.median_source === "model")
  ) {
    notices.push(
      "Median smoothing applies only to a contemporary model median, so povcalc UK uses one year.",
    );
    out.median_smoothing_years = 1;
  }
  if (typeof out.name !== "string" || !out.name) out.name = "custom";
  return { spec: out, notices };
}

/** Why results under ``spec`` are approximations (R8); empty if not. */
export function ukApproximationNotices(spec, refData = null) {
  const notes = [];
  if (spec.equivalence_scale === "smc") {
    notes.push("SMC-style equivalence scale (approximation).");
  }
  if (spec.add_liquid_assets) {
    notes.push("Liquid assets count as resources (approximation).");
  }
  if (spec.housing_costs === "hbai_plus_mortgage_capital") {
    notes.push(
      "Housing costs include mortgage capital repayment (approximation).",
    );
  }
  if (spec.threshold_structure === "budget_standard") {
    notes.push(
      `${String(spec.budget_standard).toUpperCase()} budget-standard comparison on modelled incomes and household types (approximation).`,
    );
  }
  if (spec.threshold_structure === "expenditure_share") {
    notes.push(
      "Energy burden from imputed actual energy spending, not required fuel costs (approximation).",
    );
  }
  if (spec.deduct_energy_costs) {
    notes.push(
      "Income after imputed actual energy spending (LILEE low-income leg approximation).",
    );
  }
  const preset = ukMatchingPreset(spec, refData);
  const extra = preset ? UK_PRESET_META[preset]?.approximation : null;
  if (extra) notes.push(extra);
  return notes;
}

/**
 * Whether results under ``spec`` are labelled approximations (R8). Without
 * ``refData`` only the fields count, not a preset-level reason.
 */
export function ukSpecIsApproximation(spec, refData = null) {
  return ukApproximationNotices(spec, refData).length > 0;
}

/**
 * The preset ``spec`` is, or null: its name names a preset ("x" or
 * "x_custom") and it equals that preset in every field but the name, as
 * UKPovertyMeasure.matching_preset decides. Behaviour attached to a preset
 * (a fixed line, a preset-level approximation) follows its fields.
 */
export function ukMatchingPreset(spec, refData) {
  const preset = ukPresetOfName(spec?.name);
  if (!preset || !refData) return null;
  const base = defaultUkSpecForPreset(preset, refData);
  for (const [field, value] of Object.entries(base)) {
    if (field !== "name" && spec[field] !== value) return null;
  }
  return preset;
}

/**
 * The preset whose fields ``spec`` has, whatever its name, or null. A preset
 * held at another line counts only when it is ``basePreset``: the same
 * fields reached from another measure float their own line.
 */
export function ukPresetWithFields(spec, refData, basePreset = null) {
  const floats = (key) =>
    !UK_PRESET_META[key]?.fixed_line_from && !UK_PRESET_META[key]?.line_overrides;
  return (
    [basePreset, ...UK_PRESET_KEYS.filter(floats)].find(
      (key) => key && ukMatchingPreset({ ...spec, name: key }, refData) === key,
    ) ?? null
  );
}

/**
 * The spec whose own line ``spec`` is held at, or null, as
 * UKPovertyMeasure.line_spec decides: a preset held at another line keeps
 * it when only the reporting group or, with a UK median, the reporting
 * geography changes.
 */
export function ukLineSpec(spec, refData) {
  const preset = ukPresetOfName(spec?.name);
  const meta = preset ? UK_PRESET_META[preset] : null;
  if (!refData || !(meta?.fixed_line_from || meta?.line_overrides)) return null;
  const base = defaultUkSpecForPreset(preset, refData);
  const reporting = { universe: base.universe };
  if (spec.median_geography === "uk") reporting.geography = base.geography;
  if (ukMatchingPreset({ ...spec, ...reporting }, refData) === null) return null;
  return meta.fixed_line_from
    ? defaultUkSpecForPreset(meta.fixed_line_from, refData)
    : { ...base, ...meta.line_overrides, name: `${preset}_line` };
}

// ---------------------------------------------------------------------------
// Resources (design 4.1)

// Bundle columns deducted after housing costs (section 3.5).
const AHC_COLUMNS = ["rent", "water", "mortint", "strins", "svc"];

// The benefit groups with reported receipt (REPORTED_GROUPS in bundle.py):
// each has a rep_ (reported) and a mod_ (modelled) column.
export const UK_REPORTED_GROUPS = Object.freeze([
  "sp",
  "uc",
  "legacy",
  "pc",
  "cb",
  "carer",
  "cts",
]);

/** The unit table ``spec.unit`` selects, or null if the bundle lacks it. */
export function ukUnitTable(bundle, spec) {
  const table =
    spec.unit === "benefit_unit" ? bundle.benefit_unit : bundle.household;
  const weights = table?.w_all;
  return weights && (Array.isArray(weights) || ArrayBuffer.isView(weights))
    ? table
    : null;
}

function addColumn(target, column, sign) {
  for (let i = 0; i < target.length; i++) target[i] += sign * column[i];
}

/**
 * The column -> { flag, sign } map of A2.4. reference.json nests it under
 * component_groups.groups beside descriptive keys; a bare map (as in the
 * fixtures) is read as is. Entries without a sign are not column groups.
 */
export function ukComponentGroups(refData) {
  let groups = refData?.component_groups;
  if (!groups || typeof groups !== "object") {
    throw new Error("UK reference data has no component_groups");
  }
  if (groups.groups && typeof groups.groups === "object") groups = groups.groups;
  return Object.fromEntries(
    Object.entries(groups).filter(
      ([, entry]) => entry && typeof entry === "object" && "sign" in entry,
    ),
  );
}

/**
 * Annual resources per unit under ``spec`` (already normalised), in £.
 * Returns ``{ bhc, burden, res, notices }``: ``bhc`` after the zero reset,
 * ``burden`` after housing costs where the spec deducts them (the income the
 * energy burden divides by), ``res`` after every section 4.1 cost.
 */
export function computeUkResources(bundle, table, spec, refData) {
  const n = table.w_all.length;
  const notices = [];
  const missing = [];
  const bhc = new Float64Array(n);
  const groups = ukComponentGroups(refData);
  for (const [column, group] of Object.entries(groups)) {
    const flag = group.flag;
    // A flag that names no spec field (null, "always") is always on.
    if (COMPONENT_FLAG_SET.has(flag) && spec[flag] === false) continue;
    const values = table[column];
    if (!values) {
      missing.push(column);
      continue;
    }
    addColumn(bhc, values, Number(group.sign?.value ?? group.sign));
  }
  // The whole-pound rounding residual belongs to the household, not to any
  // one component, so removing a component leaves it in place (3.6 check 1).
  if (table.resid_bhc) addColumn(bhc, table.resid_bhc, 1);
  if (spec.benefit_source === "reported") {
    for (const name of UK_REPORTED_GROUPS) {
      // A group the spec leaves out has nothing to replace.
      if (spec[groups[name]?.flag] === false) continue;
      addColumn(bhc, table[`rep_${name}`], 1);
      addColumn(bhc, table[`mod_${name}`], -1);
    }
  }
  if (spec.reset_negative_bhc_to_zero) {
    for (let i = 0; i < n; i++) if (bhc[i] < 0) bhc[i] = 0;
  }
  const res = Float64Array.from(bhc);
  const subtract = (column, on) => {
    if (!on) return;
    if (!table[column]) missing.push(column);
    else addColumn(res, table[column], -1);
  };
  for (const column of AHC_COLUMNS) {
    subtract(column, spec.housing_costs !== "none");
  }
  subtract("mortcap", spec.housing_costs === "hbai_plus_mortgage_capital");
  const burden =
    spec.threshold_structure === "expenditure_share"
      ? Float64Array.from(res)
      : null;
  subtract("childcare", spec.deduct_childcare);
  subtract("energy", spec.deduct_energy_costs);
  if (spec.add_liquid_assets) {
    if (!table.liquid) missing.push("liquid");
    else addColumn(res, table.liquid, 1);
  }
  if (missing.length > 0) {
    notices.push(
      `The bundle has no ${missing.join(", ")} column, so povcalc UK counts it as zero.`,
    );
  }
  return { bhc, burden, res, notices };
}

// ---------------------------------------------------------------------------
// Equivalisation (design 4.2)

/**
 * The equivalence scale definition the spec selects: ``null`` for no
 * equivalisation, else ``{ weights, exponent, normalise, perCapita }``.
 * Modified OECD picks its BHC or AHC companion from ``housingCosts``
 * unless the scale names one. Every scale except the HBAI modified OECD
 * scale is normalised so a childless couple has factor 1, as the Python
 * engine does, so the reference-household line is comparable.
 */
export function ukScaleDefinition(refData, scale, housingCosts) {
  const scales = refData.equivalence_scales || {};
  const key = scale.startsWith("modified_oecd") ? "modified_oecd" : scale;
  const entry = scales[key];
  const normalise = key !== "modified_oecd";
  if (!entry) {
    if (scale === "none") return null;
    if (scale === "per_capita") {
      return { weights: null, exponent: 1, normalise, perCapita: true };
    }
    throw new Error(`UK reference data has no ${scale} equivalence scale`);
  }
  const variant =
    scale === "modified_oecd_bhc"
      ? "bhc"
      : scale === "modified_oecd_ahc"
        ? "ahc"
        : hcVariant(housingCosts);
  const weights = entry[variant] || entry.any;
  if (!weights) {
    throw new Error(`UK reference data has no ${scale} ${variant} weights`);
  }
  const exponent =
    entry.form === "power" ? Number(entry.exponent?.value ?? entry.exponent) : 1;
  return { weights, exponent, normalise, perCapita: false };
}

const weightValue = (w) => Number(w?.value ?? w);

/**
 * Equivalence factor of a unit with ``nAdult`` HBAI adults and the given
 * children: ``first_adult + other_adult * max(adults - 1, 0) +
 * child_14_plus * n14p + child_under_14 * nu14`` (policyengine-uk's
 * household_equivalisation formula), raised to the exponent for a power
 * scale and divided by the childless couple's factor when normalised.
 */
export function ukEquivalenceFactor(
  definition,
  nAdult,
  nChildUnder14,
  nChild14Plus,
) {
  if (definition === null) return 1;
  if (definition.perCapita) {
    const people = nAdult + nChildUnder14 + nChild14Plus;
    return definition.normalise ? people / 2 : people;
  }
  const w = definition.weights;
  const first = weightValue(w.first_adult);
  const other = weightValue(w.other_adult);
  let total =
    first +
    other * Math.max(nAdult - 1, 0) +
    weightValue(w.child_14_plus) * nChild14Plus +
    weightValue(w.child_under_14) * nChildUnder14;
  let couple = first + other;
  if (definition.exponent !== 1) {
    total = total ** definition.exponent;
    couple = couple ** definition.exponent;
  }
  return definition.normalise ? total / couple : total;
}

// ---------------------------------------------------------------------------
// Weighted median (design 4.2: microdf's inverse CDF, no interpolation)

export const UK_MEDIAN_CONVENTIONS = Object.freeze(["inverse_cdf"]);

// The smallest value whose cumulative weight reaches half the total, by
// three-way quickselect: expected linear time, no full sort, and ties
// resolve exactly as a sort would. ``values`` and ``weights`` (the first
// ``count`` entries, all weights positive) are reordered in place. Weights
// are integers in the bundles, so 2 * cum >= total is exact.
function selectMedian(values, weights, count) {
  let total = 0;
  for (let i = 0; i < count; i++) total += weights[i];
  if (!(total > 0)) return null;
  const v = values;
  const w = weights;
  let lo = 0;
  let hi = count; // working range [lo, hi)
  let below = 0; // weight of values known to sit below the range
  while (hi > lo) {
    const pivot = v[lo + ((hi - lo) >> 1)];
    // Partition [lo, hi) into < pivot, == pivot, > pivot.
    let lt = lo;
    let i = lo;
    let gt = hi;
    let wLess = 0;
    let wEqual = 0;
    while (i < gt) {
      const x = v[i];
      const xw = w[i];
      if (x < pivot) {
        wLess += xw;
        v[i] = v[lt];
        w[i] = w[lt];
        v[lt] = x;
        w[lt] = xw;
        lt++;
        i++;
      } else if (x > pivot) {
        gt--;
        v[i] = v[gt];
        w[i] = w[gt];
        v[gt] = x;
        w[gt] = xw;
      } else {
        wEqual += xw;
        i++;
      }
    }
    if (2 * (below + wLess) >= total) {
      hi = lt;
    } else if (2 * (below + wLess + wEqual) >= total) {
      return pivot;
    } else {
      below += wLess + wEqual;
      lo = gt;
    }
  }
  return null;
}

/**
 * Weighted median of ``values`` under ``weights`` by ``convention``
 * ("inverse_cdf"): zero-weight entries are dropped and the median is the
 * smallest value whose cumulative weight is at least half the total.
 * Returns null when no entry has positive weight.
 */
export function weightedMedian(values, weights, convention = "inverse_cdf") {
  if (!UK_MEDIAN_CONVENTIONS.includes(convention)) {
    throw new RangeError(`No median convention ${convention}`);
  }
  if (values.length !== weights.length) {
    throw new RangeError("values and weights differ in length");
  }
  const v = new Float64Array(values.length);
  const w = new Float64Array(values.length);
  let count = 0;
  for (let i = 0; i < values.length; i++) {
    const weight = Number(weights[i]);
    if (weight > 0) {
      v[count] = Number(values[i]);
      w[count] = weight;
      count++;
    }
  }
  return selectMedian(v, w, count);
}

// ---------------------------------------------------------------------------
// Reference tables

function finiteOrNull(value) {
  const raw = value !== null && typeof value === "object" ? value.value : value;
  if (raw === null || raw === undefined || raw === "") return null;
  const number = Number(raw);
  return Number.isFinite(number) ? number : null;
}

/**
 * Ratio of the ``index`` level in ``toYear`` to ``fromYear`` (HBAI deflators
 * pick BHCYRDEF or AHCYRDEF by ``housingCosts``), or null if either year is
 * missing from the series.
 */
export function ukInflationFactor(
  refData,
  index,
  fromYear,
  toYear,
  housingCosts,
) {
  const entry = refData.inflation_indices?.[index];
  const series = entry?.[hcVariant(housingCosts)] || entry?.any;
  const from = finiteOrNull(series?.[String(fromYear)]);
  const to = finiteOrNull(series?.[String(toYear)]);
  if (from === null || to === null || from === 0) return null;
  return to / from;
}

function projectionNotice(refData, index, years) {
  const start = finiteOrNull(refData.inflation_indices?.[index]?.projection_from);
  if (start === null || years.length === 0) return null;
  return Math.max(...years) >= start
    ? `${index} values from ${start} are projections (OBR forecast).`
    : null;
}

// ---------------------------------------------------------------------------
// Evaluation

const UNIVERSE_WEIGHTS = {
  all: "w_all",
  children: "w_child",
  working_age: "w_wa",
  pensioners: "w_pen",
};

// Breakdown name -> bundle code column (codes listed under bundle.codes).
const BREAKDOWNS = {
  by_country: "country",
  by_region: "region",
  by_tenure: "tenure",
  by_family_type: "famtype",
  by_work_status: "work",
};

function codeList(bundle, column) {
  const codes = bundle.codes?.[column];
  return Array.isArray(codes) ? codes : [];
}

// A 0/1 mask over units for a geography, or null for the whole UK. Codes
// resolve by name through bundle.codes, never by position.
function geographyMask(bundle, table, geography) {
  if (geography === "uk") return { mask: null };
  const nation = UK_NATIONS.includes(geography);
  const column = nation ? "country" : "region";
  const name = nation ? geography.toUpperCase() : geography;
  const code = codeList(bundle, column).indexOf(name);
  const values = table[column];
  if (code < 0 || !values) {
    return {
      error: `The bundle has no ${column} code for ${geography}, so povcalc UK cannot restrict to it.`,
    };
  }
  const mask = new Uint8Array(table.w_all.length);
  for (let i = 0; i < mask.length; i++) mask[i] = values[i] === code ? 1 : 0;
  return { mask };
}

// Resources, factors, equivalised resources and masks for one bundle under
// a normalised spec, or { error }.
function prepareUnits(bundle, spec, refData) {
  const table = ukUnitTable(bundle, spec);
  if (!table) {
    return {
      error:
        spec.unit === "benefit_unit"
          ? "The benefit-unit table is not loaded for this year, so povcalc UK cannot evaluate benefit-unit measures."
          : "The bundle has no household table.",
    };
  }
  if (spec.benefit_source === "reported") {
    const year = bundle.year;
    const held = UK_REPORTED_GROUPS.every(
      (name) => table[`rep_${name}`] && table[`mod_${name}`],
    );
    if (year !== bundle.base_year || !held) {
      return {
        error: `Reported benefit receipt exists only for the base year ${bundle.base_year}, so povcalc UK cannot use it for ${year}.`,
      };
    }
  }
  const geo = geographyMask(bundle, table, spec.geography);
  if (geo.error) return { error: geo.error };
  const { burden, res, notices } = computeUkResources(
    bundle,
    table,
    spec,
    refData,
  );
  const definition = ukScaleDefinition(
    refData,
    spec.equivalence_scale,
    spec.housing_costs,
  );
  const n = table.w_all.length;
  const factor = new Float64Array(n);
  const eq = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    factor[i] = ukEquivalenceFactor(
      definition,
      table.n_adult[i],
      table.n_ch_u14[i],
      table.n_ch_14p[i],
    );
    eq[i] = res[i] / (factor[i] > 0 ? factor[i] : 1);
  }
  const medianMask = spec.median_geography === "uk" ? null : geo.mask;
  return {
    table,
    n,
    burden,
    res,
    eq,
    factor,
    mask: geo.mask,
    medianMask,
    notices,
  };
}

function modelMedian(prepared, refData) {
  const { table, eq, n, medianMask } = prepared;
  const values = new Float64Array(n);
  const weights = new Float64Array(n);
  let count = 0;
  const w = table.w_all;
  for (let i = 0; i < n; i++) {
    if (w[i] > 0 && (medianMask === null || medianMask[i])) {
      values[count] = eq[i];
      weights[count] = w[i];
      count++;
    }
  }
  const convention = refData.methods?.median_convention
    ? ukMethodValue(refData, "median_convention")
    : UK_MEDIAN_CONVENTIONS[0];
  if (!UK_MEDIAN_CONVENTIONS.includes(convention)) {
    throw new RangeError(`No median convention ${convention}`);
  }
  return selectMedian(values, weights, count);
}

function medianOfYear(bundle, year, spec, refData, bundlesByYear) {
  const other = bundlesByYear?.[year] ?? bundlesByYear?.[String(year)];
  if (!other) return { missing: true };
  const prep = prepareUnits(other, spec, refData);
  if (prep.error) return { error: prep.error };
  return { median: modelMedian(prep, refData) };
}

// The line for the reference household in annual equivalised £ (with
// threshold_multiplier) and the median the result reports, or { error }.
// Mirrors _median_line in povcalc/uk/engine.py.
function medianLine(bundle, prepared, spec, refData, bundlesByYear) {
  const year = bundle.year;
  const weeks = Number(ukMethodValue(refData, "weeks_per_year"));
  const variant = hcVariant(spec.housing_costs);
  const share = spec.median_share;
  const lines = refData.medians_and_lines || {};
  const modelMedianValue = modelMedian(prepared, refData);
  const notices = [];
  const indexYears = [];
  const info = { median: modelMedianValue, median_years: [year] };
  if (spec.anchor === "contemporary" && spec.median_source === "published") {
    const published = finiteOrNull(
      lines.published_median_week?.[variant]?.[String(year)],
    );
    if (published === null) {
      return {
        error: `HBAI publishes no ${variant.toUpperCase()} median for ${bundle.fiscal_year_label ?? year}, so povcalc UK cannot use the published median.`,
      };
    }
    const median = published * weeks;
    info.median = median;
    info.line = share * median;
    info.line_source = "published_median";
  } else if (spec.anchor === "contemporary") {
    let median = modelMedianValue;
    if (spec.median_smoothing_years > 1) {
      const span = spec.median_smoothing_years;
      const entered = [];
      const deflated = [];
      for (let y = year - span + 1; y <= year; y++) {
        let m;
        if (y === year) {
          m = modelMedianValue;
        } else {
          const other = medianOfYear(bundle, y, spec, refData, bundlesByYear);
          if (other.missing) continue;
          if (other.error) return { error: other.error };
          const ratio = ukInflationFactor(
            refData,
            spec.inflation_index,
            y,
            year,
            spec.housing_costs,
          );
          if (ratio === null) {
            return {
              error: `povcalc UK has no ${spec.inflation_index} values to carry the ${y} median to ${year}.`,
            };
          }
          indexYears.push(y, year);
          m = other.median === null ? null : other.median * ratio;
        }
        // Nobody in the median geography that year.
        if (m === null) continue;
        entered.push(y);
        deflated.push(m);
      }
      let sum = 0;
      for (const m of deflated) sum += m;
      median = deflated.length > 0 ? sum / deflated.length : null;
      info.median_years = entered;
      if (entered.length < span) {
        notices.push(
          `Median averaged over ${entered.length} of ${span} years (${entered.join(", ")}): the other years are not loaded, do not exist or hold nobody in the area.`,
        );
      }
    }
    info.median = median;
    info.line = median === null ? null : share * median;
    info.line_source = "model";
  } else if (spec.anchor === "fye2025" || spec.anchor === "fye2011") {
    const anchorYear = Number(finiteOrNull(lines.anchor_year?.[spec.anchor]));
    const parameterLine = finiteOrNull(
      lines.absolute_line_week?.[spec.anchor]?.[variant]?.[String(year)],
    );
    const headline = method(refData, "headline");
    if (spec.inflation_index === "hbai_deflator" && parameterLine !== null) {
      // The policyengine-uk parameter line, so engine and model agree
      // exactly (3.6 check 5); other shares scale it.
      let line = parameterLine * weeks;
      if (share !== headline) line = (line * share) / headline;
      info.line = line;
      info.line_source = "published_absolute_line";
    } else {
      const anchorMedianWeek = finiteOrNull(
        lines.published_median_week?.[variant]?.[String(anchorYear)],
      );
      const ratio = ukInflationFactor(
        refData,
        spec.inflation_index,
        anchorYear,
        year,
        spec.housing_costs,
      );
      if (anchorMedianWeek === null || ratio === null) {
        return {
          error: `povcalc UK has no published ${spec.anchor} median or ${spec.inflation_index} values to carry it to ${year}.`,
        };
      }
      indexYears.push(anchorYear, year);
      info.line = share * (anchorMedianWeek * weeks) * ratio;
      info.line_source = "published_anchor_median";
    }
    info.anchor_year = anchorYear;
  } else {
    const anchorYear = spec.anchor_year;
    let anchorMedian = modelMedianValue;
    if (anchorYear !== year) {
      const other = medianOfYear(
        bundle,
        anchorYear,
        spec,
        refData,
        bundlesByYear,
      );
      if (other.missing) {
        return {
          error: `An anchor in ${anchorYear} needs that year's bundle, which is not loaded.`,
        };
      }
      if (other.error) return { error: other.error };
      anchorMedian = other.median;
    }
    if (anchorMedian === null) {
      return {
        error: `The ${anchorYear} bundle holds nobody in ${spec.geography}, so it gives no median to anchor to.`,
      };
    }
    const ratio = ukInflationFactor(
      refData,
      spec.inflation_index,
      anchorYear,
      year,
      spec.housing_costs,
    );
    if (ratio === null) {
      return {
        error: `povcalc UK has no ${spec.inflation_index} values to carry the ${anchorYear} median to ${year}.`,
      };
    }
    if (anchorYear !== year) indexYears.push(anchorYear, year);
    info.line = share * anchorMedian * ratio;
    info.line_source = "bundle_year_model_median";
    info.anchor_year = anchorYear;
  }
  if (info.line !== null) info.line *= spec.threshold_multiplier;
  const projection = projectionNotice(
    refData,
    spec.inflation_index,
    indexYears,
  );
  if (projection) notices.push(projection);
  return { info, notices };
}

// Per-unit budget-standard line (annual £, unequivalised) and coverage.
function budgetLines(bundle, table, spec, refData) {
  const year = String(bundle.year);
  const budgets = refData.budgets?.[spec.budget_standard]?.[year];
  if (!budgets) {
    return {
      error: `povcalc UK has no ${spec.budget_standard} budgets for ${bundle.fiscal_year_label ?? year}.`,
    };
  }
  const weeks = Number(ukMethodValue(refData, "weeks_per_year"));
  const labels = codeList(bundle, "mis_type");
  const byCode = labels.map((label, code) =>
    finiteOrNull(budgets[label] ?? budgets[String(code)]),
  );
  const published = refData.budget_formulas?.[spec.budget_standard]?.[year];
  const rule = published
    ? {
        first: finiteOrNull(published.first_adult),
        additional: finiteOrNull(published.additional_adult),
        child: finiteOrNull(published.child),
      }
    : null;
  const n = table.w_all.length;
  const lines = new Float64Array(n);
  const covered = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    const code = table.mis_type?.[i];
    let weekly = code >= 0 ? byCode[code] : null;
    if (weekly === undefined && code >= 0) {
      weekly = finiteOrNull(budgets[String(code)]);
    }
    if ((weekly === null || weekly === undefined) && rule) {
      // A standard with published amounts per adult and child covers every
      // household, not only the named family types.
      weekly =
        rule.first +
        rule.additional * Math.max(table.n_adult[i] - 1, 0) +
        rule.child * (table.n_ch_u14[i] + table.n_ch_14p[i]);
    }
    if (weekly === null || weekly === undefined) continue;
    covered[i] = 1;
    lines[i] = weekly * weeks * spec.budget_share * spec.threshold_multiplier;
  }
  return { lines, covered };
}

function elapsed(t0) {
  return Math.round((performance.now() - t0) * 10) / 10;
}

function contextNotices(bundle, spec, refData) {
  const notices = [];
  if (Array.isArray(bundle.notices)) notices.push(...bundle.notices.map(String));
  if (bundle.synthetic && notices.length === 0) {
    notices.push("Synthetic demonstration data: figures do not describe the UK.");
  }
  notices.push(...ukApproximationNotices(spec, refData));
  if (spec.add_liquid_assets && !bundle.synthetic) {
    notices.push("Savings are imputed from the Wealth and Assets Survey.");
  }
  if (spec.unit === "benefit_unit") {
    notices.push(
      "Benefit-unit measures are experimental: household-level items are allocated to the household head's benefit unit.",
    );
  }
  if (spec.geography !== "uk") {
    notices.push(
      "Sub-UK estimates rest on small samples; official regional figures are 3-year averages.",
    );
  }
  if (
    spec.threshold_structure === "median_share" &&
    spec.median_share <= method(refData, "share_40")
  ) {
    notices.push(
      "Very low incomes are poorly measured; read rates at the lowest line with caution.",
    );
  }
  if (bundle.base_year !== undefined && bundle.year !== bundle.base_year) {
    notices.push(
      `${bundle.fiscal_year_label ?? bundle.year} is a projection from the ${bundle.base_year} base year under current policy.`,
    );
  }
  return notices;
}

/**
 * Evaluate ``spec`` on a UK unit bundle. ``bundlesByYear`` supplies other
 * bundle years for bundle-year anchors and median smoothing; ``fixedLine``
 * (annual £ for the reference household, equivalised) replaces the
 * computed line, as counterfactuals with a fixed line need (design 4.4);
 * a preset held at another spec's line (ukLineSpec) takes that line by
 * default, as in Python. Returns the result object of design 4.3. A spec povcalc UK
 * cannot evaluate on this bundle returns ``available: false`` and a notice
 * where the Python engine raises.
 */
export function evaluateUkBundle(
  bundle,
  spec,
  refData,
  { bundlesByYear = null, fixedLine = null, returnUnits = false } = {},
) {
  const t0 = performance.now();
  const normalised = normalizeUkSpec(spec, refData);
  const s = normalised.spec;
  const notices = [...contextNotices(bundle, s, refData)];
  const year = bundle.year;
  const head = {
    measure: s.name,
    reference_year: year,
    fiscal_year_label: bundle.fiscal_year_label ?? null,
    synthetic: Boolean(bundle.synthetic),
    universe: s.universe,
    geography: s.geography,
    approximation: ukSpecIsApproximation(s, refData),
  };
  const addNotices = (list) => {
    for (const note of list) if (!notices.includes(note)) notices.push(note);
  };
  addNotices(normalised.notices);
  const unavailable = (notice) => ({
    ...head,
    available: false,
    n_units: 0,
    unavailable_notice: notice,
    notices: [...notices, notice],
    elapsed_ms: elapsed(t0),
  });

  const prepared = prepareUnits(bundle, s, refData);
  if (prepared.error) return unavailable(prepared.error);
  addNotices(prepared.notices);
  const { table, n, burden, res, eq, factor, mask } = prepared;
  const weeks = Number(ukMethodValue(refData, "weeks_per_year"));
  const scale = Number(bundle.weight_scale ?? 1);

  // Each unit compares ``compare[i] < lineU[i]``, as the Python engine does:
  // equivalised resources against the line, unequivalised resources
  // against a family budget, or the income share against energy spending.
  const structure = s.threshold_structure;
  let compare;
  let lineU;
  let threshold;
  let covered = null;
  let info = {
    median: null,
    line: null,
    median_years: null,
    line_source: null,
  };
  let lineMode = "floating";
  if (structure === "median_share") {
    const given = fixedLine !== null && fixedLine !== undefined;
    const held = given ? null : heldLine(bundle, s, refData, bundlesByYear);
    if (held?.error) return unavailable(held.error);
    if (held) {
      lineMode = "fixed";
      addNotices(held.notices);
      // The median shown is the one the line is a share of.
      info = { ...held.info, line_source: "fixed", line_from: held.from };
    } else if (given) {
      lineMode = "fixed";
      info = {
        median: modelMedian(prepared, refData),
        line: Number(fixedLine),
        median_years: null,
        line_source: "fixed",
      };
    } else {
      const ml = medianLine(bundle, prepared, s, refData, bundlesByYear);
      if (ml.error) return unavailable(ml.error);
      addNotices(ml.notices);
      info = ml.info;
    }
    compare = eq;
    lineU = null; // one line for every unit: info.line
    if (returnUnits) {
      threshold = new Float64Array(n);
      for (let i = 0; i < n; i++) threshold[i] = scaleLine(info.line, factor[i]);
    }
  } else if (fixedLine !== null && fixedLine !== undefined) {
    return unavailable(
      "A fixed line applies only to the median-share threshold structure.",
    );
  } else if (structure === "budget_standard") {
    const budget = budgetLines(bundle, table, s, refData);
    if (budget.error) return unavailable(budget.error);
    compare = res;
    lineU = budget.lines;
    threshold = lineU;
    covered = budget.covered;
    info.line_source = s.budget_standard;
  } else {
    if (!table.energy) {
      return unavailable(
        "The bundle has no energy column, so povcalc UK cannot compute an energy burden.",
      );
    }
    const limit = s.expenditure_share_limit * s.threshold_multiplier;
    compare = new Float64Array(n);
    // A household with no income is above any limit (DESNZ handbook 2026,
    // section 8.1).
    for (let i = 0; i < n; i++) {
      compare[i] = burden[i] > 0 ? limit * burden[i] : -Infinity;
    }
    lineU = Float64Array.from(table.energy);
    threshold = lineU;
    info.line_source = "expenditure_share";
  }

  const wAll = table.w_all;
  const weightOf = (name) => table[name] ?? null;
  const groups = {
    all: wAll,
    child: weightOf("w_child"),
    wa: weightOf("w_wa"),
    pen: weightOf("w_pen"),
    dis: weightOf("w_dis"),
    work: weightOf("w_inwork"),
    head: weightOf(UNIVERSE_WEIGHTS[s.universe]),
  };
  const wHead = groups.head;
  const scalarLine = lineU === null ? (info.line ?? NaN) : 0;

  // Pass 1: the universe, the poor, and the gap measures (headline group).
  const inUniverse = new Uint8Array(n);
  const poorFlags = new Uint8Array(n);
  let units = 0;
  let geoTotal = 0;
  let geoCovered = 0;
  let deep = 0;
  let near = 0;
  let fgt1 = 0;
  let fgt2 = 0;
  // Shares of a line mean nothing at a line of zero or less, so the gap,
  // deep and near measures are then not reported. An energy burden has no
  // such line: a household with no energy spending is simply not burdened.
  let ratios = true;
  for (let i = 0; i < n; i++) {
    const wa = wAll[i];
    if (!(wa > 0)) continue;
    if (mask !== null && !mask[i]) continue;
    geoTotal += wa;
    if (covered !== null && !covered[i]) continue;
    geoCovered += wa;
    units++;
    inUniverse[i] = 1;
    const value = compare[i];
    const line = lineU === null ? scalarLine : lineU[i];
    if (!(line > 0) && structure !== "expenditure_share") ratios = false;
    const wu = wHead ? wHead[i] : 0;
    if (2 * value < line) deep += wu;
    if (value < 2 * line) near += wu;
    if (!(value < line)) continue;
    poorFlags[i] = 1;
    if (line > 0) {
      const gap = Math.min(Math.max((line - Math.max(value, 0)) / line, 0), 1);
      fgt1 += wu * gap;
      fgt2 += wu * (gap * gap);
    }
  }
  // Pass 2: totals and poor totals per person group, one column at a time.
  const tot = {};
  const poorW = {};
  for (const [key, w] of Object.entries(groups)) {
    if (w === null) continue;
    let t = 0;
    let p = 0;
    for (let i = 0; i < n; i++) {
      if (inUniverse[i] === 0) continue;
      t += w[i];
      if (poorFlags[i] === 1) p += w[i];
    }
    tot[key] = t;
    poorW[key] = p;
  }
  // Pass 3: breakdowns of the headline group by code.
  const breakdowns = Object.entries(BREAKDOWNS).map(([key, column]) => {
    const labels = codeList(bundle, column);
    // DWP classes people by the family type of their own benefit unit and
    // poverty by the household's income, so a household measure takes the
    // first from the benefit-unit table.
    const byUnit =
      key === "by_family_type" &&
      s.unit === "household" &&
      Boolean(bundle.benefit_unit?.hh);
    const members = byUnit ? bundle.benefit_unit : table;
    const owner = byUnit ? members.hh : null;
    const weight = byUnit ? members[UNIVERSE_WEIGHTS[s.universe]] : wHead;
    const codes = members[column] ?? null;
    const cell = {
      key,
      codes,
      labels,
      tot: new Float64Array(labels.length),
      poor: new Float64Array(labels.length),
      units: new Float64Array(labels.length),
    };
    if (!codes || !weight) return cell;
    const size = labels.length;
    // Each household counts once in a cell, however many of its benefit
    // units fall there.
    const seen = owner === null ? null : labels.map(() => new Uint8Array(n));
    for (let j = 0; j < codes.length; j++) {
      const i = owner === null ? j : owner[j];
      if (inUniverse[i] === 0) continue;
      const code = codes[j];
      if (!(code >= 0 && code < size)) continue;
      cell.tot[code] += weight[j];
      if (poorFlags[i] === 1) cell.poor[code] += weight[j];
      if (seen !== null) {
        if (seen[code][i]) continue;
        seen[code][i] = 1;
      }
      cell.units[code] += 1;
    }
    return cell;
  });

  const pct = (p, t) => (t > 0 ? (p / t) * 100 : null);
  const groupPct = (key) =>
    groups[key] === null ? null : pct(poorW[key], tot[key]);
  const thousands = (w) => w / scale / 1000;
  const median = info.median;
  const line = info.line;
  const result = {
    ...head,
    available: true,
    notices,
    n_units: units,
    line_mode: lineMode,
    line_source: info.line_source ?? null,
    line_from: info.line_from ?? null,
    median_years: info.median_years ?? null,
    median_annual: median ?? null,
    line_annual: line ?? null,
    median_week: median === null || median === undefined ? null : median / weeks,
    line_week: line === null || line === undefined ? null : line / weeks,
    headline_pct: groupPct("head"),
    all_pct: groupPct("all"),
    child_pct: groupPct("child"),
    working_age_pct: groupPct("wa"),
    pensioner_pct: groupPct("pen"),
    poor_thousands: thousands(poorW.head ?? 0),
    child_poor_thousands: thousands(poorW.child ?? 0),
    universe_thousands: thousands(tot.head ?? 0),
    deep_50_pct: ratios && wHead ? pct(deep, tot.head) : null,
    near_200_pct: ratios && wHead ? pct(near, tot.head) : null,
    fgt1_pct: ratios && wHead ? pct(fgt1, tot.head) : null,
    fgt2_pct: ratios && wHead ? pct(fgt2, tot.head) : null,
    disabled_household_pct: groupPct("dis"),
    in_work_pct: groupPct("work"),
    covered_share:
      structure === "budget_standard"
        ? geoTotal > 0
          ? geoCovered / geoTotal
          : null
        : null,
  };
  for (const b of breakdowns) {
    const cells = {};
    if (b.codes) {
      b.labels.forEach((label, code) => {
        cells[label] = {
          pct: pct(b.poor[code], b.tot[code]),
          poor_thousands: thousands(b.poor[code]),
          universe_thousands: thousands(b.tot[code]),
          n_units: b.units[code],
        };
      });
    }
    result[b.key] = cells;
  }
  if (returnUnits) {
    result.unit_results = {
      resources: res,
      factor,
      equivalised: eq,
      threshold,
      poor: poorFlags,
      in_universe: inUniverse,
    };
  }
  result.elapsed_ms = elapsed(t0);
  return result;
}

// The line and median of the spec a preset is held at (ukLineSpec), null
// when it floats its own, or { error }.
function heldLine(bundle, spec, refData, bundlesByYear) {
  const source = ukLineSpec(spec, refData);
  if (source === null) return null;
  const prepared = prepareUnits(bundle, source, refData);
  if (prepared.error) return { error: prepared.error };
  const ml = medianLine(bundle, prepared, source, refData, bundlesByYear);
  return ml.error ? ml : { ...ml, from: source.name };
}

function scaleLine(line, factor) {
  return line === null ? NaN : line * factor;
}

/**
 * The line (annual £) a spec's preset is held at, or null when it floats
 * its own.
 */
export function ukFixedLineFor(bundle, spec, refData, options = {}) {
  const held = heldLine(bundle, spec, refData, options.bundlesByYear ?? null);
  return held?.info?.line ?? null;
}

/** Evaluate a named preset (its fixed line applied, as for any spec). */
export function evaluateUkPreset(bundle, preset, refData, options = {}) {
  return evaluateUkBundle(
    bundle,
    defaultUkSpecForPreset(preset, refData),
    refData,
    options,
  );
}
