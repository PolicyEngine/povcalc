// Runs the real UkApp.jsx under node:test with the App.test.js harness:
// esbuild compiles it with a small hook runtime in place of React, the
// UI-kit shell and the charts are stubs, and the engine and fetchers are
// injected stubs, so these tests need neither the UK engine nor any data
// file. UkApp holds every hook; its panels are plain functions, so the
// tests expand them to read the text a user would see.
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { build } from "esbuild";

const RUNTIME = `
let root = null;
function slot(init) {
  const i = root.index++;
  if (!(i in root.slots)) root.slots[i] = init();
  return root.slots[i];
}
function depsChanged(prev, next) {
  return !prev || !next || prev.length !== next.length ||
    prev.some((v, i) => !Object.is(v, next[i]));
}
export function useState(initial) {
  const owner = root;
  const s = slot(() => ({
    value: typeof initial === "function" ? initial() : initial,
  }));
  s.set ??= (next) => {
    const value = typeof next === "function" ? next(s.value) : next;
    if (Object.is(value, s.value)) return;
    s.value = value;
    owner.schedule();
  };
  return [s.value, s.set];
}
export function useRef(initial) {
  return slot(() => ({ current: initial }));
}
export function useMemo(compute, deps) {
  const s = slot(() => ({}));
  if (!s.done || depsChanged(s.deps, deps)) {
    s.value = compute();
    s.deps = deps;
    s.done = true;
  }
  return s.value;
}
export function useEffect(effect, deps) {
  const s = slot(() => ({}));
  if (!s.done || depsChanged(s.deps, deps)) {
    s.deps = deps;
    s.done = true;
    root.effects.push(() => {
      s.cleanup?.();
      s.cleanup = effect() || null;
    });
  }
}
export const Fragment = "Fragment";
export function createElement(type, props, ...children) {
  return { type, props: { ...props, children } };
}
export function mount(Component, props = {}) {
  const r = { slots: [], effects: [], tree: null, error: null };
  r.render = () => {
    r.scheduled = false;
    root = r;
    r.index = 0;
    try {
      r.tree = Component(props);
    } catch (err) {
      r.error = err;
    } finally {
      root = null;
    }
    for (const run of r.effects.splice(0)) run();
  };
  r.schedule = () => {
    if (r.scheduled) return;
    r.scheduled = true;
    queueMicrotask(r.render);
  };
  r.unmount = () => {
    for (const s of r.slots) s?.cleanup?.();
  };
  r.render();
  return r;
}
// lucide-react wraps each icon in forwardRef; icons stay object-typed
// nodes with no text, which the harness leaves unexpanded.
export function forwardRef(render) { return { $$typeof: "forwardRef", render }; }
export default { createElement, forwardRef, Fragment, useEffect, useMemo, useRef, useState };
`;

const STUBS = [
  "PolicyEngineShell", "InfoTip", "PeSelect",
  "DivergingBarChart", "HorizontalBarChart", "TrendChart",
];

const result = await build({
  stdin: {
    contents:
      'export { default as UkApp } from "./UkApp.jsx";\n' +
      'export { mount } from "react";',
    resolveDir: fileURLToPath(new URL(".", import.meta.url)),
  },
  bundle: true,
  format: "esm",
  platform: "node",
  jsx: "transform",
  keepNames: true,
  define: { "import.meta.env.BASE_URL": '"/"' },
  write: false,
  logLevel: "silent",
  plugins: [{
    name: "stubs",
    setup(b) {
      b.onResolve({ filter: /^react$/ }, () => ({
        path: "react", namespace: "stub",
      }));
      b.onResolve({ filter: /^@policyengine\/ui-kit\// }, (a) => ({
        path: a.path, namespace: "stub",
      }));
      b.onResolve({ filter: /(InfoTip|PeSelect|Charts)\.jsx$/ }, (a) => ({
        path: a.path, namespace: "stub",
      }));
      b.onLoad({ filter: /.*/, namespace: "stub" }, (a) => ({
        loader: "js",
        contents: a.path === "react"
          ? RUNTIME
          : STUBS.map((n) => `export function ${n}() { return null; }`)
              .join("\n"),
      }));
    },
  }],
});
const code = Buffer.from(result.outputFiles[0].text).toString("base64");
const { UkApp, mount } = await import(`data:text/javascript;base64,${code}`);

