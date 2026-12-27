/**
 * Browser versions of the UK decompositions in povcalc/uk/decompose.py, on
 * a loaded bundle: the BHC -> AHC bridge, the HBAI -> SMC-style Shapley
 * decomposition and the tax-benefit waterfall. Each states its line mode
 * (design 4.4) and reports rates for every person group. ``evaluate`` is
 * injectable so tests can pass a stub.
 */
import {
  defaultUkSpecForPreset,
  evaluateUkBundle,
} from "./ukEngine.js";

// The person groups every decomposition reports.
export const UK_DECOMPOSE_GROUPS = Object.freeze([
  "all_pct",
  "child_pct",
  "working_age_pct",
  "pensioner_pct",
]);

function rates(result) {
  if (!result.available) {
    throw new Error(result.unavailable_notice);
  }
  return Object.fromEntries(UK_DECOMPOSE_GROUPS.map((key) => [key, result[key]]));
}

// A group with nobody in it has no rate (null), so no change either.
function minus(after, before) {
  return after === null || before === null ? null : after - before;
}

function diff(after, before) {
  return Object.fromEntries(
    UK_DECOMPOSE_GROUPS.map((key) => [key, minus(after[key], before[key])]),
  );
}

// Run a sequence of specs (each with an optional fixed line) and return
// the steps with their rates and the change from the previous step.
function sequence(bundle, refData, steps, evaluate, bundlesByYear) {
  const out = [];
  let previous = null;
  for (const step of steps) {
    const result = evaluate(bundle, step.spec, refData, {
      bundlesByYear,
      fixedLine: step.fixedLine ?? null,
    });
    const value = rates(result);
    out.push({
      key: step.key,
      label: step.label,
      line_week: result.line_week,
      rates: value,
      change: previous === null ? null : diff(value, previous),
    });
    previous = value;
  }
  return out;
}

/**
 * Sequential waterfall from relative BHC to relative AHC (floating line at
 * the end): deduct housing costs at the BHC line and scale, switch to the
 * AHC companion scale, then recompute the median on the AHC distribution.
 * Exact at both ends: the first and last steps are the two presets.
 */
export function bhcToAhcBridge(
  bundle,
  refData,
  { bundlesByYear = null, evaluate = evaluateUkBundle } = {},
) {
  const bhc = defaultUkSpecForPreset("hbai_relative_bhc", refData);
  const ahc = defaultUkSpecForPreset("hbai_relative_ahc", refData);
  const start = evaluate(bundle, bhc, refData, { bundlesByYear });
  if (!start.available) throw new Error(start.unavailable_notice);
  const bhcLine = start.line_annual;
  const steps = sequence(
    bundle,
    refData,
    [
      { key: "bhc", label: "Relative low income, before housing costs", spec: bhc },
      {
        key: "deduct_housing_costs",
        label: "Deduct housing costs (BHC line and scale)",
        spec: { ...ahc, equivalence_scale: "modified_oecd_bhc", name: "bridge" },
        fixedLine: bhcLine,
      },
      {
        key: "ahc_scale",
        label: "Switch to the AHC equivalence scale (BHC line)",
        spec: { ...ahc, equivalence_scale: "modified_oecd_ahc", name: "bridge" },
        fixedLine: bhcLine,
      },
      { key: "ahc", label: "Recompute the median on AHC income", spec: ahc },
    ],
    evaluate,
    bundlesByYear,
  );
  const first = steps[0].rates;
  const last = steps.at(-1).rates;
  return { line_mode: "floating", steps, total: diff(last, first) };
}

// The six SMC factors (design 6, piece 4), each a set of spec fields taken
// from the smc_style preset.
const SMC_FACTORS = [
  ["childcare", ["deduct_childcare"]],
  ["disability_costs", ["include_disability_benefits"]],
  ["liquid_assets", ["add_liquid_assets"]],
  ["mortgage_capital", ["housing_costs"]],
  ["threshold_share_and_smoothing", ["median_share", "median_smoothing_years"]],
  ["equivalence_scale", ["equivalence_scale"]],
];

/**
 * Exact Shapley decomposition of smc_style minus hbai_relative_ahc over the
 * six SMC factors (64 coalitions, floating line in every coalition). The
 * factor values sum to the total change in every group.
 */
