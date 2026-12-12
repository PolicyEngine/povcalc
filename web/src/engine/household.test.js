import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  aggregateHouseholdUnits,
  defaultSpecForPreset,
  evaluateBundle,
  generatePythonSnippetFromSpec,
  generateStataSnippetFromSpec,
} from "./povEngine.js";
import { headlineResult, unavailableModelNotice } from "../lib/headline.js";

const { bundle, refData, cases } = JSON.parse(
  readFileSync(
    new URL("../../../tests/fixtures/household_bundle.json", import.meta.url),
    "utf8",
  ),
);
const baseThresholds = refData.spm_base_thresholds[bundle.reference_year];
const groups = [[0, 1], [2, 3], [4], [5], [6], [7]];
const options = { includeUnitResults: true };

for (const section of ["related", "split_related"]) {
  test(`${section} falls back to kids for Betson in older bundles`, () => {
    const example = structuredClone(bundle);
    const unit = example[section];
    unit.nper[0] = 11;
    unit.adults[0] = 1;
    unit.kids[0] = 9;
    delete unit.kids_raw;
    const threshold = (equivalence_scale) => {
      const spec = {
        ...defaultSpecForPreset("opm", refData),
        pool_related_subfamilies: section === "related",
        threshold_structure: "component_basket",
        equivalence_scale,
      };
      const { unit_results } = evaluateBundle(example, refData, spec, options);
      return unit_results[0].threshold;
    };
    const legacy = threshold("three_parameter");
    const nas = threshold("nas_two_parameter");
    unit.kids_raw = [...unit.kids];
    assert.equal(threshold("three_parameter"), legacy);
    unit.kids_raw[0] = 10;
    assert.ok(threshold("three_parameter") > legacy);
    // Python uses the capped count for NAS in these two modes.
    assert.equal(threshold("nas_two_parameter"), nas);
  });
}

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
  // 30,010 is an arbitrary base that matches no policy value.
  const units = aggregateHouseholdUnits(source, { 1: 30010, 2: 10001 });
  assert.deepEqual(units.eq10k, [6535, 10000]);
  assert.deepEqual(units.ce_thresh, [19611, 5000]);
});

test("Unanchored OPM rounds ties to even for pooled and single-unit households", () => {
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
    [10000, 10000, 10000, 10000, 10000, 10000],
  );
});

for (const { name, spec, expected } of cases) {
  test(`Browser household results match Python for ${name}`, () => {
    const pooled = evaluateBundle(bundle, refData, spec, options);
    assert.equal(pooled.household_unit_available, true);
    assert.equal(pooled.tax_model_available, true);
    assert.equal(pooled.transfer_source_available, true);
    assert.equal(pooled.unit_results.length, expected.length);
    for (const [i, actual] of pooled.unit_results.entries()) {
      assert.deepEqual(actual, expected[i], `Household ${i}`);
    }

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
    generatePythonSnippetFromSpec(spec, "spm", year, refData), /pool_household=True/,
  );
  for (const mode of ["native", "bridge"]) {
    assert.throws(
      () => generateStataSnippetFromSpec(spec, "spm", year, refData, "cps", mode),
      /does not support the whole household sharing unit/,
    );
  }
});

const spmSpec = defaultSpecForPreset("spm", refData);
const nasSpec = {
  ...spmSpec,
  pool_household: true,
  equivalence_scale: "nas_two_parameter",
  geographic_adjustment: "alaska_hawaii",
};

// Python's thresholds for a named fixture case.
function pythonThresholds(name) {
  return cases
    .find((c) => c.name === name)
    .expected.map(({ threshold }) => threshold);
}

function unitResults(spec) {
  return evaluateBundle(bundle, refData, spec, {
    includeUnitResults: true,
  }).unit_results;
}

test("Zero threshold multiplier gives zero poverty thresholds", () => {
  for (const pool_household of [true, false]) {
    for (const threshold_multiplier of [0, "0"]) {
      const units = unitResults({
        ...spmSpec, pool_household, threshold_multiplier,
      });
      for (const { resources, threshold, poor } of units) {
        assert.ok(resources > 0);
        assert.equal(threshold, 0);
        assert.equal(poor, false);
      }
    }
  }
});

