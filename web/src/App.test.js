// Runs the real App.jsx under node:test. esbuild compiles it with a small
// hook runtime in place of React: state changes re-render, and effects run
// after each render, so the page's own loaders fetch from a stubbed fetch
// that serves public/data. A test reads the element tree App returns; child
// components (the Wizard, charts, the UI-kit shell) appear as elements with
// their props but do not render.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

import { build } from "esbuild";

import {
  SPM_POOLING,
  ceChoiceRatios,
  defaultSpecForPreset,
  evaluateBundle,
  HEALTH_BASE_YEAR_REASON,
  PE_TAX_OVERLAY_YEARS,
  PE_TRANSFER_OVERLAY_YEARS,
  exportRefusalNotice,
  healthBaseYearNotice,
} from "./engine/povEngine.js";
import {
  CORRECTED_SPM_COLUMN_NOTE,
  CORRECTED_SPM_NOTE,
  SAMPLING_NOTE,
  olderAdultHipmNote,
} from "./lib/censusRates.js";
import { METRO_BREAK, METRO_SOURCES, POPULATION_2025 } from "./lib/trendHistory.js";
import { HIPM_PREMIUMS, VARIANT_PRESETS } from "./lib/variantPresets.js";

const data = (name) =>
  readFileSync(new URL(`../public/data/${name}`, import.meta.url), "utf8");
