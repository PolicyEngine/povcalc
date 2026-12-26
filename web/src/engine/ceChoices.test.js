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
  exportRefusalNotice,
  generatePythonSnippetFromSpec,
  generateStataSnippetFromSpec,
  normalizeCeChoices,
  usesCeChoices,
} from "./povEngine.js";
import { headlineResult, unavailableModelNotice } from "../lib/headline.js";
import {
  ceChoiceLabels,
  ceChoiceSummary,
  isCeRatioDocument,
} from "../lib/ceChoices.js";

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
  assert.equal(
    unavailableModelNotice(outside, anchored, 2025),
    "The CE choice ratio file has no ratios for threshold year 2021, so " +
      "povcalc cannot set thresholds under these CE choices.",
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
  assert.match(ceChoiceSummary(refData, 2025, unsplit), /^Moves the 2025 base threshold by \+3\.9%/);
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
    "Moves the 2025 base thresholds for renters +7.3%, standard error 1.0 points; " +
      "owners with a mortgage −5.9%, standard error 1.0 points; " +
      "owners without one +10.9%, standard error 1.0 points.",
  );
  assert.equal(
    ceChoiceSummary(refData, 2025, { ...spec, housing_tenure_split: false }),
    "Moves the 2025 base threshold by +1.9%, standard error 1.0 points.",
  );
  assert.equal(ceChoiceSummary(refData, 2025, spm), null);
  // Away from BLS's basket the ratio scales that basket's own base.
  assert.match(
    ceChoiceSummary(refData, 2025, { ...spec, ce_include_internet: false }),
    /^Moves the 2025 base thresholds for renters \+7\.3%/,
  );
});

