// Run with: node --test. The cases mirror piece 3's Python tests; their
// bundle and synthetic reference block live in
// tests/fixtures/uk/engine_cases.json so no number is typed here.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { test } from "node:test";
import {
  UK_COMPONENT_FLAGS,
  UK_PRESET_KEYS,
  UK_PRESET_META,
  UK_REPORTED_GROUPS,
  computeUkResources,
  ukComponentGroups,
  defaultUkSpecForPreset,
  evaluateUkBundle,
  evaluateUkPreset,
  normalizeUkSpec,
  ukEquivalenceFactor,
  ukFixedLineFor,
  ukInflationFactor,
  ukScaleDefinition,
  ukSpecIsApproximation,
  weightedMedian,
} from "./ukEngine.js";
import { UK_APPROXIMATE_PRESETS } from "../lib/ukPresets.js";

const FIXTURES = new URL("../../../../tests/fixtures/uk/", import.meta.url);
const CASES = JSON.parse(readFileSync(new URL("engine_cases.json", FIXTURES), "utf8"));
const REF = CASES.ref;
const TOL = 1e-9;

function withZeroColumns(bundle) {
  const copy = structuredClone(bundle);
  const n = copy.household.w_all.length;
  for (const column of CASES.zero_columns) {
    copy.household[column] ??= new Array(n).fill(0);
  }
  return copy;
}
const BUNDLE = withZeroColumns(CASES.bundle);
const N = BUNDLE.household.w_all.length;

function bundleFor(year, transform = (x) => x) {
  const copy = structuredClone(BUNDLE);
  copy.year = year;
  for (const column of CASES.zero_columns) {
    copy.household[column] = copy.household[column].map(transform);
  }
  return copy;
}

const spec = (preset, overrides = {}) => ({
  ...defaultUkSpecForPreset(preset, REF),
  ...overrides,
});

const close = (actual, expected, message) =>
  assert.ok(Math.abs(actual - expected) <= TOL, `${message}: ${actual} != ${expected}`);

test("weighted median is the inverse CDF on hand-computed cases", () => {
  for (const { values, weights, expected } of CASES.median_cases) {
    assert.equal(weightedMedian(values, weights, "inverse_cdf"), expected, JSON.stringify(values));
  }
  assert.throws(() => weightedMedian([1], [1], "linear"), RangeError);
});

test("weighted median matches a full sort on random inputs", () => {
  let seed = 7;
  const rand = () => {
    seed = (seed * 48271) % 2147483647;
    return seed / 2147483647;
  };
  for (let trial = 0; trial < 200; trial++) {
    const n = 1 + Math.floor(rand() * 40);
    const values = Array.from({ length: n }, () => Math.floor(rand() * 10));
    const weights = Array.from({ length: n }, () => Math.floor(rand() * 4));
    const pairs = values
      .map((v, i) => [v, weights[i]])
      .filter(([, w]) => w > 0)
      .sort((a, b) => a[0] - b[0]);
    const total = pairs.reduce((s, [, w]) => s + w, 0);
    let cum = 0;
    let expected = null;
    for (const [v, w] of pairs) {
      cum += w;
      if (2 * cum >= total) {
        expected = v;
        break;
      }
    }
    assert.equal(weightedMedian(values, weights), expected);
  }
});

test("equivalence factors for each composition and scale", () => {
  for (const c of CASES.factor_cases) {
    const definition = ukScaleDefinition(REF, c.scale, c.housing_costs);
    close(
      ukEquivalenceFactor(definition, c.n_adult, c.n_ch_u14, c.n_ch_14p),
      c.expected,
      JSON.stringify(c),
    );
  }
});

test("resources reproduce the HBAI identities, zero reset and negative AHC", () => {
  const table = BUNDLE.household;
  const run = (s) => computeUkResources(BUNDLE, table, normalizeUkSpec(s, REF).spec, REF);
  const pre = run(spec("hbai_relative_bhc", { reset_negative_bhc_to_zero: false }));
  assert.deepEqual(Array.from(pre.res), CASES.expected.bhc_pre);
  assert.deepEqual(Array.from(run(spec("hbai_relative_bhc")).res), CASES.expected.bhc);
  const ahc = run(spec("hbai_relative_ahc"));
  assert.deepEqual(Array.from(ahc.res), CASES.expected.ahc);
  assert.ok(ahc.res.some((x) => x < 0), "AHC may be negative after the BHC reset");
  assert.deepEqual(ahc.notices, []);
});

