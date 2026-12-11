// CE threshold choices in the browser engine. The fixture comes from
// tests/test_ce_choices.py, which writes Python's thresholds for the same
// bundle and a synthetic ratio file, so the two engines stay in step.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  CE_CHOICE_DEFAULTS,
  ceChoiceKey,
  ceChoiceRatios,
  defaultSpecForPreset,
  evaluateBundle,
  generatePythonSnippetFromSpec,
  generateStataSnippetFromSpec,
  normalizeCeChoices,
  usesCeChoices,
} from "./povEngine.js";
import { headlineResult, unavailableModelNotice } from "../lib/headline.js";
import { ceChoiceSummary } from "../lib/ceChoices.js";

const { bundle, refData, cases, microcosm } = JSON.parse(
  readFileSync(
    new URL("../../../tests/fixtures/ce_choices_bundle.json", import.meta.url),
    "utf8",
  ),
);
const ratioData = refData.ce_choice_ratios;
const spm = defaultSpecForPreset("spm", refData);
const options = { includeUnitResults: true };
const thresholds = (spec, data = refData) =>
  evaluateBundle(bundle, data, spec, options).unit_results.map(
    ({ threshold }) => threshold,
  );

for (const { name, spec, thresholds: expected } of cases) {
  test(`Browser CE thresholds match Python for ${name}`, () => {
    assert.deepEqual(thresholds(spec), expected);
  });
}

// Microcosm's thresholds come from povcalc/microcosm.py, a separate Python
// path; the fixture reads them back from who counts as poor.
for (const { name, spec, thresholds: expected } of microcosm.cases) {
  test(`Browser Microcosm CE thresholds match Python for ${name}`, () => {
    const result = evaluateBundle(microcosm.bundle, refData, spec, options);
    assert.deepEqual(
      result.unit_results.map(({ threshold }) => threshold),
      expected,
    );
  });
}

test("the presets default to BLS's CE choices", () => {
  for (const preset of ["opm", "spm", "fpl", "hipm"]) {
    const spec = defaultSpecForPreset(preset, refData);
    assert.equal(ceChoiceKey(spec), ratioData.baseline_key);
    assert.equal(usesCeChoices(spec), false);
  }
  for (const choice of ratioData.choices) {
    assert.equal(choice.options[0].value, choice.default);
  }
});

test("BLS's choices never read the ratio file", () => {
  const { ce_choice_ratios: _, ...withoutRatios } = refData;
  assert.deepEqual(thresholds(spm, withoutRatios), thresholds(spm));
  assert.equal(ceChoiceRatios(withoutRatios, 2025, spm), null);
});

test("CE choices without ratios leave the year unavailable", () => {
  const { ce_choice_ratios: _, ...withoutRatios } = refData;
  const spec = { ...spm, ce_band: "40_60" };
  const missing = evaluateBundle(bundle, withoutRatios, spec);
  assert.equal(missing.ce_choices_available, false);
  assert.equal(headlineResult(missing), null);
  assert.match(unavailableModelNotice(missing, spec, 2025), /not loaded/);

  // A ratio file without 2021 cannot set 2021-anchored thresholds.
  const only2025 = structuredClone(refData);
  delete only2025.ce_choice_ratios.ratios["2021"];
  const anchored = { ...spec, anchor_year: 2021 };
  const outside = evaluateBundle(bundle, only2025, anchored);
  assert.equal(outside.ce_choices_available, false);
  assert.match(
    unavailableModelNotice(outside, anchored, 2025),
    /cover threshold years 2025–2025, so povcalc cannot set 2021/,
  );

  const reasons = structuredClone(refData);
  reasons.ce_choice_ratios.ratios["2025"]["5|1|fcsuti|with_children|40_60|pooled_band"] =
    { unavailable: "fewer than 30 interviews in a tenure group" };
  const suppressed = evaluateBundle(bundle, reasons, spec);
  assert.equal(headlineResult(suppressed), null);
  assert.match(
    unavailableModelNotice(suppressed, spec, 2025),
    /fewer than 30 interviews/,
  );
});

