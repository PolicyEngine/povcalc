import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  UK_BOOLEAN_FIELDS,
  UK_PRESET_KEYS,
  UK_SPEC_ENUMS,
  defaultUkSpecForPreset,
  normalizeUkSpec,
} from "../engine/ukEngine.js";
import { UK_BUNDLE_YEARS, UK_DEFAULT_YEAR } from "./ukBundleYears.js";
import { UK_DEFAULT_PRESET } from "./ukPresets.js";
import { buildUkScenarioQuery, parseUkScenarioQuery } from "./ukScenarioQuery.js";

const REF = JSON.parse(
  readFileSync(new URL("../../../../tests/fixtures/uk/engine_cases.json", import.meta.url), "utf8"),
).ref;

test("every preset round-trips through a link", () => {
  for (const preset of UK_PRESET_KEYS) {
    for (const year of UK_BUNDLE_YEARS) {
      const spec = defaultUkSpecForPreset(preset, REF);
      const qs = buildUkScenarioQuery(spec, preset, year, REF, { tab: "explore" });
      const params = new URLSearchParams(qs);
      assert.equal(params.get("country"), "uk");
      // Only the preset, year and view: no spec field differs.
      assert.deepEqual(
        [...params.keys()].filter((k) => !["country", "preset", "year", "tab"].includes(k)),
        [],
      );
      const parsed = parseUkScenarioQuery(`?${qs}`, REF);
      assert.equal(parsed.preset, preset);
      assert.equal(parsed.year, year);
      assert.equal(parsed.customised, false);
      assert.deepEqual(parsed.spec, spec);
      assert.deepEqual(parsed.notices, []);
      assert.equal(parsed.view.tab, "explore");
    }
  }
});

test("the default preset and year make the shortest link", () => {
  const spec = defaultUkSpecForPreset(UK_DEFAULT_PRESET, REF);
  assert.equal(buildUkScenarioQuery(spec, UK_DEFAULT_PRESET, UK_DEFAULT_YEAR, REF), "country=uk");
});

// A spec that differs from the preset in every field, still valid.
function everyFieldChanged() {
  const base = defaultUkSpecForPreset("hbai_relative_bhc", REF);
  const spec = { ...base };
  for (const field of UK_BOOLEAN_FIELDS) spec[field] = !base[field];
  for (const [field, values] of Object.entries(UK_SPEC_ENUMS)) {
    spec[field] = values.find((v) => v !== base[field]);
  }
  spec.geography = "scotland";
  spec.anchor = "bundle_year";
  spec.anchor_year = UK_BUNDLE_YEARS.at(-1);
  spec.median_source = "model";
  spec.median_smoothing_years = 1;
  spec.median_share = base.median_share / 2;
  spec.budget_share = base.budget_share / 2;
  spec.expenditure_share_limit = base.expenditure_share_limit / 2;
  spec.threshold_multiplier = base.threshold_multiplier * 3;
  return spec;
}

test("a spec with every field changed round-trips", () => {
  const spec = everyFieldChanged();
  const { spec: valid, notices } = normalizeUkSpec(spec, REF);
  assert.deepEqual(notices, []);
  const qs = buildUkScenarioQuery(valid, "hbai_relative_bhc", UK_BUNDLE_YEARS[1], REF);
  const parsed = parseUkScenarioQuery(qs, REF);
  assert.deepEqual(parsed.notices, []);
  assert.equal(parsed.customised, true);
  assert.equal(parsed.spec.name, "hbai_relative_bhc_custom");
  assert.deepEqual({ ...parsed.spec, name: valid.name }, valid);
  const changed = [...new URLSearchParams(qs).keys()].filter(
    (k) => !["country", "preset", "year"].includes(k),
  );
  const base = defaultUkSpecForPreset("hbai_relative_bhc", REF);
  const differing = Object.keys(valid).filter((k) => k !== "name" && valid[k] !== base[k]);
  assert.deepEqual(changed.sort(), differing.sort());
  // A bundle-year anchor needs the model median and one year.
  assert.equal(differing.length, Object.keys(valid).length - 3);
});

test("links emit only fields that differ from the active preset", () => {
  const spec = { ...defaultUkSpecForPreset("hbai_relative_ahc", REF), include_child_benefit: false };
  const params = new URLSearchParams(buildUkScenarioQuery(spec, "hbai_relative_ahc", UK_DEFAULT_YEAR, REF));
  assert.deepEqual([...params.keys()], ["country", "include_child_benefit"]);
  assert.equal(params.get("include_child_benefit"), "false");
});

test("parsing ignores unknown parameters and refuses invalid values", () => {
  assert.equal(parseUkScenarioQuery("?preset=spm", REF), null);
  const parsed = parseUkScenarioQuery(
    "?country=uk&preset=hbai_absolute_ahc&utm_source=x&housing_costs=rent_only&include_universal_credit=maybe&threshold_multiplier=abc&year=1999",
    REF,
  );
  assert.equal(parsed.preset, "hbai_absolute_ahc");
  assert.equal(parsed.year, UK_DEFAULT_YEAR);
  assert.deepEqual(parsed.spec, defaultUkSpecForPreset("hbai_absolute_ahc", REF));
  assert.equal(parsed.notices.length, 4);
  assert.ok(parsed.notices.some((n) => n.includes("rent_only")));
  const unknownPreset = parseUkScenarioQuery("?country=uk&preset=nope", REF);
  assert.equal(unknownPreset.preset, UK_DEFAULT_PRESET);
  assert.equal(unknownPreset.notices.length, 1);
});

test("a valid but inconsistent link gets the engine's notice", () => {
  const parsed = parseUkScenarioQuery("?country=uk&median_source=published&include_child_benefit=false", REF);
  assert.equal(parsed.spec.median_source, "model");
  assert.equal(parsed.notices.length, 1);
});
