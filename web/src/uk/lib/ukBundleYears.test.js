import assert from "node:assert/strict";
import { test } from "node:test";
import {
  UK_BUNDLE_KINDS,
  UK_BUNDLE_YEARS,
  UK_DEFAULT_YEAR,
  ukBundleKindForYear,
  ukBundleUrl,
  ukDataUrl,
} from "./ukBundleYears.js";

test("ukBundleUrl names one file per listed kind and year", () => {
  const [year] = UK_BUNDLE_YEARS;
  assert.equal(
    ukBundleUrl("/poverty/", "synthetic", year, "v"),
    `/poverty/data/uk/units_uk_synthetic_${year}.json.gz?v=v`,
  );
  assert.equal(
    ukBundleUrl("/", "microcosm_uk", year, "v"),
    `/data/uk/units_uk_${year}.json.gz?v=v`,
  );
  assert.equal(
    ukBundleUrl("/", "local", year, "v"),
    `/data/uk/local/units_uk_${year}.json.gz?v=v`,
  );
  for (const kind of UK_BUNDLE_KINDS) {
    for (const y of UK_BUNDLE_YEARS) assert.ok(ukBundleUrl("/", kind, y, "v"));
  }
});

test("ukBundleUrl refuses unlisted years and kinds", () => {
  const [year] = UK_BUNDLE_YEARS;
  assert.throws(() => ukBundleUrl("/", "synthetic", year - 1, "v"), RangeError);
  assert.throws(() => ukBundleUrl("/", "synthetic", String(year), "v"), RangeError);
  assert.throws(() => ukBundleUrl("/", "cps", year, "v"), RangeError);
  assert.throws(() => ukBundleUrl("/", ["synthetic"], year, "v"), RangeError);
  assert.throws(() => ukBundleUrl("/", "toString", year, "v"), RangeError);
});

test("ukDataUrl serves the committed or local summary and reference", () => {
  assert.equal(ukDataUrl("/", "summary.json", "v"), "/data/uk/summary.json?v=v");
  assert.equal(
    ukDataUrl("/", "reference.json", "v", { local: true }),
    "/data/uk/local/reference.json?v=v",
  );
  assert.throws(() => ukDataUrl("/", "units.json", "v"), RangeError);
});

test("real bundles load only for years reference.json publishes", () => {
  const [first, second] = UK_BUNDLE_YEARS;
  assert.equal(ukBundleKindForYear({}, first), "synthetic");
  assert.equal(ukBundleKindForYear({ published_bundles: [] }, first), "synthetic");
  const ref = { published_bundles: [{ year: first }] };
  assert.equal(ukBundleKindForYear(ref, first), "microcosm_uk");
  assert.equal(ukBundleKindForYear(ref, second), "synthetic");
  assert.equal(ukBundleKindForYear({ published_bundles: [second] }, second), "microcosm_uk");
  assert.equal(ukBundleKindForYear({}, first, { local: true }), "local");
});

test("the default year is the validation year, not a projection", () => {
  assert.equal(UK_DEFAULT_YEAR, 2024);
  assert.equal(UK_DEFAULT_YEAR, Math.min(...UK_BUNDLE_YEARS));
});