test("a suppressed tenure ratio blocks the tenure split, not the pooled threshold", () => {
  const spec = { ...spm, ce_years: 1 };
  const split = evaluateBundle(bundle, refData, spec);
  assert.equal(split.ce_choices_available, false);
  assert.equal(headlineResult(split), null);
  assert.match(
    unavailableModelNotice(split, spec, 2025),
    /^These CE choices have no 2025 tenure thresholds: owners without a mortgage rest on 19 CE interviews \(fewer than 30\)\. Without the housing tenure split, they set a pooled threshold\.$/,
  );
  const unsplit = { ...spec, housing_tenure_split: false };
  assert.notEqual(headlineResult(evaluateBundle(bundle, refData, unsplit)), null);
  assert.match(ceChoiceSummary(refData, 2025, unsplit), /^Moves BLS's 2025 threshold by \+3\.9%/);
  assert.match(ceChoiceSummary(refData, 2025, spec), /no 2025 tenure thresholds/);
});

test("an own-band cell names each thin group and offers no pooled threshold", () => {
  // Under own bands the pooled threshold mixes every group's own range, so
  // a thin group thins it too.
  const key = "5|1|fcsuti|with_children|47_53|own_band";
  const thin = structuredClone(refData);
  thin.ce_choice_ratios.ratios["2025"][key] = [null, 1.01, null, null];
  thin.ce_choice_ratios.suppressed = {
    2025: {
      [key]:
        "renter rests on 9 interviews; owner_without_mortgage rests on 19 " +
        "interviews (fewer than 30)",
    },
  };
  const reason =
    "renters rest on 9 CE interviews; owners without a mortgage rest on 19 " +
    "CE interviews (fewer than 30).";
  const split = { ...spm, ce_tenure: "own_band" };
  assert.equal(
    unavailableModelNotice(evaluateBundle(bundle, thin, split), split, 2025),
    `These CE choices have no 2025 tenure thresholds: ${reason}`,
  );
  const pooled = { ...split, housing_tenure_split: false };
  assert.equal(
    unavailableModelNotice(evaluateBundle(bundle, thin, pooled), pooled, 2025),
    `These CE choices have no 2025 pooled threshold: ${reason}`,
  );
});

test("a value a replicate weight left without a standard error says so", () => {
  const key = "5|1|fcsuti|with_children|40_60|pooled_band";
  const lost = structuredClone(refData);
  lost.ce_choice_ratios.ratios["2025"][key] = [null, 0.9412, 1.1093, null];
  lost.ce_choice_ratios.suppressed = {
    2025: {
      [key]:
        "renter and pooled have no standard error (replicate 7: no renter " +
        "units in the range it uses)",
    },
  };
  const pooled = { ...spm, ce_band: "40_60", housing_tenure_split: false };
  assert.equal(
    unavailableModelNotice(evaluateBundle(bundle, lost, pooled), pooled, 2025),
    "These CE choices have no 2025 pooled threshold: a CE replicate weight " +
      "leaves renters and the pooled threshold without a standard error.",
  );
});

test("normalizeCeChoices restores BLS's choices povcalc cannot honor", () => {
  const chosen = { ...spm, ce_years: 3, ce_band: "40_60" };
  // Live, on the component basket, with offered values: kept as is.
  assert.equal(normalizeCeChoices(chosen, ratioData, true), chosen);
  assert.equal(normalizeCeChoices(spm, ratioData, false), spm);
  const reset = { ...spm };
  // The option is off, or the ratios have not loaded.
  assert.deepEqual(normalizeCeChoices(chosen, ratioData, false), reset);
  assert.deepEqual(normalizeCeChoices(chosen, undefined, true), reset);
  // Another threshold structure.
  const opm = { ...chosen, threshold_structure: "orshansky_food_multiplier" };
  assert.deepEqual(normalizeCeChoices(opm, ratioData, true), {
    ...opm,
    ...CE_CHOICE_DEFAULTS,
  });
  // A value the file does not offer resets that choice alone.
  const odd = { ...chosen, ce_lag: 7 };
  assert.deepEqual(normalizeCeChoices(odd, ratioData, true), chosen);
  // The input is never modified.
  assert.equal(odd.ce_lag, 7);
});

test("links carry CE choices as spec fields", () => {
  // parseScenarioQuery copies a link's settings onto the SPM default, typed
  // by the default's type, as buildScenarioQuery wrote them.
  const params = new URLSearchParams("ce_years=3&ce_band=40_60");
  const spec = { ...spm };
  for (const [k, def] of Object.entries(spm)) {
    if (!params.has(k)) continue;
    spec[k] = typeof def === "number" ? Number(params.get(k)) : params.get(k);
  }
  assert.equal(ceChoiceKey(spec), "3|1|fcsuti|with_children|40_60|pooled_band");
  assert.deepEqual(normalizeCeChoices(spec, ratioData, true), spec);
});

test("the CE summary gives each tenure's change and standard error", () => {
  const spec = { ...spm, ce_band: "40_60" };
  assert.equal(
    ceChoiceSummary(refData, 2025, spec),
    "Moves BLS's 2025 thresholds for renters +7.3%, standard error 1.0 points; " +
      "owners with a mortgage −5.9%, standard error 1.0 points; " +
      "owners without one +10.9%, standard error 1.0 points.",
  );
  assert.equal(
    ceChoiceSummary(refData, 2025, { ...spec, housing_tenure_split: false }),
    "Moves BLS's 2025 threshold by +1.9%, standard error 1.0 points.",
  );
  assert.equal(ceChoiceSummary(refData, 2025, spm), null);
  // Away from BLS's basket the thresholds are no longer BLS's.
  assert.match(
    ceChoiceSummary(refData, 2025, { ...spec, ce_include_internet: false }),
    /^Moves the 2025 thresholds for renters \+7\.3%/,
  );
});

test("exports carry or flag CE choices", () => {
  const spec = { ...spm, ce_years: 3, ce_band: "40_60" };
  const python = generatePythonSnippetFromSpec(spec, null, 2025, refData);
  assert.match(python, /ce_years=3,/);
  assert.match(python, /ce_band="40_60",/);
  const native = generateStataSnippetFromSpec(spec, null, 2025, refData);
  assert.match(native, /CE threshold choices 3\|1\|fcsuti\|with_children\|40_60/);
  const bridge = generateStataSnippetFromSpec(
    spec, null, 2025, refData, "cps", "bridge",
  );
  assert.match(bridge, /ce_band="40_60",/);
});
