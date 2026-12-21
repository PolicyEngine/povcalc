import assert from "node:assert/strict";
import { test } from "node:test";
import {
  latestPublishedChildRate,
  statutoryTargetRows,
  targetRowLabel,
  targetView,
} from "./ukTargets.js";
import { publishedComparator, publishedContext, publishedSeries } from "./ukData.js";

const SRC = { source_title: "t", source_url: "https://example.org/t" };
// Test shares, not the statutory ones.
const STATUTORY = {
  cpa2010: {
    relative: { line_median_share: 0.6, target_share: 0.11, ...SRC },
    combined_low_income_and_material_deprivation: {
      line_median_share: 0.7,
      target_share: 0.06,
      ...SRC,
    },
    persistent: { line_median_share: 0.6, target_share: null, ...SRC },
    target_year: { value: 2020, ...SRC },
    repealed_targets: { value: true, ...SRC },
  },
  scotland2017: {
    targets: {
      final: { year: 2030, relative: 0.11, combined_low_income_and_material_deprivation: 0.06, ...SRC },
    },
  },
};
const PRESETS = {
  cpa2010_relative: {},
  cpa2010_combined_low_income: {},
  scotland2017_relative: {},
  scotland2017_combined_low_income: {},
  hbai_relative_bhc_70: {},
};
const rec = (preset, group, year, value) => ({
  preset, group, year, value, unit: "percent", period: `FYE ${year + 1}`, ...SRC,
});
const REF = {
  preset_published_comparison: {
    cpa2010_combined_low_income: {
      low_income_series: "hbai_relative_bhc_70",
      context_label: "Not comparable: Microcosm UK has no material deprivation items",
      comparable_note: "Compared with the 70% series.",
    },
    scotland2017_combined_low_income: {
      low_income_series: null,
      context_label: "Not comparable: Microcosm UK has no material deprivation items",
    },
  },
  benchmarks: {
    records: [
      rec("cpa2010_relative", "children", 2023, 20),
      rec("cpa2010_relative", "children", 2024, 21),
      rec("cpa2010_combined_low_income", "children", 2024, 13.7),
      rec("hbai_relative_bhc_70", "children", 2024, 31),
      rec("hbai_relative_bhc_70", "all", 2024, 24),
    ],
  },
};

test("target rows name the act, measure, date and preset", () => {
  const rows = statutoryTargetRows(STATUTORY, PRESETS);
  const keys = rows.map((r) => `${r.act}:${r.measure}:${r.stage}:${r.preset}`);
  assert.deepEqual(keys, [
    "cpa2010:relative:target:cpa2010_relative",
    "cpa2010:combined_low_income_and_material_deprivation:target:cpa2010_combined_low_income",
    "cpa2010:persistent:target:null",
    "scotland2017:relative:final:scotland2017_relative",
    "scotland2017:combined_low_income_and_material_deprivation:final:scotland2017_combined_low_income",
  ]);
  assert.equal(targetRowLabel(rows[0]), "Child Poverty Act 2010: relative low income");
  assert.ok(rows[0].repealed);
});

test("a comparable target shows the model gap and the latest published rate", () => {
  const [row] = statutoryTargetRows(STATUTORY, PRESETS);
  const v = targetView(row, { headline_pct: 25, child_pct: 25 }, REF);
  assert.equal(v.comparable, true);
  assert.ok(Math.abs(v.gap - 14) < 1e-9);
  assert.equal(v.published.value, 21);
  assert.equal(v.published.year, 2024);
});

test("a combined target never shows a gap; the published combined rate is context", () => {
  const rows = statutoryTargetRows(STATUTORY, PRESETS);
  const combined = rows.find((r) => r.preset === "cpa2010_combined_low_income");
  const v = targetView(combined, { headline_pct: 29.4, child_pct: 29.4 }, REF);
  assert.equal(v.comparable, false);
  assert.equal(v.gap, null);
  assert.equal(v.gapText, "Not comparable: Microcosm UK has no material deprivation items");
  assert.equal(v.modelNote, "Low-income leg only");
  assert.equal(v.published.value, 13.7);
  assert.equal(v.publishedNote, "Combined measure (context only)");
  assert.equal(v.legPublished.value, 31);
  const scot = rows.find((r) => r.preset === "scotland2017_combined_low_income");
  const vs = targetView(scot, { headline_pct: 30 }, REF);
  assert.equal(vs.gap, null);
  assert.equal(vs.published, null);
  assert.equal(vs.legPublished, null);
});

test("headline comparators route the combined preset to its low-income leg", () => {
  const leg = publishedComparator(REF, "cpa2010_combined_low_income", 2024, "child");
  assert.equal(leg.value, 31);
  assert.equal(leg.note, "Compared with the 70% series.");
  assert.equal(publishedComparator(REF, "scotland2017_combined_low_income", 2024, "child"), null);
  const ctx = publishedContext(REF, "cpa2010_combined_low_income", 2024, "child");
  assert.equal(ctx.record.value, 13.7);
  assert.match(ctx.label, /^Not comparable/);
  assert.equal(publishedContext(REF, "cpa2010_relative", 2024, "child"), null);
  assert.deepEqual(publishedSeries(REF, "cpa2010_combined_low_income", "child").values, { 2024: 31 });
  assert.equal(latestPublishedChildRate(REF, "missing"), null);
});
