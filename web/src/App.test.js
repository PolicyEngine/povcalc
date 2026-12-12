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
import { BUNDLE_YEARS } from "./lib/bundleYears.js";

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

const decompositionYear = (tree) =>
  find(tree, (n) => n.props?.ariaLabel === "Decomposition year")[0];

test("the CPS decomposition offers every CPS year", async (t) => {
  const { page, until } = open("");
  t.after(() => page.unmount());
  const tree = await until(wizardIn, "Explore");
  buttons(tree, /^OPM → SPM$/)[0].props.onClick();
  const select = decompositionYear(await until(decompositionYear, "Decompose"));
  assert.deepEqual(
    select.props.options.map((o) => Number(o.value)),
    [...BUNDLE_YEARS.cps].reverse(),
  );
});

for (const year of BUNDLE_YEARS.microcosm) {
  test(`Microcosm decomposition and exports use bundle year ${year}`, async (t) => {
    const { page, until } = open("");
    t.after(() => page.unmount());
    let tree = await until(wizardIn, "Explore");
    wizardIn(tree).props.onSwitchDataset("microcosm");
    tree = await until(
      (r) => wizardIn(r)?.props.dataset === "microcosm",
      "Microcosm",
    );
    buttons(tree, /^OPM → SPM$/)[0].props.onClick();
    tree = await until(decompositionYear, "Decompose");
    const { options, onValueChange } = decompositionYear(tree).props;
    assert.deepEqual(
      options.map((o) => Number(o.value)),
      [...BUNDLE_YEARS.microcosm].reverse(),
    );
    onValueChange(String(year));
    buttons(tree, /^Explore$/)[0].props.onClick();
    tree = await until(wizardIn, "Explore");
    buttons(tree, /^Export Python \/ Stata code/)[0].props.onClick();
    const checkExport = (root) => {
      const [code] = find(root, (n) => n.props?.className === "code-box");
      assert.deepEqual(text(code).match(/units_microcosm_\d+\.json\.gz/g), [
        `units_microcosm_${year}.json.gz`,
      ]);
    };
    tree = await until((r) => buttons(r, /^Python$/).length, "Python export");
    checkExport(tree);
    buttons(tree, /^Stata$/)[0].props.onClick();
    tree = await until(
      (r) => buttons(r, /^Stata$/)[0]?.props.className === "active",
      "Stata export",
    );
    checkExport(tree);
  });
}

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