// ---------- stub data and engine ----------

const YEARS = [2024, 2025, 2026];
const SUMMARY = {
  synthetic: true,
  presets: {
    2024: {
      hbai_relative_ahc: { all_pct: 21.7, child_pct: 29.3, by_country: {} },
      hbai_relative_bhc: { all_pct: 17.3, child_pct: 21.9 },
    },
    2025: {
      hbai_relative_ahc: { all_pct: 22.1, child_pct: 29.9 },
      hbai_relative_bhc: { all_pct: 17.9, child_pct: 22.3 },
    },
  },
};
const REFERENCE = {
  published_bundles: [],
  methods: {},
  inflation_indices: {},
};

const PRESETS = {
  hbai_relative_ahc: { label: "Relative low income, AHC (stub)" },
  hbai_relative_bhc: { label: "Relative low income, BHC (stub)" },
  smc_style: { label: "SMC-style (stub)" },
};

function defaultSpec(key) {
  return {
    name: key,
    unit: "household",
    universe: "all",
    geography: "uk",
    housing_costs: key.endsWith("_bhc") ? "none" : "hbai",
    threshold_structure: "median_share",
    anchor: "contemporary",
    median_source: "model",
    include_universal_credit: true,
  };
}

// Live results: the bundle's base rate, moved by the toggles.
function evaluate(bundle, spec) {
  const shift =
    (spec.housing_costs === "hbai" ? 3 : 0) +
    (spec.include_universal_credit === false ? 5 : 0);
  const all = bundle.base + shift;
  return {
    available: true,
    all_pct: all,
    headline_pct: all,
    child_pct: all + 1,
    working_age_pct: all - 1,
    pensioner_pct: all - 2,
    poor_thousands: 1,
    universe_thousands: 9,
    by_country: { ENGLAND: { pct: all } },
  };
}

function normalizeSpec(spec) {
  const notices = [];
  if (spec.median_source === "published" && spec.unit === "benefit_unit") {
    notices.push(
      "The published HBAI median describes household income, so it cannot be used with a benefit-unit measure.",
    );
  }
  return { spec, notices };
}

const FIELDS = ["unit", "median_source", "include_universal_credit"];

function buildQuery({ spec, activePreset, basePreset, year }) {
  const p = new URLSearchParams();
  p.set("country", "uk");
  p.set("preset", activePreset || basePreset);
  p.set("year", String(year));
  const base = defaultSpec(activePreset || basePreset);
  for (const f of FIELDS) {
    if (spec[f] !== base[f]) p.set(f, String(spec[f]));
  }
  return p.toString();
}

function parseQuery(search) {
  const p = new URLSearchParams(search);
  if (p.get("country") !== "uk") return null;
  const preset = PRESETS[p.get("preset")] ? p.get("preset") : "hbai_relative_ahc";
  const spec = defaultSpec(preset);
  let customised = false;
  for (const f of FIELDS) {
    if (!p.has(f)) continue;
    const raw = p.get(f);
    spec[f] = raw === "false" ? false : raw === "true" ? true : raw;
    customised = true;
  }
  return {
    spec,
    activePreset: customised ? null : preset,
    basePreset: preset,
    year: p.has("year") ? Number(p.get("year")) : undefined,
    notices: [],
  };
}

const ENGINE = {
  presets: PRESETS,
  topPresets: [["hbai_relative_ahc", "Relative AHC"]],
  defaultPreset: "hbai_relative_ahc",
  bundleYears: YEARS,
  defaultSpec,
  normalizeSpec,
  evaluate,
  buildQuery,
  parseQuery,
};

// ---------- harness ----------

function text(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node !== "object") return String(node);
  if (Array.isArray(node)) return node.map(text).join("");
  return text(node.props?.children);
}

