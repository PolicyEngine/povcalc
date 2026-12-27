import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { UK_PRESET_KEYS, defaultUkSpecForPreset } from "../engine/ukEngine.js";
import { UK_BUNDLE_YEARS } from "./ukBundleYears.js";
import {
  UK_STATA_PRESETS,
  generateUkPythonSnippet,
  generateUkStataSnippet,
  ukExportRefusalNotice,
} from "./ukSnippets.js";

const REF = JSON.parse(
  readFileSync(new URL("../../../../tests/fixtures/uk/engine_cases.json", import.meta.url), "utf8"),
).ref;
const [YEAR] = UK_BUNDLE_YEARS;

test("Python snippet for every preset names the preset and nothing else", () => {
  for (const preset of UK_PRESET_KEYS) {
    const code = generateUkPythonSnippet(defaultUkSpecForPreset(preset, REF), preset, YEAR, REF);
    assert.match(code, /from povcalc\.uk import /);
    assert.ok(code.includes(`UKPovertyMeasure.from_preset("${preset}")`), preset);
    assert.ok(code.includes(`load_uk_bundle(${YEAR})`) || code.includes(`bundles[${YEAR}]`));
    // No reference value leaks into the code: the preset carries them.
    for (const record of Object.values(REF.methods)) {
      if (typeof record.value === "number" && !Number.isInteger(record.value)) {
        assert.ok(!code.includes(String(record.value)), `${preset}: ${record.value}`);
      }
    }
  }
});

test("Python snippet lists every changed field as a Python literal", () => {
  const base = defaultUkSpecForPreset("hbai_relative_ahc", REF);
  const spec = {
    ...base,
    include_child_benefit: false,
    geography: "wales",
    threshold_multiplier: base.threshold_multiplier * 3,
    name: "hbai_relative_ahc_custom",
  };
  const code = generateUkPythonSnippet(spec, "hbai_relative_ahc", YEAR, REF);
  assert.ok(code.includes("    include_child_benefit=False,"));
  assert.ok(code.includes('    geography="wales",'));
  assert.ok(code.includes(`    threshold_multiplier=${spec.threshold_multiplier},`));
  assert.ok(!code.includes("name="));
  assert.ok(!code.includes("true") && !code.includes("null"));
});

test("Python snippet loads every bundle year when the spec needs them", () => {
  const spec = defaultUkSpecForPreset("smc_style", REF);
  const code = generateUkPythonSnippet(spec, "smc_style", YEAR, REF);
  assert.ok(code.includes("UK_BUNDLE_YEARS"));
  assert.ok(code.includes("bundles_by_year=bundles"));
  const pre = generateUkPythonSnippet(defaultUkSpecForPreset("pre_tax_benefit", REF), "pre_tax_benefit", YEAR, REF);
  assert.ok(pre.includes("at the line of hbai_relative_bhc"));
  // The comment follows the spec: a changed measure floats its own line.
  const changed = { ...defaultUkSpecForPreset("pre_tax_benefit", REF), include_child_benefit: true };
  assert.ok(!generateUkPythonSnippet(changed, "pre_tax_benefit", YEAR, REF).includes("at the line of"));
});

test("Stata export covers the official HBAI presets only", () => {
  assert.ok(UK_STATA_PRESETS.length > 0);
  for (const preset of UK_PRESET_KEYS) {
    const spec = defaultUkSpecForPreset(preset, REF);
    if (UK_STATA_PRESETS.includes(preset)) {
      assert.equal(ukExportRefusalNotice(spec, preset, REF, "stata"), null, preset);
      const code = generateUkStataSnippet(spec, preset, YEAR, REF);
      assert.match(code, /SN 5828/);
      assert.match(code, /has not checked these variable names/);
      assert.match(code, /scalar line = /);
    } else {
      assert.match(ukExportRefusalNotice(spec, preset, REF, "stata"), /official HBAI/);
      assert.throws(() => generateUkStataSnippet(spec, preset, YEAR, REF), /official HBAI/);
    }
  }
  const changed = { ...defaultUkSpecForPreset("hbai_relative_bhc", REF), include_child_benefit: false };
  assert.throws(() => generateUkStataSnippet(changed, "hbai_relative_bhc", YEAR, REF), /changed settings/);
});

test("Stata export needs a year HBAI has published", () => {
  const later = UK_BUNDLE_YEARS.at(-1);
  for (const preset of ["hbai_relative_bhc", "hbai_absolute_ahc"]) {
    const spec = defaultUkSpecForPreset(preset, REF);
    assert.match(ukExportRefusalNotice(spec, preset, REF, "stata", later), /has not published/);
    assert.throws(() => generateUkStataSnippet(spec, preset, later, REF), /has not published/);
    assert.equal(ukExportRefusalNotice(spec, preset, REF, "python", later), null);
  }
});

test("Stata absolute line is the reference line in pounds per week", () => {
  const spec = defaultUkSpecForPreset("hbai_absolute_ahc", REF);
  const code = generateUkStataSnippet(spec, "hbai_absolute_ahc", YEAR, REF);
  const weekly = REF.medians_and_lines.absolute_line_week.fye2025.ahc[String(YEAR)];
  assert.ok(code.includes(`scalar line = ${weekly}`));
});

test("invalid specs are refused for every export", () => {
  const spec = { ...defaultUkSpecForPreset("hbai_relative_bhc", REF), housing_costs: "rent_only" };
  assert.ok(ukExportRefusalNotice(spec, "hbai_relative_bhc", REF));
  assert.throws(() => generateUkPythonSnippet(spec, "hbai_relative_bhc", YEAR, REF));
});
