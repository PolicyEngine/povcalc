import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { build } from "esbuild";

import {
  PE_TAX_OVERLAY_YEARS,
  PE_TRANSFER_OVERLAY_YEARS,
  defaultSpecForPreset,
  evaluateBundle,
} from "../engine/povEngine.js";
import { decompositionLabel } from "./decompositionLabels.js";
import {
  METRO_BREAK,
  METRO_SOURCES,
  POPULATION_2025,
  POPULATION_SOURCES,
  anchorThresholdNote,
  customBreaks,
  historicalMeasure,
  layOutTrend,
  measureBreaks,
  spmComparisonNote,
  trendBreaks,
  trendCautions,
  trendCsv,
  unbrokenRuns,
  usesPublishedSpmThresholds,
  yearList,
  yearSpan,
} from "./trendHistory.js";
import { VARIANT_PRESETS, YEARS } from "./variantPresets.js";

const data = (name) =>
  JSON.parse(readFileSync(new URL(`../../public/data/${name}`, import.meta.url), "utf8"));
const summary = data("summary.json");
const refData = data("reference.json");
const history = summary.historical_series;
const spm = defaultSpecForPreset("spm", refData);
const opm = defaultSpecForPreset("opm", refData);
const fpl = defaultSpecForPreset("fpl", refData);
const variant = (key) => VARIANT_PRESETS[key].apply(refData);
const pairs = (breaks) => breaks.map((b) => [b.from, b.to]);
const ALL_YEARS = [...history.reference_years, ...YEARS];
const runYears = (breaks, years = ALL_YEARS) =>
  unbrokenRuns(years, years.map(() => 1), breaks)
    .map((run) => [run[0].year, run.at(-1).year]);

// Renders the real chart and note to markup. ``innerWidth`` picks the phone
// or the desktop drawing.
const require = createRequire(import.meta.url);
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
async function component(name) {
  const result = await build({
    entryPoints: [fileURLToPath(new URL(`../components/${name}.jsx`, import.meta.url))],
    bundle: true, format: "cjs", platform: "node", jsx: "transform",
    external: ["react"], write: false, logLevel: "silent",
  });
  const module = { exports: {} };
  new Function("require", "module", "exports", result.outputFiles[0].text)(
    require, module, module.exports,
  );
  return module.exports;
}
const { DivergingBarChart, TrendChart, TrendDrawing, labelLines } = await component("Charts");
const { TrendNotes } = await component("TrendNotes");
function draw(props, innerWidth) {
  globalThis.window = { innerWidth };
  try {
    return renderToStaticMarkup(React.createElement(TrendChart, props));
  } finally {
    delete globalThis.window;
  }
}
const moves = (path) => (path.match(/M/g) ?? []).length;
const paths = (markup) =>
  [...markup.matchAll(/<path d="([^"]+)"/g)].map((m) => m[1]);

test("the ruling on where each line breaks holds in the data the chart reads", () => {
  assert.deepEqual(runYears(measureBreaks(history, "opm")), [
    [2009, 2013], [2014, 2017], [2018, 2025],
  ]);
  for (const measure of ["spm", "spm_taxsim", "spm_anchored_2019_cpi_u"]) {
    assert.deepEqual(runYears(measureBreaks(history, measure)), [
      [2009, 2013], [2014, 2017], [2018, 2019], [2020, 2025],
    ], measure);
  }
});

test("only entries marked line_break break a line, wherever the data puts them", () => {
  const moved = structuredClone(history);
  for (const b of moved.comparability.breaks) b.line_break = false;
  assert.deepEqual(measureBreaks(moved, "spm"), []);
  Object.assign(moved.comparability.breaks[0], {
    line_break: true, measures: ["spm"], from_year: 2011, to_year: 2012,
  });
  assert.deepEqual(pairs(measureBreaks(moved, "spm")), [[2011, 2012]]);
  assert.deepEqual(measureBreaks(moved, "opm"), []);
});

