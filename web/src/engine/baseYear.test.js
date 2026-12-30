import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { gunzipSync } from "node:zlib";

import { defaultSpecForPreset, evaluateBundle, isHealthInclusive } from "./povEngine.js";
import { VARIANT_PRESETS } from "../lib/variantPresets.js";

const data = (file) => readFileSync(new URL(`../../public/data/${file}`, import.meta.url));
const ref = JSON.parse(data("reference.json"));
const measures = [
  ...["opm", "spm", "fpl", "hipm"].map((name) => [name, defaultSpecForPreset(name, ref)]),
  ...Object.entries(VARIANT_PRESETS).map(([name, variant]) => [name, variant.apply(ref)]),
  ["pooled tenure", { ...defaultSpecForPreset("spm", ref), housing_tenure_split: false }],
  ["Alaska and Hawaii prices",
    { ...defaultSpecForPreset("spm", ref), geographic_adjustment: "alaska_hawaii" }],
];

test("a base year leaves resources fixed outside health benefits", () => {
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

test("a base year adjusts the gross health benefit, leaving expenses fixed", () => {
  const { bundle } = JSON.parse(readFileSync(
    new URL("../../../tests/fixtures/household_bundle.json", import.meta.url),
  ));
  const spec = defaultSpecForPreset("hipm", ref);
  const u = bundle.cohabiting;
  u.hib = [...u.hin];
  // Each unit has full coverage. Only its expenses reduce the margin
  // compared with leaving both insurance fields out.
  for (const anchor_year of ref.reference_years) {
    const evaluate = (health) => evaluateBundle(bundle, ref, {
      ...spec, anchor_year,
      include_health_insurance_need: health,
      include_health_insurance_benefit: health,
    }, { includeUnitResults: true }).unit_results;
    const plain = evaluate(false);
    evaluate(true).forEach(({ resources, threshold }, i) => {
      const expected = plain[i].resources - plain[i].threshold - u.prem[i] - u.nonprem[i];
      assert.equal(resources - threshold, expected, String(anchor_year));
    });
  }
});