test("each include/deduct flag changes resources by exactly its columns", () => {
  const table = BUNDLE.household;
  const noReset = { reset_negative_bhc_to_zero: false };
  const resOf = (s) =>
    computeUkResources(BUNDLE, table, normalizeUkSpec(s, REF).spec, REF).res;
  const full = resOf(spec("hbai_relative_bhc", noReset));
  for (const flag of UK_COMPONENT_FLAGS) {
    const off = resOf(spec("hbai_relative_bhc", { ...noReset, [flag]: false }));
    for (let i = 0; i < N; i++) {
      // The rounding residual stays: it belongs to no one component.
      let expected = full[i];
      for (const [column, group] of Object.entries(REF.component_groups)) {
        if (group.flag === flag) expected -= group.sign * table[column][i];
      }
      assert.equal(off[i], expected, `${flag} unit ${i}`);
    }
  }
});

test("presets reproduce the hand-computed rates, medians and lines", () => {
  for (const [preset, expected] of Object.entries(CASES.expected.presets)) {
    const result = evaluateUkBundle(BUNDLE, spec(preset), REF);
    assert.equal(result.available, true, preset);
    for (const [key, value] of Object.entries(expected)) {
      close(result[key], value, `${preset} ${key}`);
    }
  }
});

test("every preset constructs and evaluates", () => {
  const bundles = { 2024: BUNDLE, 2025: bundleFor(2025), 2026: bundleFor(2026) };
  for (const preset of UK_PRESET_KEYS) {
    const s = spec(preset);
    assert.equal(s.name, preset);
    assert.deepEqual(normalizeUkSpec(s, REF).notices, [], preset);
    const result = evaluateUkPreset(BUNDLE, preset, REF, { bundlesByYear: bundles });
    assert.equal(result.available, true, `${preset}: ${result.unavailable_notice}`);
    for (const key of ["all_pct", "child_pct", "working_age_pct", "pensioner_pct"]) {
      assert.ok(result[key] >= 0 && result[key] <= 100, `${preset} ${key}`);
    }
  }
  assert.throws(() => defaultUkSpecForPreset("spm", REF), RangeError);
});

test("result carries every design 4.3 key", () => {
  const result = evaluateUkBundle(BUNDLE, spec("hbai_relative_ahc"), REF, { returnUnits: true });
  for (const key of [
    "reference_year", "fiscal_year_label", "n_units", "approximation", "notices",
    "median_week", "line_week", "all_pct", "child_pct", "working_age_pct",
    "pensioner_pct", "poor_thousands", "child_poor_thousands", "universe_thousands",
    "deep_50_pct", "near_200_pct", "fgt1_pct", "fgt2_pct", "by_country", "by_region",
    "by_tenure", "by_family_type", "by_work_status", "disabled_household_pct",
    "in_work_pct", "covered_share", "elapsed_ms", "unit_results",
  ]) {
    assert.ok(key in result, key);
  }
  assert.equal(result.unit_results.poor.length, N);
});

test("group counts add up to the total", () => {
  const result = evaluateUkBundle(BUNDLE, spec("hbai_absolute_ahc"), REF);
  for (const key of ["by_country", "by_region", "by_tenure", "by_family_type", "by_work_status"]) {
    const cells = Object.values(result[key]);
    close(cells.reduce((s, c) => s + c.poor_thousands, 0), result.poor_thousands, key);
    close(cells.reduce((s, c) => s + c.universe_thousands, 0), result.universe_thousands, key);
    assert.equal(cells.reduce((s, c) => s + c.n_units, 0), result.n_units, key);
  }
  const t = BUNDLE.household;
  for (let i = 0; i < N; i++) {
    assert.equal(t.w_child[i] + t.w_wa[i] + t.w_pen[i], t.w_all[i]);
  }
});

test("rates are monotone in the median share and the multiplier", () => {
  let previous = -1;
  for (const preset of ["hbai_relative_bhc_40", "hbai_relative_bhc_50", "hbai_relative_bhc", "hbai_relative_bhc_70"]) {
    const rate = evaluateUkBundle(BUNDLE, spec(preset), REF).all_pct;
    assert.ok(rate >= previous, preset);
    previous = rate;
  }
  previous = -1;
  for (const multiplier of [0, 0.5, 1, 1.5, 2, 3]) {
    const rate = evaluateUkBundle(
      BUNDLE,
      spec("hbai_absolute_bhc", { threshold_multiplier: multiplier }),
      REF,
    ).all_pct;
    assert.ok(rate >= previous, String(multiplier));
    previous = rate;
  }
});

