// UkEntry: wires the UK engine and data fetchers into UkApp. Root loads
// this module lazily, so the US page never downloads it.
//
// Data location: in the dev server only (import.meta.env.DEV), the app
// first asks for data/uk/local/summary.json, the gitignored folder the
// local real-data build writes (design Amendment A1.5). If that answers
// with a UK summary, every UK data URL is taken from data/uk/local/ and a
// "Local Microcosm UK data" badge replaces the synthetic banner. Otherwise,
// and always in production builds, the committed files are used.
import React, { useEffect, useState } from "react";
import { fetchGzipJson } from "../engine/povEngine.js";
import * as ukEngine from "./engine/ukEngine.js";
import * as ukDecompose from "./engine/ukDecompose.js";
import * as ukPresets from "./lib/ukPresets.js";
import * as ukBundleYears from "./lib/ukBundleYears.js";
import * as ukScenarioQuery from "./lib/ukScenarioQuery.js";
import * as ukSnippets from "./lib/ukSnippets.js";
import * as ukDataVersion from "./lib/ukDataVersion.js";
import { fiscalYearLabel } from "./lib/ukData.js";
import UkApp from "./UkApp.jsx";
// Styles: the shell and tokens, the shared primitives, then each tab's
// own stylesheet. Only this file imports CSS (component imports would
// break the esbuild test bundle). The glob picks up every
// components/*.css that exists, so a tab without one needs no placeholder.
import "./uk.css";
import "./ui/ui.css";
import.meta.glob("./components/*.css", { eager: true });

// Short labels for the preset buttons in the tool row; the full label of
// every preset comes from the engine with its share from the data.
const TOP_SHORT_LABELS = {
  hbai_relative_ahc: "Relative AHC",
  hbai_relative_bhc: "Relative BHC",
  hbai_absolute_ahc: "Absolute AHC",
  hbai_absolute_bhc: "Absolute BHC",
  hbai_absolute_fye2011_ahc: "Absolute AHC (FYE 2011)",
  hbai_absolute_fye2011_bhc: "Absolute BHC (FYE 2011)",
  scotland2017_relative: "Scotland 2017",
  smc_style: "SMC-style",
  mis_below: "Below MIS",
};

function resolveLabel(preset, key, refData) {
  const label = preset?.label;
  if (typeof label === "function") {
    try {
      return label(refData);
    } catch {
      return null;
    }
  }
  return typeof label === "string" ? label : null;
}

/**
 * The engine adapter UkApp expects (see the comment at the top of
 * UkApp.jsx), built from the UK engine modules. Exported for tests.
 */
