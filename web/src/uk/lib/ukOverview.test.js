import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  OVERVIEW_ALTERNATIVES,
  alternativeRows,
  geographyRows,
  headlineCards,
  modelCell,
} from "./ukOverview.js";

const SRC = { source_title: "t", source_url: "https://example.org/t" };
const SUMMARY = {
  presets: {
    2024: {
      hbai_relative_bhc: {
        all_pct: 17,
        child_pct: 21,
        working_age_pct: 15,
        pensioner_pct: 16,
        poor_thousands: 11000,
        child_poor_thousands: 3000,
        line_week: 400,
        by_country: {
          WALES: { pct: 20, tier: "reported" },
          ENGLAND: { pct: 17, tier: "reported" },
          NORTHERN_IRELAND: { pct: null, tier: "withheld" },
        },
      },
      hbai_relative_ahc: {
        all_pct: 21,
        child_pct: 30,
        disclosure: { headline: { tier: "withheld" } },
      },
      smc_style: {
        all_pct: 22,
        child_pct: 31,
        notices: ["SMC-style equivalence scale (approximation).", "Synthetic demonstration bundle: x"],
      },
      mis_below: { all_pct: 30, child_pct: 40, covered_share: 0.3 },
    },
  },
};
const REF = {
  methods: { smc_median_share: { value: 0.5, ...SRC } },
  smc: { records: [{ preset: "smc_style", group: "all", year: 2022, period: "FYE 2023", value: 24, unit: "percent", ...SRC }] },
  benchmarks: {
    records: [
      { preset: "hbai_relative_bhc", group: "all", year: 2024, value: 16, unit: "percent", ...SRC },
      { preset: "hbai_relative_bhc", group: "children", year: 2024, value: 20, unit: "percent", ...SRC },
      {
        preset: "hbai_relative_bhc", group: "all", year: 2024, value: 21, unit: "percent",
        breakdown: "region", code: "WALES", three_year_average: true, ...SRC,
      },
    ],
  },
};

test("modelCell keeps the disclosure tier", () => {
  assert.deepEqual(modelCell(12, "withheld"), { value: null, tier: "withheld" });
  assert.deepEqual(modelCell(12, "approximate"), { value: 12, tier: "approximate" });
  assert.deepEqual(modelCell(undefined), { value: null, tier: "reported" });
});

test("headline cards cover the measures in the summary, with published rates", () => {
  const cards = headlineCards(SUMMARY, REF, 2024, "FYE 2025");
  assert.deepEqual(cards.map((c) => c.preset), ["hbai_relative_bhc", "hbai_relative_ahc"]);
  const [bhc, ahc] = cards;
  const g = Object.fromEntries(bhc.groups.map((x) => [x.id, x]));
  assert.equal(g.all.value, 17);
  assert.equal(g.all.people, 11000);
  assert.equal(g.all.published, 16);
  assert.equal(g.all.gap, 1);
  assert.equal(g.child.published, 20);
  assert.equal(g.child.people, 3000);
  assert.equal(g.pensioner.published, null);
  assert.equal(bhc.lineWeek, 400);
  // A withheld headline is never shown as a number.
  assert.ok(ahc.groups.every((x) => x.tier === "withheld" && x.value === null && x.people === null));
});

test("geography rows put nations in order and keep withheld cells", () => {
  const rows = geographyRows(SUMMARY, REF, 2024, "country");
  assert.deepEqual(rows.map((r) => r.code), ["ENGLAND", "WALES", "NORTHERN_IRELAND"]);
  const wales = rows[1];
  assert.equal(wales.cells.hbai_relative_bhc.value, 20);
  assert.equal(wales.cells.hbai_absolute_bhc.tier, "missing");
  assert.equal(wales.published.hbai_relative_bhc.value, 21);
  assert.equal(wales.published.hbai_relative_bhc.threeYear, true);
  assert.equal(rows[2].cells.hbai_relative_bhc.tier, "withheld");
});

test("alternative rows carry the notices, the published figure and the definition source", () => {
  const rows = alternativeRows(SUMMARY, REF, 2024, null);
  assert.deepEqual(rows.map((r) => r.preset), [...OVERVIEW_ALTERNATIVES]);
  const smc = rows[0];
  assert.equal(smc.all.value, 22);
  assert.deepEqual(smc.notices, ["SMC-style equivalence scale (approximation)."]);
  assert.equal(smc.published.value, 24);
  assert.equal(smc.published.period, "FYE 2023");
  assert.equal(smc.definitionSource.url, "https://example.org/t");
  const mis = rows[1];
  assert.equal(mis.coveredShare, 0.3);
  const dest = rows.find((r) => r.preset === "destitution_income");
  assert.equal(dest.all.value, null);
});

test("the committed synthetic summary and reference give a full overview", () => {
  const root = new URL("../../../public/data/uk/", import.meta.url);
  const summary = JSON.parse(readFileSync(new URL("summary.json", root), "utf8"));
  const ref = JSON.parse(readFileSync(new URL("reference.json", root), "utf8"));
  const year = summary.bundle_years[0];
  const cards = headlineCards(summary, ref, year, "x");
  assert.equal(cards.length, 4);
  for (const c of cards) {
    assert.ok(c.groups.find((g) => g.id === "all").published !== null, c.preset);
  }
  assert.equal(geographyRows(summary, ref, year, "country").length, 4);
  assert.ok(geographyRows(summary, ref, year, "region").length >= 9);
  const alts = alternativeRows(summary, ref, year, ref.presets);
  assert.equal(alts.length, OVERVIEW_ALTERNATIVES.length);
  assert.ok(alts.every((a) => a.definitionSource), "every alternative cites its definition");
});
