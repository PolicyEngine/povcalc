import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";
import {
  UK_DECOMPOSE_GROUPS,
  bhcToAhcBridge,
  shapleyHbaiToSmc,
  shapleyValues,
  taxBenefitWaterfall,
} from "./ukDecompose.js";
import { defaultUkSpecForPreset, evaluateUkBundle } from "./ukEngine.js";

const FIXTURES = new URL("../../../../tests/fixtures/uk/", import.meta.url);
const CASES = JSON.parse(readFileSync(new URL("engine_cases.json", FIXTURES), "utf8"));

function caseBundle() {
  const bundle = structuredClone(CASES.bundle);
  const n = bundle.household.w_all.length;
  for (const column of CASES.zero_columns) bundle.household[column] ??= new Array(n).fill(0);
  return bundle;
}

// The richer committed fixture when piece 1 has built it.
const FIXTURE = new URL("units_uk_fixture.json", FIXTURES);
const SOURCES = [["engine cases", caseBundle(), CASES.ref]];
if (existsSync(FIXTURE)) {
  const bundle = JSON.parse(readFileSync(FIXTURE, "utf8"));
  SOURCES.push(["fixture", bundle, bundle.fixture_ref]);
}

const presetRates = (bundle, ref, preset) => {
  const result = evaluateUkBundle(bundle, defaultUkSpecForPreset(preset, ref), ref);
  return Object.fromEntries(UK_DECOMPOSE_GROUPS.map((k) => [k, result[k]]));
};

for (const [name, bundle, ref] of SOURCES) {
  test(`${name}: BHC to AHC bridge is exact at both ends`, () => {
    const bridge = bhcToAhcBridge(bundle, ref);
    assert.equal(bridge.line_mode, "floating");
    assert.deepEqual(bridge.steps[0].rates, presetRates(bundle, ref, "hbai_relative_bhc"));
    assert.deepEqual(bridge.steps.at(-1).rates, presetRates(bundle, ref, "hbai_relative_ahc"));
    for (const key of UK_DECOMPOSE_GROUPS) {
      const sum = bridge.steps.slice(1).reduce((s, step) => s + step.change[key], 0);
      assert.ok(Math.abs(sum - bridge.total[key]) < 1e-9, key);
    }
  });

  test(`${name}: tax-benefit waterfall is exact at both ends`, () => {
    const waterfall = taxBenefitWaterfall(bundle, ref);
    assert.equal(waterfall.line_mode, "fixed");
    const pre = evaluateUkBundle(bundle, defaultUkSpecForPreset("pre_tax_benefit", ref), ref);
    for (const key of UK_DECOMPOSE_GROUPS) {
      assert.equal(waterfall.steps[0].rates[key], pre[key], key);
      assert.equal(waterfall.steps.at(-1).rates[key], waterfall.end[key], key);
    }
    assert.deepEqual(waterfall.end, presetRates(bundle, ref, "hbai_relative_bhc"));
  });

  test(`${name}: Shapley values sum to smc_style minus hbai_relative_ahc`, () => {
    const shapley = shapleyHbaiToSmc(bundle, ref);
    assert.equal(shapley.factors.length, 6);
    const start = presetRates(bundle, ref, "hbai_relative_ahc");
    const end = presetRates(bundle, ref, "smc_style");
    assert.deepEqual(shapley.start, start);
    assert.deepEqual(shapley.end, end);
    for (const key of UK_DECOMPOSE_GROUPS) {
      const sum = shapley.factors.reduce((s, f) => s + f.value[key], 0);
      assert.ok(Math.abs(sum - (end[key] - start[key])) < 1e-9, key);
    }
  });
}

test("Shapley values: two-player case solved by hand, and symmetry", () => {
  // v(0) = 0, v({0}) = 2, v({1}) = 4, v({0, 1}) = 10:
  // phi_0 = (2 + (10 - 4)) / 2 = 4, phi_1 = (4 + (10 - 2)) / 2 = 6.
  const table = [0, 2, 4, 10];
  const asRates = (x) => Object.fromEntries(UK_DECOMPOSE_GROUPS.map((k) => [k, x]));
  const { contributions } = shapleyValues(2, (mask) => asRates(table[mask]));
  assert.equal(contributions[0].all_pct, 4);
  assert.equal(contributions[1].all_pct, 6);
  // Symmetric players get equal values.
  const sym = shapleyValues(3, (mask) => asRates([0, 1, 1, 5, 3, 6, 6, 9][mask]));
  assert.equal(sym.contributions[0].all_pct, sym.contributions[1].all_pct);
});

test("decompositions take an injected evaluator", () => {
  const calls = [];
  const stub = (bundle, spec, ref, options) => {
    calls.push({ spec, options });
    const value = spec.housing_costs === "none" ? 1 : 2;
    return {
      available: true,
      line_annual: value,
      line_week: value,
      ...Object.fromEntries(UK_DECOMPOSE_GROUPS.map((k) => [k, value])),
    };
  };
  const bridge = bhcToAhcBridge({}, CASES.ref, { evaluate: stub });
  assert.equal(bridge.total.all_pct, 1);
  assert.ok(calls.some((c) => c.options.fixedLine === 1));
});