test("the Python export writes string fields as Python literals", () => {
  const spec = { ...spm, ce_band: "40_60", inflation_index: 'a"b' };
  const python = generatePythonSnippetFromSpec(spec, null, 2025, refData);
  assert.match(python, /ce_band="40_60",/);
  assert.match(python, /inflation_index="a\\"b",/);
});

test("exports carry or flag CE choices", () => {
  const spec = { ...spm, ce_years: 3, ce_band: "40_60" };
  // The exports check the cell, so the file needs this one.
  const data = structuredClone(refData);
  data.ce_choice_ratios.ratios["2025"][ceChoiceKey(spec)] = [1, 1, 1, 1];
  const python = generatePythonSnippetFromSpec(spec, null, 2025, data);
  assert.match(python, /ce_years=3,/);
  assert.match(python, /ce_band="40_60",/);
  const native = generateStataSnippetFromSpec(spec, null, 2025, data);
  assert.match(native, /CE threshold choices 3\|1\|fcsuti\|with_children\|40_60/);
  const bridge = generateStataSnippetFromSpec(
    spec, null, 2025, data, "cps", "bridge",
  );
  assert.match(bridge, /ce_band="40_60",/);
});

test("exports refuse the CE choices the engine refuses, by base year", () => {
  const three = { ...spm, ce_years: 3 };
  const noLag = { ...spm, ce_lag: 0 };
  const data = structuredClone(refData);
  data.ce_choice_ratios.ratios["2025"][ceChoiceKey(noLag)] = {
    unavailable:
      "window 2021Q2-2026Q1 lies outside the cached CE files (2014Q2-2025Q1)",
  };
  // [spec, reference year, dataset, the thresholds' base year]
  for (const [spec, year, dataset, base] of [
    [three, 2019, "cps", 2019],
    [{ ...three, anchor_year: 2019 }, 2025, "cps", 2019],
    [{ ...three, anchor_year: 2019 }, 2025, "microcosm", 2019],
    [noLag, 2025, "cps", 2025],
    // A suppressed tenure ratio.
    [{ ...spm, ce_years: 1 }, 2025, "cps", 2025],
  ]) {
    const { notice } = ceChoiceRatios(data, base, spec);
    const label = `${ceChoiceKey(spec)} ${dataset} ${year}`;
    assert.ok(notice, label);
    assert.equal(exportRefusalNotice(spec, year, data, dataset), notice, label);
    assert.throws(
      () => generatePythonSnippetFromSpec(spec, null, year, data, dataset),
      { message: notice },
      label,
    );
    for (const mode of ["native", "bridge"]) {
      assert.throws(
        () => generateStataSnippetFromSpec(spec, null, year, data, dataset, mode),
        { message: notice },
        label,
      );
    }
  }
  // A base the file covers applies them to an older reference year.
  const based = { ...three, anchor_year: 2021 };
  assert.equal(exportRefusalNotice(based, 2019, data), null);
  assert.match(
    generatePythonSnippetFromSpec(based, null, 2019, data),
    /ce_years=3,/,
  );
  // BLS's choices export for 2019 without the ratio file.
  const { ce_choice_ratios: _, ...withoutRatios } = refData;
  const anchored = { ...spm, anchor_year: 2019 };
  assert.equal(exportRefusalNotice(anchored, 2025, withoutRatios), null);
  assert.match(
    generatePythonSnippetFromSpec(spm, "spm", 2019, withoutRatios),
    /PovertyMeasure\.from_preset\("spm"\)/,
  );
});

test("a cell a replicate weight emptied says why in readers' words", () => {
  const key = "5|1|fcsuti|two_children|47_53|pooled_band";
  const gone = structuredClone(refData);
  gone.ce_choice_ratios.ratios["2025"][key] = {
    unavailable:
      "renter, owner_with_mortgage, owner_without_mortgage and pooled have " +
      "no standard error (replicate 1: no units in the sample)",
  };
  const spec = { ...spm, ce_sample: "two_children" };
  assert.equal(
    unavailableModelNotice(evaluateBundle(bundle, gone, spec), spec, 2025),
    "These CE choices have no 2025 threshold: a CE replicate weight leaves " +
      "renters, owners with a mortgage, owners without a mortgage and the " +
      "pooled threshold without a standard error.",
  );
});

test("the summary says the ratio applies before health insurance need", () => {
  const spec = {
    ...defaultSpecForPreset("hipm", refData),
    ce_band: "40_60",
    housing_tenure_split: false,
  };
  assert.match(
    ceChoiceSummary(refData, 2025, spec),
    /^Moves the 2025 base threshold before health insurance need by /,
  );
});

test("the guided summary names a spec's CE choices in the file's labels", () => {
  const spec = { ...spm, ce_years: 3, ce_band: "40_60" };
  const labelled = structuredClone(ratioData);
  for (const choice of labelled.choices) {
    for (const option of choice.options) option.label = `${choice.key} ${option.value}`;
  }
  assert.deepEqual(ceChoiceLabels(spec, labelled), ["years 3", "band 40_60"]);
  assert.deepEqual(ceChoiceLabels(spm, ratioData), []);
  assert.deepEqual(ceChoiceLabels(spec, null), ["ce_years=3", "ce_band=40_60"]);
});

test("isCeRatioDocument refuses a file that would crash or mislead the page", () => {
  assert.equal(isCeRatioDocument(ratioData), true);
  const key = "1|1|fcsuti|with_children|47_53|pooled_band";
  const broken = {
    "a null choice": (d) => d.choices.push(null),
    "a choice twice": (d) => d.choices.push(d.choices[0]),
    "a choice without options": (d) => delete d.choices[0].options,
    "numeric option values": (d) => {
      d.choices[0].options = d.choices[0].options.map((o) => ({
        ...o,
        value: Number(o.value),
      }));
    },
    "a primitive option": (d) => d.choices[0].options.push(5),
    "no years": (d) => {
      d.ratios = {};
    },
    "a three-value cell": (d) => d.ratios["2025"][key].pop(),
    "a ratio of zero": (d) => {
      d.ratios["2025"][key][0] = 0;
    },
    "an unavailable cell without a reason": (d) => {
      d.ratios["2025"][key] = { unavailable: "" };
    },
    "no standard errors": (d) => delete d.standard_errors,
    "a ratio with a null standard error": (d) => {
      d.standard_errors["2025"][key][0] = null;
    },
    "a standard error beside a null": (d) => {
      d.standard_errors["2025"][key][2] = 0.01;
    },
    "a null without a reason": (d) => delete d.suppressed["2025"][key],
    "a reason that is not words": (d) => {
      d.suppressed["2025"][key] = { renter: 27 };
    },
    "a malformed no-standard-error map": (d) => {
      d.no_standard_error["2025"][key] = "renter";
    },
    "a padded years option": (d) => {
      d.choices.find((c) => c.key === "years").options.push({ value: "03", label: "3" });
    },
    "a NaN years option": (d) => {
      d.choices.find((c) => c.key === "years").options[1].value = "NaN";
    },
    "a band value with a quote": (d) => {
      d.choices.find((c) => c.key === "band").options[1].value = '45"55';
    },
    "BLS's band missing": (d) => {
      const band = d.choices.find((c) => c.key === "band");
      band.options = band.options.filter((o) => o.value !== "47_53");
    },
    "BLS's band twice": (d) => {
      const band = d.choices.find((c) => c.key === "band");
      band.options[1] = { value: "47_53", label: "again" };
    },
    "a blank label": (d) => {
      d.choices[0].options[0].label = " ";
    },
    "the key order joined": (d) => {
      d.key_order = [d.key_order.join("|")];
    },
    "a ratio of 1e308": (d) => {
      d.ratios["2025"][key][0] = 1e308;
    },
    "a standard error of 1e308": (d) => {
      d.standard_errors["2025"][key][0] = 1e308;
    },
    "a standard error for no cell": (d) => {
      d.standard_errors["2025"]["9|9|x|y|z|w"] = [0.01, 0.01, 0.01, 0.01];
    },
    "a blank unavailable reason": (d) => {
      d.ratios["2025"][key] = { unavailable: " " };
    },
    "standard errors left beside an unavailable cell": (d) => {
      d.ratios["2025"][key] = { unavailable: "window outside the files" };
    },
    "a cell key no link can select": (d) => {
      const moved = key.replace("47_53", "47-53");
      d.ratios["2025"][moved] = d.ratios["2025"][key];
      d.standard_errors["2025"][moved] = d.standard_errors["2025"][key];
      delete d.ratios["2025"][key];
      delete d.standard_errors["2025"][key];
    },
    "standard errors for a year with no ratios": (d) => {
      d.standard_errors["2031"] = {};
    },
    "a blank reason in a year with no ratios": (d) => {
      d.suppressed["2031"] = { [key]: " " };
    },
  };
  // A year whose cells are all unavailable needs no standard-error map.
  const window = {
    ...structuredClone(ratioData),
    ratios: { 2025: { [key]: { unavailable: "window outside the files" } } },
    standard_errors: {},
    suppressed: {},
    no_standard_error: {},
  };
  assert.equal(isCeRatioDocument(window), true);
  // So does one whose only listed cell has no ratio left.
  const nulls = {
    ...window,
    ratios: { 2025: { [key]: [null, null, null, null] } },
    suppressed: { 2025: { [key]: "every value rests on too few interviews" } },
  };
  assert.equal(isCeRatioDocument(nulls), true);
  for (const [name, breakIt] of Object.entries(broken)) {
    const doc = structuredClone(ratioData);
    assert.equal(isCeRatioDocument(doc), true, name);
    breakIt(doc);
    assert.equal(isCeRatioDocument(doc), false, name);
  }
});

test("CE choices refuse base years before 2020 under every basket", () => {
  const refusal = (year) =>
    "CE choices apply to threshold years from 2020, the first year whose " +
    "published CPS ASEC thresholds follow BLS's current choices, so povcalc " +
    `cannot set ${year} thresholds under these CE choices.`;
  const spec = { ...spm, ce_band: "40_60", anchor_year: 2019 };
  const notice = ceChoiceRatios(refData, 2019, spec).notice;
  assert.equal(notice, refusal(2019));
  assert.equal(ceChoiceSummary(refData, 2019, spec), notice);
  // Unanchored, the reference year decides.
  const unanchored = { ...spm, ce_band: "40_60" };
  assert.equal(ceChoiceRatios(refData, 2019, unanchored).notice, refusal(2019));
  assert.equal(ceChoiceRatios(refData, 2018, unanchored).notice, refusal(2018));
  // The harmonized basket builds 2019 from BLS's revised components, so the
  // notice states the rule, not a method for povcalc's 2019 thresholds.
  const harmonized = { ...unanchored, harmonize_ce_methodology: true };
  assert.equal(ceChoiceRatios(refData, 2019, harmonized).notice, refusal(2019));
  assert.equal(ceChoiceRatios(refData, 2019, spm), null);
});

test("a year the ratio file lacks is named, inside or past its span", () => {
  // The fixture's file holds 2021 and 2025, so 2023 sits inside its span.
  const spec = { ...spm, ce_band: "40_60" };
  for (const year of [2023, 2026]) {
    assert.equal(
      ceChoiceRatios(refData, year, spec).notice,
      `The CE choice ratio file has no ratios for threshold year ${year}, ` +
        "so povcalc cannot set thresholds under these CE choices.",
    );
  }
});

function referenceFamilyBundle(year, tenures) {
  const fill = (value) => tenures.map(() => value);
  const cohabiting = Object.fromEntries(
    Object.keys(bundle.cohabiting).map((key) => [key, fill(0)]),
  );
  return {
    reference_year: year,
    cohabiting: {
      ...cohabiting,
      ten: tenures,
      fips: fill(6),
      nper: fill(4),
      adults: fill(2),
      kids: fill(2),
      eq10k: fill(10000),
      geo10k: fill(10000),
      ce_thresh: tenures.map((code) => refData.spm_base_thresholds[year][code]),
    },
  };
}

test("Live CE choices apply finite ratios and standard errors across the grid", () => {
  const variants = ratioData.choices.reduce(
    (specs, { key, options: choices }) => specs.flatMap((spec) =>
      choices.map(({ value }) => ({ ...spec, ["ce_" + key]: value })),
    ),
    [spm],
  );
  assert.equal(variants.length, 864);
  const ratios = {};
  const standardErrors = {};
  let seed = 20261211;
  function draw() {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 2 ** 32;
  }
  for (const spec of variants) {
    ratios[ceChoiceKey(spec)] = Array.from({ length: 4 }, () => 0.75 + draw() / 2);
    standardErrors[ceChoiceKey(spec)] = Array.from({ length: 4 }, () => draw() / 10);
  }
  ratios[ratioData.baseline_key] = [1, 1, 1, 1];
  standardErrors[ratioData.baseline_key] = [0, 0, 0, 0];
  const doc = {
    ...ratioData,
    ratios: { 2025: ratios },
    standard_errors: { 2025: standardErrors },
    suppressed: {},
    no_standard_error: {},
  };
  assert.equal(isCeRatioDocument(doc), true);
  const data = { ...refData, ce_choice_ratios: doc };
  const sample = referenceFamilyBundle(2025, [1, 2, 3]);
  const names = ["owner_with_mortgage", "owner_without_mortgage", "renter"];
  const bases = refData.spm_base_thresholds[2025];
  const pooled = refData.spm_all_tenure_bases[2025];
  for (const spec of variants) {
    const live = normalizeCeChoices(spec, doc, true);
    const key = ceChoiceKey(spec);
    assert.equal(ceChoiceKey(live), key);
    assert.equal(ceChoiceKey(normalizeCeChoices(spec, doc, false)), doc.baseline_key);
    if (!usesCeChoices(live)) continue;
    for (const split of [true, false]) {
      const choice = { ...live, housing_tenure_split: split };
      const lookup = ceChoiceRatios(data, 2025, choice);
      const needed = split ? [1, 2, 3] : ["pooled"];
      for (const code of needed) {
        const position = doc.ratio_order.indexOf(names[code - 1] ?? code);
        assert.equal(lookup.ratios[code], ratios[key][position]);
        assert.ok(Number.isFinite(lookup.ratios[code]) && lookup.ratios[code] > 0);
        assert.equal(lookup.standardErrors[code], standardErrors[key][position]);
        assert.ok(Number.isFinite(lookup.standardErrors[code]) && lookup.standardErrors[code] >= 0);
      }
      const result = evaluateBundle(sample, data, choice, options);
      assert.equal(result.n_units, 3);
      for (const [i, row] of result.unit_results.entries()) {
        assert.ok(Number.isFinite(row.threshold) && row.threshold > 0);
        const base = split ? bases[i + 1] : pooled;
        const ratio = lookup.ratios[split ? i + 1 : "pooled"];
        assert.ok(Math.abs(row.threshold - base * ratio) <= 0.5);
      }
    }
  }
});

test("Live BLS defaults reproduce the published whole-dollar reference thresholds", () => {
  const names = ["owner_with_mortgage", "owner_without_mortgage", "renter"];
  for (const year of [2021, 2025]) {
    const sample = referenceFamilyBundle(year, [1, 2, 3]);
    const live = normalizeCeChoices(
      { ...spm, harmonize_ce_methodology: true }, ratioData, true,
    );
    const published = refData.ce_components.years[year].published_bls_thresholds_082;
    if (year === 2021) {
      Object.assign(sample.cohabiting, {
        c_thresh: names.map((name) => Math.round(published[name])),
        c_house: [0, 0, 0],
        c_other: [0, 0, 0],
      });
    }
    const result = evaluateBundle(sample, refData, live, options);
    assert.deepEqual(
      result.unit_results.map(({ threshold }) => threshold),
      names.map((name) => Math.round(published[name])),
    );
  }
});

test("Microcosm retains modeled assistance even if a lower CPS cap would bind", () => {
  const data = structuredClone(microcosm.bundle);
  const spec = { ...spm, ce_reference_share: 0.78 };
  const before = evaluateBundle(data, refData, spec, options);
  data.cohabiting.house[0] += 50000;
  const result = evaluateBundle(data, refData, spec, options);
  assert.equal(result.unit_results[0].resources, before.unit_results[0].resources + 50000);
});