test("scaling every income leaves relative rates unchanged", () => {
  const doubled = bundleFor(2024, (x) => x * 2);
  for (const preset of ["hbai_relative_bhc", "hbai_relative_ahc", "hbai_relative_ahc_70"]) {
    const a = evaluateUkBundle(BUNDLE, spec(preset), REF);
    const b = evaluateUkBundle(doubled, spec(preset), REF);
    assert.equal(b.all_pct, a.all_pct, preset);
    close(b.median_week, 2 * a.median_week, preset);
  }
});

test("removing an income under a fixed line weakly raises poverty", () => {
  const base = evaluateUkBundle(BUNDLE, spec("hbai_relative_bhc"), REF);
  for (const flag of UK_COMPONENT_FLAGS.filter((f) => f.startsWith("include_"))) {
    const without = evaluateUkBundle(BUNDLE, spec("hbai_relative_bhc", { [flag]: false }), REF, {
      fixedLine: base.line_annual,
    });
    assert.equal(without.line_mode, "fixed");
    for (const key of ["all_pct", "child_pct", "working_age_pct", "pensioner_pct"]) {
      assert.ok(without[key] >= base[key], `${flag} ${key}`);
    }
  }
});

test("geography restricts the universe; the median stays UK-wide unless asked", () => {
  const ukMedian = evaluateUkBundle(BUNDLE, spec("hbai_relative_bhc", { geography: "scotland" }), REF);
  const expected = CASES.expected.scotland_relative_bhc_uk_median;
  for (const [key, value] of Object.entries(expected)) close(ukMedian[key], value, key);
  const local = evaluateUkBundle(
    BUNDLE,
    spec("hbai_relative_bhc", { geography: "scotland", median_geography: "same_as_geography" }),
    REF,
    { returnUnits: true },
  );
  const t = BUNDLE.household;
  const scotland = BUNDLE.codes.country.indexOf("SCOTLAND");
  const eq = local.unit_results.equivalised;
  const idx = [...Array(N).keys()].filter((i) => t.country[i] === scotland);
  const median = weightedMedian(idx.map((i) => eq[i]), idx.map((i) => t.w_all[i]));
  close(local.median_week, median / REF.methods.weeks_per_year.value, "local median");
  assert.equal(local.n_units, idx.length);
  const region = evaluateUkBundle(BUNDLE, spec("hbai_relative_bhc", { geography: "LONDON" }), REF);
  assert.equal(region.n_units, 1);
});

test("absolute anchors use the parameter line or rebuild it with another index", () => {
  const weeks = REF.methods.weeks_per_year.value;
  const lines = REF.medians_and_lines;
  const later = bundleFor(2025);
  const param = evaluateUkBundle(later, spec("hbai_absolute_bhc"), REF);
  close(param.line_week, lines.absolute_line_week.fye2025.bhc["2025"], "parameter line");
  assert.ok(param.notices.some((n) => n.includes("projection")));
  const cpi = evaluateUkBundle(later, spec("hbai_absolute_bhc", { inflation_index: "cpi" }), REF);
  const factor = ukInflationFactor(REF, "cpi", 2024, 2025, "none");
  close(
    cpi.line_week,
    REF.methods.headline_median_share.value * lines.published_median_week.bhc["2024"] * factor,
    "rebuilt line",
  );
  const old = evaluateUkBundle(BUNDLE, spec("hbai_absolute_fye2011_ahc", { inflation_index: "cpi" }), REF);
  close(
    old.line_week,
    REF.methods.headline_median_share.value *
      lines.published_median_week.ahc["2010"] *
      ukInflationFactor(REF, "cpi", 2010, 2024, "hbai"),
    "fye2011 rebuilt",
  );
  const share = REF.methods.broad_median_share_70.value;
  const scaled = evaluateUkBundle(BUNDLE, spec("hbai_absolute_bhc", { median_share: share }), REF);
  close(
    scaled.line_week,
    (lines.absolute_line_week.fye2025.bhc["2024"] * share) / REF.methods.headline_median_share.value,
    "scaled parameter line",
  );
  assert.equal(scaled.line_annual, scaled.line_week * weeks);
});