test("custom lines break where the data's conditions say", () => {
  const [components, method] = history.comparability.custom_measures.breaks
    .map((b) => [b.from_year, b.to_year]);
  const at = (spec) => pairs(customBreaks(history, spec, refData.methods));
  for (const key of ["spm_consistent_2026", "spm_ce_cash_only", "spm_ce_no_internet"]) {
    assert.deepEqual(at(variant(key)), [components, method], key);
    assert.deepEqual(at({ ...variant(key), anchor_year: 2019 }), [method], `${key} anchored`);
  }
  assert.deepEqual(at({ ...spm, ce_reference_share: 0.79 }), [components, method]);
  assert.deepEqual(at({ ...spm, other_needs_multiplier: spm.other_needs_multiplier * 2 }), [components, method]);
  for (const key of ["spm_no_moop", "spm_anchored_2019_pce", "opm_plus", "spm_pe_tax"]) {
    assert.deepEqual(at(variant(key)), [method], key);
  }
  for (const key of ["opm_200pct", "opm_deep_50pct", "fpl_130", "fpl_200"]) {
    assert.deepEqual(at(variant(key)), [], key);
  }
  assert.deepEqual(at(fpl), []);
  // Any one part of the revised SPM method is enough to break the line.
  for (const change of [
    { include_snap: true },
    { include_wic: true },
    { include_health_insurance_benefit: true },
    { include_health_insurance_need: true },
    { geographic_adjustment: "acs_rent_index" },
    { threshold_structure: "component_basket" },
  ]) {
    for (const base of [opm, fpl]) {
      assert.deepEqual(at({ ...base, ...change }), [method], JSON.stringify(change));
    }
  }
  // A threshold that keeps one method across 2019 and 2020 doesn't: a base
  // year's, moved by prices, or one rebuilt from BLS's components each year.
  const cash = {
    geographic_adjustment: "none",
    ...Object.fromEntries(Object.keys(spm)
      .filter((k) => /^include_(snap|housing|school|liheap|wic|broadband)/.test(k))
      .map((k) => [k, false])),
  };
  assert.equal(Object.keys(cash).length, 7);
  const anchored = { ...variant("spm_anchored_cpi_u"), ...cash };
  const rebuilt = { ...variant("spm_consistent_2026"), ...cash };
  assert.deepEqual(at(anchored), []);
  assert.deepEqual(at(rebuilt), [components]);
  assert.deepEqual(at({ ...rebuilt, anchor_year: 2019 }), []);
  assert.deepEqual(at({ ...spm, ...cash }), [method]);
  for (const base of [anchored, { ...rebuilt, anchor_year: 2019 }]) {
    for (const change of [
      { include_snap: true },
      { include_health_insurance_benefit: true },
      { include_health_insurance_need: true },
      { geographic_adjustment: "acs_rent_index" },
    ]) assert.deepEqual(at({ ...base, ...change }), [method], JSON.stringify(change));
  }
  // The revision left taxes and subtracted costs alone, so they don't break it.
  const costs = [
    "include_federal_income_tax", "include_eitc", "include_refundable_ctc",
    "include_other_refundable_credits", "include_state_income_tax", "include_payroll_tax",
    "deduct_medical_oop", "deduct_work_and_childcare", "deduct_child_support_paid",
  ];
  for (const base of [opm, fpl]) {
    for (const cost of costs) assert.deepEqual(at({ ...base, [cost]: true }), [], cost);
    assert.deepEqual(at({ ...base, ...Object.fromEntries(costs.map((c) => [c, true])) }), []);
  }
});

