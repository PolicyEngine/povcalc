// Guard for the US/UK switch: without ?country=uk, Root renders the US App
// exactly as main.jsx did, never evaluates the UK module and never fetches
// anything under /uk/. Uses the App.test.js pattern: esbuild compiles the
// real Root.jsx and App.jsx with a small hook runtime in place of React.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { build } from "esbuild";

const data = (name) =>
  readFileSync(new URL(`../public/data/${name}`, import.meta.url), "utf8");
const DATA = {
  "summary.json": data("summary.json"),
  "reference.json": data("reference.json"),
  "admin_benchmarks_2024.json": data("admin_benchmarks_2024.json"),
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
export function useCallback(fn, deps) {
  return useMemo(() => fn, deps);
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
export const Suspense = "Suspense";
export function lazy(factory) {
  function Lazy() { return null; }
  Lazy.factory = factory;
  return Lazy;
}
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
export default {
  createElement, Fragment, Suspense, lazy, useCallback, useEffect, useMemo,
  useRef, useState,
};
`;

const result = await build({
  stdin: {
    contents:
      'export { default as Root } from "./Root.jsx";\n' +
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
      // The UK entry marks that it was evaluated, so the test can tell
      // whether the US path ever loaded it.
      b.onResolve({ filter: /uk\/index\.jsx$/ }, () => ({
        path: "uk-entry", namespace: "stub",
      }));
      b.onLoad({ filter: /.*/, namespace: "stub" }, (a) => ({
        loader: "js",
        contents: a.path === "react"
          ? RUNTIME
          : a.path === "uk-entry"
            ? "globalThis.__povcalcUkLoaded = true;\n" +
              "export default function UkEntry() { return null; }"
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
const { Root, App, mount } = await import(
  `data:text/javascript;base64,${code}`
);

function installWindow(search) {
  const requests = [];
  globalThis.fetch = async (url) => {
    const path = String(url).split("?")[0];
    requests.push(String(url));
    const name = path.split("/").pop();
    if (!path.includes("/uk/") && DATA[name]) {
      return new Response(DATA[name], { status: 200 });
    }
    return new Response("", { status: 404 });
  };
  globalThis.window = {
    location: {
      pathname: "/",
      search,
      href: `http://localhost/${search}`,
      assign() {},
    },
    history: {
      replaceState(_state, _title, url) {
        const query = url.includes("?") ? url.slice(url.indexOf("?")) : "";
        window.location.search = query;
      },
    },
  };
  return requests;
}

async function settle(page, check) {
  for (let i = 0; i < 400; i += 1) {
    if (page.error) throw page.error;
    if (page.tree && check(page.tree)) return page.tree;
    await new Promise((resolve) => setTimeout(resolve, 5));
  }
  assert.fail("timed out");
}

const hasToolBar = (node) => {
  if (node == null || typeof node !== "object") return false;
  if (Array.isArray(node)) return node.some(hasToolBar);
  if (node.props?.className === "pov-tool-bar") return true;
  return hasToolBar(node.props?.children);
};

test("with no country parameter Root renders the US App", async () => {
  delete globalThis.__povcalcUkLoaded;
  for (const search of ["", "?preset=spm&year=2024", "?country=fr"]) {
    const requests = installWindow(search);
    const root = mount(Root);
    assert.equal(root.error, null);
    assert.equal(root.tree.type, App, `${search || "(none)"} renders App`);
    // Run the App it renders until its data has loaded: nothing it asks
    // for is under /uk/, and the UK module was never evaluated.
    const app = mount(root.tree.type);
    await settle(app, hasToolBar);
    app.unmount();
    assert.ok(requests.length > 0);
    assert.deepEqual(
      requests.filter((u) => u.includes("/uk/")),
      [],
      `${search || "(none)"} requests nothing under /uk/`,
    );
    assert.equal(globalThis.__povcalcUkLoaded, undefined);
  }
});

test("?country=uk renders the lazy UK entry inside Suspense", async () => {
  delete globalThis.__povcalcUkLoaded;
  installWindow("?country=uk&preset=hbai_relative_bhc");
  const root = mount(Root);
  assert.equal(root.error, null);
  assert.equal(root.tree.type, "Suspense");
  assert.ok(root.tree.props.fallback, "a loading fallback is shown");
  const [entry] = root.tree.props.children;
  assert.equal(typeof entry.type.factory, "function");
  // The lazy factory loads the UK module only when called.
  assert.equal(globalThis.__povcalcUkLoaded, undefined);
  const mod = await entry.type.factory();
  assert.equal(typeof mod.default, "function");
  assert.equal(globalThis.__povcalcUkLoaded, true);
});
