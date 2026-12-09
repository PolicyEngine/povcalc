import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  aggregateHouseholdUnits,
  evaluateBundle,
  generatePythonSnippetFromSpec,
  generateStataSnippetFromSpec,
} from "./povEngine.js";

const { bundle, refData, cases } = JSON.parse(
  readFileSync(
    new URL("../../../tests/fixtures/household_bundle.json", import.meta.url),
    "utf8",
  ),
);
const baseThresholds = refData.spm_base_thresholds[bundle.reference_year];
const groups = [[0, 1], [2, 3], [4], [5], [6], [7]];
const options = { includeUnitResults: true };

test("Household aggregation sums columns and keeps reference values", () => {
  const source = structuredClone(bundle.cohabiting);
  const units = aggregateHouseholdUnits(source, baseThresholds);
  assert.deepEqual(source, bundle.cohabiting);
  assert.deepEqual(source.hh, [0, 0, 1, 1, 2, 3, 4, 5]);

  const refs = groups.map((indices) => {
    const selected = indices.filter((i) => source.hh_ref[i] === 1);
    assert.equal(selected.length, 1);
    return selected[0];
  });
  for (const column of ["hage", "ten", "geo10k", "fips"]) {
    assert.deepEqual(units[column], refs.map((i) => source[column][i]));
  }
  const attributes = ["hh", "hh_ref", "hage", "ten", "geo10k", "fips"];
  for (const [column, values] of Object.entries(source)) {
    if (attributes.includes(column)) continue;
    if (column === "eq10k" || column === "ce_thresh") {
      assert.deepEqual(units[column].slice(2), values.slice(4), column);
      continue;
    }
    const sums = groups.map((indices) =>
      indices.reduce((sum, i) => sum + values[i], 0),
    );
    assert.deepEqual(units[column], sums, column);
  }
});

test("Household stand-ins round from the unrounded Betson scale", () => {
  const source = {
    hh: [0, 0, 1, 1],
    hh_ref: [0, 1, 1, 0],
    adults: [1, 1, 1, 1],
    kids: [0, 0, 1, 1],
    eq10k: [4635, 4635, 7000, 7000],
    geo10k: [8900, 10000, 5000, 10000],
    ce_thresh: [1, 1, 1, 1],
    ten: [2, 1, 2, 2],
  };
  const units = aggregateHouseholdUnits(source, { 1: 30000, 2: 10001 });
  assert.deepEqual(units.eq10k, [6535, 10000]);
  assert.deepEqual(units.ce_thresh, [19604, 5000]);
});

test("Alternate thresholds round ties to even for pooled households", () => {
  const halfGeo = structuredClone(bundle);
  halfGeo.cohabiting.geo10k.fill(5000);
  const reference = structuredClone(refData);
  const year = bundle.reference_year;
  const matrix = reference.opm_thresholds[year];
  for (const cell of Object.keys(matrix)) matrix[cell] = 20001;
  const spec = {
    ...cases[0].spec,
    threshold_structure: "orshansky_food_multiplier",
  };
  const result = evaluateBundle(halfGeo, reference, spec, options);
  assert.deepEqual(
    result.unit_results.map(({ threshold }) => threshold),
    [10000, 10000, 10001, 10001, 10001, 10001],
  );
});

for (const { name, spec, expected } of cases) {
  test(`Browser household results match Python for ${name}`, () => {
    const pooled = evaluateBundle(bundle, refData, spec, options);
    assert.equal(pooled.household_unit_available, true);
    assert.equal(pooled.tax_model_available, true);
    assert.equal(pooled.transfer_source_available, true);
    assert.deepEqual(pooled.unit_results, expected);

    const { w_all: weights } = aggregateHouseholdUnits(
      bundle.cohabiting, baseThresholds,
    );
    const total = weights.reduce((sum, weight) => sum + weight, 0);
    const poor = weights.reduce(
      (sum, weight, i) => sum + (expected[i].poor ? weight : 0),
      0,
    );
    assert.equal(pooled.all_pct, (poor / total) * 100);
  });

  test(`Single SPM units keep their browser results for ${name}`, () => {
    const pooled = evaluateBundle(bundle, refData, spec, options);
    const ordinary = evaluateBundle(
      bundle, refData, { ...spec, pool_household: false }, options,
    );
    for (const [i, indices] of groups.entries()) {
      if (indices.length === 1) {
        assert.deepEqual(
          pooled.unit_results[i], ordinary.unit_results[indices[0]],
        );
      }
    }
  });
}

test("Older and Microcosm bundles report household mode unavailable", () => {
  const { spec } = cases[0];
  const available = evaluateBundle(bundle, refData, spec, options);
  const older = structuredClone(bundle);
  delete older.cohabiting.hh;
  delete older.cohabiting.hh_ref;
  const microcosm = { ...bundle, calculated_only: true };
  for (const unavailable of [older, microcosm]) {
    const result = evaluateBundle(unavailable, refData, spec, options);
    assert.deepEqual(Object.keys(result), Object.keys(available));
    assert.equal(result.household_unit_available, false);
    assert.equal(result.n_units, 0);
    assert.equal(result.universe_thousands, 0);
    assert.deepEqual(result.unit_results, []);
  }
});

test("Python code carries household mode and Stata rejects it", () => {
  const { spec } = cases[0];
  const year = bundle.reference_year;
  assert.match(
    generatePythonSnippetFromSpec(spec, "spm", year), /pool_household=True/,
  );
  for (const mode of ["native", "bridge"]) {
    assert.throws(
      () => generateStataSnippetFromSpec(spec, "spm", year, "cps", mode),
      /does not support the whole household sharing unit/,
    );
  }
});