function find(node, match, out = []) {
  if (node == null || typeof node !== "object") return out;
  if (Array.isArray(node)) {
    for (const child of node) find(child, match, out);
    return out;
  }
  if (match(node)) out.push(node);
  return find(node.props?.children, match, out);
}

// Renders the hookless child components into the tree, so the text the
// panels show can be read. Stubs (the UI-kit shell, selects, charts)
// render nothing, so their own children stay in the tree.
function expand(node, depth = 0) {
  if (node == null || typeof node !== "object" || depth > 40) return node;
  if (Array.isArray(node)) return node.map((n) => expand(n, depth));
  if (typeof node.type === "function") {
    const rendered = STUBS.includes(node.type.name)
      ? node.props?.children
      : node.type({ ...node.props });
    return {
      type: node.type,
      props: { ...node.props, children: expand(rendered, depth + 1) },
    };
  }
  return {
    ...node,
    props: { ...node.props, children: expand(node.props?.children, depth) },
  };
}

const byName = (tree, name) =>
  find(tree, (n) => typeof n.type === "function" && n.type.name === name);
const buttons = (tree, label) =>
  find(
    tree,
    (n) => n.type === "button" && label.test(text(n.props.children)),
  );

/**
 * Opens UkApp at ``search``. ``bundle(year, attempt)`` answers each bundle
 * request: a bundle object, or null for a failed download.
 */
function open(search, {
  summary = SUMMARY,
  reference = REFERENCE,
  bundle = (year) => ({ year, base: year - 2010, codes: {} }),
} = {}) {
  const calls = [];
  const urls = [];
  const fetchJson = async (name) => {
    calls.push(`json:${name}`);
    if (name === "summary.json") return structuredClone(summary);
    if (name === "reference.json") return structuredClone(reference);
    throw new Error(`no ${name}`);
  };
  const fetchBundle = async (kind, year) => {
    calls.push(`bundle:${kind}:${year}`);
    const attempt = calls.filter((c) => c === `bundle:${kind}:${year}`).length;
    const body = bundle(year, attempt);
    if (!body) throw new Error(`HTTP 500 for ${year}`);
    return body;
  };
  globalThis.window = {
    location: { pathname: "/", search, href: `http://localhost/${search}` },
    history: {
      replaceState(_state, _title, url) {
        urls.push(url);
        const query = url.includes("?") ? url.slice(url.indexOf("?")) : "";
        window.location.search = query;
        window.location.href = `http://localhost${url}`;
      },
    },
  };
  const page = mount(UkApp, {
    engine: ENGINE,
    fetchJson,
    fetchBundle,
  });
  return {
    page,
    calls,
    urls,
    tree: () => expand(page.tree),
    async until(check, label) {
      for (let i = 0; i < 400; i += 1) {
        if (page.error) throw page.error;
        if (page.tree) {
          const t = expand(page.tree);
          if (check(t)) return t;
        }
        await new Promise((resolve) => setTimeout(resolve, 5));
      }
      assert.fail(`timed out waiting for ${label}`);
    },
  };
}

const loaded = (t) =>
  find(t, (n) => n.props?.className === "pov-tool-bar").length > 0;
const heroNumber = (t) =>
  find(t, (n) => n.props?.className === "hero-number").map(text)[0];
const allBundles = (calls) =>
  YEARS.every((y) => calls.some((c) => c.endsWith(`:${y}`)));

// The Explore tab (the page opens on the Overview), pinned to the first
// stub year: a link without a year opens the latest year the summary
// covers, and these tests assert the first year's values.
const EXPLORE = "?country=uk&tab=explore&year=2024";

// ---------- tests ----------