test("bundle-year anchors and three-year smoothing use the other bundles", () => {
  const b25 = bundleFor(2025, (x) => x * 1.1);
  const b26 = bundleFor(2026, (x) => x * 1.2);
  const bundles = { 2024: BUNDLE, 2025: b25, 2026: b26 };
  const share = REF.methods.headline_median_share.value;
  const m24 = evaluateUkBundle(BUNDLE, spec("hbai_relative_bhc"), REF).median_week;
  const m25 = evaluateUkBundle(b25, spec("hbai_relative_bhc"), REF).median_week;
  const m26 = evaluateUkBundle(b26, spec("hbai_relative_bhc"), REF).median_week;
  const anchored = evaluateUkBundle(
    b26,
    spec("hbai_relative_bhc", { anchor: "bundle_year", anchor_year: 2024 }),
    REF,
    { bundlesByYear: bundles },
  );
  close(anchored.line_week, share * m24 * ukInflationFactor(REF, "hbai_deflator", 2024, 2026, "none"), "anchored");
  const missing = evaluateUkBundle(
    b26,
    spec("hbai_relative_bhc", { anchor: "bundle_year", anchor_year: 2024 }),
    REF,
  );
  assert.equal(missing.available, false);
  const smoothed = evaluateUkBundle(b26, spec("hbai_relative_bhc", { median_smoothing_years: 3 }), REF, {
    bundlesByYear: bundles,
  });
  const f = (y) => ukInflationFactor(REF, "hbai_deflator", y, 2026, "none");
  close(smoothed.median_week, (m24 * f(2024) + m25 * f(2025) + m26) / 3, "smoothed");
  assert.deepEqual(smoothed.median_years, [2024, 2025, 2026]);
  const partial = evaluateUkBundle(b26, spec("hbai_relative_bhc", { median_smoothing_years: 3 }), REF);
  assert.deepEqual(partial.median_years, [2026]);
});

test("published median: used when comparable, refused otherwise", () => {
  const published = evaluateUkBundle(BUNDLE, spec("hbai_relative_bhc", { median_source: "published" }), REF);
  close(
    published.line_week,
    REF.methods.headline_median_share.value * REF.medians_and_lines.published_median_week.bhc["2024"],
    "published line",
  );
  const { spec: refused, notices } = normalizeUkSpec(
    spec("hbai_relative_bhc", { median_source: "published", include_child_benefit: false }),
    REF,
  );
  assert.equal(refused.median_source, "model");
  assert.equal(notices.length, 1);
  const noYear = evaluateUkBundle(bundleFor(2025), spec("hbai_relative_bhc", { median_source: "published" }), REF);
  assert.equal(noYear.available, false);
});

test("budget standards compare unequivalised resources with family budgets", () => {
  const t = BUNDLE.household;
  const weeks = REF.methods.weeks_per_year.value;
  const ahc = CASES.expected.ahc;
  for (const [preset, standard] of [["mis_below", "mis"], ["mis_below_75", "mis"], ["destitution_income", "destitution"]]) {
    const s = spec(preset);
    const result = evaluateUkBundle(BUNDLE, s, REF);
    let covered = 0;
    let total = 0;
    let poor = 0;
    for (let i = 0; i < N; i++) {
      total += t.w_all[i];
      if (t.mis_type[i] < 0) continue;
      covered += t.w_all[i];
      const label = BUNDLE.codes.mis_type[t.mis_type[i]];
      const line = REF.budgets[standard]["2024"][label] * weeks * s.budget_share;
      const res = ahc[i] - (s.deduct_childcare ? t.childcare[i] : 0);
      if (res < line) poor += t.w_all[i];
    }
    close(result.covered_share, covered / total, `${preset} covered`);
    close(result.all_pct, (poor / covered) * 100, `${preset} rate`);
    assert.equal(result.approximation, true);
    assert.equal(result.line_week, null);
  }
});

