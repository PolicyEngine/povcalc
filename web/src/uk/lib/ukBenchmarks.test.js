import assert from "node:assert/strict";
import { test } from "node:test";
import {
  benchmarkCounts,
  benchmarkRows,
  breakdownModel,
  normaliseBenchmarkRow,
  reviewThresholds,
  thresholdText,
} from "./ukBenchmarks.js";

// Test thresholds, deliberately not the packaged values.
const METHODS = {
  benchmark_review_overall_pp: { value: 1.5 },
  benchmark_review_group_pp: { value: 2.5 },
  benchmark_review_breakdown_pp: { value: 4 },
  benchmark_review_median_share: { value: 0.04 },
};
const SRC = { source_title: "t", source_url: "https://example.org/t" };

const SUMMARY = {
  presets: {
    2024: {
      hbai_relative_bhc: {
        all_pct: 20,
        child_pct: 30,
        median_week: 720,
        by_region: { LONDON: { pct: 30 } },
        by_country: { WALES: { pct: 10 } },
        by_tenure: {
          RENT_FROM_COUNCIL: { pct: 40, poor_thousands: 400, universe_thousands: 1000 },
          RENT_FROM_HA: { pct: 20, poor_thousands: 600, universe_thousands: 3000 },
          RENT_PRIVATELY: { pct: null, poor_thousands: null, universe_thousands: null, tier: "withheld" },
        },
      },
      hbai_relative_bhc_70: { all_pct: 24, child_pct: 29.4 },
      cpa2010_combined_low_income: { all_pct: 22, child_pct: 29.4, headline_pct: 29.4 },
    },
  },
};

const rec = (preset, group, value, extra = {}) => ({
  preset,
  group,
  year: 2024,
  value,
  unit: "percent",
  ...SRC,
  ...extra,
});

const REF = {
  methods: METHODS,
  presets: {
    cpa2010_combined_low_income: { universe: "children" },
    hbai_relative_bhc_70: { universe: "all" },
  },
  preset_published_comparison: {
    cpa2010_combined_low_income: {
      low_income_series: "hbai_relative_bhc_70",
      context_label: "Not comparable: Microcosm UK has no material deprivation items",
      comparable_note: "Compared with the 70% series.",
    },
  },
  medians_and_lines: {
    published_median_week: { bhc: { 2024: 700 } },
    published_median_week_sources: { bhc: { 2024: SRC } },
  },
  benchmarks: {
    records: [
      rec("hbai_relative_bhc", "all", 17),
      rec("hbai_relative_bhc", "children", 28),
      rec("hbai_relative_bhc", "all", 26.5, {
        breakdown: "region", code: "LONDON", category: "London", three_year_average: true,
      }),
      rec("hbai_relative_bhc", "all", 13.5, { breakdown: "region", code: "WALES", category: "Wales" }),
      rec("hbai_relative_bhc", "all", 30, {
        breakdown: "tenure", code: "SOCIAL_RENTED", category: "Social rented",
      }),
      rec("hbai_relative_bhc", "all", 15, {
        breakdown: "tenure", code: "RENT_PRIVATELY", category: "Private rented",
      }),
      rec("cpa2010_combined_low_income", "children", 13.7),
      rec("hbai_relative_bhc_70", "children", 31),
    ],
  },
};

const byKey = (rows) => Object.fromEntries(rows.map((r) => [r.key, r]));

test("reviewThresholds reads the benchmark_review_* methods", () => {
  assert.deepEqual(reviewThresholds(METHODS), {
    overall_pp: 1.5,
    group_pp: 2.5,
    breakdown_pp: 4,
    median_share: 0.04,
  });
  assert.deepEqual(reviewThresholds({}), {});
});

test("breakdownModel pools social renting and skips withheld cells", () => {
  const r = SUMMARY.presets[2024].hbai_relative_bhc;
  assert.equal(breakdownModel(r, "tenure", "SOCIAL_RENTED"), 25);
  assert.equal(breakdownModel(r, "tenure", "RENT_PRIVATELY"), null);
  // Nations sit in HBAI's regional table but in the model's by_country.
  assert.equal(breakdownModel(r, "region", "WALES"), 10);
  assert.equal(breakdownModel(r, "region", "LONDON"), 30);
});