test("loads the summary and reference, then the bundles year by year", async () => {
  const { page, calls, until } = open("");
  await until(loaded, "the page");
  await until(() => allBundles(calls), "every bundle");
  const firstBundle = calls.findIndex((c) => c.startsWith("bundle:"));
  assert.ok(calls.indexOf("json:summary.json") < firstBundle);
  assert.ok(calls.indexOf("json:reference.json") < firstBundle);
  // No real bundle is listed, so the synthetic ones are requested, the
  // default year (the latest the summary covers, 2025 in the stub) first.
  assert.deepEqual(
    calls.filter((c) => c.startsWith("bundle:")),
    ["bundle:synthetic:2025", "bundle:synthetic:2024", "bundle:synthetic:2026"],
  );
  page.unmount();
});

test("shows the headline for the default preset from the summary", async () => {
  const { page, until } = open(EXPLORE);
  const t = await until((x) => heroNumber(x) !== undefined, "the headline");
  assert.equal(heroNumber(t), "21.7%");
  assert.match(text(t), /Relative low income, AHC \(stub\)/);
  assert.match(text(t), /Named measure, computed at build time/);
  page.unmount();
});

test("the BHC / AHC switch moves to the companion preset", async () => {
  const { page, until } = open(EXPLORE);
  let t = await until((x) => heroNumber(x) === "21.7%", "the AHC headline");
  const [twin] = byName(t, "UkTwinBasis");
  assert.ok(twin, "the twin BHC/AHC display is shown");
  assert.equal(twin.props.twin.active, "ahc");
  assert.equal(twin.props.twin.bhc.all_pct, 17.3);
  const [bhcCard] = find(
    twin,
    (n) => n.type === "button" && /Before housing costs/.test(text(n)),
  );
  assert.equal(bhcCard.props["aria-pressed"], false);
  bhcCard.props.onClick();
  t = await until((x) => heroNumber(x) === "17.3%", "the BHC headline");
  assert.match(text(t), /Relative low income, BHC \(stub\)/);
  assert.equal(byName(t, "UkTwinBasis")[0].props.twin.active, "bhc");
  page.unmount();
});

test("shows the synthetic banner when no real bundle is published", async () => {
  const { page, until } = open("");
  const t = await until(loaded, "the page");
  const [banner] = byName(t, "UkDataBanner");
  assert.equal(banner.props.mode, "synthetic");
  assert.match(text(banner), /synthetic demonstration data/);
  page.unmount();

  // A real-data summary with no published bundle shows the design's banner.
  const real = open("", { summary: { ...SUMMARY, synthetic: false } });
  const t2 = await real.until(loaded, "the page");
  const [banner2] = byName(t2, "UkDataBanner");
  assert.equal(banner2.props.mode, "aggregates");
  assert.match(
    text(banner2),
    /Live custom measures are running on synthetic demonstration data\. Figures for the named measures above are computed on Microcosm UK\./,
  );
  real.page.unmount();

  // Published real bundles: no banner, and the real kind is requested.
  const pub = open("", {
    summary: { ...SUMMARY, synthetic: false },
    reference: { ...REFERENCE, published_bundles: [{ kind: "microcosm_uk", year: 2024 }] },
  });
  const t3 = await pub.until(
    () => pub.calls.some((c) => c.startsWith("bundle:")),
    "a bundle request",
  );
  assert.equal(byName(t3, "UkDataBanner")[0].props.mode, "published");
  assert.equal(text(byName(t3, "UkDataBanner")[0]), "");
  assert.deepEqual(
    pub.calls.filter((c) => c.startsWith("bundle:")),
    ["bundle:microcosm_uk:2024"],
  );
  pub.page.unmount();
});

test("shows the refusal notice normalizeUkSpec passes up", async () => {
  const { page, until } = open(
    "?country=uk&preset=hbai_relative_ahc&unit=benefit_unit&median_source=published",
  );
  const t = await until(
    (x) => find(x, (n) => n.props?.className?.includes?.("uk-notice")).length,
    "the notice",
  );
  const [notice] = find(t, (n) => n.props?.className?.includes?.("uk-notice"));
  assert.equal(notice.props.role, "status");
  assert.match(text(notice), /published HBAI median describes household income/);
  page.unmount();
});