test("the note under a custom line's 2019-2020 gap says why that line breaks", () => {
  const rule = history.comparability.custom_measures.breaks.at(-1);
  assert.match(rule.note, /^Census revised its Supplemental Poverty Measure \(SPM\) method/);
  assert.match(rule.note, /so its line breaks here\.$/);
  assert.doesNotMatch(rule.note, /doesn't break/);
  for (const spec of [variant("spm_anchored_cpi_u"), { ...opm, include_snap: true }]) {
    assert.deepEqual(customBreaks(history, spec, refData.methods).at(-1).notes, [rule.note]);
  }
});

test("a condition the page doesn't know breaks the line", () => {
  const changed = structuredClone(history);
  changed.comparability.custom_measures.breaks = [
    { id: "a", from_year: 2018, to_year: 2019, applies_when: "unheard_of", note: "" },
    { id: "b", from_year: 2021, to_year: 2022, note: "" },
  ];
  assert.deepEqual(pairs(customBreaks(changed, opm, refData.methods)), [
    [2018, 2019], [2021, 2022],
  ]);
});

test("a selection matches a historical measure by its spec", () => {
  const presets = [
    [["presets", "opm"], opm],
    [["presets", "spm"], spm],
    [["model_comparisons", "spm_taxsim"], variant("spm_taxsim")],
    [["presets", "spm_anchored_2019_cpi_u"], variant("spm_anchored_2019_cpi_u")],
  ];
  const match = (spec) => historicalMeasure(history, spec, presets);
  assert.equal(match(opm), "opm");
  assert.equal(match({ ...spm }), "spm");
  // A price index without a base year changes nothing; with one it does.
  assert.equal(match({ ...spm, inflation_index: "pce" }), "spm");
  assert.equal(match({ ...spm, tax_model: "taxsim" }), "spm_taxsim");
  assert.equal(match({ ...spm, anchor_year: 2019 }), "spm_anchored_2019_cpi_u");
  assert.equal(match(variant("spm_anchored_2019_pce")), null);
  assert.equal(match(variant("opm_plus")), null);
  assert.equal(match({ ...spm, pool_household: true }), null);
  assert.equal(historicalMeasure(null, spm, presets), null);
  // The official measure counts no tax and no noncash benefit, so neither the
  // tax model nor the survey's way of valuing benefits changes it.
  for (const tax_model of ["taxsim", "policyengine"]) {
    assert.equal(match({ ...opm, tax_model }), "opm", tax_model);
  }
  assert.equal(match({ ...opm, transfer_source: "reported_dollars_only" }), "opm");
  assert.equal(match({ ...opm, tax_model: "taxsim", include_eitc: true }), null);
  assert.equal(match({ ...opm, transfer_source: "policyengine" }), null);
  assert.equal(match({ ...spm, transfer_source: "reported_dollars_only" }), null);
  assert.equal(match({ ...spm, tax_model: "policyengine" }), null);
});

// One made-up bundle for each year, without PolicyEngine's amounts in the
// years it doesn't cover. Census, TAXSIM and PolicyEngine amounts all differ.
const madeUpYears = (() => {
  const { bundle } = JSON.parse(readFileSync(
    new URL("../../../tests/fixtures/household_bundle.json", import.meta.url), "utf8"));
  const taxes = ["fedtax_bc", "eitc", "actc", "oth_cred", "sttax", "fica"].map((k) => `pe_${k}`);
  return YEARS.map((year) => {
    const copy = { ...structuredClone(bundle), reference_year: year };
    for (const units of [copy.cohabiting, copy.related, copy.split_related]) {
      for (const key of Object.keys(units).filter((k) => k.startsWith("pe_"))) {
        const years = taxes.includes(key) ? PE_TAX_OVERLAY_YEARS : PE_TRANSFER_OVERLAY_YEARS;
        if (!years.includes(year)) delete units[key];
      }
    }
    return copy;
  });
})();
const ratesOf = (spec) => JSON.stringify(madeUpYears.map((bundle) => {
  const { elapsed_ms: _, ...result } =
    evaluateBundle(bundle, refData, spec, { includeUnitResults: true });
  return result;
}));

test("measures that match give the same 2018-2025 resources, thresholds and rates", () => {
  const same = (a, b) => historicalMeasure(history, a, [[["presets", "opm"], b]]) === "opm";
  const models = ["census_tax_model", "taxsim", "policyengine"].flatMap((tax_model) =>
    ["reported_receipt", "reported_dollars_only", "policyengine"].map(
      (transfer_source) => ({ tax_model, transfer_source })));
  const flags = Object.keys(opm).filter((k) => /^(include|deduct)_/.test(k));
  const only = (pattern) => Object.fromEntries(
    flags.filter((k) => pattern.test(k)).map((k) => [k, false]));
  const taxes = /_tax$|_eitc$|_ctc$|_credits$/;
  const noncash = /_snap$|_housing_|_lunch$|_liheap$|_wic$|_broadband_/;
  const cash = /_ssi$|_tanf$/;
  let matched = 0;
  let differed = 0;
  for (const base of [opm, spm, fpl, variant("spm_anchored_2019_cpi_u")]) {
    for (const change of [
      {}, only(taxes), only(noncash), only(cash),
      { ...only(taxes), ...only(noncash) },
      { ...only(taxes), ...only(noncash), ...only(cash) },
      ...flags.map((k) => ({ [k]: !base[k] })),
    ]) {
      const specs = models.map((m) => ({ ...base, ...change, ...m }));
      const rates = specs.map(ratesOf);
      for (const [i, a] of specs.entries()) {
        for (const [j, b] of specs.entries()) {
          if (i === j) continue;
          if (rates[i] !== rates[j]) differed += 1;
          if (!same(a, b)) continue;
          matched += 1;
          assert.equal(rates[i], rates[j], JSON.stringify([change, models[i], models[j]]));
        }
      }
    }
  }
  assert.ok(matched > 100 && differed > 100, `${matched} ${differed}`);
});

test("a run never crosses a break, even when the years beside it are missing", () => {
  const breaks = [{ from: 2013, to: 2014 }];
  const years = [2011, 2012, 2013, 2014, 2015];
  assert.deepEqual(runYears(breaks, years), [[2011, 2013], [2014, 2015]]);
  const values = [1, 1, null, null, 1];
  assert.deepEqual(
    unbrokenRuns(years, values, breaks).map((r) => r.map((p) => p.year)),
    [[2011, 2012], [2015]],
  );
  // Without a break, a missing year leaves one run, as the chart always drew it.
  assert.equal(unbrokenRuns(years, [1, null, 1, 1, 1], []).length, 1);
  // Zero is a rate.
  assert.equal(unbrokenRuns([2011], [0], []).length, 1);
});

// The Overall view of one measure, laid out as App does.
function overall(measure, values = YEARS.map(() => 12)) {
  const line = (name, key, field, dashed) => ({
    name, color: "#000", dashed, values, measure: key, field,
    breaks: measureBreaks(history, key),
  });
  return layOutTrend(history, [
    line("Official OPM", "opm", "all_pct", true),
    line("SPM as published", "spm", "all_pct", true),
    measure
      ? line("Selected measure", measure, "all_pct", false)
      : {
          ...line("Selected measure", null, "all_pct", false),
          breaks: customBreaks(history, variant("spm_consistent_2026"), refData.methods),
        },
  ], YEARS);
}

test("early years take the historical rates and later years keep the page's", () => {
  const trend = overall("spm_taxsim", YEARS.map((y) => y / 100));
  assert.deepEqual(trend.years, ALL_YEARS);
  assert.equal(yearSpan(trend.years), "2009–2025");
  const selected = trend.series.at(-1);
  trend.years.forEach((year, i) => {
    assert.equal(
      selected.values[i],
      YEARS.includes(year) ? year / 100 : history.series[year].spm_taxsim.all_pct,
    );
  });
  const custom = overall(null).series.at(-1);
  assert.ok(custom.values.slice(0, history.reference_years.length).every((v) => v === null));
  // Lines with no early rates keep the chart at the page's years.
  assert.deepEqual(
    layOutTrend(history, [{ name: "a", values: YEARS.map(() => 1), measure: "spm", field: null }], YEARS).years,
    [...YEARS],
  );
});

test("the drawn paths leave a gap at every break and keep every point", () => {
  for (const width of [375, 1280]) {
    const trend = overall("spm");
    const markup = draw(
      { ...trend, breakMarks: trendBreaks(trend), selectedYear: 2025, selectableYears: YEARS, onSelectYear() {} },
      width,
    );
    assert.deepEqual(paths(markup).map(moves), [3, 4, 4], `${width}`);
    assert.equal((markup.match(/<circle/g) ?? []).length, 3 * 17);
    assert.deepEqual(
      [...markup.matchAll(/font-weight="700" fill="#475569">([A-Z])</g)].map((m) => m[1]),
      ["A", "B", "C"],
    );
    // Every year has a label, and only 2018 on answers a tap.
    for (const year of ALL_YEARS) assert.ok(markup.includes(`>${year}</text>`), `${year}`);
    assert.equal((markup.match(/fill="transparent"/g) ?? []).length, YEARS.length);
  }
});

test("on a phone the seventeen year labels and the rate labels don't overlap", () => {
  for (const [width, selectedYear] of [[375, 2025], [375, 2019], [1280, 2025], [1280, 2018]]) {
    for (const measure of ["spm", null]) {
      const trend = overall(measure);
      const markup = draw({ ...trend, selectedYear }, width);
      const texts = [...markup.matchAll(
        /<text x="([\d.]+)" y="([\d.]+)" text-anchor="(\w+)" font-size="([\d.]+)"[^>]*>([^<]+)<\/text>/g,
      )].map(([, x, y, anchor, size, label]) => {
        const w = label.length * 0.6 * Number(size);
        const left = anchor === "middle" ? x - w / 2 : anchor === "end" ? x - w : Number(x);
        return { label, y: Number(y), left, right: left + w };
      });
      for (const kind of [/^\d{4}$/, /^\d+\.\d\d%$/]) {
        const labels = texts.filter((t) => kind.test(t.label));
        assert.ok(labels.length > 1, `${kind}`);
        for (const a of labels) {
          for (const b of labels) {
            if (a === b || Math.abs(a.y - b.y) >= 12) continue;
            assert.ok(a.right <= b.left || b.right <= a.left, `${a.label} and ${b.label} at ${width}`);
          }
        }
      }
    }
  }
});

test("the chart's text keeps its size at every column width", () => {
  // 335 and 474 are the columns beside the controls in 861 and 1000 px windows.
  for (const shown of [335, 343, 474, 559, 560, 610, 674, 804]) {
    for (const [years, series] of [
      [ALL_YEARS, overall("spm").series],
      [[...YEARS], [{ name: "a", color: "#000", values: YEARS.map(() => 12) }]],
    ]) {
      const markup = renderToStaticMarkup(
        React.createElement(TrendDrawing, { shown, years, series, selectedYear: 2025 }));
      const [, width, height] = markup.match(/viewBox="0 0 (\d+) (\d+)"/).map(Number);
      const scale = shown / width;
      const long = years.length > YEARS.length;
      const sizes = [...markup.matchAll(/font-size="([\d.]+)"/g)].map((m) => m[1] * scale);
      assert.ok(Math.min(...sizes) >= (long ? 10 : 8), `${shown}: ${Math.min(...sizes)}`);
      assert.ok(Math.max(...sizes) <= 14, `${shown}: ${Math.max(...sizes)}`);
      // Year labels stay apart, inside the drawing and below the plot.
      const labels = [...markup.matchAll(
        /<text x="([\d.]+)" y="([\d.]+)" text-anchor="middle" font-size="([\d.]+)"[^>]*>(\d{4})</g,
      )].map(([, x, y, size]) => ({ x: Number(x), y: Number(y), half: 1.2 * size }));
      assert.equal(labels.length, years.length);
      const plotBottom = Math.max(...[...markup.matchAll(/<line [^>]*y2="([\d.]+)"/g)].map((m) => Number(m[1])));
      for (const a of labels) {
        assert.ok(a.x + a.half <= width && a.y <= height && a.y - 9 >= plotBottom, `${shown}`);
        for (const b of labels) {
          if (a !== b && a.y === b.y) assert.ok(Math.abs(a.x - b.x) >= a.half + b.half, `${shown}`);
        }
      }
    }
  }
});

test("eight-year charts keep a rate label on every point", () => {
  const values = YEARS.map(() => 12);
  const markup = draw(
    { years: YEARS, series: [{ name: "a", color: "#000", values }], selectedYear: 2025 }, 1280,
  );
  assert.equal((markup.match(/12\.00%<\/text>/g) ?? []).length, YEARS.length);
  assert.deepEqual(paths(markup).map(moves), [1]);
});

test("the decomposition charts print long labels in full, on at most two lines", () => {
  const long = "4. Add refundable federal tax credits (EITC, ACTC, 2020-21 EIP, 2021 CDCC)";
  const labels = [long, "LIHEAP energy assistance"].concat(YEARS.flatMap((year) => [
    ...summary.shapley_opm_to_spm[year].components, ...summary.opm_to_spm_bridges[year].steps,
  ].map((item) => decompositionLabel(item.label))));
  for (const label of labels) {
    const lines = labelLines(label);
    assert.equal(lines.join(" "), label);
    assert.ok(lines.length <= 2 && lines.every((line) => line.length <= 44), label);
  }
  const markup = renderToStaticMarkup(
    React.createElement(DivergingBarChart, { items: [{ label: long, value: -1.5 }] }),
  );
  assert.equal([...markup.matchAll(/<tspan[^>]*>([^<]*)</g)].map((m) => m[1]).join(" "), long);
});

test("the note names each break, who it covers and Census's two rates", () => {
  const trend = overall("spm");
  const breaks = trendBreaks(trend);
  assert.deepEqual(breaks.map((b) => b.letter), ["A", "B", "C"]);
  const props = {
    breaks,
    cautions: trendCautions(history, trend),
    sources: history.comparability.sources,
    onToggle() {},
  };
  const plain = (open) =>
    renderToStaticMarkup(React.createElement(TrendNotes, { ...props, open }))
      .replace(/<[^>]+>/g, "").replaceAll("&#x27;", "'");
  const short = plain(false);
  const full = plain(true);
  for (const entry of history.comparability.breaks) {
    assert.equal(short.includes(entry.label), entry.line_break, entry.id);
    assert.ok(!short.includes(entry.note), entry.id);
    assert.ok(full.includes(entry.note), entry.id);
  }
  for (const b of breaks) {
    const { effect } = b;
    assert.equal(effect.measure, "spm");
    assert.ok(short.includes(
      `Census's ${effect.year} SPM rate: ${effect.old_pct.toFixed(1)}% the old way, ${effect.new_pct.toFixed(1)}% the new way`,
    ));
  }
  // The official line runs through the SPM's own change, and only that one.
  assert.deepEqual(breaks.map((b) => b.only), [
    null, null, "SPM as published and Selected measure",
  ]);
  assert.ok(short.includes(`${breaks[2].label} (${breaks[2].only} only)`));
  const shared = trendBreaks(overall(null)).at(-1);
  assert.deepEqual(shared.notes, breaks[2].notes);
  for (const note of history.comparability.year_notes) assert.ok(full.includes(note.note), note.id);
  assert.equal(renderToStaticMarkup(React.createElement(TrendNotes, {
    breaks: [], cautions: [], sources: {}, onToggle() {},
  })), "");
});

test("the metro break leaves 2025 on its own and the note cites Census", () => {
  const breaks = [...measureBreaks(history, "spm"), METRO_BREAK];
  assert.deepEqual(runYears(breaks, YEARS), [[2018, 2019], [2020, 2024], [2025, 2025]]);
  const series = ["Non-metro", "Metro"].map((name, i) => ({
    name, measure: "spm", color: "#000", breaks, values: YEARS.map(() => 12 + i),
  }));
  const marks = trendBreaks({ years: YEARS, series });
  assert.deepEqual(pairs(marks), [[2019, 2020], [2024, 2025]]);
  assert.deepEqual(paths(draw({ years: YEARS, series, breakMarks: marks }, 1280)).map(moves), [3, 3]);
  const note = renderToStaticMarkup(React.createElement(TrendNotes, {
    breaks: marks, cautions: [], sources: { ...history.comparability.sources, ...METRO_SOURCES },
    open: true, onToggle() {},
  })).replaceAll("&#x27;", "'");
  for (const said of [METRO_BREAK.label, ...METRO_BREAK.notes]) assert.ok(note.includes(said), said);
  for (const id of METRO_BREAK.sources) {
    assert.ok(note.includes(METRO_SOURCES[id].title), id);
    assert.ok(note.includes(METRO_SOURCES[id].url), id);
  }
});

test("two changes between the same years share a letter that explains both", () => {
  const changed = structuredClone(history);
  const { breaks: official, custom_measures: custom } = changed.comparability;
  const correction = official.find((b) => b.id === "spm_threshold_correction_2025");
  assert.deepEqual([correction.from_year, correction.to_year], [METRO_BREAK.from, METRO_BREAK.to]);
  correction.line_break = true;
  custom.breaks.push({ id: correction.id, from_year: 2024, to_year: 2025, note: "A custom note." });
  const metroLines = (measure, own) => trendBreaks({
    years: YEARS,
    series: ["Non-metro", "Metro"].map((name) => ({
      name, measure, breaks: [...own, METRO_BREAK], values: YEARS.map(() => 12),
    })),
  }).at(-1);
  for (const [measure, own, note] of [
    ["spm", measureBreaks(changed, "spm"), correction.note],
    [null, customBreaks(changed, variant("spm_consistent_2026"), refData.methods), "A custom note."],
  ]) {
    const mark = metroLines(measure, own);
    assert.equal(mark.label, `${correction.label}; ${METRO_BREAK.label}`);
    assert.deepEqual(mark.notes, [note, ...METRO_BREAK.notes]);
    assert.deepEqual(mark.sources, [...correction.sources, ...METRO_BREAK.sources]);
    assert.deepEqual(mark.lines, ["Non-metro", "Metro"]);
    assert.equal(mark.only, null);
  }
});

test("a line takes only the notes on years it shows", () => {
  const trend = (from, extra = {}) => ({
    years: [...YEARS],
    series: [{ name: "a", values: YEARS.map((y) => (y >= from ? 12 : null)), breaks: [], ...extra }],
  });
  const ids = (...args) => trendCautions(history, trend(...args)).map((c) => c.id);
  const recent = "population_controls_2025";
  assert.deepEqual(ids(2018), ["nonresponse_2019", "population_controls_2021", recent]);
  // Census's caution about 2019 covers 2021 as well, in the note's own words.
  assert.deepEqual(ids(2021), ["nonresponse_2019", recent]);
  const { note } = history.comparability.year_notes.find((n) => n.id === "nonresponse_2019");
  assert.match(note, /comparing 2019, 2020 and 2021 with other years/);
  assert.deepEqual(ids(2024), [recent]);
  assert.deepEqual(ids(2024, { publishedThresholds: true }), ["spm_threshold_correction_2025", recent]);
  assert.deepEqual(ids(2025, { publishedThresholds: true }), []);
  assert.deepEqual(ids(2030), []);
  assert.deepEqual(ids(2024, { measure: "spm" }), ["spm_threshold_correction_2025", recent]);
  assert.deepEqual(ids(2024, { measure: "opm", publishedThresholds: true }), [recent]);
});

test("every measure's notes say that 2025 rests on newer population counts than 2024", () => {
  assert.ok(!POPULATION_2025.line_break);
  for (const id of POPULATION_2025.sources) assert.ok(POPULATION_SOURCES[id].url, id);
  for (const measure of [...Object.keys(history.measures), null]) {
    const found = trendCautions(history, overall(measure)).filter((c) => c.id === POPULATION_2025.id);
    assert.deepEqual(found.map((c) => [c.when, c.note]), [["2024–2025", POPULATION_2025.note]], `${measure}`);
  }
});

test("the notes that stay in view come first, whether or not the rest are open", () => {
  const shown = (props) => renderToStaticMarkup(React.createElement(TrendNotes, {
    breaks: [], cautions: [], sources: {}, onToggle() {}, ...props,
  }));
  assert.equal(shown({ leads: ["One.", "Two."] }), '<div class="trend-notes"><p>One.</p><p>Two.</p></div>');
  assert.match(shown({ leads: ["One."], startNote: "Starts." }), /<p>One\.<\/p><p>Starts\.<\/p>/);
});

test("published thresholds are the ones no anchor or rebuilt basket replaces", () => {
  const uses = (spec) => usesPublishedSpmThresholds(spec, refData.methods);
  for (const spec of [spm, variant("spm_deep_50pct"), variant("spm_nas"), { ...spm, tax_model: "taxsim" }]) {
    assert.equal(uses(spec), true);
  }
  for (const spec of [
    opm, fpl, variant("spm_consistent_2026"), variant("spm_anchored_2019_pce"),
    { ...spm, ce_reference_share: 0.79 },
  ]) assert.equal(uses(spec), false);
});

test("a measure anchored to a threshold BLS corrected says so", () => {
  const { sources, first_published_thresholds: years } = history.comparability.breaks
    .find((b) => b.kind === "threshold_correction");
  assert.deepEqual(years, [2020, 2021, 2022, 2023, 2024]);
  const note = (spec) => anchorThresholdNote(history, spec, refData.methods);
  for (const year of YEARS) {
    const found = note({ ...spm, anchor_year: year });
    if (!years.includes(year)) {
      assert.equal(found, null, `${year}`);
      continue;
    }
    assert.equal(found.when, `${year} threshold`);
    assert.equal(found.note,
      `Your measure starts from the ${year} Supplemental Poverty Measure (SPM) threshold as first ` +
      "published, before the Bureau of Labor Statistics (BLS) corrected it in July 2026.");
    assert.deepEqual(found.sources, sources);
  }
  // No base year, corrected components, or an official or guideline threshold.
  for (const spec of [
    spm,
    { ...variant("spm_consistent_2026"), anchor_year: 2021 },
    { ...spm, anchor_year: 2021, ce_include_inkind: false },
    variant("opm_plus"),
    { ...fpl, anchor_year: 2021 },
  ]) assert.equal(note(spec), null);
  assert.equal(anchorThresholdNote(null, { ...spm, anchor_year: 2021 }, refData.methods), null);
});

test("two years of the SPM come with what changed between them", () => {
  const note = (from, to) => spmComparisonNote(history, from, to);
  const name = (year) => `The ${year} Supplemental Poverty Measure (SPM)`;
  const early = (year) => `${name(year)} uses poverty thresholds as first published, ` +
    "before the Bureau of Labor Statistics (BLS) corrected them in July 2026. " +
    "The 2025 SPM uses the corrected method.";
  assert.equal(note(2019, 2025),
    `${name(2019)} uses Census's original method, and the 2025 SPM uses the revised one.`);
  assert.equal(note(2021, 2025), early(2021));
  assert.equal(note(2022, 2025),
    `${early(2022)} The correction lowers the 2022 rate for all people from 12.4% to 12.1%.`);
  // Both years on the same method and the same thresholds need no note.
  assert.equal(note(2021, 2024), null);
  assert.equal(spmComparisonNote(null, 2019, 2025), null);
});

test("a list of years leaves out the missing ones", () => {
  assert.equal(yearList([2020, 2022, 2023, 2025]), "2020, 2022 to 2023, 2025");
  assert.equal(yearList([2018, 2019]), "2018 to 2019");
  const csv = trendCsv({
    years: [2020, 2021, 2022], series: [{ name: "a", values: [1, null, 1], breaks: [] }],
  });
  assert.ok(csv.includes('"a","2020, 2022",1.00,,1.00'));
});

function parseCsv(text) {
  return text.split("\n").map((line) =>
    [...line.matchAll(/(?:^|,)(?:"((?:[^"]|"")*)"|([^,]*))/g)]
      .map((m) => (m[1] ?? m[2]).replaceAll('""', '"')));
}

test("the CSV puts each unbroken run on its own row with its reason", () => {
  const trend = overall("opm");
  const rows = parseCsv(trendCsv(trend, {
    extraRows: [["CE basket", trend.years.map(() => 'a "b", c')]],
    notes: [["Caution", "2009–2010", "x, y"]],
  }));
  const [header, ...body] = rows;
  assert.deepEqual(header.slice(2, -1).map(Number), ALL_YEARS);
  for (const row of rows) assert.equal(row.length, header.length);
  for (const s of trend.series) {
    const own = body.filter((r) => r[0] === s.name);
    const runs = unbrokenRuns(trend.years, s.values, s.breaks);
    assert.equal(own.length, runs.length, s.name);
    own.forEach((row, i) => {
      assert.equal(row[1], `${runs[i][0].year} to ${runs[i].at(-1).year}`);
      const filled = trend.years.filter((_, j) => row[j + 2] !== "");
      assert.deepEqual(filled, runs[i].map((p) => p.year));
      const reason = s.breaks.find((b) => b.to === runs[i][0].year);
      assert.equal(row.at(-1), i === 0
        ? ""
        : `Don't compare with earlier years. ${reason.label}: ${reason.notes.join(" ")}`);
    });
  }
  assert.equal(body.at(-2)[2], 'a "b", c');
  assert.deepEqual([body.at(-1)[1], body.at(-1).at(-1)], ["2009 to 2010", "x, y"]);
});

test("accessibility: the trend describes the Year menu and hides click targets", () => {
  const markup = draw({
    years: YEARS, series: overall("spm").series, onSelectYear() {},
  }, 375);
  assert.match(markup, /<svg role="img" aria-label="[^"]+"[^>]*><desc>[^<]*Year menu/);
  const targets = markup.match(/<g[^>]*cursor:pointer[^>]*>/g);
  assert.ok(targets.length > YEARS.length);
  for (const target of targets) assert.match(target, /aria-hidden="true"/);
});

test("accessibility: small trend labels contrast at least 4.5:1", () => {
  const series = ["#8796ab", "#0d9ede", "#d97706"].map((color, i) => ({
    name: String(i), color, values: [10 + i, 11 + i],
  }));
  const markup = draw({ years: [2024, 2025], series }, 1280);
  const labels = [...markup.matchAll(/<text [^>]*fill="#([0-9a-f]{6})"[^>]*>[\d.]+%<\/text>/g)];
  assert.ok(labels.length >= series.length);
  for (const [, hex] of labels) {
    const [r, g, b] = hex.match(/../g).map((h) => parseInt(h, 16) / 255)
      .map((v) => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
    assert.ok(1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05) >= 4.5, hex);
  }
});

for (const name of ["DivergingBarChart", "HorizontalBarChart"]) {
  test(`accessibility: ${name} has a description and folded values on both layouts`, async () => {
    const Chart = (await component("Charts"))[name];
    for (const innerWidth of [1280, 375]) {
      globalThis.window = { innerWidth };
      try {
        const items = [{ key: "a", label: "First", value: 1.25 }];
        const markup = renderToStaticMarkup(React.createElement(Chart, { items }));
        if (innerWidth === 1280) assert.match(markup, /<svg role="img" aria-label="[^"]+"[^>]*><desc>[^<]+<\/desc>/);
        assert.match(markup, /aria-expanded="false">View data table/);
        assert.match(markup, /hidden=""><table/);
        assert.ok(markup.includes(`<th scope="row">First</th><td class="num">${name === "DivergingBarChart" ? "+1.25" : "1.25%"}</td>`));
      } finally {
        delete globalThis.window;
      }
    }
  });
}