export function createUkEngine({
  engine = ukEngine,
  decompose = ukDecompose,
  presets = ukPresets,
  bundleYears = ukBundleYears,
  query = ukScenarioQuery,
  snippets = ukSnippets,
} = {}) {
  const presetTable = presets.UK_PRESETS || {};
  const meta = engine.UK_PRESET_META || {};
  const description = (key) => {
    const approx = meta[key]?.approximation;
    return typeof approx === "string" ? approx : undefined;
  };
  const wrap = (fn) =>
    typeof fn === "function"
      ? (bundle, refData, opts = {}) =>
          fn(bundle, refData, { bundlesByYear: opts.bundlesByYear ?? null })
      : undefined;
  return {
    presets: presetTable,
    resolvePresets(refData) {
      return Object.fromEntries(
        Object.entries(presetTable).map(([key, p]) => [
          key,
          {
            key,
            group: p.group,
            approximation: p.approximation,
            label: resolveLabel(p, key, refData) || key,
            description: description(key),
          },
        ]),
      );
    },
    topPresets: (presets.UK_TOP_PRESETS || []).map((k) => [
      k,
      TOP_SHORT_LABELS[k] || k,
    ]),
    defaultPreset: presets.UK_DEFAULT_PRESET,
    defaultYear: bundleYears.UK_DEFAULT_YEAR,
    bundleYears: [...(bundleYears.UK_BUNDLE_YEARS || [])],
    defaultSpec: (key, refData) => engine.defaultUkSpecForPreset(key, refData),
    matchPreset: (spec, basePreset, refData) =>
      engine.ukPresetWithFields(spec, refData, basePreset),
    normalizeSpec: (spec, refData) => engine.normalizeUkSpec(spec, refData),
    evaluate: (bundle, spec, refData, opts = {}) =>
      engine.evaluateUkBundle(bundle, spec, refData, {
        bundlesByYear: opts.bundlesByYear ?? null,
      }),
    buildQuery: ({ spec, activePreset, basePreset, year, refData }) =>
      query.buildUkScenarioQuery(
        spec,
        activePreset || basePreset,
        year,
        refData,
      ),
    parseQuery(search, refData) {
      const parsed = query.parseUkScenarioQuery(search, refData);
      if (!parsed) return null;
      return {
        spec: parsed.spec,
        activePreset: parsed.customised ? null : parsed.preset,
        basePreset: parsed.preset,
        year: parsed.year,
        notices: parsed.notices || [],
      };
    },
    pythonSnippet: snippets.generateUkPythonSnippet
      ? (spec, year, refData, preset) =>
          snippets.generateUkPythonSnippet(spec, preset, year, refData)
      : undefined,
    stataSnippet: snippets.generateUkStataSnippet
      ? (spec, year, refData, preset) =>
          snippets.generateUkStataSnippet(
            spec, preset, year, refData, fiscalYearLabel(year),
          )
      : undefined,
    decompose: {
      bridge: wrap(decompose.bhcToAhcBridge),
      shapley: wrap(decompose.shapleyHbaiToSmc),
      waterfall: wrap(decompose.taxBenefitWaterfall),
    },
  };
}

const VERSION = ukDataVersion.UK_DATA_VERSION;

/** Fetchers for the committed or the local data folder. */
export function createUkFetchers(base, { local = false } = {}) {
  const dataUrl = (file) =>
    ukBundleYears.ukDataUrl
      ? ukBundleYears.ukDataUrl(base, file, VERSION, { local })
      : `${base}data/uk/${local ? "local/" : ""}${file}?v=${VERSION}`;
  return {
    async fetchJson(file) {
      const r = await fetch(dataUrl(file));
      if (!r.ok) throw new Error(`${file}: HTTP ${r.status}`);
      return r.json();
    },
    fetchBundle(kind, year, { signal, onProgress } = {}) {
      const url = ukBundleYears.ukBundleUrl(
        base,
        local ? "local" : kind,
        year,
        VERSION,
      );
      return fetchGzipJson(url, onProgress, signal);
    },
  };
}

// The dev server answers a missing file with index.html (status 200), so
// the probe parses the body and checks that it is a UK summary.
async function probeLocalData(base) {
  try {
    const r = await fetch(`${base}data/uk/local/summary.json`, {
      cache: "no-store",
    });
    if (!r.ok) return false;
    const doc = JSON.parse(await r.text());
    return Boolean(
      doc && typeof doc === "object" && (doc.country === "uk" || doc.presets),
    );
  } catch {
    return false;
  }
}

const ENGINE = createUkEngine();

export default function UkEntry() {
  const base = import.meta.env.BASE_URL || "/";
  const dev = Boolean(import.meta.env.DEV);
  const [local, setLocal] = useState(dev ? null : false);
  useEffect(() => {
    if (!dev) return undefined;
    let cancelled = false;
    probeLocalData(base).then((found) => {
      if (!cancelled) setLocal(found);
    });
    return () => {
      cancelled = true;
    };
  }, []);
  if (local === null) {
    return (
      <div className="pov-shell">
        <div className="pov-loading-screen" role="status" aria-live="polite">
          <div className="pov-spinner lg" />
          <div>Loading the UK poverty workbench…</div>
        </div>
      </div>
    );
  }
  const fetchers = createUkFetchers(base, { local });
  return (
    <UkApp
      engine={ENGINE}
      fetchJson={fetchers.fetchJson}
      fetchBundle={fetchers.fetchBundle}
      dataMode={local ? "local" : "committed"}
    />
  );
}
