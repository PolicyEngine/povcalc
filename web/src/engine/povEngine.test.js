// Run with: npm test (node --test). The engine reads the browser's shipped
// reference.json, and the cases mirror tests/test_povcalc.py so the browser
// and Python engines stay in step.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  defaultSpecForPreset,
  effectiveEquivalenceScale,
  evaluateBundle,
} from "./povEngine.js";

const REF = JSON.parse(
  readFileSync(new URL("../../public/data/reference.json", import.meta.url), "utf8"),
);

const ZERO_COLUMNS = [
  "ss",
  "ssi",
  "tanf",
  "ui",
  "wc",
  "csp_rec",
  "snap",
  "house",
  "lunch",
  "liheap",
  "wic",
  "bb",
  "fedtax_bc",
  "eitc",
  "actc",
  "oth_cred",
  "sttax",
  "fica",
  "wkcc_cap",
  "wkcc_uncap",
  "csp_paid",
  "hib",
  "prem",
  "nonprem",
  "moop",
  "hin",
  "orsh_thresh",
  "ce_thresh",
  "w_child",
  "w_old",
  "w_unins",
];

// Build a bundle of renters that differ only in the given columns.
const unitBundle = (year, { fips, nper, kids, adults, cash }) => {
  const fill = (value) => cash.map(() => value);
  const units = {
    fips,
    nper,
    kids,
    adults,
    cash,
    hage: fill(40),
    ten: fill(3),
    geo10k: fill(10000),
    eq10k: fill(10000),
    w_all: fill(1),
    w_work: fill(1),
    w_ins: fill(1),
    ...Object.fromEntries(ZERO_COLUMNS.map((column) => [column, fill(0)])),
  };
  return { reference_year: year, related: units, cohabiting: units };
};

test("the HHS guideline scale is linear outside the HHS structure", () => {
  const scale = (threshold_structure, equivalence_scale = "hhs_guideline") =>
    effectiveEquivalenceScale({ threshold_structure, equivalence_scale });
  assert.equal(scale("administrative_guideline"), "hhs_guideline");
  assert.equal(scale("component_basket"), "linear_per_person");
  assert.equal(scale("orshansky_food_multiplier"), "linear_per_person");
  assert.equal(scale("component_basket", "three_parameter"), "three_parameter");
});

test("the engine applies the linear scale to an HHS spec on a CE basket", () => {
  const hhs = {
    ...defaultSpecForPreset("fpl", REF),
    threshold_structure: "component_basket",
  };
  const linear = { ...hhs, equivalence_scale: "linear_per_person" };
  const betson = { ...hhs, equivalence_scale: "three_parameter" };
  // Three adults in California on an income ladder that crosses both
  // thresholds: the linear scale gives about 0.83 and Betson gives 1.0.
  const cash = Array.from({ length: 81 }, (_, step) => step * 1000);
  const bundle = unitBundle(2025, {
    fips: cash.map(() => 6),
    nper: cash.map(() => 3),
    kids: cash.map(() => 0),
    adults: cash.map(() => 3),
    cash,
  });
  const [hhsRate, linearRate, betsonRate] = [hhs, linear, betson].map(
    (spec) => evaluateBundle(bundle, REF, spec).all_pct,
  );
  assert.equal(hhsRate, linearRate);
  assert.ok(linearRate < betsonRate, `${linearRate} < ${betsonRate}`);
});

test("an anchored Alaska threshold uses the anchor year's AK/HI ratio", () => {
  // The review's case: a four-person Alaska family with two children under
  // a 2021-anchored OPM threshold, evaluated in 2025.
  const ratios = REF.pe_parameters.derived.ak_hi_ratio_4p;
  const cpi = REF.inflation_indices.cpi_u.values;
  const uprated = Math.round(
    REF.opm_thresholds["2021"]["4|2|0"] * (cpi["2025"] / cpi["2021"]),
  );
  const at2021 = Math.round(uprated * ratios["2021"].AK);
  const at2025 = Math.round(uprated * ratios["2025"].AK);
  // The Python test expects the same two values.
  assert.deepEqual([at2021, at2025], [40816, 40813]);

  const spec = {
    ...defaultSpecForPreset("opm", REF),
    anchor_year: 2021,
    geographic_adjustment: "alaska_hawaii",
  };
  assert.equal(spec.inflation_index, "cpi_u");
  // A unit $1 below the 2021-ratio threshold is poor and a unit at it is
  // not. Under the 2025 ratio neither unit would be poor.
  const bundle = unitBundle(2025, {
    fips: [2, 2],
    nper: [4, 4],
    kids: [2, 2],
    adults: [2, 2],
    cash: [at2021 - 1, at2021],
  });
  assert.equal(evaluateBundle(bundle, REF, spec).all_pct, 50);
});
