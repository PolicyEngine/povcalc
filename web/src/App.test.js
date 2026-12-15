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
  exportRefusalNotice,
} from "./engine/povEngine.js";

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
function open(search, bundle = () => null, harness = standard) {
  const requests = [];
  globalThis.fetch = async (url) => {
    const path = String(url).split("?")[0];
    requests.push(path);
    const name = path.split("/").pop();
    if (DATA[name]) return new Response(DATA[name], { status: 200 });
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

test("live and cached rates keep the rent warning beside the rate, summary and exports", async () => {
  for (const [query, bundle] of [
    ["?year=2019&variant=spm_consistent_2026", () => null],
    ["?year=2019&ce_reference_share=0.78", (year) => ({ ...fixture.bundle, reference_year: year })],
  ]) {
    const { page, until } = open(query, bundle);
    const tree = await until(
      (t) => find(t, (n) => n.props?.className === "hero-number").length,
      query,
    );
    const [notice] = find(tree, (n) => n.props?.role === "status" && /povcalc#60/.test(text(n)));
    assert.match(text(notice), /^In 2019, Census built/);
    const [summary] = find(tree, (n) => n.type?.name === "WizardSummary");
    assert.ok(text(summary.type(summary.props)).includes(text(notice)));
    click(/^Export Python \/ Stata code/)(tree);
    const drawer = (t) => find(t, (n) => n.props?.className === "drawer")[0];
    const expanded = await until((t) => find(drawer(t), (n) => n.type === "pre").length, "code");
    assert.ok(text(drawer(expanded)).includes(text(notice)));
    click(/^All controls$/)(expanded);
    const all = await until((t) => find(t, (n) => n.props?.ariaLabel === "Geography").length, "all controls");
    const tip = (title) => find(all, (n) => n.props?.title === title)[0].props.method;
    assert.match(tip("Geographic cost-of-living adjustment"), /For 2019–2024, Census used shares/);
    assert.match(tip("Housing subsidies"), /doesn't recompute the cap for other or anchored thresholds/);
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

// Guided: choose the SPM, then go to the sharing-unit step, which starts the
// downloads. The 2025 bundle fails until its third request.
async function failedGuidedDownload() {
  const session = open("", (year, attempt) =>
    year === 2025 && attempt >= 3 ? fixture.bundle : null,
  );
  const { requests, until } = session;
  let wizard = wizardIn(await until(wizardIn, "the wizard"));
  wizard.props.selectTopPreset("spm");
  wizard = wizardIn(await until(wizardIn, "the wizard"));
  wizard.props.setStep(1);
  session.tries = () =>
    requests.filter((p) => p.endsWith("units_2025.json.gz")).length;
  session.failedAfter = (n) => (t) =>
    session.tries() === n &&
    !downloading(t) &&
    FAILED_NOTE.test(wizardIn(t)?.props.householdNote ?? "");
  session.tree = await until(session.failedAfter(1), "the failed bundle");
  return session;
}

// Retry loads the bundle: the household card and the bundle's SPM rate
// come back, and no Retry is left.
async function assertRecovered(session) {
  const tree = await session.until(
    (t) =>
      !downloading(t) && wizardIn(t)?.props.householdNote === undefined,
    "the loaded 2025 bundle",
  );
  assert.equal(session.tries(), 3);
  assert.equal(wizardIn(tree).props.onRetryHousehold, undefined);
  assert.equal(canvasRetry(tree).length, 0);
  const reference = JSON.parse(DATA["reference.json"]);
  const rate = evaluateBundle(
    fixture.bundle,
    reference,
    defaultSpecForPreset("spm", reference),
  ).all_pct;
  const [hero] = find(tree, (n) => n.props?.className === "hero-number");
  assert.equal(text(hero), `${rate.toFixed(2)}%`);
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
      assert.match(text(tree), year === 2018 ? /same result as that reconstruction/ : /original ranking/);
      if (variant === "spm_ce_cash_only") {
        assert.match(text(tree), /purchases made with SNAP/);
        assert.equal(summaryIn(tree).props.variantPresets[variant].label,
          "SPM without imputed in-kind benefits in the CE threshold (fixed band)");
      }
      page.unmount();
    }
    const { page, until } = open(`?variant=${variant}&custom=true&anchor_year=2018`);
    const anchored = await until(summaryIn, "the anchored variant");
    assert.match(text(anchored), /same result as that reconstruction/);
    page.unmount();
  }
});

test("cached 2025 Harmonized SPM discloses only affected historical years, including CSV", async (t) => {
  const { page, until } = open("?year=2025&variant=spm_consistent_2026");
  t.after(() => page.unmount());
  const tree = await until(loaded, "the page");
  const rent = "Local rent adjustments for 2019–2024 are approximate (PolicyEngine/povcalc#60).";
  const subsidy = "Housing subsidies for 2018–2024 keep the values Census capped at its own thresholds (PolicyEngine/povcalc#60).";
  const check = (node) => {
    assert.ok(text(node).includes(rent));
    assert.ok(text(node).includes(subsidy));
  };
  check(tree);
  assert.equal(find(tree, (n) => n.props?.role === "status" && /povcalc#60/.test(text(n))).length, 0);
  const [summary] = find(tree, (n) => n.type?.name === "WizardSummary");
  check(summary.type(summary.props));
  click(/^View data table/)(tree);
  const dataTable = (node) => find(node, (n) => n.type === "table" && text(n).startsWith("Series"))[0];
  const opened = await until(dataTable, "expanded history table");
  const ids = dataTable(opened).props["aria-describedby"].split(" ");
  check(ids.map((id) => find(opened, (n) => n.props?.id === id)[0]));
  click(/^Export Python \/ Stata code/)(tree);
  const drawer = (node) => find(node, (n) => n.props?.className === "drawer")[0];
  const expanded = await until((node) => find(drawer(node), (n) => n.type === "pre").length, "code");
  check(drawer(expanded));

  let csv;
  t.mock.method(URL, "createObjectURL", (blob) => {
    csv = blob.text();
    return "blob:test";
  });
  globalThis.document = { createElement: () => ({ click() {} }) };
  t.after(() => { delete globalThis.document; });
  click(/^Download CSV/)(expanded);
  const rows = (await csv).split("\n");
  const rents = rows.find((row) => row.startsWith("Rent index notice,"));
  assert.match(rents, /^Rent index notice,,"In 2019,/);
  assert.match(rents, /#60\).",$/);
  assert.deepEqual([...rents.matchAll(/"In (\d+),/g)].map((m) => Number(m[1])),
    [2019, 2020, 2021, 2022, 2023, 2024]);
  const subsidies = rows.find((row) => row.startsWith("Housing subsidy notice,"));
  assert.equal(subsidies.match(/"Census caps/g).length, 7);
  assert.match(subsidies, /#60\).",$/);
});

test("mobile cue describes exactly the selected rate's notices", async (t) => {
  globalThis.IntersectionObserver = class {
    constructor(callback) { this.callback = callback; }
    observe() { this.callback([{ isIntersecting: false }]); }
    disconnect() {}
  };
  t.after(() => { delete globalThis.IntersectionObserver; });
  for (const [query, fields] of [
    ["?year=2019&variant=spm_consistent_2026", ["rent_index_notice", "housing_subsidy_notice"]],
    ["?year=2025&variant=spm_anchored_2019_cpi_u", ["housing_subsidy_notice"]],
    ["?year=2025&variant=spm_consistent_2026", []],
  ]) {
    const { page, until } = open(query);
    const sticky = (node) => find(node, (n) => n.props?.className === "pov-mobile-sticky")[0];
    const tree = await until(sticky, "sticky rate");
    const [cue] = find(sticky(tree), (n) => n.type === "span" && text(n) === "Approximate");
    assert.deepEqual(cue?.props["aria-describedby"]?.split(" ") ?? [], fields);
    for (const field of fields) {
      const [notice] = find(tree, (n) => n.props?.id === field);
      assert.match(text(notice), /PolicyEngine\/povcalc#60/);
    }
    page.unmount();
  }
});

test("Inflation discloses Census caps only for displayed sweeps with subsidy flags", async () => {
  const message = "Housing subsidies in these anchored rates keep the values Census capped at its own thresholds (PolicyEngine/povcalc#60).";
  for (const measure of ["spm", "opm"]) {
    for (const base of [2019, 2021]) {
      const { page, until } = open(
        `?tab=inflation&inflation_measure=${measure}&inflation_base=${base}&year=2025`,
      );
      const tree = await until(loaded, "inflation sweep");
      assert.ok(text(tree).includes(`2025 ${measure === "spm" ? "Anchored SPM" : "OPM"} Uprated from ${base}`));
      assert.equal(text(tree).includes(message), measure === "spm");
      page.unmount();
    }
  }
});