test("energy burden compares energy spending with a share of income", () => {
  const t = BUNDLE.household;
  const limit = REF.methods.energy_burden_share.value;
  const result = evaluateUkBundle(BUNDLE, spec("energy_burden_10pct"), REF);
  const bhc = CASES.expected.bhc;
  let poor = 0;
  let total = 0;
  for (let i = 0; i < N; i++) {
    total += t.w_all[i];
    if (bhc[i] <= 0 || t.energy[i] > limit * bhc[i]) poor += t.w_all[i];
  }
  assert.ok(poor > 0);
  close(result.all_pct, (poor / total) * 100, "burden");
  assert.equal(typeof result.fgt1_pct, "number");
  // Rent leaves less income to pay for energy when the basis is after
  // housing costs, and changes nothing before housing costs.
  const rented = structuredClone(BUNDLE);
  rented.household.rent = bhc.map((income) => Math.round(Math.max(income, 0) * 0.9));
  const other = ["water", "mortint", "strins", "svc"];
  let burdened = 0;
  for (let i = 0; i < N; i++) {
    const costs = other.reduce((sum, c) => sum + (t[c]?.[i] ?? 0), rented.household.rent[i]);
    const income = Math.max(bhc[i], 0) - costs;
    if (income <= 0 || t.energy[i] > limit * income) burdened += t.w_all[i];
  }
  const ahc = evaluateUkBundle(rented, spec("energy_burden_10pct", { housing_costs: "hbai" }), REF);
  close(ahc.all_pct, (burdened / total) * 100, "burden after housing costs");
  assert.ok(ahc.all_pct > result.all_pct);
  close(evaluateUkBundle(rented, spec("energy_burden_10pct"), REF).all_pct, result.all_pct, "BHC");
});

test("unavailable data returns a notice instead of throwing", () => {
  const bu = evaluateUkBundle(BUNDLE, spec("hbai_relative_bhc", { unit: "benefit_unit" }), REF);
  assert.equal(bu.available, false);
  assert.match(bu.unavailable_notice, /benefit-unit/);
  const reported = evaluateUkBundle(
    bundleFor(2025),
    spec("hbai_relative_bhc", { benefit_source: "reported" }),
    REF,
  );
  assert.equal(reported.available, false);
  assert.match(reported.unavailable_notice, /base year/);
});

test("benefit-unit table and reported benefits evaluate when present", () => {
  const bundle = structuredClone(BUNDLE);
  bundle.benefit_unit = structuredClone(BUNDLE.household);
  const n = bundle.household.w_all.length;
  for (const group of UK_REPORTED_GROUPS) {
    bundle.household[`rep_${group}`] = bundle.household[group].slice();
    bundle.household[`mod_${group}`] = bundle.household[group].slice();
  }
  bundle.household.rep_uc = new Array(n).fill(0);
  bundle.benefit_unit.hh = [...Array(n).keys()];
  const bu = evaluateUkBundle(bundle, spec("hbai_relative_bhc", { unit: "benefit_unit" }), REF);
  assert.equal(bu.available, true);
  assert.ok(bu.notices.some((n) => n.includes("experimental")));
  // Reported receipt of zero UC equals switching UC off (no residual).
  const reported = evaluateUkBundle(bundle, spec("hbai_absolute_bhc", { benefit_source: "reported" }), REF);
  const noUc = evaluateUkBundle(bundle, spec("hbai_absolute_bhc", { include_universal_credit: false }), REF);
  assert.equal(reported.all_pct, noUc.all_pct);
  // With UC out of the measure there is nothing to replace.
  const off = spec("hbai_absolute_bhc", { include_universal_credit: false, benefit_source: "reported" });
  assert.equal(evaluateUkBundle(bundle, off, REF).all_pct, noUc.all_pct);
});

test("validation rules become notices and defaults", () => {
  const { spec: s, notices } = normalizeUkSpec(
    {
      ...spec("hbai_relative_bhc"),
      housing_costs: "rent_only",
      threshold_multiplier: -1,
      median_share: 0,
      anchor: "bundle_year",
      anchor_year: 2019,
      median_smoothing_years: 2,
      include_universal_credit: "yes",
    },
    REF,
  );
  assert.equal(s.housing_costs, "none");
  assert.equal(s.threshold_multiplier, 1);
  assert.equal(s.median_share, REF.methods.headline_median_share.value);
  assert.equal(s.anchor, "contemporary");
  assert.equal(s.median_smoothing_years, 1);
  assert.equal(s.include_universal_credit, true);
  assert.equal(notices.length, 6);
  const result = evaluateUkBundle(BUNDLE, { ...spec("hbai_relative_bhc"), unit: "family" }, REF);
  assert.equal(result.available, true);
  assert.ok(result.notices.some((n) => n.includes("unit option")));
});