test("paired rows: headline, breakdown and median cells use their own thresholds", () => {
  const rows = byKey(benchmarkRows(SUMMARY, REF, {}));
  const all = rows["hbai_relative_bhc|all|2024"];
  assert.equal(all.gap, 3);
  assert.equal(all.reviewThreshold, 1.5);
  assert.equal(all.flagged, true);
  const child = rows["hbai_relative_bhc|children|2024"];
  assert.equal(child.reviewThreshold, 2.5);
  assert.equal(child.flagged, false);

  const london = rows["hbai_relative_bhc|all|2024|region:LONDON"];
  assert.equal(london.group, "Region: London (three-year average)");
  assert.equal(london.model, 30);
  assert.equal(london.gap, 3.5);
  assert.equal(london.reviewThreshold, 4);
  assert.equal(london.flagged, false);
  const social = rows["hbai_relative_bhc|all|2024|tenure:SOCIAL_RENTED"];
  assert.equal(social.model, 25);
  assert.equal(social.flagged, true);
  // A withheld category has no model value, so no row.
  assert.equal(rows["hbai_relative_bhc|all|2024|tenure:RENT_PRIVATELY"], undefined);

  const median = rows["hbai_relative_bhc|median|2024"];
  assert.equal(median.median, true);
  assert.equal(median.group, "Median income");
  assert.ok(Math.abs(median.gap - 20 / 700) < 1e-12);
  assert.equal(median.reviewThreshold, 0.04);
  assert.equal(median.flagged, false);
});

test("the combined measure is context only; its low-income leg is compared", () => {
  const rows = byKey(benchmarkRows(SUMMARY, REF, {}));
  const context = rows["cpa2010_combined_low_income|children|2024|published_measure"];
  assert.equal(context.comparable, false);
  assert.equal(context.model, null);
  assert.equal(context.gap, null);
  assert.equal(context.flagged, false);
  assert.equal(context.reviewThreshold, null);
  assert.equal(context.contextLabel, "Not comparable: Microcosm UK has no material deprivation items");
  const leg = rows["cpa2010_combined_low_income|children|2024|low_income_leg"];
  assert.equal(leg.comparable, true);
  assert.equal(leg.published, 31);
  assert.ok(Math.abs(leg.gap + 1.6) < 1e-9);
  assert.equal(leg.flagged, false);
  assert.match(leg.comparatorLabel, /hbai relative bhc 70/i);
  // No row pairs the model with the combined rate.
  for (const r of Object.values(rows)) {
    if (r.published === 13.7) assert.equal(r.gap, null);
  }
});

test("stored cells keep the build's flags and context labels", () => {
  const summary = {
    benchmark_comparison: {
      review_thresholds: { overall_pp: 2, median_share: 0.05 },
      cells: [
        { id: "a", measure: "x", group: "all", year: 2024, published: 10, model: 13, gap_pp: 3, review_threshold: 2, flagged: true, explanation: null },
        { id: "b", measure: "x", group: "median", year: 2024, unit: "gbp_per_week", published: 700, model: 714, gap_share: 0.02, review_threshold: 0.05, flagged: false },
        { id: "c", measure: "y", group: "children", year: 2024, published: 13.7, comparable: false, context_label: "Not comparable: z", model: null, gap_pp: null, flagged: null },
      ],
    },
  };
  const rows = byKey(benchmarkRows(summary, { methods: {} }, {}));
  assert.equal(rows.a.flagged, true);
  assert.equal(rows.b.median, true);
  assert.equal(rows.b.gap, 0.02);
  assert.equal(rows.c.comparable, false);
  assert.equal(rows.c.contextLabel, "Not comparable: z");
  assert.deepEqual(benchmarkCounts(Object.values(rows)), {
    compared: 2, flagged: 1, unexplained: 1, context: 1, judged: 2,
  });
});

test("an unflagged stored cell is judged against methods thresholds", () => {
  const r = normaliseBenchmarkRow(
    { id: "x", group: "children", published: 20, model: 23.5 },
    {},
    reviewThresholds(METHODS),
  );
  assert.equal(r.reviewThreshold, 2.5);
  assert.equal(r.flagged, true);
});

test("thresholdText formats points and shares", () => {
  assert.equal(thresholdText("overall_pp", 1.5), "1.5 pp");
  assert.equal(thresholdText("median_share", 0.04), "4%");
  assert.equal(thresholdText("group_pp", null), "–");
});
