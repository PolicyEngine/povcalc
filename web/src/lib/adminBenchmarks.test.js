// Run with: npm test (node --test, no extra dependencies).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  ADMIN_ROWS,
  isValidBenchmarks,
  loadBenchmarks,
  money,
  noteText,
  tableRows,
} from "./adminBenchmarks.js";

const readJson = (rel) => JSON.parse(readFileSync(new URL(rel, import.meta.url), "utf8"));
const BENCH = readJson("../../public/data/admin_benchmarks_2024.json");
const SUMMARY = readJson("../../public/data/summary.json");
const clone = (x) => JSON.parse(JSON.stringify(x));

// A copy of the real file in which every row carries a distinct value and
// period, so a row that shows another row's figure fails.
function distinctBench() {
  const b = clone(BENCH);
  ADMIN_ROWS.forEach(([, k], i) => {
    if (b.rows[k]) {
      b.rows[k].value_billions = 100 + i;
      b.rows[k].period = i % 2 ? "CY2024" : "FY2024";
    }
  });
  return b;
}

test("the committed benchmark file is valid", () => {
  assert.ok(isValidBenchmarks(BENCH));
});

test("each row shows its own benchmark, period and source", () => {
  const b = distinctBench();
  const rows = tableRows(SUMMARY, { status: "ok", data: b });
  assert.deepEqual(
    rows.map((r) => r.key),
    ADMIN_ROWS.map(([, k]) => k),
  );
  rows.forEach((r, i) => {
    const src = b.rows[r.key];
    if (r.key === "housing") {
      assert.equal(r.admin, "n/a");
      assert.equal(r.period, "—");
      assert.equal(r.title, undefined);
      return;
    }
    assert.equal(r.admin, money(100 + i));
    assert.equal(r.period, src.period);
    assert.ok(r.title.includes(src.publisher) && r.title.includes(src.table));
  });
});

test("the CPS ASEC and PolicyEngine columns come from summary.json", () => {
  const agg = SUMMARY.transfer_aggregates_billions["2024"];
  for (const status of ["ok", "error", "loading"]) {
    const bench = status === "ok" ? { status, data: BENCH } : { status };
    for (const r of tableRows(SUMMARY, bench)) {
      assert.equal(r.cps, money(agg.cps_reported[r.key]));
      assert.equal(r.pe, money(agg.pe_statutory[r.key]));
    }
  }
});

test("a failed load shows unavailable, and loading shows an ellipsis", () => {
  for (const r of tableRows(SUMMARY, { status: "error" })) assert.equal(r.admin, "unavailable");
  for (const r of tableRows(SUMMARY, { status: "loading" })) assert.equal(r.admin, "…");
  assert.match(noteText({ status: "error" }), /unavailable/);
  assert.equal(noteText({ status: "ok", data: BENCH }), BENCH.explorer_note);
});

test("malformed benchmark files are rejected", () => {
  const cases = {
    "a future period": (b) => (b.rows.wic.period = "FY2099"),
    "a blank period": (b) => (b.rows.snap.period = ""),
    "a missing publisher": (b) => delete b.rows.ssi.publisher,
    "a blank table name": (b) => (b.rows.eitc.table = " "),
    "a non-null housing row": (b) => (b.rows.housing = clone(b.rows.snap)),
    "a zero value": (b) => (b.rows.tanf.value_billions = 0),
    "a string value": (b) => (b.rows.actc.value_billions = "26.2"),
    "a missing row": (b) => delete b.rows.social_security,
    "another reference year": (b) => (b.reference_year = 2025),
    "no note": (b) => (b.explorer_note = ""),
  };
  for (const [name, mutate] of Object.entries(cases)) {
    const b = clone(BENCH);
    mutate(b);
    assert.equal(isValidBenchmarks(b), false, name);
  }
});

test("loadBenchmarks resolves to ok only for a valid file", async () => {
  const respond = (ok, body) => async () => ({
    ok,
    status: ok ? 200 : 404,
    json: async () => (typeof body === "function" ? body() : body),
  });
  assert.deepEqual(await loadBenchmarks("x", respond(true, BENCH)), { status: "ok", data: BENCH });
  assert.deepEqual(await loadBenchmarks("x", respond(false, BENCH)), { status: "error" });
  const bad = clone(BENCH);
  bad.rows.wic.period = "FY2099";
  assert.deepEqual(await loadBenchmarks("x", respond(true, bad)), { status: "error" });
  const parseError = () => {
    throw new SyntaxError("Unexpected token");
  };
  assert.deepEqual(await loadBenchmarks("x", respond(true, parseError)), { status: "error" });
  const networkError = async () => {
    throw new TypeError("Failed to fetch");
  };
  assert.deepEqual(await loadBenchmarks("x", networkError), { status: "error" });
});