export function shapleyHbaiToSmc(
  bundle,
  refData,
  { bundlesByYear = null, evaluate = evaluateUkBundle } = {},
) {
  const start = defaultUkSpecForPreset("hbai_relative_ahc", refData);
  const target = defaultUkSpecForPreset("smc_style", refData);
  const factors = SMC_FACTORS.map(([key, fields]) => ({ key, fields }));
  let full = null;
  const values = shapleyValues(factors.length, (mask) => {
    const spec = { ...start, name: "shapley" };
    factors.forEach((factor, i) => {
      if (mask & (1 << i)) {
        for (const field of factor.fields) spec[field] = target[field];
      }
    });
    if (mask === (1 << factors.length) - 1) spec.name = "smc_style";
    if (mask === 0) spec.name = "hbai_relative_ahc";
    const result = evaluate(bundle, spec, refData, { bundlesByYear });
    if (mask === (1 << factors.length) - 1) full = result;
    return rates(result);
  });
  return {
    line_mode: "floating",
    // The years the SMC-style median averages, and why it is an
    // approximation, so a short window shows beside the split.
    median_years: full?.median_years ?? null,
    notices: [...(full?.notices ?? [])],
    start: values.start,
    end: values.end,
    total: diff(values.end, values.start),
    factors: factors.map((factor, i) => ({
      key: factor.key,
      fields: factor.fields,
      value: values.contributions[i],
    })),
  };
}

/**
 * Shapley values of ``count`` players, where ``valueOf(mask)`` returns the
 * group rates of a coalition (bit i set = player i in). Exported for tests.
 */
export function shapleyValues(count, valueOf) {
  const size = 1 << count;
  const cache = new Array(size);
  for (let mask = 0; mask < size; mask++) cache[mask] = valueOf(mask);
  const factorial = [1];
  for (let k = 1; k <= count; k++) factorial[k] = factorial[k - 1] * k;
  const bits = (mask) => {
    let c = 0;
    for (let m = mask; m; m &= m - 1) c++;
    return c;
  };
  const contributions = [];
  for (let i = 0; i < count; i++) {
    const total = Object.fromEntries(UK_DECOMPOSE_GROUPS.map((key) => [key, 0]));
    for (let mask = 0; mask < size; mask++) {
      if (mask & (1 << i)) continue;
      const s = bits(mask);
      const weight = (factorial[s] * factorial[count - s - 1]) / factorial[count];
      const withI = cache[mask | (1 << i)];
      const without = cache[mask];
      for (const key of UK_DECOMPOSE_GROUPS) {
        const change = minus(withI[key], without[key]);
        total[key] =
          change === null || total[key] === null
            ? null
            : total[key] + weight * change;
      }
    }
    contributions.push(total);
  }
  return { start: cache[0], end: cache[size - 1], contributions };
}

// The order state support and deductions enter the waterfall, the same as
// WATERFALL_ORDER in povcalc/uk/decompose.py: a step's size depends on it.
export const UK_WATERFALL_ORDER = Object.freeze([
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
  "include_inkind_benefits",
  "include_council_tax_support",
  "deduct_income_tax",
  "deduct_national_insurance",
  "deduct_council_tax",
  "deduct_pension_contributions",
  "deduct_student_loan_repayments",
  "deduct_maintenance_paid",
]);

/**
 * Fixed-line waterfall from pre_tax_benefit (market and private income,
 * private pensions included as in that preset) to HBAI net income, adding
 * each state support group and then each tax and deduction, at the
 * hbai_relative_bhc line. Exact at both ends: the first step is the
 * pre_tax_benefit preset and the last is hbai_relative_bhc.
 */
export function taxBenefitWaterfall(
  bundle,
  refData,
  { bundlesByYear = null, evaluate = evaluateUkBundle } = {},
) {
  const headline = defaultUkSpecForPreset("hbai_relative_bhc", refData);
  const baseline = evaluate(bundle, headline, refData, { bundlesByYear });
  if (!baseline.available) throw new Error(baseline.unavailable_notice);
  const fixedLine = baseline.line_annual;
  let spec = defaultUkSpecForPreset("pre_tax_benefit", refData);
  const steps = [{ key: "pre_tax_benefit", label: "Before taxes and state support", spec, fixedLine }];
  for (const flag of UK_WATERFALL_ORDER) {
    spec = { ...spec, [flag]: true, name: "waterfall" };
    steps.push({ key: flag, label: flag, spec, fixedLine });
  }
  steps[steps.length - 1].spec = { ...spec, name: "hbai_relative_bhc" };
  return {
    line_mode: "fixed",
    line_week: baseline.line_week,
    steps: sequence(bundle, refData, steps, evaluate, bundlesByYear),
    end: rates(baseline),
  };
}