test("writes the scenario to the URL as settings change", async () => {
  const { page, urls, until } = open(EXPLORE);
  let t = await until(loaded, "the page");
  await until((x) => heroNumber(x) === "21.7%", "the headline");
  assert.ok(urls.length > 0);
  assert.match(urls.at(-1), /^\/\?country=uk&/);
  // Switch to all controls and untick Universal Credit.
  buttons(t, /^All controls$/)[0].props.onClick();
  t = await until((x) => byName(x, "UkControls").length > 0, "the controls");
  byName(t, "UkControls")[0].props.onField("include_universal_credit", false);
  t = await until(
    () => /include_universal_credit=false/.test(urls.at(-1)),
    "the URL",
  );
  const url = urls.at(-1);
  assert.match(url, /country=uk/);
  assert.equal(url.match(/country=/g).length, 1);
  assert.match(url, /preset=hbai_relative_ahc/);
  // A custom measure is evaluated live on the loaded bundle: base 14 for
  // 2024, +3 AHC, +5 without Universal Credit.
  t = await until((x) => heroNumber(x) === "22.0%", "the live headline");
  assert.match(text(t), /Computed live in your browser/);
  assert.match(text(t), /Custom measure/);
  // View state rides along: the Decompose tab.
  buttons(t, /^Decompose$/)[0].props.onClick();
  await until(() => /tab=decompose/.test(urls.at(-1)), "the tab in the URL");
  page.unmount();
});

test("restores the scenario from a link", async () => {
  const { page, until } = open(
    "?country=uk&preset=hbai_relative_bhc&year=2025&tab=explore&breakdown=country",
  );
  const t = await until((x) => heroNumber(x) === "17.9%", "the linked headline");
  const [year] = find(t, (n) => n.props?.ariaLabel === "Financial year");
  assert.equal(year.props.value, "2025");
  assert.equal(byName(t, "UkBreakdowns")[0].props.breakdown, "country");
  // A link opens the guided summary, not the first wizard step.
  assert.equal(byName(t, "UkWizardSummary").length, 1);

  const custom = open("?country=uk&preset=hbai_relative_bhc&include_universal_credit=false&year=2024");
  // 2024 bundle base 14, BHC, without Universal Credit: 19.
  const t2 = await custom.until((x) => heroNumber(x) === "19.0%", "the custom link");
  assert.match(text(t2), /Custom measure \(from Relative low income, BHC \(stub\)\)/);
  custom.page.unmount();
  page.unmount();
});

test("marks a failed year with a retry that reloads it", async () => {
  const { page, calls, until } = open(EXPLORE, {
    bundle: (year, attempt) =>
      year === 2024 && attempt === 1 ? null : { year, base: year - 2010, codes: {} },
  });
  // The named measure still shows from the summary; the banner offers a
  // retry for the failed bundle.
  let t = await until(
    (x) => buttons(x, /^Retry$/).length > 0,
    "the retry",
  );
  assert.equal(heroNumber(t), "21.7%");
  const [alert] = find(
    t,
    (n) => n.props?.role === "alert" && /did not download/.test(text(n)),
  );
  assert.ok(alert);
  assert.match(byName(t, "UkTrend")[0].props.failedYears.join(), /2024/);
  buttons(t, /^Retry$/)[0].props.onClick();
  t = await until(
    (x) => buttons(x, /^Retry$/).length === 0 &&
      calls.filter((c) => c === "bundle:synthetic:2024").length === 2,
    "the reloaded year",
  );
  // A retry asks only for the year that failed.
  assert.equal(calls.filter((c) => c === "bundle:synthetic:2025").length, 1);
  assert.equal(byName(t, "UkTrend")[0].props.failedYears.length, 0);
  page.unmount();
});

test("a failed year with a custom measure shows the retry in the hero", async () => {
  const { page, until } = open(
    "?country=uk&preset=hbai_relative_ahc&include_universal_credit=false&year=2024",
    { bundle: (year) => (year === 2024 ? null : { year, base: 1, codes: {} }) },
  );
  const t = await until((x) => buttons(x, /^Retry$/).length > 0, "the retry");
  const [hero] = find(
    t,
    (n) => n.props?.className === "hero-row" && n.props?.role === "alert",
  );
  assert.match(text(hero), /did not download/);
  page.unmount();
});

