import assert from "node:assert/strict";
import { test } from "node:test";
import {
  isWithheld,
  summaryEntry,
  withheldCells,
  withholdLive,
} from "./ukDisclosure.js";

const held = { pct: null, tier: "withheld" };
const SUMMARY = {
  presets: {
    2024: {
      a: { all_pct: 10, by_region: { LONDON: { pct: 1, tier: "reported" }, WALES: held } },
      b: { all_pct: 12, by_region: { LONDON: { pct: 2, tier: "reported" }, SCOTLAND: held } },
      scotland: { all_pct: null, disclosure: { headline: { tier: "withheld" } } },
    },
  },
};
const live = (extra = {}) => ({
  synthetic: false,
  all_pct: 11,
  poor_thousands: 5,
  median_week: 500,
  by_region: { LONDON: { pct: 3 }, WALES: { pct: 4 }, SCOTLAND: { pct: 5 } },
  ...extra,
});

test("a withheld measure is told from one the summary lacks", () => {
  assert.equal(isWithheld(SUMMARY, 2024, "scotland"), true);
  assert.equal(isWithheld(SUMMARY, 2024, "a"), false);
  assert.equal(isWithheld(SUMMARY, 2024, "missing"), false);
  assert.equal(summaryEntry(SUMMARY, 2025, "a"), null);
});

test("a live result withholds every cell withheld for a named measure", () => {
  assert.deepEqual([...withheldCells(SUMMARY, 2024).by_region], ["WALES", "SCOTLAND"]);
  const out = withholdLive(live(), SUMMARY, 2024, { geography: "uk" });
  assert.equal(out.by_region.LONDON.pct, 3);
  assert.equal(out.by_region.WALES.pct, null);
  assert.equal(out.by_region.SCOTLAND.tier, "withheld");
  assert.equal(out.all_pct, 11);
});

test("a live measure of a withheld area shows no figure", () => {
  const out = withholdLive(live(), SUMMARY, 2024, { geography: "scotland" });
  assert.equal(out.suppressed, true);
  assert.equal(out.all_pct, null);
  assert.equal(out.poor_thousands, null);
  assert.equal(out.by_region.LONDON.pct, null);
  assert.equal(out.median_week, 500);
});

test("synthetic results are left alone", () => {
  const result = live({ synthetic: true });
  assert.equal(withholdLive(result, SUMMARY, 2024, { geography: "scotland" }), result);
});
