import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { gunzipSync } from "node:zlib";

import { defaultSpecForPreset, evaluateBundle, isHealthInclusive } from "./povEngine.js";
import { VARIANT_PRESETS } from "../lib/variantPresets.js";

const data = (file) => readFileSync(new URL(`../../public/data/${file}`, import.meta.url));
const ref = JSON.parse(data("reference.json"));
const measures = [
  ...["opm", "spm", "fpl"].map((name) => [name, defaultSpecForPreset(name, ref)]),
  ...Object.entries(VARIANT_PRESETS).map(([name, variant]) => [name, variant.apply(ref)]),
  ["pooled tenure", { ...defaultSpecForPreset("spm", ref), housing_tenure_split: false }],
  ["Alaska and Hawaii prices",
    { ...defaultSpecForPreset("spm", ref), geographic_adjustment: "alaska_hawaii" }],
];

test("a base year moves no unit's resources", () => {
  for (const year of ref.reference_years) {
    const bundle = JSON.parse(gunzipSync(data(`units_${year}.json.gz`)));
    for (const [name, spec] of measures) {
      if (isHealthInclusive(spec)) continue;
      const resources = (anchor_year) =>
        evaluateBundle(bundle, ref, { ...spec, anchor_year }, { includeUnitResults: true })
          .unit_results.map((unit) => unit.resources);
      const plain = resources(null);
      for (const base of [2019, 2024]) {
        assert.deepEqual(resources(base), plain, `${year} ${name} from ${base}`);
      }
    }
  }
});

test("the year shown as base leaves every available measure unchanged", () => {
  for (const year of ref.reference_years) {
    const bundle = JSON.parse(gunzipSync(data(`units_${year}.json.gz`)));
    for (const [name, spec] of measures) {
      if (isHealthInclusive(spec)) continue;
      const result = (anchor_year) => {
        const { elapsed_ms, ...values } = evaluateBundle(bundle, ref, { ...spec, anchor_year });
        return values;
      };
      const plain = result(null);
      assert.deepEqual(result(year), plain, `${year} ${name}`);
      if (plain.tax_model_available !== false && plain.transfer_source_available !== false) {
        assert.ok(Number.isFinite(plain.all_pct), `${year} ${name}`);
      }
    }
  }
});
