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

import { defaultSpecForPreset, evaluateBundle } from "./engine/povEngine.js";

const data = (name) =>
  readFileSync(new URL(`../public/data/${name}`, import.meta.url), "utf8");
const DATA = {
  "summary.json": data("summary.json"),
  "reference.json": data("reference.json"),
  "admin_benchmarks_2024.json": data("admin_benchmarks_2024.json"),
};
const fixture = JSON.parse(
  readFileSync(
    new URL("../../tests/fixtures/household_bundle.json", import.meta.url),
    "utf8",
  ),
);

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

const { App, mount } = await (async () => {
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
})();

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
function open(search, bundle = () => null) {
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
  const page = mount(App);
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
