// Run with: npm test (node --test; esbuild, which Vite installs, compiles the
// component's JSX for the render tests).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as nodeModule from "node:module";
import { test } from "node:test";
import { transformSync } from "esbuild";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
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
const TABLE7 = readFileSync(new URL("../../../paper/_generated/table7.md", import.meta.url), "utf8");

// Compile .jsx on import. Node 22.15+ has synchronous module.registerHooks;
// Node 20.6+ has only module.register, whose hooks run in a separate module.
const compileJsx = (source) =>
  transformSync(String(source), { loader: "jsx", format: "esm", jsx: "automatic" }).code;
if (typeof nodeModule.registerHooks === "function") {
  nodeModule.registerHooks({
    load(url, context, nextLoad) {
      if (!url.endsWith(".jsx")) return nextLoad(url, context);
      const { source } = nextLoad(url, { ...context, format: "module" });
      return { format: "module", source: compileJsx(source), shortCircuit: true };
    },
  });
} else {
  const hooks = `let transformSync;
export async function initialize({ esbuild }) { ({ transformSync } = await import(esbuild)); }
export async function load(url, context, nextLoad) {
  if (!url.endsWith(".jsx")) return nextLoad(url, context);
  const { source } = await nextLoad(url, { ...context, format: "module" });
  const { code } = transformSync(String(source), { loader: "jsx", format: "esm", jsx: "automatic" });
  return { format: "module", source: code, shortCircuit: true };
}`;
  nodeModule.register(`data:text/javascript,${encodeURIComponent(hooks)}`, {
    data: { esbuild: import.meta.resolve("esbuild") },
  });
}
const { AdminBenchmarkTable } = await import("../components/AdminBenchmarkTable.jsx");

// The body cells of the rendered table, row by row.
function renderedCells(summary, bench) {
  const html = renderToStaticMarkup(createElement(AdminBenchmarkTable, { summary, bench }));
  const body = html.slice(html.indexOf("<tbody>"), html.indexOf("</tbody>"));
  return [...body.matchAll(/<tr>(.*?)<\/tr>/g)].map(([, tr]) =>
    [...tr.matchAll(/<td[^>]*>(.*?)<\/td>/g)].map(([, td]) => td.replace(/&amp;/g, "&")),
  );
}

// A copy of the real file in which every row carries a distinct value, so a
// row that shows another row's figure fails.
function distinctBench() {
  const b = clone(BENCH);
  ADMIN_ROWS.forEach(([, k], i) => {
    if (b.rows[k]) b.rows[k].value_billions = 100 + i;
  });
  return b;
}

test("the committed benchmark file is valid", () => {
  assert.ok(isValidBenchmarks(BENCH));
});

test("money matches Table 7's Python formatting, ties and separators included", () => {
  const cases = [
    [33.65, "$33.6B"],
    [22.25, "$22.2B"],
    [21.75, "$21.8B"],
    [2.85, "$2.9B"],
    [999.95, "$1,000.0B"],
    [1226.32, "$1,226.3B"],
    [1234567.89, "$1,234,567.9B"],
    [NaN, "—"],
  ];
  for (const [x, want] of cases) assert.equal(money(x), want, String(x));
});

test("the rendered table matches Table 7 cell for cell", () => {
  const md = TABLE7.split("\n")
    .filter((l) => l.startsWith("| ") && !l.startsWith("| 2024 Program"))
    .map((l) => l.slice(2, -2).split(" | ").map((c) => c.replaceAll("\\$", "$")));
  assert.equal(md.length, ADMIN_ROWS.length);
  assert.deepEqual(renderedCells(SUMMARY, { status: "ok", data: BENCH }), md);
});

test("the rendered table names its dollar columns as Table 7 does", () => {
  const header = TABLE7.split("\n").find((l) => l.startsWith("| 2024 Program"));
  const html = renderToStaticMarkup(
    createElement(AdminBenchmarkTable, { summary: SUMMARY, bench: { status: "ok", data: BENCH } }),
  );
  const shown = [...html.matchAll(/<th[^>]*>(.*?)<\/th>/g)].map(([, th]) => th);
  assert.deepEqual(shown.slice(1), header.slice(2, -2).split(" | ").slice(1));
  assert.equal(shown[2], "PolicyEngine US on CPS ASEC");
});

test("each rendered column shows its own source", () => {
  // Distinct values in every row and column, with literal expected cells, so a
  // swapped column or row fails.
  const keys = ADMIN_ROWS.map(([, k]) => k);
  const summary = {
    transfer_aggregates_billions: {
      2024: {
        cps_reported: Object.fromEntries(keys.map((k, i) => [k, 1 + i])),
        pe_statutory: Object.fromEntries(keys.map((k, i) => [k, 11 + i])),
      },
    },
  };
  const got = renderedCells(summary, { status: "ok", data: distinctBench() });
  assert.deepEqual(got, [
    ["SNAP", "$1.0B", "$11.0B", "$100.0B", "FY2024"],
    ["SSI", "$2.0B", "$12.0B", "$101.0B", "CY2024"],
    ["TANF / Cash PA", "$3.0B", "$13.0B", "$102.0B", "FY2024"],
    ["WIC", "$4.0B", "$14.0B", "$103.0B", "FY2024"],
    ["School meals", "$5.0B", "$15.0B", "$104.0B", "FY2024"],
    ["Housing subsidies (capped)", "$6.0B", "$16.0B", "n/a", "—"],
    ["EITC", "$7.0B", "$17.0B", "$106.0B", "FY2024"],
    ["Refundable CTC (ACTC)", "$8.0B", "$18.0B", "$107.0B", "FY2024"],
    ["Social Security", "$9.0B", "$19.0B", "$108.0B", "CY2024"],
  ]);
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
    "a swapped period": (b) => (b.rows.wic.period = "CY2024"),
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

test("the audit heading and PERLIS note come from summary.json", async () => {
  const { auditTotals, perlisSentence } = await import("./microdataAudit.js");
  const years = Object.keys(SUMMARY.microdata_audits).map(Number);
  const { arithmetic, perlis } = auditTotals(SUMMARY.microdata_audits, years);
  assert.equal(arithmetic, 0);
  assert.deepEqual(perlis, [{ year: 2020, persons: 3, of: 163253 }]);
  assert.match(perlisSentence(perlis), /PERLIS flag differs from the recomputed OPM status for 3 of 163,253 people in the official poverty universe in reference year 2020\.$/);
  assert.equal(perlisSentence([]), "");
  const bad = clone(SUMMARY.microdata_audits);
  bad["2024"].spm_poor_mismatches = 2;
  assert.equal(auditTotals(bad, years).arithmetic, 2);
});
