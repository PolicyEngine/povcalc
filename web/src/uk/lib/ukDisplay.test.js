import assert from "node:assert/strict";
import { test } from "node:test";
import {
  auditPasses,
  auditRows,
  auditSections,
  fmtNumber,
  fmtRelative,
  gateRows,
  humaniseStepLabel,
  indexLabel,
  shortYearLabel,
  trendRows,
} from "./ukDisplay.js";

const AUDIT = {
  year: 2024,
  synthetic: false,
  n_households: 12345,
  bhc_pre_mismatches: 0,
  equivalisation_mismatches: { bhc: 0, ahc: 0 },
  absolute_flag_mismatches: { abs_bhc: 2, abs11_ahc: 0 },
  absolute_flag_mismatches_off_band: { abs_bhc: 0, abs11_ahc: 0 },
  median_integer_vs_model_relative_gap: { bhc: -3e-7, ahc: -0.0000214 },
  skipped: [],
  problems: [],
  ok: true,
};

test("audit rows use human labels and never raw keys, YEAR 2,024 or -0", () => {
  const rows = auditRows(AUDIT);
  const text = rows.map((r) => `${r.label}: ${r.text}`).join("\n");
  assert.doesNotMatch(text, /_/);
  assert.doesNotMatch(text, /2,024/);
  assert.doesNotMatch(text, /(^|[^\w])-0([^.\d]|$)/m);
  const byKey = Object.fromEntries(rows.map((r) => [r.key, r]));
  assert.equal(byKey.year.text, "FYE 2025");
  assert.equal(byKey.n_households.text, "12,345");
  assert.equal(byKey.equivalisation_mismatches.text, "BHC 0 · AHC 0");
  // "synthetic: false" is not worth a row on real data.
  assert.equal(byKey.synthetic, undefined);
  // In-band flag differences are allowed (note), off-band ones fail.
  assert.equal(byKey.absolute_flag_mismatches.bad, false);
  assert.match(byKey.absolute_flag_mismatches.note, /within £1/);
  assert.equal(byKey.absolute_flag_mismatches_off_band.bad, false);
  assert.equal(
    byKey.median_integer_vs_model_relative_gap.text,
    "BHC −0.00003% · AHC −0.00214%",
  );
  assert.equal(auditPasses(AUDIT), true);
  assert.equal(auditPasses({ ...AUDIT, absolute_flag_mismatches_off_band: { abs_bhc: 1 } }), false);
  assert.equal(auditPasses({ ...AUDIT, ok: false }), false);
});

test("a build record's float and integer audits become sections", () => {
  const sections = auditSections({
    float: { identity_bhc_max_abs_diff: 0.47, identity_bhc_mismatches: 0 },
    integer: { ...AUDIT },
    n_households_model: 12360,
  });
  assert.deepEqual(sections.map((s) => s.title), [
    null,
    "Integer bundle (as published to the browser)",
    "Float checks at build time (before rounding)",
  ]);
  const float = sections[2].rows;
  assert.equal(float[0].text, "£0.47");
  assert.equal(
    auditRows({ identity_bhc_max_excess_over_tolerance: -0.01 })[0].text,
    "−£0.01",
  );
  assert.equal(
    auditRows({ median_bundle: { bhc: 25000.5 } })[0].text,
    "BHC £25,000.50",
  );
});

test("number formatting", () => {
  assert.equal(fmtNumber(-0), "0");
  assert.equal(fmtNumber(1e-12), "0 (to rounding)");
  assert.equal(fmtNumber(-3.5), "−3.5");
  assert.equal(fmtNumber(12345), "12,345");
  assert.equal(fmtRelative(-4.2e-10), "0% (to rounding)");
  assert.equal(fmtRelative(1e-6), "0.0001%");
  assert.equal(fmtRelative(0.0217), "2.17%");
});

test("gate rows summarise the step 0 record", () => {
  const rows = gateRows({
    applies_to: "Microcosm UK unit bundles (real data)",
    note: null,
    policyengine_uk: "3.0.1",
    year: 2024,
    fiscal_year_label: "FYE 2025",
    passed: true,
    failures: [],
    variables_missing: [],
    hbai_adds_count: 63,
    aggregates_max_abs_relative_gap: 0.0217,
  });
  const byKey = Object.fromEntries(rows.map((r) => [r.key, r]));
  assert.equal(byKey.note, undefined);
  assert.equal(byKey.fiscal_year_label, undefined);
  assert.equal(byKey.year.text, "FYE 2025");
  assert.equal(byKey.passed.text, "Yes");
  assert.equal(byKey.failures.text, "None");
  assert.equal(byKey.hbai_adds_count.label, "HBAI income components found");
  assert.equal(byKey.aggregates_max_abs_relative_gap.text, "2.17%");
  assert.ok(rows.every((r) => !r.bad));
  const bad = gateRows({ passed: false, failures: ["x"] });
  assert.ok(bad.every((r) => r.bad));
});

test("index labels are short and human", () => {
  assert.equal(indexLabel("hbai_deflator"), "HBAI deflator");
  assert.equal(indexLabel("cpih"), "CPIH");
  assert.equal(indexLabel("awe"), "Average weekly earnings");
  assert.equal(indexLabel("gdp"), "GDP");
  assert.equal(shortYearLabel(2024), "FYE 2025");
});

test("decomposition step labels lose their raw preset keys", () => {
  assert.equal(
    humaniseStepLabel("1. Relative low income, BHC (hbai_relative_bhc)"),
    "1. Relative low income, BHC",
  );
  assert.equal(
    humaniseStepLabel("Market income (pre_tax_benefit)"),
    "Market income",
  );
  assert.equal(
    humaniseStepLabel("Market income (before taxes and state support)"),
    "Market income (before taxes and state support)",
  );
});

test("trend rows read the per-basis trend divergence", () => {
  const trend = {
    "2024_to_2025": {
      bhc: {
        from_year: 2024,
        to_year: 2025,
        relative: { change_pp: { all: -0.07, child: 0.2 } },
        absolute: { change_pp: { all: 0.18, child: 0.52 } },
        divergence_pp: { all: -0.25, child: -0.32 },
        divergence_income_growth_pp: { all: -0.13, child: -0.22 },
        divergence_line_movement_pp: { all: -0.12, child: -0.1 },
      },
      ahc: { error: "ValueError: no bundle" },
    },
  };
  const rows = trendRows(trend, "child");
  assert.equal(rows.length, 2);
  assert.deepEqual(
    { ...rows[0], key: undefined },
    {
      key: undefined,
      period: "FYE 2025 to FYE 2026",
      basis: "BHC",
      relative: 0.2,
      absolute: 0.52,
      divergence: -0.32,
      incomeGrowth: -0.22,
      lineMovement: -0.1,
    },
  );
  assert.equal(rows[1].error, "ValueError: no bundle");
});