const fixture = JSON.parse(
  readFileSync(
    new URL("../../tests/fixtures/household_bundle.json", import.meta.url),
    "utf8",
  ),
);
// The synthetic ratio file tests/test_ce_choices.py writes, so these tests
// do not move when spm-calculator rebuilds the real one. No lag has no 2025
// window in the cached CE files.
const CE_RATIOS = JSON.parse(
  readFileSync(
    new URL("../../tests/fixtures/ce_choices_bundle.json", import.meta.url),
    "utf8",
  ),
).refData.ce_choice_ratios;
CE_RATIOS.ratios["2025"]["5|0|fcsuti|with_children|47_53|pooled_band"] = {
  unavailable:
    "window 2021Q2-2026Q1 lies outside the cached CE files (2014Q2-2025Q1)",
};
const DATA = {
  "summary.json": data("summary.json"),
  "reference.json": data("reference.json"),
  "admin_benchmarks_2024.json": data("admin_benchmarks_2024.json"),
  "ce_choice_ratios.json": JSON.stringify(CE_RATIOS),
};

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
  if (props?.ref && typeof type === "string") props.ref.current = {};
  return { type, props: { ...props, children } };
}
export function mount(Component) {
  const r = { slots: [], effects: [], tree: null, error: null };
  r.render = () => {
    r.scheduled = false;
    root = r;
    r.index = 0;
    try {
      r.tree = Component({});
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
export default { createElement, Fragment, useEffect, useMemo, useRef, useState };
`;

// Compiles App.jsx with the CE threshold choices' flag set to ``ceLive``,
// whatever the source says, so each harness tests what it names before and
// after a release flips the flag.
async function compile(ceLive) {
  const result = await build({
    stdin: {
      contents:
        'export { default as App } from "./App.jsx";\n' +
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
        b.onLoad({ filter: /App\.jsx$/ }, async (a) => {
          const source = readFileSync(a.path, "utf8");
          const flag = /const CE_CHOICES_LIVE = (true|false);/;
          assert.match(source, flag);
          return {
            loader: "jsx",
            contents: source.replace(
              flag,
              `const CE_CHOICES_LIVE = ${Boolean(ceLive)};`,
            ),
          };
        });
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
            : [
                "PolicyEngineShell", "InfoTip", "PeSelect",
                "DivergingBarChart", "HorizontalBarChart", "TrendChart",
              ].map((n) => `export function ${n}() { return null; }`)
                .join("\n"),
        }));
      },
    }],
  });
  const code = Buffer.from(result.outputFiles[0].text).toString("base64");
  return import(`data:text/javascript;base64,${code}`);
}
// Each build carries its own React stand-in, so each App mounts with its own.
const standard = await compile(false);
const { App, mount } = standard;
const live = await compile(true);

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

const buttons = (node, label) =>
  find(node, (n) => n.type === "button" && label.test(text(n.props.children)));

// Opens App at ``search``. ``bundle(year, attempt)`` answers each microdata
// request: a JSON bundle to serve gzipped, or null for an HTTP 500.
function open(search, bundle = () => null, harness = standard, files = DATA) {
  const requests = [];
  globalThis.fetch = async (url) => {
    const path = String(url).split("?")[0];
    requests.push(path);
    const name = path.split("/").pop();
    if (files[name]) return new Response(files[name], { status: 200 });
    const unit = name.match(/^units_(\d{4})\.json\.gz$/);
    if (unit) {
      const year = Number(unit[1]);
      const attempt = requests.filter((p) => p === path).length;
      const body = bundle(year, attempt);
      return body
        ? new Response(gzipSync(JSON.stringify(body)), { status: 200 })
        : new Response("", { status: 500 });
    }
    return new Response("", { status: 404 });
  };
  globalThis.window = {
    location: { pathname: "/", search, href: `http://localhost/${search}` },
    history: {
      replaceState(_state, _title, url) {
        const query = url.includes("?") ? url.slice(url.indexOf("?")) : "";
        window.location.search = query;
        window.location.href = `http://localhost${url}`;
      },
    },
  };
  const page = harness.mount(harness.App);
  return {
    page,
    requests,
    async until(check, label) {
      for (let i = 0; i < 400; i += 1) {
        if (page.error) throw page.error;
        if (page.tree && check(page.tree)) return page.tree;
        await new Promise((resolve) => setTimeout(resolve, 5));
      }
      assert.fail(`timed out waiting for ${label}`);
    },
  };
}

const NOTICE = /threshold tables for base years 2018–2025 only/;
const shellNotices = (tree) =>
  find(tree, (n) => n.props?.role === "status" && NOTICE.test(text(n)));
const loaded = (tree) =>
  find(tree, (n) => n.props?.className === "pov-tool-bar").length > 0;
// The download banner, which shows while a bundle is on its way.
const downloading = (tree) =>
  find(
    tree,
    (n) =>
      n.props?.className === "pov-progress-banner" &&
      n.props["aria-live"] === "polite",
  ).length > 0;

for (const tab of ["explore", "decompose", "inflation", "audit", "paper"]) {
  test(`a link's notice shows on the ${tab} tab`, async () => {
    const link = `?tab=${tab}&anchor_year=2026`;
    const { page, until } = open(link);
    const tree = await until(loaded, "the page");
    assert.equal(
      find(tree, (n) => n.props?.className === "pov-nav-link active")
        .map(text)
        .join(),
      { explore: "Explore", decompose: "OPM → SPM", inflation: "Inflation",
        audit: "Verification", paper: "Paper" }[tab],
    );
    const [notice] = shellNotices(tree);
    assert.ok(notice, `${link} shows its notice`);
    const [dismiss] = buttons(notice, /^Dismiss$/);
    dismiss.props.onClick();
    await until((t) => shellNotices(t).length === 0, "the dismissed notice");
    page.unmount();
  });
}

// Every heading and bar a tab shows.
const numbers = (tree) => ({
  headings: find(tree, (n) => n.type === "h2").map(text),
  bars: find(
    tree,
    (n) => typeof n.type === "function" && /BarChart$/.test(n.type.name),
  ).map((n) => n.props.items),
});
const ageGroup = (value) => (tree) =>
  find(tree, (n) => n.props?.ariaLabel === "Age group")[0]
    .props.onValueChange(value);
const click = (label) => (tree) => buttons(tree, label)[0].props.onClick();

async function modelText(versions) {
  const summary = { ...JSON.parse(DATA["summary.json"]), versions };
  const { page, until } = open("", undefined, standard, {
    ...DATA,
    "summary.json": JSON.stringify(summary),
  });
  click(/^All controls$/)(await until(loaded, "the page"));
  const select = (tree, label) => find(tree, (n) => n.props?.ariaLabel === label)[0];
  const tree = await until((t) => select(t, "Tax model"), "model controls");
  const labels = (label) => select(tree, label).props.options.map((o) => o.label);
  const [tip] = find(tree, (n) => n.props?.title === "Tax microsimulation model");
  const [help] = find(tree, (n) => n.props?.title === "Where benefit amounts come from");
  select(tree, "Transfer source").props.onValueChange("policyengine");
  const isNote = (n) => n.type === "p" && /^SNAP, SSI, TANF, WIC/.test(text(n));
  const withNote = await until((t) => find(t, isNote).length, "PolicyEngine transfer note");
  const [note] = find(withNote, isNote);
  click(/^Verification$/)(tree);
  const audit = await until((t) => text(t).includes("Figures as of"), "figure date");
  const lines = find(audit, (n) => n.type === "p" && text(n).includes("Figures as of"));
  assert.equal(lines.length, 1);
  page.unmount();
  return {
    tax: labels("Tax model"),
    transfer: labels("Transfer source"),
    method: tip.props.method,
    help: help.props,
    note: text(note),
    line: text(lines[0]),
  };
}

test("model labels, help and figure date use the summary's recorded builds", async () => {
  const { tax, transfer, method, help, note, line } = await modelText({
    povcalc: "test-package",
    taxsim_repo: "example/taxsim",
    taxsim_commit: "550e194",
    taxsim_compile_date: "test-build",
    taxsim_law_through: 2023,
    policyengine_us_build: {
      version: "test-release",
      published_to_pypi_on: "2026-09-04",
      upstream_commit: "a03e82e",
      extra_commits: { count: 2, short_label: "MD CCS" },
    },
  });
  assert.deepEqual(tax, [
    "Census Tax Model",
    "NBER TAXSIM 35 (550e194, 6 Dec 2026)",
    "PolicyEngine US test-release+ (4 Sep 2026, 2021–2025)",
  ]);
  assert.equal(transfer[2], "PolicyEngine US test-release+ (4 Sep 2026, 2024–2025, full take-up)");
  assert.match(method, /example\/taxsim commit 550e194, federal and state law through 2023/);
  // Someone who has never heard of the survey reads this help.
  assert.match(help.method, /“PolicyEngine US”, a computer model of benefit rules \(version test-release, 2024–2025\)/);
  // This build records no take-up setting, as builds with full take-up did.
  for (const shown of [help.method, note]) {
    assert.match(shown, /counts everyone eligible as taking part/);
    assert.doesNotMatch(shown, /reported take-up|benefits families report/);
  }
  assert.match(help.method, /“full take-up”/);
  // Savings can still cost a family benefits through the interest they earn.
  assert.match(help.method, /everyone passes limits on savings\. Interest can still count/);
  // A lower threshold can cut the housing help the Explorer counts.
  // Builds with full take-up calculated all SSI and left out Summer EBT.
  assert.match(help.method, /\(the school year for lunch\)\. Housing, energy and internet help start from their survey values\. Changing the poverty threshold can lower the housing help counted\./);
  assert.match(note, /as taking part\. Housing, energy and internet help start from their CPS ASEC values\./);
  // InfoTip would otherwise read "How Where benefit amounts come from works" aloud.
  assert.equal(help.label, help.title);
  assert.doesNotMatch(help.concept + help.method, /SPM_|[A-Z]VAL\b/);
  assert.match(line, /^Figures as of 26 December 2026 \(data version 2026-12-26-v1\)/);
  assert.match(line, /povcalc test-package, NBER TAXSIM 35 version test-build/);
  assert.match(line, /example\/taxsim commit 550e194, committed 6 December 2026/);
  assert.match(line, /policyengine-us test-release \(PyPI release on 4 September 2026\)/);
  assert.match(line, /two Maryland child-care-subsidy commits through a03e82e \(7 September 2026\)/);
});

test("missing builds and unfamiliar commits never inherit a version or date", async () => {
  const { tax, transfer, method, line } = await modelText(undefined);
  assert.match(tax[1], /not recorded, date not recorded/);
  for (const label of [tax[2], transfer[2]]) {
    assert.match(label, /PolicyEngine US not recorded \(date not recorded,/);
  }
  assert.match(method, /law year not recorded/);
  assert.match(line, /povcalc not recorded, NBER TAXSIM 35 version not recorded/);
  assert.match(line, /policyengine-us not recorded \(PyPI release date not recorded\)/);
  assert.doesNotMatch(method + line, /550e194|1e9dc85|1\.822\.5|2\.239\.12|a03e82e/);

  const reported = await modelText({
    taxsim_commit: "1e9dc85",
    policyengine_us_build: {
      version: "2.239.12",
      published_to_pypi_on: "2026-12-20",
      take_up: "reported",
    },
  });
  assert.equal(reported.tax[1], "NBER TAXSIM 35 (1e9dc85, 20 Dec 2026)");
  assert.equal(
    reported.transfer[2],
    "PolicyEngine US 2.239.12 (20 Dec 2026, 2024–2025, reported take-up)"
  );
  for (const shown of [reported.help.method, reported.note]) {
    assert.match(shown, /starts from the benefits families report and checks who is eligible/);
    assert.doesNotMatch(shown, /full take-up|everyone eligible/);
  }
  assert.match(reported.help.method, /“reported take-up”/);

  const changed = await modelText({
    taxsim_commit: "abc1234",
    policyengine_us_build: {
      version: "new-release",
      published_to_pypi_on: "2026-12-01",
      upstream_commit: "abc5678",
      extra_commits: { count: 1 },
    },
  });
  assert.match(changed.tax[1], /abc1234, date not recorded/);
  assert.match(changed.tax[2], /new-release\+ \(1 Dec 2026,/);
  assert.match(changed.line, /abc1234, date not recorded/);
  assert.match(changed.line, /abc5678 \(date not recorded\)/);

  const legacy = await modelText({ policyengine_us: "earlier-release" });
  assert.match(legacy.tax[2], /earlier-release \(date not recorded,/);
  assert.match(legacy.line, /policyengine-us earlier-release \(PyPI release date not recorded\)/);
});

test("every age group the Decompose tab offers has numbers in each view", async () => {
  const { page, until } = open("?tab=decompose");
  const [select] = find(
    await until(loaded, "the page"),
    (n) => n.props?.ariaLabel === "Age group",
  );
  const ages = select.props.options.map((o) => o.value);
  page.unmount();
  assert.equal(new Set(ages).size, 9);
  for (const view of ["shapley", "waterfall", "trend_19", "marginal"]) {
    for (const age of ages) {
      const shown = open(`?tab=decompose&decomp=${view}&decomp_age=${age}`);
      const { bars } = numbers(await shown.until(loaded, `${view} ${age}`));
      shown.page.unmount();
      const values = bars.flat().flatMap(Object.values);
      assert.ok(values.some(Number.isFinite), `${view} ${age}`);
      assert.ok(!values.some(Number.isNaN), `${view} ${age}`);
    }
  }
});

test("the footnote names a PolicyEngine overlay only when the measure uses it", async () => {
  const taxes = "include_federal_income_tax include_eitc include_refundable_ctc " +
    "include_other_refundable_credits include_state_income_tax include_payroll_tax";
  const off = taxes.split(" ").map((flag) => `${flag}=false`).join("&");
  for (const [link, overlay] of [
    ["?tax_model=policyengine", "tax"],
    [`?tax_model=policyengine&${off}`, null],
    ["?transfer_source=policyengine", "transfer"],
    ["?tax_model=policyengine&transfer_source=policyengine", "tax and transfer"],
  ]) {
    const { page, until } = open(link);
    const [, named] = /Active PolicyEngine US (.*?) overlay/.exec(
      text(await until(loaded, link)).replace(/\s+/g, " "),
    ) ?? [null, null];
    assert.equal(named, overlay, link);
    page.unmount();
  }
});

for (const [link, controls, written] of [
  ["?tab=decompose", [ageGroup("child")], "?tab=decompose&decomp_age=child"],
  [
    "?tab=decompose&decomp=trend_21",
    [ageGroup("other_race")],
    "?tab=decompose&decomp=trend_21&decomp_age=other_race",
  ],
  ["?tab=inflation", [click(/^Anchored SPM$/)], "?tab=inflation&inflation_measure=spm"],
  ["?tab=inflation", [click(/^2021 base$/)], "?tab=inflation&inflation_base=2021"],
  ["?tab=inflation", [click(/^All \d+$/)], "?tab=inflation&inflation_series=all"],
  [
    "?tab=inflation&year=2023",
    [click(/^Anchored SPM$/), click(/^2021 base$/), click(/^All \d+$/)],
    "?tab=inflation&inflation_measure=spm&inflation_base=2021&inflation_series=all&year=2023",
  ],
]) {
  test(`a link shows the numbers on the sender's screen (${written})`, async () => {
    const sender = open(link);
    const before = numbers(await sender.until(loaded, "the page"));
    for (const control of controls) control(sender.page.tree);
    await sender.until(() => window.location.search === written, written);
    const sent = numbers(sender.page.tree);
    assert.notDeepEqual(sent, before);
    sender.page.unmount();

    const { page, until } = open(written);
    const tree = await until(loaded, "the shared link");
    assert.deepEqual(numbers(tree), sent);
    assert.equal(window.location.search, written);
    page.unmount();
  });
}

// The page dropped Microcosm US, so its old links open on CPS ASEC.
test("a Microcosm link shows the CPS ASEC rate of the same link and says so", async () => {
  const visit = async (link) => {
    const { page, until, requests } = open(link);
    const tree = await until(
      (t) => find(t, (n) => n.props?.className === "hero-number").length,
      `the rate for ${link}`,
    );
    const [hero] = find(tree, (n) => n.props?.className === "hero-number");
    const notices = find(
      tree,
      (n) => n.props?.role === "status" && /Microcosm US link/.test(text(n)),
    );
    const seen = {
      rate: text(hero),
      notices: notices.map(text),
      search: window.location.search,
      requests: [...requests],
    };
    page.unmount();
    return seen;
  };
  for (const query of [
    "preset=opm&year=2024",
    "variant=spm_no_moop",
    "preset=spm",
    "preset=opm&anchor_year=2026",
  ]) {
    const cps = await visit(`?${query}`);
    const microcosm = await visit(`?dataset=microcosm&${query}`);
    assert.match(microcosm.rate, /^\d+\.\d\d%$/, query);
    assert.equal(microcosm.rate, cps.rate, query);
    assert.equal(cps.notices.length, 0, query);
    assert.equal(microcosm.notices.length, 1, query);
    // The Microcosm notice leads any other notice the link brings.
    assert.match(
      microcosm.notices[0],
      /^This page uses CPS ASEC only, so povcalc opened this Microcosm US link on CPS ASEC\./,
      query,
    );
    assert.equal(microcosm.search, cps.search, query);
    assert.ok(
      !microcosm.requests.some((path) => path.includes("microcosm")),
      query,
    );
  }
});

const ceLinkNotices = (tree) =>
  find(
    tree,
    (n) => n.props?.role === "status" && /link's.*CE threshold choice|CE threshold choices.*link's/.test(text(n)),
  );

test("while the CE option is off, a link's CE choices open with BLS's", async () => {
  const { page, requests, until } = open(
    "?ce_years=3&ce_band=40_60&include_snap=false&anchor_year=2026",
  );
  const tree = await until(loaded, "the page");
  // The page rewrites the link without the CE choices and keeps the rest.
  await until(
    () => window.location.search === "?include_snap=false",
    "the rewritten link",
  );
  assert.ok(!requests.some((path) => path.endsWith("ce_choice_ratios.json")));
  // One notice names the ignored base year and the ignored CE choices.
  const [notice] = ceLinkNotices(tree);
  assert.match(text(notice), NOTICE);
  assert.match(
    text(notice),
    /does not offer CE threshold choices yet, so it ignored this link's CE threshold choices \(ce_years=3, ce_band=40_60\)/,
  );
  page.unmount();
});

test("with the CE option live, a link's unoffered CE value says so", async () => {
  const { page, until } = open("?ce_band=99&include_snap=false", () => null, live);
  const tree = await until(loaded, "the page");
  await until(
    () => window.location.search === "?include_snap=false",
    "the rewritten link",
  );
  const [notice] = ceLinkNotices(tree);
  assert.match(
    text(notice),
    /does not offer this link's CE threshold choice \(ce_band=99\) for this measure, so it used BLS's choice there\./,
  );
  page.unmount();
});

for (const [link, dropped] of [
  ["?ce_years=3.0&include_snap=false", "ce_years=3.0"],
  ["?ce_lag=&include_snap=false", "ce_lag="],
]) {
  test(`with the CE option live, ${link} is not a CE choice`, async () => {
    const { page, until } = open(link, () => null, live);
    const tree = await until(loaded, "the page");
    await until(
      () => window.location.search === "?include_snap=false",
      "the rewritten link",
    );
    // The rewritten link drops the value, so the spec kept BLS's choice.
    const [notice] = ceLinkNotices(tree);
    assert.ok(notice, link);
    assert.ok(text(notice).includes(`(${dropped})`), text(notice));
    page.unmount();
  });
}

for (const [name, harness] of [["off", standard], ["live", live]]) {
  test(`with the CE option ${name}, a link of only CE junk still says so`, async () => {
    const { page, until } = open("?ce_years=abc", () => null, harness);
    const tree = await until(loaded, "the page");
    const [notice] = ceLinkNotices(tree);
    assert.ok(notice, "the CE link notice");
    assert.ok(text(notice).includes("(ce_years=abc)"), text(notice));
    page.unmount();
  });
}

test("with the CE option live, a malformed ratio file counts as not loaded", async () => {
  const saved = DATA["ce_choice_ratios.json"];
  DATA["ce_choice_ratios.json"] = JSON.stringify({ ratios: {} });
  try {
    const { page, until } = open("?ce_years=3", () => null, live);
    const tree = await until(loaded, "the page");
    const [notice] = ceLinkNotices(tree);
    assert.match(text(notice), /ratios did not load/);
    page.unmount();
  } finally {
    DATA["ce_choice_ratios.json"] = saved;
  }
});

test("with the CE option live, a link's CE choice scales the rate", async () => {
  const { page, until } = open("?ce_years=3", () => fixture.bundle, live);
  const reference = JSON.parse(DATA["reference.json"]);
  const spm = defaultSpecForPreset("spm", reference);
  const withRatios = { ...reference, ce_choice_ratios: CE_RATIOS };
  const rate = evaluateBundle(
    fixture.bundle,
    withRatios,
    { ...spm, ce_years: 3 },
  ).all_pct;
  const bls = evaluateBundle(fixture.bundle, reference, spm).all_pct;
  assert.notEqual(rate, bls);
  const tree = await until(
    (t) =>
      find(t, (n) => n.props?.className === "hero-number").some(
        (n) => text(n) === `${rate.toFixed(2)}%`,
      ),
    "the CE-scaled rate",
  );
  assert.equal(window.location.search, "?ce_years=3");
  assert.equal(ceLinkNotices(tree).length, 0);
  page.unmount();
});

test("with the CE option live, a failed ratio fetch leaves the page up", async () => {
  const saved = DATA["ce_choice_ratios.json"];
  delete DATA["ce_choice_ratios.json"];
  try {
    const { page, until } = open("?ce_years=3", () => null, live);
    const tree = await until(loaded, "the page");
    const [notice] = ceLinkNotices(tree);
    assert.match(text(notice), /ratios did not load, so the Explorer ignored this link's CE threshold choices \(ce_years=3\)/);
    // No CE controls without the ratios.
    assert.equal(find(tree, (n) => typeof n.type === "function" && n.type.name === "CeChoiceControls").length, 0);
    page.unmount();
  } finally {
    DATA["ce_choice_ratios.json"] = saved;
  }
});

test("with the CE option live, a link's CE choices load the ratios and apply", async () => {
  const { page, requests, until } = open(
    "?ce_lag=0",
    () => fixture.bundle,
    live,
  );
  await until(loaded, "the page");
  assert.ok(requests.some((path) => path.endsWith("ce_choice_ratios.json")));
  assert.equal(window.location.search, "?ce_lag=0");
  assert.equal(ceLinkNotices(page.tree).length, 0);
  // CE files end in 2025Q1, so no lag has no 2025 threshold: the hero says
  // why instead of showing BLS's rate.
  const hero = await until(
    (t) => find(t, (n) => n.props?.role === "status" && /CE choices/.test(text(n))).length,
    "the CE notice",
  );
  const [notice] = find(hero, (n) => n.props?.role === "status" && /CE choices/.test(text(n)));
  assert.match(text(notice), /no 2025 threshold: .*outside the cached CE files/);
  page.unmount();
});

const retiredWarnings = /povcalc#60|Local rent adjustments for|Housing subsidies for \d{4}|recovered index differs by tenure/;
const anchoredDisclosure = "A base year changes only the threshold. Housing subsidies stay as they are without one.";

test("live and cached results explain rents and subsidies in help without warnings", async () => {
  for (const [query, bundle] of [
    ["?year=2019&variant=spm_consistent_2026", () => null],
    ["?year=2019&ce_reference_share=0.78", unitsFor],
  ]) {
    const { page, until } = open(query, bundle);
    const tree = await until(
      (t) => find(t, (n) => n.props?.className === "hero-number").length,
      query,
    );
    assert.doesNotMatch(text(tree), retiredWarnings);
    const [summary] = find(tree, (n) => n.type?.name === "WizardSummary");
    assert.doesNotMatch(text(summary.type(summary.props)), retiredWarnings);
    click(/^Export Python \/ Stata code/)(tree);
    const drawer = (t) => find(t, (n) => n.props?.className === "drawer")[0];
    const expanded = await until((t) => find(drawer(t), (n) => n.type === "pre").length, "code");
    assert.doesNotMatch(text(drawer(expanded)), retiredWarnings);
    click(/^All controls$/)(expanded);
    const all = await until((t) => find(t, (n) => n.props?.ariaLabel === "Geography").length, "all controls");
    const tip = (title) => find(all, (n) => n.props?.title === title)[0].props.method;
    assert.match(tip("Geographic cost-of-living adjustment"), /housing shares Census used/);
    assert.match(tip("Housing subsidies"), /estimates the tenant's payment/);
    assert.ok(tip("Housing subsidies").includes(anchoredDisclosure));
    page.unmount();
  }
});

test("with the CE option live, a named link's CE choices keep its base year", async () => {
  // CE choices make the SPM preset a custom measure, so the page keeps the
  // link's 2019 base year and refuses the choices there instead of showing
  // an unanchored rate.
  const { page, until } = open(
    "?preset=spm&anchor_year=2019&ce_years=3",
    () => fixture.bundle,
    live,
  );
  await until(loaded, "the page");
  await until(() => {
    const params = new URLSearchParams(window.location.search);
    return (
      !params.has("preset") &&
      params.get("anchor_year") === "2019" &&
      params.get("ce_years") === "3"
    );
  }, "the rewritten link");
  const reference = JSON.parse(DATA["reference.json"]);
  const refusal = evaluateBundle(
    fixture.bundle,
    { ...reference, ce_choice_ratios: CE_RATIOS },
    { ...defaultSpecForPreset("spm", reference), ce_years: 3, anchor_year: 2019 },
  ).ce_choices_notice;
  assert.match(refusal, /\b2019\b/);
  const refusals = (t) =>
    find(t, (n) => n.props?.role === "status" && text(n).includes(refusal));
  await until((t) => refusals(t).length > 0, "the 2019 refusal");
  assert.equal(ceLinkNotices(page.tree).length, 0);
  page.unmount();
});

test("with the CE option live, a 2019 base's refusal shows in the summary and the exports", async () => {
  const reference = JSON.parse(DATA["reference.json"]);
  const { notice } = ceChoiceRatios(
    { ...reference, ce_choice_ratios: CE_RATIOS },
    2019,
    { ...defaultSpecForPreset("spm", reference), ce_years: 3 },
  );
  assert.ok(notice);
  const { page, until } = open(
    "?anchor_year=2019&ce_years=3",
    () => fixture.bundle,
    live,
  );
  let tree = await until(loaded, "the page");
  // The guided summary keeps the choices and says why they do not apply.
  const [summary] = find(
    tree,
    (n) => typeof n.type === "function" && n.type.name === "WizardSummary",
  );
  assert.equal(summary.props.baseYear, 2019);
  const shown = summary.type(summary.props);
  assert.equal(
    find(shown, (n) => n.type === "span" && text(n) === "CE choices").length,
    1,
  );
  const notes = (props) =>
    find(summary.type(props), (n) => n.props?.className === "wiz-note").map(text);
  assert.deepEqual(notes(summary.props), [notice]);
  // A base year the ratios cover, or BLS's choices, need no notice.
  assert.deepEqual(notes({ ...summary.props, baseYear: 2025 }), []);
  assert.deepEqual(
    notes({ ...summary.props, spec: { ...summary.props.spec, ce_years: 5 } }),
    [],
  );
  // The drawer shows the same notice in place of code for each export.
  const drawer = (t) => find(t, (n) => n.props?.className === "drawer")[0];
  const active = (t, label) =>
    buttons(drawer(t), new RegExp(`^${label}$`)).some(
      (b) => b.props.className === "active",
    );
  const refused = (t) =>
    find(drawer(t), (n) => n.type === "pre").length === 0 &&
    find(drawer(t), (n) => n.props?.className === "wiz-note")
      .map(text)
      .join("") === notice &&
    buttons(drawer(t), /^Copy$/)[0]?.props.disabled === true;
  buttons(tree, /^Export Python \/ Stata code/)[0].props.onClick();
  tree = await until(
    (t) => active(t, "Python") && refused(t),
    "the Python refusal",
  );
  buttons(drawer(tree), /^Stata$/)[0].props.onClick();
  tree = await until(
    (t) => active(t, "Stata") && refused(t),
    "the native Stata refusal",
  );
  buttons(drawer(tree), /^Python bridge$/)[0].props.onClick();
  await until(
    (t) => active(t, "Python bridge") && refused(t),
    "the bridge refusal",
  );
  page.unmount();
});

const wizardIn = (t) =>
  find(t, (n) => typeof n.type === "function" && n.type.name === "Wizard")[0];
const canvasRetry = (t) => {
  const [canvas] = find(t, (n) => n.props?.className === "results-canvas");
  return buttons(canvas, /^Retry$/);
};
const FAILED_NOTE = /bundle for 2025 did not download/;

const HOUSEHOLD_CARD = "Whole household";
// The Wizard's own function, called with the props the page gives it, so a
// test can press its cards and buttons. Its state starts afresh each time.
const wizardTree = (t) => {
  const wizard = wizardIn(t);
  return standard.mount(() => wizard.type(wizard.props)).tree;
};
const card = (t, title) =>
  find(wizardTree(t), (n) => n.props?.title === title)[0];
const householdCard = (t) => card(t, HOUSEHOLD_CARD);
function unitsFor(year) {
  const bundle = { ...fixture.bundle, reference_year: year };
  if (year >= 2019 && year <= 2024) {
    const u = bundle.cohabiting;
    bundle.cohabiting = {
      ...u, c_thresh: u.ce_thresh, c_house: u.house, c_other: u.house.map(() => 0),
    };
  }
  return bundle;
}
const unitRequests = (requests) => requests.filter((p) => p.includes("units_"));
const settle = () => new Promise((resolve) => setTimeout(resolve, 20));
const heroRate = (t) =>
  find(t, (n) => n.props?.className === "hero-number").map(text)[0];

test("the guided steps download no survey records until a custom choice", async () => {
  const { page, requests, until } = open("", unitsFor);
  let tree = await until(wizardIn, "the wizard");
  let offered = false;
  // Press Next on every step, up to the summary that follows the last one.
  for (let step = 0; wizardIn(tree); step += 1) {
    assert.ok(step < 20, "the guided steps end");
    assert.equal(wizardIn(tree).props.step, step);
    const household = householdCard(tree);
    if (household) {
      offered = true;
      assert.equal(household.props.disabledNote, undefined);
    }
    const [next] = buttons(wizardTree(tree), /^(Next|Review summary)/);
    assert.ok(next, `step ${step} has a way on`);
    next.props.onClick();
    tree = await until(
      (t) => wizardIn(t)?.props.step !== step,
      `the step after ${step}`,
    );
    await settle();
    assert.deepEqual(unitRequests(requests), []);
  }
  assert.ok(offered, "a step offers the household card");
  page.unmount();
});

// The guided controls that show a choice already made: cards and chips where
// one option holds at a time, and menus. A chip or card that switches one
// setting on and off is left out, since pressing it is a change.
function chosen(t) {
  const { step, spec } = wizardIn(t).props;
  const view = wizardTree(t);
  const named = (name) => find(view, (n) => n.type?.name === name);
  const cards = step <= 1 ? named("OptionCard") : [];
  const chips = named("ToggleChip").filter((n) =>
    n.props.key == null
      ? /nchored/.test(text(n))
      : typeof spec[n.props.key] !== "boolean",
  );
  return [
    ...[...cards, ...chips]
      .filter((n) => n.props.selected)
      .map((n) => [n.props.title ?? text(n), n.props.onClick]),
    ...menus(view),
  ];
}
const menus = (tree) =>
  find(tree, (n) => n.type?.name === "PeSelect")
    .filter((n) => ![undefined, null, ""].includes(n.props.value))
    .map((n) => [
      n.props.ariaLabel,
      () => n.props.onValueChange(String(n.props.value)),
    ]);
const PRESET_NAMES = ["opm", "spm", "fpl", "hipm", ...Object.keys(VARIANT_PRESETS)];

test("choosing what a preset already uses keeps the preset and downloads nothing", async () => {
  const { page, requests, until } = open("", unitsFor);
  await until(wizardIn, "the wizard");
  const named = (t) => {
    const { activePreset, variantSelect } = wizardIn(t).props;
    return variantSelect || activePreset;
  };
  const pressed = new Set();
  for (const name of PRESET_NAMES) {
    const { selectTopPreset, selectVariantPreset } = wizardIn(page.tree).props;
    (VARIANT_PRESETS[name] ? selectVariantPreset : selectTopPreset)(name);
    const { spec, updateToggle } = wizardIn(
      await until((t) => named(t) === name, name),
    ).props;
    const unchanged = async (label) => {
      await Promise.resolve();
      assert.equal(named(page.tree), name, `${name}: ${label}`);
      assert.deepEqual(wizardIn(page.tree).props.spec, spec, `${name}: ${label}`);
    };
    for (const [key, value] of Object.entries(spec)) {
      updateToggle(key, value);
      await unchanged(key);
    }
    for (let step = 0; step < 5; step += 1) {
      wizardIn(page.tree).props.setStep(step);
      await until((t) => wizardIn(t).props.step === step, `step ${step}`);
      for (const [label, press] of chosen(page.tree)) {
        press();
        pressed.add(label);
        await unchanged(label);
      }
    }
  }
  for (const label of [
    "Extended sharing unit (SPM)",
    "Legal family only (OPM)",
    "Census Tax Model",
    "Unanchored (annual)",
    "Share of median spending",
  ]) {
    assert.ok(pressed.has(label), `${label} among ${[...pressed].join("; ")}`);
  }
  await settle();
  assert.deepEqual(unitRequests(requests), []);
  page.unmount();
});

test("setting a menu under All controls to its own value downloads nothing", async () => {
  const { page, requests, until } = open("", unitsFor);
  click(/^All controls$/)(await until(loaded, "the page"));
  const presets = (t) =>
    find(t, (n) => n.props?.ariaLabel === "More presets")[0];
  await until(presets, "All controls");
  const TOP = { opm: /^OPM$/, spm: /^SPM$/, fpl: /^HHS FPL$/, hipm: /^HIPM$/ };
  const active = (t, name) =>
    TOP[name]
      ? buttons(t, TOP[name])[0].props.className === "active"
      : presets(t).props.value === name;
  for (const name of PRESET_NAMES) {
    if (TOP[name]) click(TOP[name])(page.tree);
    else presets(page.tree).props.onValueChange(name);
    await until((t) => active(t, name), name);
    for (const [label, press] of menus(page.tree)) {
      press();
      await Promise.resolve();
      assert.ok(active(page.tree, name), `${name}: ${label}`);
    }
  }
  await settle();
  assert.deepEqual(unitRequests(requests), []);
  page.unmount();
});

test("a menu with nothing chosen shows no earlier choice", async () => {
  const names = ["Select", "SelectContent", "SelectItem", "SelectTrigger", "SelectValue"];
  const result = await build({
    entryPoints: [
      fileURLToPath(new URL("./components/PeSelect.jsx", import.meta.url)),
    ],
    bundle: true,
    format: "esm",
    platform: "node",
    jsx: "transform",
    write: false,
    logLevel: "silent",
    plugins: [{
      name: "stubs",
      setup(b) {
        b.onResolve({ filter: /^(react$|@policyengine\/)/ }, (a) => ({
          path: a.path, namespace: "stub",
        }));
        b.onLoad({ filter: /.*/, namespace: "stub" }, (a) => ({
          loader: "js",
          contents: a.path === "react"
            ? "export default { createElement: (type, props) => ({ type, props }) };"
            : names.map((n) => `export const ${n} = "${n}";`).join("\n"),
        }));
      },
    }],
  });
  const code = Buffer.from(result.outputFiles[0].text).toString("base64");
  const { PeSelect } = await import(`data:text/javascript;base64,${code}`);
  // React treats an undefined value as "keep your own", so the menu went on
  // naming a preset the page had left.
  for (const [value, shown] of [["", ""], [null, ""], [undefined, ""], ["opm", "opm"], [2019, "2019"]]) {
    assert.equal(PeSelect({ value, options: [] }).props.value, shown);
  }
});

test("a preset shows its published rates before and after records load", async () => {
  const { page, requests, until } = open("?preset=hipm&breakdown=health", unitsFor);
  const shown = (t) => ({
    hero: heroRate(t),
    stats: find(t, (n) => n.props?.className === "stat-line").map(text),
    trend: trendIn(t).series,
  });
  let tree = await until(heroRate, "the HIPM rate");
  const before = shown(tree);
  assert.deepEqual(unitRequests(requests), []);
  click(/^All controls$/)(tree);
  const geography = (t) =>
    find(t, (n) => n.props?.ariaLabel === "Geography")[0];
  tree = await until(geography, "all controls");
  geography(tree).props.onValueChange("none");
  await until(
    (t) => unitRequests(requests).length === 8 && !downloading(t) &&
      rated(t, 2018) && heroRate(t) !== before.hero,
    "a custom measure's rates",
  );
  await settle();
  click(/^HIPM$/)(page.tree);
  tree = await until((t) => heroRate(t) === before.hero, "the HIPM rate again");
  assert.deepEqual(shown(tree), before);
  page.unmount();
});

test("choosing the household loads the selected year first", async () => {
  // At twice the threshold, pooling the fixture's households moves its rate.
  const { page, requests, until } = open("?variant=spm_200pct", unitsFor);
  const pickYear = (t) =>
    find(t, (n) => n.props?.ariaLabel === "Reference year")[0];
  let tree = await until(loaded, "the page");
  const [summary] = find(tree, (n) => n.type?.name === "WizardSummary");
  summary.props.onEditStep(1);
  pickYear(tree).props.onValueChange("2022");
  tree = await until(
    (t) =>
      wizardIn(t) && pickYear(t).props.value === "2022" && householdCard(t),
    "the sharing-unit step for 2022",
  );
  assert.deepEqual(unitRequests(requests), []);
  householdCard(tree).props.onClick();
  tree = await until(
    (t) => wizardIn(t).props.spec.pool_household && heroRate(t),
    "the household rate",
  );
  assert.match(unitRequests(requests)[0], /units_2022\.json\.gz$/);
  const reference = JSON.parse(DATA["reference.json"]);
  const { spec } = wizardIn(tree).props;
  const rate = (pooled) =>
    evaluateBundle(unitsFor(2022), reference, { ...spec, pool_household: pooled })
      .all_pct.toFixed(2);
  assert.notEqual(rate(true), rate(false));
  assert.equal(heroRate(tree), `${rate(true)}%`);
  page.unmount();
});

// Guided: a custom choice starts the downloads, and then the SPM preset takes
// its rate from the summary. The 2025 bundle fails until its third request.
async function failedGuidedDownload() {
  const session = open("", (year, attempt) =>
    year === 2025 && attempt >= 3 ? fixture.bundle : null,
  );
  const { requests, until } = session;
  let wizard = wizardIn(await until(wizardIn, "the wizard"));
  wizard.props.setStep(1);
  wizard.props.updateToggle("deduct_medical_oop", false);
  session.tries = () =>
    requests.filter((p) => p.endsWith("units_2025.json.gz")).length;
  session.failedAfter = (n) => (t) =>
    session.tries() === n &&
    !downloading(t) &&
    FAILED_NOTE.test(wizardIn(t)?.props.householdNote ?? "");
  wizard = wizardIn(await until(session.failedAfter(1), "the failed bundle"));
  wizard.props.selectTopPreset("spm");
  session.tree = await until(
    (t) =>
      session.failedAfter(1)(t) && wizardIn(t).props.activePreset === "spm",
    "the SPM preset",
  );
  return session;
}

// Retry loads the bundle: the household card comes back, no Retry is left,
// and the preset keeps its published rate.
async function assertRecovered(session) {
  const tree = await session.until(
    (t) =>
      !downloading(t) && wizardIn(t)?.props.householdNote === undefined,
    "the loaded 2025 bundle",
  );
  assert.equal(session.tries(), 3);
  assert.equal(wizardIn(tree).props.onRetryHousehold, undefined);
  assert.equal(canvasRetry(tree).length, 0);
  const { presets } = JSON.parse(DATA["summary.json"]);
  assert.equal(heroRate(tree), `${presets["2025"].spm.all_pct.toFixed(2)}%`);
  session.page.unmount();
}

test("the wizard offers Retry beside a household card a failed download disabled", async () => {
  const session = await failedGuidedDownload();
  for (const attempt of [2, 3]) {
    const { onRetryHousehold } = wizardIn(session.tree).props;
    assert.equal(typeof onRetryHousehold, "function");
    onRetryHousehold();
    if (attempt === 2) {
      session.tree = await session.until(
        session.failedAfter(2),
        "the second failure",
      );
    }
  }
  await assertRecovered(session);
});

test("the results canvas offers Retry while the preset's rate comes from the summary", async () => {
  const session = await failedGuidedDownload();
  // The hero still shows the SPM rate from the summary.
  const [hero] = find(session.tree, (n) => n.props?.className === "hero-number");
  assert.match(text(hero), /^\d+\.\d\d%$/);
  for (const attempt of [2, 3]) {
    const [retry] = canvasRetry(session.tree);
    assert.ok(retry, "the results canvas offers Retry");
    retry.props.onClick();
    if (attempt === 2) {
      session.tree = await session.until(
        session.failedAfter(2),
        "the second failure",
      );
    }
  }
  await assertRecovered(session);
});

// The All controls checkbox for related subfamilies, found by its label.
const subfamilyBox = (t) => {
  const [row] = find(
    t,
    (n) => n.type === "label" && /Pool related subfamilies/.test(text(n)),
  );
  return row ? { row, input: find(row, (n) => n.type === "input")[0] } : null;
};

test("on Microcosm, All controls keeps related subfamilies pooled", async () => {
  const { page, until } = open("");
  let tree = await until(wizardIn, "the wizard");
  const mode = (label) => buttons(page.tree, label)[0].props.onClick();

  // On CPS the box is live: split the related subfamilies.
  mode(/^All controls$/);
  tree = await until(subfamilyBox, "All controls");
  let { input } = subfamilyBox(tree);
  assert.equal(input.props.disabled, false);
  assert.equal(input.props.checked, true);
  input.props.onChange({ target: { checked: false } });
  tree = await until(
    (t) => subfamilyBox(t)?.input.props.checked === false,
    "the split",
  );

  // Switching to Microcosm pools them again, and the box stays disabled,
  // since Python refuses a Microcosm split (#25).
  mode(/^Guided$/);
  tree = await until(wizardIn, "the wizard");
  wizardIn(tree).props.onSwitchDataset("microcosm");
  await until((t) => wizardIn(t)?.props.dataset === "microcosm", "Microcosm");
  mode(/^All controls$/);
  tree = await until(subfamilyBox, "All controls on Microcosm");
  const box = subfamilyBox(tree);
  assert.equal(box.input.props.disabled, true);
  assert.equal(box.input.props.checked, true);
  assert.match(box.row.props.title, /does not separately track/);
  page.unmount();
});

const checkRow = (label) => (t) => {
  const [row] = find(
    t,
    (n) => n.type === "label" && label.test(text(n)),
  );
  return row ? { row, input: find(row, (n) => n.type === "input")[0] } : null;
};

test("a deduction after splitting subfamilies stores the whole SPM unit", async () => {
  const { page, until } = open("");
  let tree = await until(wizardIn, "the wizard");
  const mode = (label) => buttons(page.tree, label)[0].props.onClick();

  // Splitting related subfamilies in All controls also turns sharing off.
  mode(/^All controls$/);
  tree = await until(subfamilyBox, "All controls");
  subfamilyBox(tree).input.props.onChange({ target: { checked: false } });
  tree = await until(
    (t) => subfamilyBox(t)?.input.props.checked === false,
    "the split",
  );

  // A work and childcare deduction needs full SPM units, so the page pools
  // them again, related subfamilies included, and its exports still run.
  const workBox = checkRow(/Work & childcare/);
  workBox(tree).input.props.onChange({ target: { checked: true } });
  tree = await until(
    (t) => workBox(t)?.input.props.checked === true,
    "the deduction",
  );
  assert.equal(subfamilyBox(tree).input.props.checked, true);
  mode(/^Guided$/);
  tree = await until(wizardIn, "the wizard");
  const { spec, year } = wizardIn(tree).props;
  for (const [field, value] of Object.entries(SPM_POOLING)) {
    assert.equal(spec[field], value, field);
  }
  assert.equal(spec.deduct_work_and_childcare, true);
  assert.equal(exportRefusalNotice(spec, year, JSON.parse(DATA["reference.json"])), null);
  page.unmount();
});

test("All controls offers the NAS shares and keeps the CE basket fixed", async () => {
  const { page, until } = open("");
  await until(wizardIn, "the wizard");
  buttons(page.tree, /^All controls$/)[0].props.onClick();
  const tree = await until(subfamilyBox, "All controls");
  const [share] = find(tree, (n) => n.props?.ariaLabel === "Share of median spending");
  assert.equal(share.props.value, "census");
  assert.deepEqual(share.props.options.slice(1).map((o) => Number(o.value)), [
    0.78, 0.79, 0.80, 0.81, 0.82, 0.83,
  ]);
  assert.doesNotMatch(text(tree), /CE (clothing|telephone|internet|in-kind benefits)/i);
  page.unmount();
});

test("the inflation chart identifies the FCSUti approximation", async () => {
  const { page, until } = open("?tab=inflation");
  const tree = await until(
    (t) => find(t, (n) => n.props?.title === "FCSUti approximation").length,
    "the FCSUti note",
  );
  const [tip] = find(tree, (n) => n.props?.title === "FCSUti approximation");
  for (const term of ["primary", "hand-set", "no published source", "fixed every year", "largest", "omits internet"]) {
    assert.ok(tip.props.method.includes(term), term);
  }
  const [chart] = find(tree, (n) => n.props?.highlightKey === "cpi_u");
  const composite = chart.props.items.find((item) => item.key === "fcsuti_cpi");
  assert.equal(composite.label, "FCSUti approximation (fixed weights)");
  page.unmount();
});

test("retained basket links display the named estimates and explain the base year", async () => {
  const summary = JSON.parse(DATA["summary.json"]);
  const summaryIn = (tree) => find(tree, (n) => n.type?.name === "WizardSummary")[0];
  for (const variant of ["spm_ce_cash_only", "spm_ce_no_internet"]) {
    for (const year of [2018, 2024, 2025]) {
      const { page, until } = open(`?variant=${variant}&custom=true${year === 2025 ? "" : "&year=" + year}`);
      const tree = await until(summaryIn, "the selected variant");
      assert.equal(summaryIn(tree).props.variantSelect, variant);
      const [hero] = find(tree, (n) => n.props?.className === "hero-number");
      assert.equal(text(hero), summary.presets[year][variant].all_pct.toFixed(2) + "%");
      assert.match(text(tree), year === 2018 ? /takes nothing out of it/ : /original ranking/);
      if (variant === "spm_ce_cash_only") {
        assert.match(text(tree), /purchases made with SNAP/);
        assert.equal(summaryIn(tree).props.variantPresets[variant].label,
          "SPM without imputed in-kind benefits in the CE threshold (fixed band)");
      }
      page.unmount();
    }
    const { page, until } = open(`?variant=${variant}&custom=true&anchor_year=2018`);
    const anchored = await until(summaryIn, "the anchored variant");
    assert.match(text(anchored), /takes nothing out of it/);
    page.unmount();
  }
});

test("Harmonized SPM history and CSV keep the basket without notice rows", async (t) => {
  const { page, until } = open("?year=2025&variant=spm_consistent_2026");
  t.after(() => page.unmount());
  const tree = await until(loaded, "the page");
  assert.doesNotMatch(text(tree), retiredWarnings);
  click(/^View data table/)(tree);
  const dataTable = (node) => find(node, (n) => n.type === "table" && text(n).startsWith("Series"))[0];
  const opened = await until(dataTable, "expanded history table");
  assert.equal(dataTable(opened).props["aria-describedby"], undefined);

  let csv;
  t.mock.method(URL, "createObjectURL", (blob) => {
    csv = blob.text();
    return "blob:test";
  });
  globalThis.document = { createElement: () => ({ click() {} }) };
  t.after(() => { delete globalThis.document; });
  click(/^Download CSV/)(opened);
  const basket = (await csv).match(/^CE basket,.*$/m)[0];
  assert.equal(basket.match(/82%, Census's corrected thresholds/g).length, 6);
  assert.equal(basket.match(/As published by Census, earlier method/g).length, 1);
  assert.equal(basket.match(/82%, as published by Census/g).length, 1);
  assert.doesNotMatch(await csv, /notice,|povcalc#60/);
});

test("the mobile rate omits the approximation cue", async (t) => {
  globalThis.IntersectionObserver = class {
    constructor(callback) { this.callback = callback; }
    observe() { this.callback([{ isIntersecting: false }]); }
    disconnect() {}
  };
  t.after(() => { delete globalThis.IntersectionObserver; });
  for (const query of [
    "?year=2019&variant=spm_consistent_2026",
    "?year=2025&variant=spm_anchored_2019_cpi_u",
  ]) {
    const { page, until } = open(query);
    const sticky = (node) => find(node, (n) => n.props?.className === "pov-mobile-sticky")[0];
    const tree = await until(sticky, "sticky rate");
    assert.doesNotMatch(text(sticky(tree)), /Approximate/);
    page.unmount();
  }
});

test("all four anchored SPM presets explain Census caps in the result's help", async () => {
  for (const variant of [
    "spm_anchored_2019_cpi_u", "spm_anchored_2019_pce",
    "spm_anchored_cpi_u", "spm_anchored_pce",
  ]) {
    const { page, until } = open(`?variant=${variant}`);
    const tree = await until(loaded, variant);
    const [hero] = find(tree, (n) => n.props?.className === "hero-row");
    const [tip] = find(hero, (n) => n.props?.title?.startsWith("Anchored SPM"));
    assert.ok(tip.props.method.includes(anchoredDisclosure));
    assert.doesNotMatch(text(tree), retiredWarnings);
    page.unmount();
  }
});

test("Inflation discloses Census caps once on every SPM sweep", async () => {
  for (const measure of ["spm", "opm"]) {
    for (const base of [2019, 2021]) {
      for (let year = base + 1; year <= 2025; year++) {
        const { page, until } = open(
          `?tab=inflation&inflation_measure=${measure}&inflation_base=${base}&year=${year}`,
        );
        const tree = await until(loaded, "inflation sweep");
        assert.ok(text(tree).includes(`${year} ${measure === "spm" ? "Anchored SPM" : "OPM"} Uprated from ${base}`));
        assert.equal(text(tree).split(anchoredDisclosure).length - 1, measure === "spm" ? 1 : 0);
        assert.doesNotMatch(text(tree), retiredWarnings);
        page.unmount();
      }
    }
  }
});

const HISTORY = JSON.parse(DATA["summary.json"]).historical_series;
const trendIn = (tree) => find(tree, (n) => n.type?.name === "TrendChart")[0]?.props;
const notesIn = (tree) => find(tree, (n) => n.type?.name === "TrendNotes")[0]?.props;
const firstYear = ({ years, series }) =>
  years[series.at(-1).values.findIndex((v) => v != null)];

async function trendOf(query, bundle, files) {
  const { page, until } = open(query, bundle, standard, files);
  const tree = await until(trendIn, query);
  const seen = { trend: trendIn(tree), notes: notesIn(tree), text: text(tree) };
  page.unmount();
  return seen;
}

test("the four standard measures reach back to 2009 with the summary's rates", async () => {
  const summary = JSON.parse(DATA["summary.json"]);
  const years = [...HISTORY.reference_years, ...Object.keys(summary.presets).map(Number)];
  for (const [query, key] of [
    ["?preset=opm&year=2025", "opm"],
    ["", "spm"],
    ["?variant=spm_taxsim", "spm_taxsim"],
    ["?variant=spm_anchored_2019_cpi_u", "spm_anchored_2019_cpi_u"],
  ]) {
    const [section, name] = HISTORY.measures[key].continues;
    for (const [breakdown, fields] of [
      ["overall", ["all_pct"]],
      ["age", ["child_pct", "working_age_pct", "older_adult_pct"]],
    ]) {
      const { trend, notes, text: shown } = await trendOf(
        `${query || "?"}${query ? "&" : ""}breakdown=${breakdown}`,
      );
      assert.deepEqual(trend.years, years, key);
      assert.match(shown, /2009–2025 poverty rate/);
      const lines = trend.series.slice(-fields.length);
      fields.forEach((field, i) => {
        assert.deepEqual(
          lines[i].values,
          years.map((y) => (HISTORY.series[y]?.[key] ?? summary[section][y][name])[field]),
          `${key} ${field}`,
        );
        assert.deepEqual(
          lines[i].breaks.map((b) => [b.from, b.to]),
          HISTORY.comparability.breaks
            .filter((b) => b.line_break && b.measures.includes(key))
            .map((b) => [b.from_year, b.to_year]),
        );
      });
      assert.equal(notes.startNote, null);
      assert.equal(notes.measureNote?.note, HISTORY.measures[key].note);
    }
  }
});

test("any other measure starts in 2018 beside official lines from 2009, and says why", async () => {
  const start = HISTORY.comparability.custom_measures.first_year;
  for (const [query, breaks] of [
    ["?variant=spm_consistent_2026", 2],
    ["?variant=spm_no_moop", 1],
    ["?preset=fpl", 0],
    ["?variant=opm_plus", 1],
  ]) {
    const { trend, notes } = await trendOf(query);
    assert.equal(trend.years[0], HISTORY.reference_years[0], query);
    assert.equal(firstYear(trend), start, query);
    assert.equal(trend.series.at(-1).breaks.length, breaks, query);
    assert.ok(trend.series.slice(0, 2).every((s) => s.values[0] != null));
    assert.equal(
      notes.startNote,
      `Your line starts in ${start}, because the Explorer has survey records only from ${start} on.`,
    );
    const byAge = await trendOf(`${query}&breakdown=age`);
    assert.equal(byAge.trend.years[0], start, query);
    assert.match(byAge.text, new RegExp(`${start}–2025 poverty rate`));
  }
  const pe = await trendOf("?variant=spm_pe_tax");
  assert.equal(pe.notes.startNote,
    `Your line starts in ${firstYear(pe.trend)}, the first year with PolicyEngine taxes.`);
  const race = await trendOf("?breakdown=race");
  assert.equal(race.trend.years[0], start);
  assert.match(race.notes.startNote, /^This breakdown starts in 2018/);
  assert.deepEqual(race.trend.breakMarks.map((b) => [b.from, b.to]), [[2019, 2020]]);
});

test("a measure the page computes itself starts in 2018 with the official lines intact", async () => {
  const { page, until } = open(
    "?deduct_medical_oop=false",
    (year) => ({ ...fixture.bundle, reference_year: year }),
  );
  const tree = await until(
    (t) => trendIn(t)?.series.at(-1).values.filter((v) => v != null).length === 8,
    "all eight live years",
  );
  assert.equal(firstYear(trendIn(tree)), 2018);
  assert.match(notesIn(tree).startNote, /^Your line starts in 2018/);
  page.unmount();
});

// The fixture's units with Census's taxes standing in for PolicyEngine's in
// the years its tax overlay covers.
function peBundle(year) {
  const bundle = structuredClone(fixture.bundle);
  bundle.reference_year = year;
  for (const units of [bundle.cohabiting, bundle.related, bundle.split_related]) {
    if (!units) continue;
    for (const key of Object.keys(units)) if (key.startsWith("pe_")) delete units[key];
    if (!PE_TAX_OVERLAY_YEARS.includes(year)) continue;
    for (const key of ["fedtax_bc", "eitc", "actc", "oth_cred", "sttax", "fica"]) {
      units[`pe_${key}`] = units[key];
    }
  }
  return bundle;
}
const rated = (tree, year) => {
  const trend = trendIn(tree);
  return trend?.series.at(-1).values[trend.years.indexOf(year)] != null;
};

test("a PolicyEngine line names its first year before and after its data arrives", async () => {
  const [first] = PE_TAX_OVERLAY_YEARS;
  const query = "?tax_model=policyengine&deduct_medical_oop=false";
  const starts = `Your line starts in ${first}, the first year with PolicyEngine taxes.`;
  for (const failing of [null, first]) {
    const { page, until } = open(query, (year) => (year === failing ? null : peBundle(year)));
    const seen = new Set();
    const tree = await until((t) => {
      if (notesIn(t)) seen.add(notesIn(t).startNote);
      return trendIn(t) && rated(t, failing ? first + 1 : first) &&
        (!failing || notesIn(t).missingNote);
    }, "the PolicyEngine years");
    assert.deepEqual([...seen], [starts]);
    assert.equal(
      notesIn(tree).missingNote,
      failing && `The ${first} data didn't download, so your measure has no rate for that year. Select it to try again.`,
    );
    page.unmount();
  }
  // A failed year before PolicyEngine's first isn't missing from its line.
  const { page, requests, until } = open(query, (year) => (year < first ? null : peBundle(year)));
  await until(() => requests.some((p) => p.includes("units_2018")), "the last download");
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.ok(rated(page.tree, first));
  assert.equal(notesIn(page.tree).missingNote, null);
  page.unmount();
  const both = await trendOf("?variant=spm_pe_all");
  assert.equal(firstYear(both.trend), PE_TRANSFER_OVERLAY_YEARS[0]);
  // Taxes start earlier, so the transfers set this line's first year.
  const transfers =
    `Your line starts in ${PE_TRANSFER_OVERLAY_YEARS[0]}, the first year with PolicyEngine transfers.`;
  assert.equal(both.notes.startNote, transfers);
  assert.equal((await trendOf("?transfer_source=policyengine")).notes.startNote, transfers);
});

test("a year that failed to download is named on the page and in the CSV", async (t) => {
  let csv;
  t.mock.method(URL, "createObjectURL", (blob) => {
    csv = blob.text();
    return "blob:test";
  });
  globalThis.document = { createElement: () => ({ click() {} }) };
  t.after(() => { delete globalThis.document; });
  const serve = (...failing) => (year) =>
    failing.includes(year) ? null : { ...fixture.bundle, reference_year: year };
  const { page, until } = open("?deduct_medical_oop=false", serve(2021));
  const tree = await until((n) => rated(n, 2018) && notesIn(n).missingNote, "every other year");
  click(/^Download CSV/)(tree);
  const lines = (await csv).split("\n");
  assert.ok(lines.some((l) => l.startsWith('"Selected measure","2020, 2022 to 2025"')));
  assert.ok(lines.some((l) =>
    l.startsWith('"Missing","2021"') && l.includes(notesIn(tree).missingNote)));
  // Selecting the year offers the retry the note promises.
  trendIn(tree).onSelectYear(2021);
  await until((n) => buttons(n, /Retry/).length > 0, "the retry");
  page.unmount();

  const two = open("?deduct_medical_oop=false", serve(2020, 2021));
  const notes = notesIn(await two.until(
    (n) => rated(n, 2018) && /2020 and 2021/.test(notesIn(n).missingNote), "both missing years"));
  assert.match(notes.missingNote, /no rates for those years/);
  two.page.unmount();
  // A measure the summary holds needs no bundle, so nothing is missing.
  assert.equal((await trendOf("")).notes.missingNote, null);
});

test("a custom line on Census's thresholds keeps the note on their correction", async () => {
  const correction = HISTORY.comparability.breaks.find((b) => b.kind === "threshold_correction");
  const note = async (query) =>
    (await trendOf(query)).notes.cautions.find((c) => c.id === correction.id)?.note;
  const shared = `${correction.note} Your measure builds on the same thresholds.`;
  for (const breakdown of ["overall", "age", "race"]) {
    for (const key of ["spm_deep_50pct", "spm_no_moop", "spm_nas", "spm_pe_all"]) {
      assert.equal(await note(`?variant=${key}&breakdown=${breakdown}`), shared, `${key} ${breakdown}`);
    }
    assert.equal(await note(`?breakdown=${breakdown}`), correction.note);
  }
  for (const query of ["variant=spm_consistent_2026", "variant=spm_anchored_2019_pce", "preset=fpl", "variant=opm_200pct"]) {
    assert.equal(await note(`?${query}&breakdown=age`), undefined, query);
  }
});

test("a line anchored to a corrected threshold says so in every view", async (t) => {
  let csv;
  t.mock.method(URL, "createObjectURL", (blob) => {
    csv = blob.text();
    return "blob:test";
  });
  globalThis.document = { createElement: () => ({ click() {} }) };
  t.after(() => { delete globalThis.document; });
  const sentence = "Your measure starts from the 2021 Supplemental Poverty Measure (SPM) threshold as first " +
    "published, before the Bureau of Labor Statistics (BLS) corrected it in July 2026.";
  for (const breakdown of ["overall", "age", "race", "metro", "housing", "health"]) {
    const { page, until } = open(`?variant=spm_anchored_cpi_u&breakdown=${breakdown}`);
    const tree = await until(trendIn, breakdown);
    const said = notesIn(tree).cautions.filter((c) => c.id === "anchor_threshold");
    assert.deepEqual(said.map((c) => c.note), [sentence], breakdown);
    click(/^Download CSV/)(tree);
    assert.equal((await csv).split(sentence).length, 2, breakdown);
    page.unmount();
  }
  for (const query of ["", "?variant=spm_anchored_2019_cpi_u", "?variant=spm_anchored_2019_pce", "?variant=opm_plus"]) {
    const { notes } = await trendOf(query);
    assert.ok(!notes.cautions.some((c) => c.id === "anchor_threshold"), query);
  }
});

test("the official measure keeps its early years when a control it ignores changes", async () => {
  const early = HISTORY.reference_years.length;
  for (const [control, value, starts] of [
    ["Tax model", "taxsim", null],
    ["Transfer source", "reported_dollars_only", null],
    ["Transfer source", "policyengine",
      `Your line starts in ${PE_TRANSFER_OVERLAY_YEARS[0]}, the first year with PolicyEngine transfers.`],
  ]) {
    const { page, until } = open("?preset=opm");
    click(/^All controls$/)(await until(trendIn, "the chart"));
    const select = (tree) => find(tree, (n) => n.props?.ariaLabel === control)[0];
    select(await until(select, control)).props.onValueChange(value);
    const tree = await until((t) => select(t).props.value === value, value);
    const [official, , selected] = trendIn(tree).series;
    assert.equal(notesIn(tree).startNote, starts, value);
    assert.deepEqual(
      selected.values.slice(0, early),
      starts ? Array(early).fill(null) : official.values.slice(0, early), value);
    assert.equal(selected.breaks.length, starts ? 0 : official.breaks.length, value);
    page.unmount();
  }
});

// Percent of all people in Census's P60-283 (September 2024), Tables A-3 and
// B-2, 2009 to 2017: the rows for the older income questions (2013) and the
// old processing system (2017).
const CENSUS = {
  opm: [14.3, 15.1, 15.0, 15.0, 14.5, 14.8, 13.5, 12.7, 12.3],
  spm: [15.1, 15.9, 16.1, 16.0, 15.5, 15.6, 14.5, 14.0, 13.9],
};
// The SPM rates in the annual reports of November 2011 (P60-241), September
// 2015 (P60-254) and September 2016 (P60-258). They aren't all the first ones:
// a 2011 working paper (SEHSD-WP2011-20) had already put 2009 at 15.8%.
const ANNUAL_REPORT_SPM = { 2009: 15.3, 2014: 15.3, 2015: 14.3 };

test("the footnote gives each span of years its own distance from Census", async () => {
  const footnote = async (query) => {
    const { page, until } = open(query);
    const tree = await until(trendIn, query);
    const [note] = find(tree, (n) => n.props?.className === "pov-pumf-note");
    page.unmount();
    return text(note).replace(/\s+/g, " ");
  };
  const recent = "2018–2025 OPM and SPM rates for all people may differ slightly (~0.0–0.1 pp) from the rates published in each Census P60 report";
  const groups = "Rates for groups can differ by more: the 2025 SPM rate outside metropolitan areas is " +
    "12.12% here and 12.8% in Census's report (P60-290, Table 4). " +
    "We have not established what causes that difference.";
  const early = "Our 2009–2017 official (OPM) and supplemental (SPM) poverty rates for all people are " +
    "within 0.1 percentage points of the ones in the historical tables of Census's 2023 poverty report " +
    "(P60-283, Tables A-3 and B-2). That report's SPM rates for 2009, 2014 and 2015 differ by " +
    "0.2–0.3 points from the ones in the annual SPM reports Census published in 2011, 2015 and 2016.";
  for (const query of ["", "?preset=fpl", "?variant=spm_taxsim&breakdown=age"]) {
    const shown = await footnote(query);
    assert.ok(shown.includes("(2009–2025; 0 row-level"), query);
    assert.ok(shown.includes(recent) && shown.includes(groups), query);
    assert.ok(shown.endsWith(`${early} Changelog`), query);
  }
  for (const query of ["?breakdown=race", "?preset=fpl&breakdown=age"]) {
    const shown = await footnote(query);
    assert.ok(shown.includes("(2018–2025; 0 row-level"), query);
    assert.ok(shown.includes(recent) && !shown.includes("P60-283"), query);
    assert.ok(shown.endsWith(`${groups} Changelog`), query);
  }
  // The Verification tab says the same of its table.
  const { page, until } = open("?tab=audit");
  const audit = text(await until(loaded, "the audit")).replace(/\s+/g, " ");
  assert.ok(audit.includes("OPM and SPM rates for all people may differ slightly (~0.0–0.1 pp)"));
  assert.ok(audit.includes(groups));
  page.unmount();
  HISTORY.reference_years.forEach((year, i) => {
    for (const key of ["opm", "spm"]) {
      const gap = Math.abs(HISTORY.series[year][key].all_pct - CENSUS[key][i]);
      assert.ok(gap <= 0.1, `${key} ${year}: ${gap}`);
    }
    if (ANNUAL_REPORT_SPM[year]) {
      const gap = Math.abs(CENSUS.spm[i] - ANNUAL_REPORT_SPM[year]).toFixed(1);
      assert.ok(["0.2", "0.3"].includes(gap), `${year}: ${gap}`);
    }
  });
});

test("the metro lines break where Census redrew the areas, whatever the measure", async (t) => {
  let csv;
  t.mock.method(URL, "createObjectURL", (blob) => {
    csv = blob.text();
    return "blob:test";
  });
  globalThis.document = { createElement: () => ({ click() {} }) };
  t.after(() => { delete globalThis.document; });
  const metro = [METRO_BREAK.from, METRO_BREAK.to];
  assert.deepEqual(metro, [2024, 2025]);
  for (const [query, others] of [
    ["", [[2019, 2020]]],
    ["preset=opm&", []],
    ["preset=fpl&", []],
    ["preset=hipm&", [[2019, 2020]]],
    ["variant=spm_consistent_2026&", [[2018, 2019], [2019, 2020]]],
  ]) {
    const { page, until } = open(`?${query}breakdown=metro`);
    const tree = await until(trendIn, query);
    const { series, breakMarks } = trendIn(tree);
    assert.deepEqual(series.map((s) => s.name), ["Non-metro", "Metro"]);
    for (const s of series) assert.deepEqual(s.breaks.at(-1), METRO_BREAK, query);
    assert.deepEqual(breakMarks.map((b) => [b.from, b.to]), [...others, metro], query);
    const mark = breakMarks.at(-1);
    assert.equal(mark.only, null, query);
    assert.deepEqual(mark.notes, METRO_BREAK.notes);
    // The note's source resolves, beside the ones the data names.
    const { sources, breaks } = notesIn(tree);
    assert.equal(breaks.at(-1).label, METRO_BREAK.label);
    for (const id of METRO_BREAK.sources) assert.deepEqual(sources[id], METRO_SOURCES[id]);
    for (const id of Object.keys(HISTORY.comparability.sources)) assert.ok(sources[id], id);
    click(/^Download CSV/)(tree);
    const rows = (await csv).split("\n").filter((l) => /^"(Non-metro|Metro)","2025"/.test(l));
    assert.equal(rows.length, 2, query);
    for (const row of rows) assert.ok(row.includes(METRO_BREAK.notes[0]), query);
    page.unmount();
  }
  for (const breakdown of ["overall", "age", "race", "housing", "health"]) {
    const { trend } = await trendOf(`?breakdown=${breakdown}`);
    assert.ok(!trend.breakMarks.some((b) => b.to === METRO_BREAK.to), breakdown);
  }
});

test("the caption names the lines its two depth rates use", async () => {
  const summary = JSON.parse(DATA["summary.json"]).presets["2025"];
  const captionOf = async (query, bundle) => {
    const { page, until } = open(query, bundle);
    const isCaption = (n) => n.props?.className === "hero-caption" && /Poverty gap/.test(text(n));
    const tree = await until((n) => find(n, isCaption).length, query);
    const [caption] = find(tree, isCaption);
    page.unmount();
    return text(caption).split("Poverty gap")[0].replace(/\s+/g, " ").replace(/ · $/, "");
  };
  for (const [query, key, deep, near] of [
    ["", "spm", "Deep (<50%)", "Below 200%"],
    ["?preset=opm", "opm", "Deep (<50%)", "Below 200%"],
    ["?preset=hipm", "hipm",
      "Below 50% of the non-health threshold, plus the full health need",
      "Below 200% of the non-health threshold, plus the full health need"],
    ["?variant=spm_200pct", "spm_200pct",
      "Below 100% of the SPM threshold", "Below 400% of the SPM threshold"],
    ["?variant=spm_deep_50pct", "spm_deep_50pct",
      "Below 25% of the SPM threshold", "Below 100% of the SPM threshold"],
    ["?variant=opm_200pct", "opm_200pct",
      "Below 100% of the OPM threshold", "Below 400% of the OPM threshold"],
    ["?variant=opm_deep_50pct", "opm_deep_50pct",
      "Below 25% of the OPM threshold", "Below 100% of the OPM threshold"],
    ["?variant=fpl_130", "fpl_130pct_snap", "Below 65% of the HHS FPL", "Below 260% of the HHS FPL"],
    ["?variant=fpl_200", "fpl_200pct", "Below 100% of the HHS FPL", "Below 400% of the HHS FPL"],
  ]) {
    const { deep_50_pct: half, near_200_pct: twice } = summary[key];
    assert.equal(
      await captionOf(query), `${deep}: ${half.toFixed(2)}% · ${near}: ${twice.toFixed(2)}%`, query,
    );
  }
  // Each "Below 100%" is the plain measure's own rate.
  for (const key of ["spm", "opm"]) {
    assert.equal(summary[`${key}_200pct`].deep_50_pct, summary[key].all_pct);
    assert.equal(summary[`${key}_deep_50pct`].near_200_pct, summary[key].all_pct);
  }
  assert.equal(summary.fpl_200pct.deep_50_pct, summary.fpl_100pct.all_pct);
  // The Verification table says the same of its HIPM column.
  const { page: audit, until: untilAudit } = open("?tab=audit");
  assert.ok(text(await untilAudit(loaded, "the audit")).replace(/\s+/g, " ").includes(
    "The HIPM's 50% and 200% lines scale only the non-health part of the threshold and add the full health need",
  ));
  audit.unmount();
  // A custom measure's threshold has no name of its own, and a health need
  // stays whole at every line.
  for (const [query, threshold] of [
    ["?include_snap=false&threshold_multiplier=1.234", "the unmultiplied threshold"],
    ["?include_health_insurance_need=true&threshold_multiplier=1.234",
      "the non-health threshold, plus the full health need"],
  ]) {
    assert.match(
      await captionOf(query, unitsFor),
      new RegExp(`^Below 61\\.7% of ${threshold}: [\\d.]+% · Below 246\\.8% of ${threshold}: [\\d.]+%$`),
    );
  }
  // A link's multiplier keeps every digit it was written with.
  for (const [multiplier, half, twice] of [
    ["1.00001", "50.0005", "200.002"],
    ["0.00001", "0.0005", "0.002"],
    ["1.23456", "61.728", "246.912"],
    ["1.1", "55", "220"],
  ]) {
    const caption = await captionOf(`?threshold_multiplier=${multiplier}`, unitsFor);
    assert.ok(caption.startsWith(`Below ${half}% of the SPM threshold: `), caption);
    assert.ok(caption.includes(` · Below ${twice}% of the SPM threshold: `), caption);
  }
});

const anchorBox = checkRow(/^Anchor to fixed base year/);
const shownNotice = (tree, notice) =>
  find(tree, (n) => n.props?.role === "status" && text(n).includes(notice)).length > 0;

test("adding health insurance turns off the base year in both panels", async () => {
  const notice = healthBaseYearNotice("povcalc turned off the base year");
  const reason = (tree) => find(tree, (n) => n.type === "p" && text(n) === HEALTH_BASE_YEAR_REASON);
  for (const label of [/^Include health insurance need/, /^Health insurance need/, /^Health insurance benefit/]) {
    const { page, until } = open("?variant=spm_anchored_2019_cpi_u", unitsFor);
    click(/^All controls$/)(await until(loaded, "the page"));
    let tree = await until(anchorBox, "All controls");
    assert.equal(anchorBox(tree).input.props.checked, true);
    assert.ok(!anchorBox(tree).input.props.disabled);
    assert.equal(reason(tree).length, 0);

    checkRow(label)(tree).input.props.onChange({ target: { checked: true } });
    tree = await until((t) => anchorBox(t).input.props.disabled, `${label}`);
    assert.equal(anchorBox(tree).input.props.checked, false);
    assert.equal(find(tree, (n) => n.props?.ariaLabel === "Base year").length, 0);
    assert.equal(reason(tree).length, 1);
    assert.ok(shownNotice(tree, notice));
    assert.ok(!window.location.search.includes("anchor_year"));
    // A click that reaches the disabled box changes nothing.
    anchorBox(tree).input.props.onChange({ target: { checked: true } });
    await settle();
    assert.equal(anchorBox(page.tree).input.props.checked, false);

    checkRow(label)(page.tree).input.props.onChange({ target: { checked: false } });
    tree = await until((t) => !anchorBox(t).input.props.disabled, "the base year on offer again");
    assert.equal(anchorBox(tree).input.props.checked, false);
    assert.equal(reason(tree).length, 0);
    // The next change of measure clears the notice.
    assert.ok(!shownNotice(tree, notice));
    page.unmount();
  }

  // The guided steps use the same rule.
  const { page, until } = open("?variant=spm_anchored_2019_cpi_u", unitsFor);
  const summaryStep = (t) => find(t, (n) => n.type?.name === "WizardSummary")[0];
  summaryStep(await until(summaryStep, "the summary")).props.onEditStep(3);
  let tree = await until(wizardIn, "the expenses step");
  card(tree, "Health-inclusive accounting (HIPM)").props.onClick();
  tree = await until((t) => wizardIn(t).props.spec.include_health_insurance_need, "health insurance");
  assert.equal(wizardIn(tree).props.spec.anchor_year, null);
  assert.ok(shownNotice(tree, notice));
  wizardIn(tree).props.setStep(4);
  tree = await until((t) => wizardIn(t).props.step === 4, "the threshold step");
  const chip = (t) => find(wizardTree(t), (n) =>
    n.type?.name === "ToggleChip" && text(n) === "Anchored to base year")[0];
  assert.equal(chip(tree).props.disabled, true);
  assert.equal(reason(wizardTree(tree)).length, 1);
  page.unmount();
});

test("the notice that the base year is off lasts until the next change of measure", async () => {
  const off = healthBaseYearNotice("povcalc turned off the base year");
  const menu = (tree) => find(tree, (n) => n.props?.ariaLabel === "More presets")[0];
  const changes = {
    "another preset": click(/^OPM$/),
    "a variant": (tree) => menu(tree).props.onValueChange("fpl_130"),
    "a sharing-unit box": (tree) =>
      checkRow(/^Pool related subfamilies/)(tree).input.props.onChange({ target: { checked: false } }),
  };
  for (const [name, change] of Object.entries(changes)) {
    const { page, until } = open("?variant=spm_anchored_2019_cpi_u", unitsFor);
    click(/^All controls$/)(await until(loaded, "the page"));
    const tree = await until(anchorBox, "All controls");
    checkRow(/^Health insurance need/)(tree).input.props.onChange({ target: { checked: true } });
    await until((t) => shownNotice(t, off), "the notice");
    change(page.tree);
    await until((t) => !shownNotice(t, off), name);
    page.unmount();
  }
});

const MICROCOSM_NOTICE =
  "This page uses CPS ASEC only, so povcalc opened this Microcosm US link on CPS ASEC.";

test("turning off the base year keeps a link's own notice", async () => {
  const off = healthBaseYearNotice("povcalc turned off the base year");
  const { page, until } = open("?dataset=microcosm&anchor_year=2019", unitsFor);
  click(/^All controls$/)(await until(loaded, "the page"));
  let tree = await until(anchorBox, "All controls");
  assert.ok(shownNotice(tree, MICROCOSM_NOTICE));
  const need = checkRow(/^Health insurance need/);
  need(tree).input.props.onChange({ target: { checked: true } });
  tree = await until((t) => shownNotice(t, off), "both notices");
  assert.ok(shownNotice(tree, MICROCOSM_NOTICE));
  need(tree).input.props.onChange({ target: { checked: false } });
  tree = await until((t) => !shownNotice(t, off), "the next change of measure");
  assert.ok(shownNotice(tree, MICROCOSM_NOTICE));
  need(tree).input.props.onChange({ target: { checked: true } });
  await settle();
  assert.ok(!shownNotice(page.tree, off), "the base year was off already");
  click(/^Dismiss$/)(page.tree);
  await until((t) => !shownNotice(t, MICROCOSM_NOTICE), "no notice");
  page.unmount();
});

test("the health-inclusive preset offers no base year and other presets do", async () => {
  for (const [query, offered] of [["", true], ["?preset=opm", true], ["?preset=hipm", false]]) {
    const { page, until } = open(query);
    click(/^All controls$/)(await until(loaded, "the page"));
    const tree = await until(anchorBox, query);
    assert.equal(Boolean(anchorBox(tree).input.props.disabled), !offered, query);
    assert.equal(text(tree).includes(HEALTH_BASE_YEAR_REASON), !offered, query);
    page.unmount();
  }
});

test("an old link with health insurance and a base year opens without the base year", async () => {
  const link = "?deduct_medical_oop=false&include_health_insurance_benefit=true" +
    "&include_health_insurance_need=true";
  const { page, until } = open(`${link}&anchor_year=2019`, unitsFor);
  const tree = await until(heroRate, "the rate");
  assert.ok(shownNotice(tree, healthBaseYearNotice("povcalc ignored this link's base year")));
  assert.ok(!window.location.search.includes("anchor_year"));
  page.unmount();
  const plain = open(link, unitsFor);
  assert.equal(heroRate(tree), heroRate(await plain.until(heroRate, "the plain rate")));
  plain.page.unmount();
});

test("a health-inclusive poverty gap says what it is a share of", async () => {
  const share = "of the non-health part of the threshold, at most 100% for each unit";
  for (const [query, shown] of [["", false], ["?preset=opm", false], ["?preset=hipm", true]]) {
    const { page, until } = open(query);
    const tree = await until((t) => loaded(t) && /Poverty gap/.test(text(t)), query);
    assert.equal(text(tree).includes(share), shown, query);
    page.unmount();
  }
});

test("the page's descriptions promise decompositions from 2018 and trends from 2009", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const summary = JSON.parse(DATA["summary.json"]);
  const years = Object.keys(summary.opm_to_spm_bridges).map(Number);
  const phrase = `Census survey data (CPS ASEC) for ${Math.min(...years)}–${Math.max(...years)}, with trends ` +
    `in the official (OPM) and supplemental (SPM) measures from ${HISTORY.reference_years[0]}.`;
  assert.equal(html.split(phrase).length - 1, 2);
  assert.equal(html.split("CPS ASEC").length - 1, 2);
});

test("each OPM to SPM trend says what changed between its two years", async () => {
  const name = (year) => `The ${year} Supplemental Poverty Measure (SPM)`;
  const published = "uses poverty thresholds as first published, before the Bureau of Labor Statistics (BLS) " +
    "corrected them in July 2026. The 2025 SPM uses the corrected method.";
  for (const [view, expected] of [
    ["trend_19", `${name(2019)} uses Census's original method, and the 2025 SPM uses the revised one.`],
    ["trend_21", `${name(2021)} ${published}`],
    ["trend_22", `${name(2022)} ${published} The correction lowers the 2022 rate for all people from 12.4% to 12.1%.`],
    ["shapley", null], ["waterfall", null], ["marginal", null],
  ]) {
    const { page, until } = open(`?tab=decompose&decomp=${view}`);
    const tree = await until(loaded, view);
    const said = find(tree, (n) => n.type === "p" && /first published|original method/.test(text(n)));
    assert.deepEqual(said.map(text), expected ? [expected] : [], view);
    page.unmount();
  }
});

test("the TAXSIM help gives the years a reader can choose and the chart's reach", async () => {
  const { page, until } = open("");
  click(/^All controls$/)(await until(loaded, "the page"));
  const tree = await until(
    (t) => find(t, (n) => n.props?.title === "Tax microsimulation model").length, "the help");
  const [tip] = find(tree, (n) => n.props?.title === "Tax microsimulation model");
  assert.ok(tip.props.method.includes(
    `covers 2018–2025 on Census's tax units, and the trend chart takes the SPM with TAXSIM taxes back to ${HISTORY.reference_years[0]}.`,
  ));
  page.unmount();
});

test("moving a break in the data moves it on the chart", async () => {
  const summary = JSON.parse(DATA["summary.json"]);
  for (const b of summary.historical_series.comparability.breaks) {
    if (b.line_break) { b.from_year -= 2; b.to_year -= 2; }
  }
  const { trend } = await trendOf("", undefined, {
    ...DATA, "summary.json": JSON.stringify(summary),
  });
  assert.deepEqual(
    trend.breakMarks.map((b) => [b.from, b.to]),
    HISTORY.comparability.breaks
      .filter((b) => b.line_break)
      .map((b) => [b.from_year - 2, b.to_year - 2]),
  );
});

test("only 2018 on can be picked from the chart", async () => {
  const { page, until } = open("");
  const chart = trendIn(await until(trendIn, "the chart"));
  assert.equal(chart.selectableYears[0], 2018);
  chart.onSelectYear(2012);
  chart.onSelectYear(2019);
  await until((t) => trendIn(t).selectedYear === 2019, "2019");
  assert.equal(window.location.search, "?year=2019");
  page.unmount();
});

test("the data table and the CSV carry the breaks", async (t) => {
  let csv;
  t.mock.method(URL, "createObjectURL", (blob) => {
    csv = blob.text();
    return "blob:test";
  });
  globalThis.document = { createElement: () => ({ click() {} }) };
  t.after(() => { delete globalThis.document; });
  for (const [query, breaks] of [["", [2, 3, 3]], ["?variant=spm_consistent_2026", [2, 3, 2]]]) {
    const { page, until } = open(query);
    click(/^View data table/)(await until(trendIn, "the chart"));
    const tree = await until((n) => find(n, (x) => x.type === "table").length, "the table");
    const table = find(tree, (n) => n.type === "table")[0];
    const heads = find(table, (n) => n.type === "th").map(text);
    assert.equal(heads.filter((h) => /^\d{4}$/.test(h)).length, 17);
    const rows = find(table, (n) => n.type === "tr").slice(1)
      .map((row) => find(row, (n) => n.type === "td").map(text));
    for (const row of rows) assert.equal(row.length, heads.length);
    assert.deepEqual(rows.map((r) => r.filter((c) => c === "break").length), breaks);

    click(/^Download CSV/)(tree);
    const lines = (await csv).split("\n");
    const header = lines[0].split(",");
    assert.equal(header.filter((h) => /^\d{4}$/.test(h)).length, 17);
    assert.deepEqual(
      ["Official OPM", "SPM as published", "Selected measure"].map(
        (name) => lines.filter((l) => l.startsWith(`"${name}"`)).length),
      breaks.map((n) => n + 1),
    );
    const basket = lines.find((l) => l.startsWith("CE basket,")).split(",");
    // A custom basket has no rate before 2018, so it claims none there.
    assert.equal(basket[2] === "", query !== "");
    assert.ok(lines.some((l) => l.startsWith('"Source","2009 to 2017"') &&
      l.includes(HISTORY.versions.povcalc_commit.slice(0, 7))));
    assert.ok(lines.some((l) => l.startsWith('"Source","2018 to 2025"') &&
      l.includes("Figures as of 26 December 2026 (data version 2026-12-26-v1)")));
    page.unmount();
  }
});

const statusText = (tree) =>
  find(tree, (n) => n.props?.className === "pov-progress-banner" && buttons(n, /^Dismiss$/).length)
    .map((n) => text(find(n, (m) => m.type === "span")[0])).join();

test("a click on a benefit or an expense that widens the sharing unit says so", async () => {
  const wider = "This choice also widened the sharing unit. It now includes cohabiting partners, foster " +
    "children and unrelated children under 15, as in the SPM, so the change in the rate includes the " +
    "effect of the wider unit.";
  for (const label of [/^SNAP$/, /Child support paid$/]) {
    const { page, until } = open("?preset=opm", unitsFor);
    click(/^All controls$/)(await until(loaded, "the page"));
    let tree = await until(checkRow(label), `${label}`);
    assert.equal(statusText(tree), "");
    checkRow(label)(tree).input.props.onChange({ target: { checked: true } });
    tree = await until((t) => statusText(t), "the notice");
    assert.equal(statusText(tree), wider);
    // The next change leaves the unit alone, so the notice goes.
    checkRow(/^SSI$/)(tree).input.props.onChange({ target: { checked: false } });
    await until((t) => !statusText(t), "no notice");
    page.unmount();
  }
  // A change that leaves the unit alone, or that asks for it, has no notice.
  const { page, until } = open("?preset=opm", unitsFor);
  click(/^All controls$/)(await until(loaded, "the page"));
  const tree = await until(checkRow(/^\+ EITC$/), "the EITC");
  checkRow(/^\+ EITC$/)(tree).input.props.onChange({ target: { checked: true } });
  await until((t) => checkRow(/^\+ EITC$/)(t).input.props.checked, "the EITC on");
  assert.equal(statusText(page.tree), "");
  page.unmount();
  const guided = open("?preset=opm", unitsFor);
  const summaryStep = (t) => find(t, (n) => n.type?.name === "WizardSummary")[0];
  summaryStep(await guided.until(summaryStep, "the summary")).props.onEditStep(1);
  card(await guided.until(wizardIn, "the unit step"), "Extended sharing unit (SPM)").props.onClick();
  await guided.until((t) => wizardIn(t).props.spec.pool_cohabiting_partners, "the wider unit");
  assert.equal(statusText(guided.page.tree), "");
  // The guided "All" button for in-kind benefits widens it too.
  wizardIn(guided.page.tree).props.selectTopPreset("opm");
  wizardIn(guided.page.tree).props.setStep(2);
  const step = await guided.until((t) => wizardIn(t).props.step === 2, "the income step");
  buttons(wizardTree(step), /^All$/)[0].props.onClick();
  assert.match(statusText(await guided.until((t) => statusText(t), "the notice")), /widened the sharing unit/);
  guided.page.unmount();
});

const scaleSelect = (tree) => find(tree, (n) => n.props?.ariaLabel === "Equivalence scale")[0];

test("the equivalence scale can be chosen only where it sets the thresholds", async () => {
  for (const [query, value, reason] of [
    ["", "three_parameter", null],
    ["?equivalence_scale=orshansky_48cell", "three_parameter", null],
    ["?preset=opm", "orshansky_48cell",
      "The official thresholds already vary by family size and number of children, so you can't change the scale."],
    ["?preset=fpl", "hhs_guideline",
      "The HHS guidelines set their own amount for each family size, so you can't change the scale."],
  ]) {
    const { page, until } = open(query, unitsFor);
    click(/^All controls$/)(await until(loaded, "the page"));
    const { props } = scaleSelect(await until(scaleSelect, query));
    assert.equal(props.value, value, query);
    assert.equal(props.disabled, Boolean(reason), query);
    assert.deepEqual(
      props.options.map((o) => o.value),
      reason ? [value] : ["three_parameter", "nas_two_parameter", "linear_per_person"], query,
    );
    assert.equal(/can't change the scale/.test(text(page.tree)), Boolean(reason), query);
    if (reason) assert.ok(text(page.tree).includes(reason), query);
    page.unmount();
  }
});

test("the page warns of double-counted medical costs only when they are", async () => {
  for (const [query, warned] of [
    ["?include_health_insurance_need=true", false],
    ["?include_health_insurance_benefit=true", true],
    ["?include_health_insurance_need=true&include_health_insurance_benefit=true", true],
    ["?preset=hipm", false],
  ]) {
    const { page, until } = open(query, unitsFor);
    click(/^All controls$/)(await until(loaded, "the page"));
    const tree = await until(checkRow(/^Health insurance need/), query);
    assert.equal(/Medical costs count twice here/.test(text(tree)), warned, query);
    page.unmount();
  }
});

test("the guided steps' HIPM gets the note on older adults too", async () => {
  const { page, until } = open("?breakdown=age", unitsFor);
  const summaryStep = (t) => find(t, (n) => n.type?.name === "WizardSummary")[0];
  summaryStep(await until(summaryStep, "the summary")).props.onEditStep(3);
  card(await until(wizardIn, "the expenses step"), "Health-inclusive accounting (HIPM)").props.onClick();
  const tree = await until((t) =>
    wizardIn(t).props.spec.include_health_insurance_need && notesIn(t), "the HIPM by age");
  assert.equal(wizardIn(tree).props.activePreset, null);
  assert.ok(notesIn(tree).leads.includes(olderAdultHipmNote(JSON.parse(DATA["summary.json"]))));
  page.unmount();
});

test("a link's notice on its sharing unit goes when the measure changes", async () => {
  const { page, until } = open(
    "?pool_cohabiting_partners=false&pool_foster_children=false&pool_unrelated_children_under_15=false",
    unitsFor,
  );
  click(/^All controls$/)(await until(loaded, "the page"));
  const tree = await until(checkRow(/^SNAP$/), "All controls");
  assert.match(statusText(tree), /pooled/);
  click(/^OPM$/)(tree);
  const opm = await until((t) => !statusText(t) && checkRow(/^SNAP$/)(t), "no notice");
  checkRow(/^SNAP$/)(opm).input.props.onChange({ target: { checked: true } });
  await until((t) => statusText(t), "the click's notice");
  assert.match(statusText(page.tree), /^This choice also widened the sharing unit\./);
  page.unmount();
});

test("one health insurance setting alone isn't called the HIPM", async () => {
  for (const [field, name] of [
    ["include_health_insurance_need", "need"], ["include_health_insurance_benefit", "benefit"],
  ]) {
    const { page, until } = open(`?${field}=true`, unitsFor);
    click(/^All controls$/)(await until(loaded, "the page"));
    const tree = await until(checkRow(/^Health insurance need/), "the health settings");
    assert.ok(text(tree).includes(`Only the health insurance ${name} is on. ` +
      "The health-inclusive measure (HIPM) counts the need and the benefit together."));
    page.unmount();
  }
  const { page, until } = open("?preset=hipm");
  click(/^All controls$/)(await until(loaded, "the page"));
  const tree = await until(checkRow(/^Health insurance need/), "the health settings");
  assert.doesNotMatch(text(tree), /Only the health insurance/);
  page.unmount();
});

test("the result names the SPM it is compared with", async () => {
  const caption = async (query) => {
    const { page, until } = open(query);
    const tree = await until(heroRate, query);
    const [shown] = find(tree, (n) => n.props?.className === "hero-caption");
    const said = { caption: text(shown), page: text(tree) };
    page.unmount();
    return said;
  };
  assert.match((await caption("?preset=opm&year=2022")).caption, /-0\.90 pp vs SPM as first published$/);
  assert.match((await caption("?preset=opm&year=2025")).caption, /-2\.91 pp vs SPM$/);
  const net = await caption("?variant=spm_ce_no_internet&year=2022");
  assert.match(net.caption, /-0\.50 pp vs SPM on corrected thresholds/);
  assert.ok(net.page.includes("It starts from the thresholds BLS corrected in July 2026, " +
    "so we compare it with the SPM on corrected thresholds."));
  const cash = await caption("?variant=spm_ce_cash_only&year=2022");
  assert.match(cash.caption, /-0\.89 pp vs SPM as first published/);
  assert.ok(cash.page.includes("It starts from the thresholds BLS corrected in July 2026, not the ones first published."));
  // The 2025 thresholds were the corrected ones from the start.
  const recent = await caption("?variant=spm_ce_no_internet&year=2025");
  assert.match(recent.caption, /-0\.59 pp vs SPM$/);
  assert.doesNotMatch(recent.page, /It starts from the thresholds/);
});

test("Census's corrected rates and its margin stay in view under the chart", async () => {
  for (const [query, corrected] of [
    ["", true], ["?preset=opm", true], ["?breakdown=age", true], ["?preset=opm&breakdown=age", false],
  ]) {
    const { notes } = await trendOf(query);
    assert.deepEqual(notes.leads, [...(corrected ? [CORRECTED_SPM_NOTE] : []), SAMPLING_NOTE], query);
    // The full notes add the newer population counts, with their source.
    assert.equal(notes.cautions.filter((c) => c.id === POPULATION_2025.id).length, 1, query);
    for (const id of POPULATION_2025.sources) assert.ok(notes.sources[id], query);
  }
  // By age, the HIPM's note starts with how older adults' rates compare.
  const older = olderAdultHipmNote(JSON.parse(DATA["summary.json"]));
  assert.deepEqual((await trendOf("?preset=hipm&breakdown=age")).notes.leads, [older, SAMPLING_NOTE]);
  assert.ok(!(await trendOf("?preset=hipm")).notes.leads.includes(older));
});

test("the Verification table shows Census's corrected SPM rates beside the published ones", async () => {
  const { page, until } = open("?tab=audit&year=2022");
  const tree = await until(loaded, "the audit");
  const [table] = find(tree, (n) => n.type === "table" && text(n).startsWith("BenchmarkSource"));
  const rows = find(table, (n) => n.type === "tr").map((row) =>
    find(row, (n) => n.type === "td" || n.type === "th").map(text));
  assert.deepEqual(rows[0], ["Benchmark", "Source", "Published", "Census, corrected", "povcalc", "Diff"]);
  const shown = Object.fromEntries(rows.slice(1).filter((r) => r[3]).map((r) => [r[0], r.slice(2, 5)]));
  assert.deepEqual(shown, {
    "2024 SPM (All persons)": ["12.9%", "13.0%", "12.93%"],
    "2023 SPM (All persons)": ["12.9%", "12.7%", "12.93%"],
    "2022 SPM (All persons)": ["12.4%", "12.1%", "12.39%"],
    "2021 SPM (All persons)": ["7.8%", "7.7%", "7.77%"],
    "2020 SPM (All persons)": ["9.1%", "9.1%", "9.13%"],
    "2019 SPM (All persons)": ["11.7%", "11.7%", "11.71%"],
  });
  const said = text(tree).replace(/\s+/g, " ");
  assert.ok(said.includes(CORRECTED_SPM_COLUMN_NOTE));
  assert.ok(said.includes(olderAdultHipmNote(JSON.parse(DATA["summary.json"]))));
  assert.ok(said.includes("2022 Official OPM vs. SPM as first published vs. HIPM"));
  assert.ok(said.includes(HIPM_PREMIUMS));
  assert.doesNotMatch(said, /Official SPM/);
  page.unmount();
});

test("the race and housing breakdowns say who their groups hold", async () => {
  const race = (await trendOf("?breakdown=race")).text;
  assert.match(race, /broken down by race and Hispanic origin, in five groups that don't overlap/);
  assert.match(race, /count Hispanic people in most race groups, so those rates differ from ours\./);
  assert.doesNotMatch(race, /P60 race|population partition/);
  assert.match((await trendOf("?breakdown=housing")).text, /includes people who live rent-free/);
});

test("both panels say the other credits cover 2020 and 2021", async () => {
  const { page, until } = open("");
  let tree = await until(wizardIn, "the wizard");
  wizardIn(tree).props.setStep(2);
  tree = await until((t) => wizardIn(t).props.step === 2, "the income step");
  const label = "+ 2020–21 EIP / 2021 CDCC";
  assert.ok(text(wizardTree(tree)).includes(label));
  click(/^All controls$/)(tree);
  assert.ok(text(await until(checkRow(/EIP \/ 2021 CDCC$/), "the credits")).includes(label));
  page.unmount();
  for (const view of ["shapley", "waterfall", "trend_21", "marginal"]) {
    const session = open(`?tab=decompose&decomp=${view}`);
    const [{ items }] = find(await session.until(loaded, view), (n) =>
      n.type?.name === "DivergingBarChart").map((n) => n.props);
    assert.equal(items.filter((i) => i.label.includes("2020-21 EIP, 2021 CDCC")).length, 1, view);
    assert.ok(!items.some((i) => i.label.includes("Official SPM")), view);
    session.page.unmount();
  }
});

test("the CSV names the measure it holds and links to it", async (t) => {
  let csv;
  t.mock.method(URL, "createObjectURL", (blob) => {
    csv = blob.text();
    return "blob:test";
  });
  globalThis.document = { createElement: () => ({ click() {} }) };
  t.after(() => { delete globalThis.document; });
  for (const [query, name] of [
    ["", "Supplemental Poverty Measure (SPM)"],
    ["?preset=opm&breakdown=age", "Official Poverty Measure (OPM)"],
    ["?variant=spm_no_moop", "SPM excluding medical expenses"],
    ["?deduct_medical_oop=false", "Custom measure"],
  ]) {
    const { page, until } = open(query, unitsFor);
    click(/^Download CSV/)(await until(trendIn, query));
    const rows = (await csv).split("\n").filter((l) => l.startsWith('"Measure"'));
    assert.equal(rows.length, 1, query);
    assert.ok(rows[0].endsWith(`"${name}. This link opens it: ${window.location.href}"`), rows[0]);
    page.unmount();
  }
});

test("accessibility: wizard choices and help have separate controls", async () => {
  const { page, until } = open("");
  const view = wizardTree(await until(trendIn, "the chart"));
  const option = find(view, (n) => n.type?.name === "OptionCard" && n.props.info)[0];
  const row = option.type(option.props);
  assert.notEqual(row.props.role, "button");
  const [choice] = buttons(row, /./);
  assert.equal(text(choice), option.props.title);
  assert.equal(choice.props["aria-pressed"], option.props.selected);
  const help = (n) => n.type?.name === "InfoTip";
  assert.equal(find(choice, help).length, 0);
  assert.equal(find(row, help)[0].props.title, option.props.title);
  page.unmount();
});

test("accessibility: every view uses pressed buttons with a visible underline", async () => {
  const { page, until } = open("");
  let tree = await until(trendIn, "the chart");
  const check = (root) => {
    assert.equal(find(root, (n) => /^tab(list)?$/.test(n.props?.role)).length, 0);
    const choices = buttons(root, /./).filter((b) => /\bactive\b/.test(b.props.className));
    assert.ok(choices.length);
    for (const b of choices) assert.equal(b.props["aria-pressed"], true, text(b));
  };
  check(wizardTree(tree));
  for (const label of [/^All controls$/, /^OPM → SPM$/, /^Inflation$/, /^Verification$/, /^Paper$/]) {
    click(label)(tree);
    tree = await until((t) => buttons(t, label)[0]?.props.className.includes("active"), "active view");
    check(tree);
  }
  assert.match(readFileSync(new URL("./styles.css", import.meta.url), "utf8"),
    /button\[aria-pressed="true"\]\s*\{[^}]*text-decoration: underline/);
  page.unmount();
});

test("accessibility: folded sections report whether they are open", async () => {
  const { page, until } = open("");
  let tree = await until(trendIn, "the chart");
  const [toggle] = buttons(tree, /^View data table/);
  assert.equal(toggle.props["aria-expanded"], false);
  toggle.props.onClick();
  tree = await until((t) => buttons(t, /^Hide data table/).length, "table");
  assert.equal(buttons(tree, /^Hide data table/)[0].props["aria-expanded"], true);
  click(/^All controls$/)(tree);
  const folds = (t) => find(t, (n) => n.type?.name === "Accordion")
    .map((n) => buttons(n.type(n.props), /./)[0]);
  tree = await until((t) => folds(t).length, "accordions");
  for (const b of folds(tree)) assert.equal(b.props["aria-expanded"], text(b).endsWith("−"));
  page.unmount();
});

test("accessibility: one polite headline follows the Year menu", async () => {
  const { page, until } = open("");
  let tree = await until(trendIn, "the chart");
  const year = (t) => find(t, (n) => n.props?.ariaLabel === "Reference year")[0].props;
  assert.deepEqual(year(tree).options.map((o) => Number(o.value)).reverse(), trendIn(tree).selectableYears);
  year(tree).onValueChange("2024");
  tree = await until((t) => trendIn(t)?.selectedYear === 2024, "year change");
  const live = find(tree, (n) => n.props?.["aria-live"] === "polite" && text(n).includes(heroRate(tree)));
  assert.equal(live.length, 1);
  assert.equal(live[0].props["aria-atomic"], "true");
  assert.equal(text(live[0]), `Supplemental Poverty Measure (SPM), 2024, ${heroRate(tree)}`);
  page.unmount();
});

test("accessibility: trend lines contrast at least 3:1 against white", async () => {
  for (const breakdown of ["overall", "age", "race", "housing"]) {
    const { trend } = await trendOf(`?breakdown=${breakdown}`);
    for (const { color } of trend.series) {
      const rgb = color.slice(1).match(/../g).map((h) => parseInt(h, 16) / 255);
      const [r, g, b] = rgb.map((v) => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
      assert.ok(1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05) >= 3, color);
    }
  }
});

test("accessibility: phone rows wrap and keep labels beside verification figures", async () => {
  const { page, until } = open("?tab=audit");
  const tree = await until(loaded, "Verification");
  const wide = find(tree, (n) => n.type === "table" && /wide-table/.test(n.props.className));
  assert.equal(wide.length, 2);
  for (const table of wide) {
    const headers = find(table, (n) => n.type === "th").map(text);
    for (const row of find(table, (n) => n.type === "tr").slice(1)) {
      const cells = find(row, (n) => n.type === "td");
      assert.deepEqual(cells.slice(1).map((n) => n.props["data-label"]), headers.slice(1));
    }
  }
  const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
  assert.match(css, /\.clean-table tr > :first-child\s*\{[^}]*white-space: normal/);
  page.unmount();
});

test("accessibility: phone trend rows pair each figure and break with its heading", async () => {
  const { page, until } = open("");
  click(/^View data table/)(await until(trendIn, "the chart"));
  const tree = await until((t) => buttons(t, /^Hide data table/).length, "table");
  const [table] = find(tree, (n) => n.type === "table");
  assert.match(table.props.className, /wide-table/);
  const headers = find(table, (n) => n.type === "th").map(text);
  for (const row of find(table, (n) => n.type === "tr").slice(1)) {
    const cells = find(row, (n) => n.type === "td");
    assert.deepEqual(cells.slice(1).map((n) => String(n.props["data-label"])), headers.slice(1));
  }
  page.unmount();
});