test("approximations are labelled", () => {
  assert.deepEqual(
    UK_PRESET_KEYS.filter((preset) => ukSpecIsApproximation(spec(preset), REF)),
    [...UK_APPROXIMATE_PRESETS],
  );
  for (const preset of ["smc_style", "mis_below", "destitution_income", "energy_burden_10pct", "lilee_low_income_leg", "cpa2010_combined_low_income"]) {
    assert.equal(ukSpecIsApproximation(spec(preset), REF), true, preset);
  }
  for (const preset of ["hbai_relative_bhc", "hbai_absolute_ahc", "scotland2017_relative", "pre_tax_benefit"]) {
    assert.equal(ukSpecIsApproximation(spec(preset), REF), false, preset);
  }
});

test("pre_tax_benefit is evaluated at the hbai_relative_bhc line", () => {
  const headline = evaluateUkBundle(BUNDLE, spec("hbai_relative_bhc"), REF);
  assert.equal(ukFixedLineFor(BUNDLE, spec("pre_tax_benefit"), REF), headline.line_annual);
  const pre = evaluateUkPreset(BUNDLE, "pre_tax_benefit", REF);
  assert.equal(pre.line_mode, "fixed");
  assert.equal(pre.line_week, headline.line_week);
  assert.ok(pre.all_pct >= headline.all_pct);
  // Preset behaviour follows the fields: a changed spec floats its line.
  const changed = spec("pre_tax_benefit", {
    name: "pre_tax_benefit_custom",
    include_child_benefit: true,
  });
  assert.equal(ukFixedLineFor(BUNDLE, changed, REF), null);
  assert.equal(evaluateUkBundle(BUNDLE, changed, REF).line_mode, "floating");
  const renamed = spec("pre_tax_benefit", { name: "pre_tax_benefit_custom" });
  assert.equal(evaluateUkBundle(BUNDLE, renamed, REF).line_mode, "fixed");
  // Who is reported on does not move the line; a local median does.
  for (const change of [{ universe: "children" }, { geography: "scotland" }]) {
    const s = spec("pre_tax_benefit", { ...change, name: "pre_tax_benefit_custom" });
    assert.equal(evaluateUkBundle(BUNDLE, s, REF).line_annual, headline.line_annual);
  }
  const local = spec("pre_tax_benefit", { geography: "scotland", median_geography: "same_as_geography" });
  assert.equal(evaluateUkBundle(BUNDLE, local, REF).line_mode, "floating");
});

test("the LILEE line is set before energy costs", () => {
  const s = spec("lilee_low_income_leg");
  const result = evaluateUkBundle(BUNDLE, s, REF);
  const before = evaluateUkBundle(BUNDLE, { ...s, name: "x", deduct_energy_costs: false }, REF);
  assert.equal(result.line_annual, before.line_annual);
  assert.equal(result.median_annual, before.median_annual);
  assert.equal(result.line_from, "lilee_low_income_leg_line");
});

test("measures relative to the line are absent at a line of zero", () => {
  const result = evaluateUkBundle(BUNDLE, spec("hbai_relative_ahc", { threshold_multiplier: 0 }), REF);
  for (const key of ["deep_50_pct", "near_200_pct", "fgt1_pct", "fgt2_pct"]) {
    assert.equal(result[key], null, key);
  }
  assert.equal(typeof result.all_pct, "number");
});

test("preset rules and notices match the reference data written by Python", { skip: !existsSync(new URL("../../../public/data/uk/reference.json", import.meta.url)) }, () => {
  const ref = JSON.parse(readFileSync(new URL("../../../public/data/uk/reference.json", import.meta.url), "utf8"));
  const pick = (field) =>
    Object.fromEntries(
      Object.entries(UK_PRESET_META).filter(([, m]) => m[field]).map(([k, m]) => [k, m[field]]),
    );
  assert.deepEqual(pick("fixed_line_from"), ref.preset_fixed_line_from);
  assert.deepEqual(pick("line_overrides"), ref.preset_line_overrides);
  assert.deepEqual(pick("approximation"), ref.preset_approximations);
  for (const key of UK_PRESET_KEYS) {
    const { label, ...fields } = ref.presets[key];
    assert.deepEqual({ ...defaultUkSpecForPreset(key, ref) }, fields, `${key} (${label})`);
  }
});

// Money amounts in the generated table span the case bundle's largest one.
const MONEY_MAX = Math.max(
  ...CASES.zero_columns.flatMap((column) => BUNDLE.household[column]),
);

