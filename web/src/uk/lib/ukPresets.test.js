import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { UK_PRESET_KEYS, defaultUkSpecForPreset } from "../engine/ukEngine.js";
import {
  UK_DEFAULT_PRESET,
  UK_PRESETS,
  UK_TOP_PRESETS,
  ukPresetLabel,
  ukPresetsInGroup,
} from "./ukPresets.js";

const ROOT = new URL("../../../../", import.meta.url);
const REF = JSON.parse(readFileSync(new URL("tests/fixtures/uk/engine_cases.json", ROOT), "utf8")).ref;

test("UK_PRESETS has every preset key, each with a label and a spec", () => {
  assert.deepEqual(Object.keys(UK_PRESETS), [...UK_PRESET_KEYS]);
  for (const key of UK_PRESET_KEYS) {
    const preset = UK_PRESETS[key];
    assert.equal(typeof ukPresetLabel(key, REF), "string");
    assert.deepEqual(preset.apply(REF), defaultUkSpecForPreset(key, REF));
    assert.ok(["hbai", "statutory", "alternative", "counterfactual"].includes(preset.group));
  }
  assert.ok(UK_PRESET_KEYS.includes(UK_DEFAULT_PRESET));
  for (const key of UK_TOP_PRESETS) assert.ok(UK_PRESET_KEYS.includes(key));
  assert.equal(
    ["hbai", "statutory", "alternative", "counterfactual"].flatMap(ukPresetsInGroup).length,
    UK_PRESET_KEYS.length,
  );
  assert.equal(UK_PRESETS.pre_tax_benefit.fixedLineFrom, "hbai_relative_bhc");
});

test("labels carry the share from the reference data", () => {
  const share = REF.methods.broad_median_share_70.value;
  assert.ok(ukPresetLabel("hbai_relative_bhc_70", REF).includes(`${Math.round(share * 1000) / 10}%`));
});

test("preset keys match UK_PRESETS in povcalc/uk/spec.py", { skip: !existsSync(new URL("povcalc/uk/spec.py", ROOT)) && "spec.py not present" }, () => {
  const source = readFileSync(new URL("povcalc/uk/spec.py", ROOT), "utf8");
  for (const key of UK_PRESET_KEYS) {
    const literal = key.replace(/_(40|50|70)$/, "_{suffix}");
    assert.ok(source.includes(`"${key}"`) || source.includes(`"${literal}"`) || source.includes(`f"${literal}"`), key);
  }
});
