// Census's figures beside povcalc's: the page's words, the rates they quote
// and the rate each measure is compared with.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { defaultSpecForPreset } from "../engine/povEngine.js";
import {
  CORRECTED_SPM,
  CORRECTED_SPM_COLUMN_NOTE,
  CORRECTED_SPM_NOTE,
  MARGIN_2025,
  SAMPLING_NOTE,
  spmComparison,
  spmName,
} from "./censusRates.js";
import { decompositionLabel } from "./decompositionLabels.js";
import { VARIANT_PRESETS, YEARS } from "./variantPresets.js";

const data = (name) =>
  JSON.parse(readFileSync(new URL(`../../public/data/${name}`, import.meta.url), "utf8"));
const summary = data("summary.json");
const refData = data("reference.json");
const correction = summary.historical_series.comparability.breaks
  .find((b) => b.kind === "threshold_correction");

test("Census's corrected SPM rates cover the years BLS corrected and agree with the data's note", () => {
  // BLS corrected 2019 too, but our 2019 rate uses Census's original method.
  assert.deepEqual(
    Object.keys(CORRECTED_SPM).map(Number), [2019, ...correction.first_published_thresholds],
  );
  for (const effect of correction.published_effects) {
    assert.equal(CORRECTED_SPM[effect.year], effect.new_pct, `${effect.year}`);
  }
  for (const [year, rate] of Object.entries(CORRECTED_SPM)) {
    // povcalc's own estimate on the corrected thresholds comes close to each.
    const ours = summary.presets[year].spm_consistent_2026.all_pct;
    assert.ok(Math.abs(ours - rate) < 0.1, `${year}: ${ours}`);
    assert.equal(CORRECTED_SPM_NOTE.includes(`${rate.toFixed(1)}% (${year})`), year !== "2019", year);
  }
  assert.match(CORRECTED_SPM_NOTE, /^The SPM rates for 2020 to 2024 use the poverty thresholds as first published\./);
  assert.match(CORRECTED_SPM_COLUMN_NOTE, /\(SEHSD-WP2026-17, Table 4\)\. Our SPM rates for 2020 to 2024/);
});

test("only the years BLS corrected are named as first published, and none as official", () => {
  assert.deepEqual(
    YEARS.filter((year) => spmName(year) === "SPM as first published"),
    correction.first_published_thresholds,
  );
  for (const year of [2018, 2019, 2025]) assert.equal(spmName(year), "SPM");
});

test("the note on sampling gives Census's margin for both measures", () => {
  assert.equal(MARGIN_2025, 0.3);
  assert.ok(SAMPLING_NOTE.includes("±0.3 percentage points for both the official measure and the SPM (P60-290)"));
});

test("the measure without home internet is compared with the SPM on the same thresholds", () => {
  const difference = (key, year) => {
    const spec = VARIANT_PRESETS[key].apply(refData);
    const beside = spmComparison(summary.presets[year], spec, year, refData.methods);
    return [(summary.presets[year][key].all_pct - beside.all_pct).toFixed(2), beside.name];
  };
  const corrected = "SPM on corrected thresholds";
  assert.deepEqual(YEARS.slice(1).map((year) => difference("spm_ce_no_internet", year)), [
    ["-0.42", corrected], ["-0.33", corrected], ["-0.36", corrected], ["-0.50", corrected],
    ["-0.56", corrected], ["-0.64", corrected], ["-0.59", "SPM"],
  ]);
  // One year's thresholds carried to every year aren't that year's corrected ones.
  const anchored = { ...VARIANT_PRESETS.spm_ce_no_internet.apply(refData), anchor_year: 2019 };
  assert.equal(spmComparison(summary.presets[2022], anchored, 2022, refData.methods).name, "SPM as first published");
  const sameYear = { ...anchored, anchor_year: 2022 };
  assert.equal(spmComparison(summary.presets[2022], sameYear, 2022, refData.methods).name, "SPM on corrected thresholds");
  // Every other measure keeps the published SPM.
  assert.deepEqual(difference("spm_ce_cash_only", 2022), ["-0.89", "SPM as first published"]);
  for (const preset of ["opm", "fpl", "hipm", "spm"]) {
    const spec = defaultSpecForPreset(preset, refData);
    for (const year of YEARS) {
      assert.deepEqual(spmComparison(summary.presets[year], spec, year, refData.methods),
        { all_pct: summary.presets[year].spm.all_pct, name: spmName(year) });
    }
  }
});

test("the decompositions' labels count the 2020 payments and keep official for the OPM", () => {
  for (const year of YEARS) {
    const labels = [
      ...summary.shapley_opm_to_spm[year].components,
      ...summary.opm_to_spm_bridges[year].steps,
      ...summary.marginal_element_effects[year],
    ].map((item) => decompositionLabel(item.label));
    assert.equal(labels.filter((l) => l.includes("2020-21 EIP, 2021 CDCC")).length, 3, `${year}`);
    assert.ok(!labels.some((l) => /EIP\/CDCC|Official SPM/.test(l)), `${year}`);
    for (const label of labels) assert.equal(decompositionLabel(label), label);
  }
});