// A generated household table of ``n`` rows, deterministic.
function largeBundle(n) {
  let seed = 12345;
  const rand = () => {
    seed = (seed * 48271) % 2147483647;
    return seed / 2147483647;
  };
  const t = {};
  for (const column of CASES.zero_columns) t[column] = new Array(n);
  for (const column of ["n_adult", "n_ch_u14", "n_ch_14p", "w_all", "w_child", "w_wa", "w_pen", "w_dis", "w_inwork", "region", "country", "tenure", "famtype", "work", "mis_type"]) {
    t[column] = new Array(n);
  }
  for (let i = 0; i < n; i++) {
    for (const column of CASES.zero_columns) t[column][i] = Math.floor(rand() * rand() * MONEY_MAX);
    const adults = 1 + Math.floor(rand() * 2);
    const kids = Math.floor(rand() * 3);
    t.n_adult[i] = adults;
    t.n_ch_u14[i] = kids;
    t.n_ch_14p[i] = 0;
    const weight = 1 + Math.floor(rand() * 500);
    t.w_all[i] = (adults + kids) * weight;
    t.w_child[i] = kids * weight;
    t.w_wa[i] = adults * weight;
    t.w_pen[i] = 0;
    t.w_dis[i] = 0;
    t.w_inwork[i] = t.w_all[i];
    t.region[i] = Math.floor(rand() * BUNDLE.codes.region.length);
    t.country[i] = Math.floor(rand() * BUNDLE.codes.country.length);
    t.tenure[i] = Math.floor(rand() * BUNDLE.codes.tenure.length);
    t.famtype[i] = Math.floor(rand() * BUNDLE.codes.famtype.length);
    t.work[i] = Math.floor(rand() * BUNDLE.codes.work.length);
    t.mis_type[i] = -1;
  }
  return { ...BUNDLE, household: t };
}

// A guard against an accidental quadratic step, not a benchmark: shared CI
// runners and busy laptops are several times slower than the usual 15 ms.
test("one evaluation of an 80,000-household bundle takes well under a second", () => {
  const big = largeBundle(80000);
  const s = spec("hbai_relative_ahc");
  for (let k = 0; k < 3; k++) evaluateUkBundle(big, s, REF);
  let best = Infinity;
  for (let k = 0; k < 7; k++) {
    const t0 = performance.now();
    evaluateUkBundle(big, s, REF);
    best = Math.min(best, performance.now() - t0);
  }
  assert.ok(best < 500, `best of 7: ${best.toFixed(1)} ms`);
});

// The committed fixture (piece 1) carries its own synthetic reference
// block; its pe block was computed by the section 4 formulas.
const FIXTURE = new URL("units_uk_fixture.json", FIXTURES);
test("committed fixture: absolute and relative presets reproduce pe flags", { skip: !existsSync(FIXTURE) && "fixture not built yet (piece 1)" }, () => {
  const bundle = JSON.parse(readFileSync(FIXTURE, "utf8"));
  const ref = bundle.fixture_ref;
  const flags = {
    hbai_absolute_bhc: "abs_poor_bhc",
    hbai_absolute_ahc: "abs_poor_ahc",
    hbai_absolute_fye2011_bhc: "abs11_poor_bhc",
    hbai_absolute_fye2011_ahc: "abs11_poor_ahc",
    hbai_relative_bhc: "rel_poor_bhc",
    hbai_relative_ahc: "rel_poor_ahc",
  };
  const w = bundle.household.w_all;
  for (const [preset, column] of Object.entries(flags)) {
    const expected = bundle.pe?.[column];
    if (!expected) continue;
    const result = evaluateUkBundle(bundle, defaultUkSpecForPreset(preset, ref), ref, { returnUnits: true });
    let mismatches = 0;
    for (let i = 0; i < expected.length; i++) {
      if (w[i] > 0 && result.unit_results.poor[i] !== Number(expected[i])) mismatches++;
    }
    assert.equal(mismatches, 0, preset);
  }
});