test("Zero NAS child weight counts adults only", () => {
  // Python: the scale is (adults / 2) ** 0.7, even for the family with
  // two adults and a child. The threshold includes the AK/HI factors.
  // Python wrote these values into the fixture with zero as a number;
  // the browser must match them for 0 and "0".
  for (const value of [0, "0"]) {
    const units = unitResults({ ...nasSpec, nas_child_weight: value });
    assert.deepEqual(
      units.map(({ threshold }) => threshold),
      pythonThresholds("Zero NAS child weight"),
    );
  }
});

test("Zero NAS economy scale makes the equivalence scale one", () => {
  // Python: every positive composition to the power zero equals one.
  for (const value of [0, "0"]) {
    const units = unitResults({ ...nasSpec, nas_economy_scale: value });
    assert.deepEqual(
      units.map(({ threshold }) => threshold),
      pythonThresholds("Zero NAS economy scale"),
    );
  }
});

test("Missing and NaN numeric overrides retain the default values", () => {
  const expected = unitResults(nasSpec);
  for (const field of [
    "threshold_multiplier", "nas_child_weight", "nas_economy_scale",
  ]) {
    for (const value of [undefined, null, NaN, "not a number"]) {
      assert.deepEqual(unitResults({ ...nasSpec, [field]: value }), expected);
    }
  }
});

test("Native Stata snippets preserve zero threshold multipliers", () => {
  const year = bundle.reference_year;
  for (const value of [0, "0"]) {
    const spec = { ...spmSpec, threshold_multiplier: value };
    assert.match(
      generateStataSnippetFromSpec(spec, "spm", year, refData),
      /gen byte poor = \(rec_res < SPM_POVTHRESHOLD \* 0\)/,
    );
  }
  for (const value of [undefined, null, NaN]) {
    const spec = { ...spmSpec, threshold_multiplier: value };
    assert.match(
      generateStataSnippetFromSpec(spec, "spm", year, refData),
      /gen byte poor = \(rec_res < SPM_POVTHRESHOLD \* 1\)/,
    );
  }
});

const spm = cases.find(({ name }) => name === "SPM").spec;
const year = bundle.reference_year;

for (const pool_household of [false, true]) {
  const mode = pool_household ? "household" : "SPM unit";
  for (const [overrides, missing, flag, label] of [
    [
      { tax_model: "taxsim" },
      "ts_fedtax_bc", "tax_model_available", "NBER TAXSIM 35",
    ],
    [
      { tax_model: "policyengine" },
      "pe_fedtax_bc", "tax_model_available", "PolicyEngine US tax",
    ],
    [
      { transfer_source: "policyengine" },
      "pe_snap", "transfer_source_available", "PolicyEngine US transfer",
    ],
  ]) {
    test(`Headline requires ${label} for the ${mode}`, () => {
      const spec = { ...spm, ...overrides, pool_household };
      const available = evaluateBundle(bundle, refData, spec);
      assert.equal(available[flag], true);
      assert.equal(headlineResult(available), available);
      assert.equal(unavailableModelNotice(available, spec, year), null);

      const incomplete = structuredClone(bundle);
      delete incomplete.cohabiting[missing];
      const result = evaluateBundle(incomplete, refData, spec);
      assert.equal(result[flag], false);
      // The fallback rate exists but must not be displayed as requested.
      assert.equal(typeof result.all_pct, "number");
      assert.equal(headlineResult(result), null);
      assert.equal(
        unavailableModelNotice(result, spec, year),
        `${label} results are not available for ${year}.`,
      );
    });
  }
}

test("Headline also rejects missing household data and pending evaluations", () => {
  const older = structuredClone(bundle);
  delete older.cohabiting.hh;
  delete older.cohabiting.hh_ref;
  const result = evaluateBundle(older, refData, spm);
  assert.equal(result.household_unit_available, false);
  assert.equal(headlineResult(result), null);
  assert.equal(headlineResult(null), null);
  assert.equal(unavailableModelNotice(null, spm, year), null);
});