test("every tab renders from the stub data", async () => {
  for (const tab of ["overview", "explore", "decompose", "inflation", "verification", "reference", "methods"]) {
    const { page, until } = open(`?country=uk&tab=${tab}`);
    const t = await until(loaded, tab);
    const [active] = find(
      t,
      (n) => n.props?.className === "pov-nav-link active",
    );
    assert.ok(active, `${tab} is the active tab`);
    assert.equal(page.error, null);
    page.unmount();
  }
});

test("the country switch in the tool bar marks the UK as current", async () => {
  const { page, until } = open("");
  const t = await until(loaded, "the page");
  const [sw] = byName(t, "CountrySwitch");
  assert.equal(sw.props.country, "uk");
  const [group] = find(sw, (n) => n.props?.role === "group");
  assert.equal(group.props["aria-label"], "Country");
  const pressed = find(sw, (n) => n.type === "button" && n.props["aria-pressed"]);
  assert.deepEqual(pressed.map(text), ["United Kingdom"]);
  page.unmount();
});

test("opens on the overview, with a card per headline measure", async () => {
  const { page, until } = open("?country=uk&tab=overview&year=2024");
  const t = await until(
    (x) => byName(x, "UkOverview").length > 0,
    "the overview",
  );
  const [active] = find(t, (n) => n.props?.className === "pov-nav-link active");
  assert.equal(text(active), "Overview");
  const cards = byName(t, "HeadlineCard");
  // The stub summary has the two relative measures.
  assert.deepEqual(
    cards.map((c) => c.props.card.preset),
    ["hbai_relative_bhc", "hbai_relative_ahc"],
  );
  assert.match(text(cards[1]), /21\.7%/);
  // "Explore this measure" opens Explore on that preset.
  buttons(cards[0], /^Explore this measure$/)[0].props.onClick();
  const t2 = await until((x) => heroNumber(x) === "17.3%", "the BHC headline");
  const [active2] = find(t2, (n) => n.props?.className === "pov-nav-link active");
  assert.equal(text(active2), "Explore");
  page.unmount();
});

test("a link with a measure but no tab opens Explore", async () => {
  const { page, until } = open("?country=uk&preset=hbai_relative_bhc&year=2025");
  const t = await until((x) => heroNumber(x) === "17.9%", "the linked headline");
  const [active] = find(t, (n) => n.props?.className === "pov-nav-link active");
  assert.equal(text(active), "Explore");
  page.unmount();
});

test("the written link always names the tab", async () => {
  const { page, urls, until } = open("");
  await until((x) => byName(x, "UkOverview").length > 0, "the overview");
  await until(() => /tab=overview/.test(urls.at(-1) || ""), "the tab in the URL");
  page.unmount();
});

test("a bare link opens on the latest year the summary covers", async () => {
  const { page, until } = open("?country=uk");
  const t = await until(loaded, "the page");
  const [year] = find(t, (n) => n.props?.ariaLabel === "Financial year");
  // The stub summary covers 2024 and 2025.
  assert.equal(year.props.value, "2025");
  // No "the link asks for" notice: the link named no year.
  assert.doesNotMatch(text(t), /The link asks for/);
  page.unmount();
});

test("the UK shell has its own one-line footer and no band data chip", async () => {
  const { page, until } = open("?country=uk");
  const t = await until(loaded, "the page");
  const [shell] = find(t, (n) => n.type?.name === "PolicyEngineShell");
  assert.equal(shell.props.showFooter, false);
  assert.equal(byName(t, "UkFooter").length, 1);
  const [home] = find(t, (n) => n.props?.className === "uk-band-home");
  assert.equal(home.props.href, "https://policyengine.org/uk");
  const [band] = find(t, (n) => n.props?.className === "pov-tool-bar");
  assert.equal(find(band, (n) => /uk-chip/.test(n.props?.className || "")).length, 0);
  page.unmount();
});