// Written by scripts/uk/make_uk_expected_results.py from the Python engine;
// parity to 1e-9 on every figure and exactly on every unit.
const EXPECTED = new URL("expected_results.json", FIXTURES);
const WEB_DATA = new URL("../../../public/data/uk/", import.meta.url);
function moved(bundle, country) {
  const code = bundle.codes.country.indexOf(country);
  const out = { ...bundle };
  for (const table of ["household", "benefit_unit"]) {
    out[table] = {
      ...bundle[table],
      country: bundle[table].country.map((c) => (c === code ? 0 : c)),
    };
  }
  return out;
}
test("committed fixture: results equal the Python engine's", { skip: !existsSync(EXPECTED) && "expected_results.json not written yet" }, () => {
  const fixture = JSON.parse(readFileSync(FIXTURE, "utf8"));
  const expected = JSON.parse(readFileSync(EXPECTED, "utf8"));
  const ref = fixture.fixture_ref;
  const shipped = Object.fromEntries(
    [2024, 2025, 2026].map((year) => [
      year,
      JSON.parse(gunzipSync(readFileSync(new URL(`units_uk_synthetic_${year}.json.gz`, WEB_DATA)))),
    ]),
  );
  const bits = (mask) => Array.from(mask, (x) => (x ? "1" : "0")).join("");
  const seen = { breakdowns: 0, absent: 0, years: 0 };
  for (const c of expected.cases) {
    const s = c.spec ?? defaultUkSpecForPreset(c.preset, ref);
    const name = `${c.preset ?? s.name} ${c.year ?? ""} ${JSON.stringify(c.without ?? "")}`;
    const bundles = { ...shipped };
    if (c.without) bundles[c.without.year] = moved(bundles[c.without.year], c.without.country);
    const result = evaluateUkBundle(c.year ? bundles[c.year] : fixture, s, ref, {
      bundlesByYear: c.year ? bundles : null,
      returnUnits: true,
    });
    assert.equal(result.available, true, `${name}: ${result.unavailable_notice}`);
    for (const [key, value] of Object.entries(c.result)) {
      if (typeof value === "number") close(result[key], value, `${name} ${key}`);
    }
    for (const key of c.absent) assert.equal(result[key], null, `${name} ${key}`);
    assert.deepEqual(result.median_years, c.median_years, `${name} median years`);
    assert.equal(bits(result.unit_results.poor), c.poor, `${name} poor units`);
    assert.equal(bits(result.unit_results.in_universe), c.in_universe, `${name} units counted`);
    for (const [key, cells] of Object.entries(c.breakdowns ?? {})) {
      assert.deepEqual(Object.keys(result[key]), Object.keys(result[key]).filter((k) => k in cells));
      for (const [label, cell] of Object.entries(cells)) {
        for (const [field, value] of Object.entries(cell)) {
          const got = result[key][label][field];
          if (value === null) assert.equal(got, null, `${name} ${key} ${label} ${field}`);
          else close(got, value, `${name} ${key} ${label} ${field}`);
        }
      }
      seen.breakdowns++;
    }
    seen.absent += c.absent.length;
    if (c.median_years?.length > 1) seen.years++;
  }
  // The cases reach what a plain preset run does not.
  assert.ok(seen.breakdowns > 100 && seen.absent > 0 && seen.years > 0, JSON.stringify(seen));
});

test("component groups nested under component_groups.groups resolve", () => {
  const nested = {
    ...REF,
    component_groups: { description: "map", groups: REF.component_groups, housing: {} },
  };
  assert.deepEqual(ukComponentGroups(nested), ukComponentGroups(REF));
  const a = evaluateUkBundle(BUNDLE, spec("hbai_relative_ahc"), REF);
  const b = evaluateUkBundle(BUNDLE, spec("hbai_relative_ahc"), nested);
  assert.equal(b.all_pct, a.all_pct);
  assert.equal(b.median_week, a.median_week);
});

// The shipped synthetic bundles and reference.json (piece 4), when built.
const DATA = new URL("../../../public/data/uk/", import.meta.url);
const SHIPPED = existsSync(new URL("reference.json", DATA));
test("shipped synthetic data: every preset evaluates in every year", { skip: !SHIPPED && "web/public/data/uk not built yet" }, () => {
  const ref = JSON.parse(readFileSync(new URL("reference.json", DATA), "utf8"));
  const bundles = {};
  for (const year of [2024, 2025, 2026]) {
    const file = new URL(`units_uk_synthetic_${year}.json.gz`, DATA);
    if (existsSync(file)) bundles[year] = JSON.parse(gunzipSync(readFileSync(file)));
  }
  for (const bundle of Object.values(bundles)) {
    for (const preset of UK_PRESET_KEYS) {
      const result = evaluateUkPreset(bundle, preset, ref, { bundlesByYear: bundles });
      assert.equal(result.available, true, `${bundle.year} ${preset}: ${result.unavailable_notice}`);
    }
    const headline = evaluateUkBundle(bundle, defaultUkSpecForPreset("hbai_relative_bhc", ref), ref);
    assert.ok(headline.median_week > 0, "resources read from the nested component map");
  }
});
