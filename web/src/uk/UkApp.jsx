// The UK poverty workbench. Mirrors the US App: summary and reference
// tables load first, then microdata bundles year by year; named measures
// read their build-time results from summary.json and anything custom is
// evaluated live in the browser on the loaded bundle.
//
// UkApp takes its engine and fetchers as props (see uk/index.jsx), so the
// tests run it with stubs. The ``engine`` prop is this adapter:
//   presets               {key: {label, description?}}   (UK_PRESETS)
//   topPresets            [[key, label], ...]             (UK_TOP_PRESETS)
//   bundleYears           [year, ...]                     (UK_BUNDLE_YEARS)
//   defaultPreset         preset key opened with no link
//   defaultSpec(key, ref) -> spec
//   normalizeSpec(spec, ref) -> {spec, notices}
//   evaluate(bundle, spec, ref, {bundlesByYear}) -> result (design 4.3)
//   buildQuery({spec, activePreset, basePreset, year, refData}) -> string
//   parseQuery(search, ref) -> {spec, activePreset, basePreset, year,
//                               notices} | null
//   pythonSnippet(spec, year, ref) -> string
//   stataSnippet(spec, year, ref) -> string (throws with the refusal)
//   decompose.{bridge, shapley, waterfall, marginal, trend}
//                          (bundle, ref, {bundlesByYear, year}) -> block
// fetchJson(name) loads "summary.json" or "reference.json";
// fetchBundle(kind, year, {signal, onProgress}) loads one unit bundle.
import React, { useEffect, useMemo, useRef, useState } from "react";
import { PolicyEngineShell } from "@policyengine/ui-kit/layout";
import { PeSelect } from "../components/PeSelect.jsx";
import { CountrySwitch } from "../components/CountrySwitch.jsx";
import { bundleState, loadBundleYears } from "../lib/bundleLoader.js";
import { UkBreakdowns, UkTrend } from "./components/UkBreakdowns.jsx";
import { UkCodeExport } from "./components/UkCodeExport.jsx";
import { UkControls } from "./components/UkControls.jsx";
import {
  DATA_MODE_LABELS,
  UkDataBanner,
  dataModeFor,
} from "./components/UkDataBanner.jsx";
import { DECOMP_MODES, UkDecompose } from "./components/UkDecompose.jsx";
import {
  UkHeadline,
  UkTwinBasis,
  universeGroup,
} from "./components/UkHeadline.jsx";
import { INFLATION_ANCHORS, UkInflation } from "./components/UkInflation.jsx";
import { UkMethods } from "./components/UkMethods.jsx";
import { UkReference } from "./components/UkReference.jsx";
import { UkVerification } from "./components/UkVerification.jsx";
import { benchmarkRows } from "./components/UkBenchmarkTable.jsx";
import { indexLabel } from "./lib/ukDisplay.js";
import { UkOverview } from "./components/UkOverview.jsx";
import {
  UkWizard,
  UkWizardSummary,
  UK_WIZARD_STEPS,
} from "./components/UkWizard.jsx";
import {
  UK_BREAKDOWNS,
  UK_GROUPS,
  fiscalYearLabel,
  housingCompanion,
  isApproximationSpec,
  isFiniteNumber,
  presetLabel,
  publishedBundles,
  publishedComparator,
  publishedContext,
  publishedSeries,
  recordSource,
  summaryResult,
  summaryYears,
} from "./components/ukData.jsx";

export const UK_TABS = [
  ["overview", "Overview"],
  ["explore", "Explore"],
  ["decompose", "Decompose"],
  ["inflation", "Inflation and anchors"],
  ["verification", "Verification"],
  ["reference", "Targets and reference"],
  ["methods", "Methods"],
];

// View state the link carries beside the measure; defaults are omitted.
const VIEW_PARAMS = {
  // The overview is the landing page; a link that carries a measure but
  // no tab opens Explore (parseUkView).
  tab: { def: "overview", values: UK_TABS.map(([id]) => id) },
  breakdown: { def: "group", values: UK_BREAKDOWNS.map((b) => b.id) },
  decomp: { def: "bridge", values: DECOMP_MODES.map(([id]) => id) },
  dgroup: { def: "all", values: UK_GROUPS.map((g) => g.id) },
  // FYE 2011 by default: over 14 years the choice of index visibly moves
  // the line, which is what this tab is for.
  inf_anchor: { def: "fye2011", values: INFLATION_ANCHORS.map(([id]) => id) },
  inf_basis: { def: "ahc", values: ["bhc", "ahc"] },
};

/** View parameters from a query string, each checked against its values. */
export function parseUkView(search) {
  const params = new URLSearchParams(search || "");
  const out = {};
  for (const [k, { def, values }] of Object.entries(VIEW_PARAMS)) {
    const v = params.get(k);
    out[k] = v && values.includes(v) ? v : def;
  }
  if (!params.get("tab") && hasScenario(search)) out.tab = "explore";
  return out;
}

/** Whether a link carries a scenario (anything beyond country=uk). */
function hasScenario(search) {
  const params = new URLSearchParams(search || "");
  return [...params.keys()].some((k) => k !== "country" && !(k in VIEW_PARAMS));
}

function errorText(err) {
  return String(err?.message || err);
}

const DEFAULT_PRESET = "hbai_relative_ahc";

export default function UkApp({
  engine,
  fetchJson,
  fetchBundle,
  dataMode = "committed",
}) {
  const [refData, setRefData] = useState(null);
  // Preset labels read their shares from the reference data.
  const presets = useMemo(() => {
    if (refData && typeof engine.resolvePresets === "function") {
      try {
        return engine.resolvePresets(refData);
      } catch {
        // Fall back to the unresolved presets (keys and metadata).
      }
    }
    return engine.presets || {};
  }, [refData]);
  const defaultPreset =
    engine.defaultPreset && presets[engine.defaultPreset]
      ? engine.defaultPreset
      : presets[DEFAULT_PRESET]
        ? DEFAULT_PRESET
        : Object.keys(presets)[0] || null;

  const [tab, setTab] = useState(VIEW_PARAMS.tab.def);
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState(null);
  const [year, setYear] = useState(null);
  const [bundles, setBundles] = useState({});
  const [bundleErrors, setBundleErrors] = useState({});
  const [loadProgress, setLoadProgress] = useState(null);
  const [bundleRetry, setBundleRetry] = useState(0);
  const loadedYearsRef = useRef(new Set());

  const [activePreset, setActivePreset] = useState(defaultPreset);
  const [basePreset, setBasePreset] = useState(defaultPreset);
  const [spec, setSpec] = useState(null);
  const [linkNotices, setLinkNotices] = useState([]);
  const [configMode, setConfigMode] = useState("guided");
  const [wizardStep, setWizardStep] = useState(0);
  const [wizardComplete, setWizardComplete] = useState(false);
  const [openGroups, setOpenGroups] = useState(() => new Set());
  const [breakdown, setBreakdown] = useState("group");
  const [decompMode, setDecompMode] = useState("bridge");
  const [decompGroup, setDecompGroup] = useState("all");
  const [overviewGeo, setOverviewGeo] = useState("country");
  const [flaggedOnly, setFlaggedOnly] = useState(false);
  const [infAnchor, setInfAnchor] = useState(VIEW_PARAMS.inf_anchor.def);
  const [infBasis, setInfBasis] = useState("ahc");
  const [showCode, setShowCode] = useState(false);
  const [codeTab, setCodeTab] = useState("python");
  const [copied, setCopied] = useState(false);
  const [copyLinkStatus, setCopyLinkStatus] = useState("idle");

  const published = useMemo(() => publishedBundles(refData), [refData]);
  const bundleKind = published.years.length ? published.kind : "synthetic";
  const bundleYears = published.years.length
    ? published.years
    : [...(engine.bundleYears || [])];
  const years = useMemo(
    () => summaryYears(summary, bundleYears),
    [summary, bundleYears.join(",")],
  );
  const mode = dataModeFor({ dataMode, summary, published });
  const dataLabel = DATA_MODE_LABELS[mode];

  // Summary and reference tables first, then the link, then bundles.
  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchJson("summary.json"), fetchJson("reference.json")])
      .then(([sum, ref]) => {
        if (cancelled) return;
        const search = window.location.search;
        let parsed = null;
        try {
          parsed = engine.parseQuery ? engine.parseQuery(search, ref) : null;
        } catch (err) {
          parsed = { notices: [errorText(err)] };
        }
        const view = parseUkView(search);
        setTab(view.tab);
        setBreakdown(view.breakdown);
        setDecompMode(view.decomp);
        setDecompGroup(view.dgroup);
        setInfAnchor(view.inf_anchor);
        setInfBasis(view.inf_basis);
        const refPublished = publishedBundles(ref);
        const yearsAvailable = summaryYears(
          sum,
          refPublished.years.length ? refPublished.years : engine.bundleYears,
        );
        const fallbackYear =
          [sum?.default_year, sum?.base_year].find((y) =>
            yearsAvailable.includes(Number(y)),
          ) ?? yearsAvailable[0];
        const linkYear = Number(parsed?.year);
        setYear(
          yearsAvailable.includes(linkYear) ? linkYear : Number(fallbackYear),
        );
        const preset =
          parsed && "activePreset" in parsed
            ? parsed.activePreset ?? null
            : defaultPreset;
        setActivePreset(preset);
        setBasePreset(parsed?.basePreset ?? preset ?? defaultPreset);
        setSpec(parsed?.spec ?? engine.defaultSpec(preset || defaultPreset, ref));
        const notices = [
          ...(Array.isArray(parsed?.notices) ? parsed.notices : []),
          ...(parsed?.notice ? [parsed.notice] : []),
        ];
        if (parsed?.year != null && !yearsAvailable.includes(linkYear)) {
          notices.push(
            `The link asks for ${parsed.year}, which has no UK data; showing ${fiscalYearLabel(fallbackYear, sum)}.`,
          );
        }
        setLinkNotices(notices);
        if (hasScenario(search)) setWizardComplete(true);
        setSummary(sum);
        setRefData(ref);
      })
      .catch((err) => {
        if (!cancelled) setError(errorText(err));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!summary || !refData || year === null) return;
    const order = [year, ...bundleYears.filter((y) => y !== year)].filter(
      (y) => bundleYears.includes(y) && !loadedYearsRef.current.has(y),
    );
    if (!order.length) return;
    const controller = new AbortController();
    (async () => {
      await loadBundleYears(
        order,
        (yr, signal) =>
          fetchBundle(bundleKind, yr, {
            signal,
            onProgress: (p) => {
              if (!signal.aborted) setLoadProgress({ activeYear: yr, ...p });
            },
          }),
        {
          signal: controller.signal,
          onStart: (yr) => {
            setLoadProgress({ activeYear: yr, stage: "downloading", pct: 0 });
            setBundleErrors((prev) =>
              prev[yr] ? { ...prev, [yr]: null } : prev,
            );
          },
          onLoaded: (yr, b) => {
            loadedYearsRef.current.add(yr);
            setBundles((prev) => ({ ...prev, [yr]: b }));
          },
          onFailed: (yr, err) => {
            setBundleErrors((prev) => ({ ...prev, [yr]: errorText(err) }));
          },
        },
      );
      if (!controller.signal.aborted) setLoadProgress(null);
    })();
    return () => controller.abort();
  }, [summary, refData, bundleKind, bundleRetry]);

  const normalized = useMemo(() => {
    if (!spec || !refData) return null;
    try {
      const out = engine.normalizeSpec
        ? engine.normalizeSpec(spec, refData)
        : { spec, notices: [] };
      return { spec: out?.spec || spec, notices: out?.notices || [] };
    } catch (err) {
      return { spec, notices: [errorText(err)] };
    }
  }, [spec, refData]);

  const evaluate = (bundle, s) => {
    if (!bundle || !s) return { result: null, error: null };
    try {
      const result = engine.evaluate(bundle, s, refData, {
        bundlesByYear: bundles,
      });
      // The engine reports a spec it cannot evaluate on this bundle as
      // available: false with a notice, where Python raises.
      if (result && result.available === false) {
        return {
          result: null,
          error: result.unavailable_notice || "unavailable on this bundle",
        };
      }
      return { result, error: null };
    } catch (err) {
      return { result: null, error: errorText(err) };
    }
  };
  const evaluatePreset = (key, yr) => {
    const fromSummary = summaryResult(summary, yr, key);
    if (fromSummary) return fromSummary;
    if (!bundles[yr] || !presets[key]) return null;
    try {
      const s = engine.defaultSpec(key, refData);
      const n = engine.normalizeSpec ? engine.normalizeSpec(s, refData).spec : s;
      return evaluate(bundles[yr], n).result;
    } catch {
      return null;
    }
  };

  const live = useMemo(
    () =>
      normalized && bundles[year]
        ? evaluate(bundles[year], normalized.spec)
        : null,
    [normalized, bundles, year],
  );
  const named = activePreset ? summaryResult(summary, year, activePreset) : null;
  const headline = named || live?.result || null;
  const headlineOrigin = named
    ? `Named measure, computed at build time on ${dataLabel}.`
    : `Computed live in your browser on ${dataLabel}.`;

  const fyLabel = fiscalYearLabel(year, summary, bundles[year]);
  const group = universeGroup(spec?.universe);
  const groupLabel = UK_GROUPS.find((g) => g.id === group)?.label || "All people";
  const groupKey = UK_GROUPS.find((g) => g.id === group)?.key || "all_pct";
  const comparator = activePreset
    ? publishedComparator(refData, activePreset, year, group, fyLabel)
    : null;
  const comparatorContext = activePreset
    ? publishedContext(refData, activePreset, year, group, fyLabel)
    : null;
  const bundleStatus =
    year === null ? "loading" : bundleState(year, bundles, bundleErrors);
  const failedYears = bundleYears.filter(
    (y) => bundleState(y, bundles, bundleErrors) === "failed",
  );

  const basisApplicable =
    spec &&
    (spec.threshold_structure || "median_share") === "median_share" &&
    (spec.housing_costs === "none" || spec.housing_costs === "hbai");
  const twin = useMemo(() => {
    if (!basisApplicable || !normalized) return null;
    const active = spec.housing_costs === "hbai" ? "ahc" : "bhc";
    const out = { active, pending: !bundles[year] };
    for (const [id, hc, toAhc] of [
      ["bhc", "none", false],
      ["ahc", "hbai", true],
    ]) {
      if (id === active) {
        out[id] = headline;
        continue;
      }
      const comp = activePreset
        ? housingCompanion(activePreset, presets, toAhc)
        : null;
      out[id] = comp
        ? evaluatePreset(comp, year)
        : evaluate(bundles[year], { ...normalized.spec, housing_costs: hc })
            .result;
    }
    return out;
  }, [basisApplicable, normalized, bundles, year, headline, activePreset, summary]);

  const trendValues = useMemo(
    () =>
      years.map((y) => {
        const r =
          (activePreset && summaryResult(summary, y, activePreset)) ||
          (normalized && bundles[y]
            ? evaluate(bundles[y], normalized.spec).result
            : null);
        return r && isFiniteNumber(r[groupKey]) ? r[groupKey] : null;
      }),
    [years, activePreset, summary, normalized, bundles, groupKey],
  );
  const pubSeries = publishedSeries(refData, activePreset || basePreset, group);

  const shareOptions = useMemo(() => {
    if (!refData) return { median: [], budget: [] };
    const shares = new Set();
    const budget = new Set();
    for (const key of Object.keys(presets)) {
      try {
        const s = engine.defaultSpec(key, refData);
        if ((s.threshold_structure || "median_share") === "median_share") {
          if (isFiniteNumber(s.median_share)) shares.add(s.median_share);
        } else if (s.threshold_structure === "budget_standard") {
          if (isFiniteNumber(s.budget_share)) budget.add(s.budget_share);
        }
      } catch {
        // A preset the engine cannot build offers no chip.
      }
    }
    return {
      median: [...shares].sort((a, b) => a - b),
      budget: [...budget].sort((a, b) => a - b),
    };
  }, [refData]);

  const decomposition = useMemo(() => {
    if (tab !== "decompose" || !summary) return { data: {}, origins: {} };
    const y = String(year);
    const fromSummary = {
      bridge: summary.bhc_to_ahc_bridges?.[y] ?? summary.bhc_to_ahc_bridge?.[y],
      shapley: summary.shapley_hbai_to_smc?.[y],
      waterfall:
        summary.tax_benefit_waterfalls?.[y] ?? summary.tax_benefit_waterfall?.[y],
      marginal:
        summary.marginal_element_effects?.[y] ??
        summary.uk_marginal_element_effects?.[y],
      trend: summary.trend_divergence ?? summary.uk_trend_divergence,
    };
    const data = {};
    const origins = {};
    for (const [k, block] of Object.entries(fromSummary)) {
      if (block) {
        data[k] = block;
        origins[k] = `Computed at build time on ${dataLabel}.`;
        continue;
      }
      const fn = engine.decompose?.[k];
      if (typeof fn === "function" && bundles[year]) {
        try {
          data[k] = fn(bundles[year], refData, { bundlesByYear: bundles, year });
          origins[k] = `Computed live in your browser on ${dataLabel}.`;
        } catch (err) {
          origins[k] = `Could not compute: ${errorText(err)}`;
        }
      }
    }
    return { data, origins };
  }, [tab, year, summary, bundles, refData, dataLabel]);

  const inflation = useMemo(() => {
    if (tab !== "inflation" || !refData) return { rows: [] };
    const y = String(year);
    const indices = refData.inflation_indices || {};
    const anchorYear = refData.medians_and_lines?.anchor_year?.[infAnchor];
    const rowMeta = (idx) => {
      const series = indices[idx]?.[infBasis] || {};
      const from = series[String(anchorYear)];
      const to = series[y];
      const projectionFrom = indices[idx]?.projection_from;
      return {
        index: idx,
        label: indexLabel(idx),
        title: indices[idx]?.label || null,
        factor: isFiniteNumber(from) && isFiniteNumber(to) && from ? to / from : null,
        projection: isFiniteNumber(projectionFrom) && Number(year) >= projectionFrom,
      };
    };
    const sweep = summary?.inflation_sweeps?.[infAnchor]?.[infBasis]?.[y];
    let rows;
    let origin;
    if (Array.isArray(sweep) && sweep.length) {
      rows = sweep.map((r) => ({ ...r, ...rowMeta(r.inflation_index) }));
      origin = `Computed at build time on ${dataLabel}.`;
    } else if (bundles[year]) {
      const suffix = infAnchor === "fye2011" ? `fye2011_${infBasis}` : infBasis;
      const key = `hbai_absolute_${suffix}`;
      let base = null;
      try {
        base = presets[key]
          ? engine.defaultSpec(key, refData)
          : {
              ...engine.defaultSpec(defaultPreset, refData),
              anchor: infAnchor,
              housing_costs: infBasis === "ahc" ? "hbai" : "none",
            };
      } catch {
        base = null;
      }
      rows = Object.keys(indices).map((idx) => {
        const s = { ...base, inflation_index: idx };
        const n = engine.normalizeSpec ? engine.normalizeSpec(s, refData).spec : s;
        const r = base ? evaluate(bundles[year], n).result : null;
        return { ...(r || {}), ...rowMeta(idx) };
      });
      origin = `Computed live in your browser on ${dataLabel}.`;
    } else {
      rows = Object.keys(indices).map(rowMeta);
      origin = null;
    }
    const relative = evaluatePreset(`hbai_relative_${infBasis}`, year);
    const indexSources = Object.fromEntries(
      Object.keys(indices)
        .map((idx) => [idx, recordSource(indices[idx])])
        .filter(([, s]) => s),
    );
    return { rows, origin, relative, indexSources };
  }, [tab, refData, summary, bundles, year, infAnchor, infBasis, dataLabel]);

  // The link always reflects the page: measure, year and view.
  useEffect(() => {
    if (!spec || !refData || year === null) return;
    let qs = "";
    try {
      qs = engine.buildQuery
        ? engine.buildQuery({ spec, activePreset, basePreset, year, refData })
        : "";
    } catch {
      qs = "";
    }
    const params = new URLSearchParams(String(qs || "").replace(/^\?/, ""));
    if (!engine.buildQuery) {
      if (activePreset) params.set("preset", activePreset);
      params.set("year", String(year));
    }
    params.delete("country");
    const view = {
      tab,
      breakdown,
      decomp: decompMode,
      dgroup: decompGroup,
      inf_anchor: infAnchor,
      inf_basis: infBasis,
    };
    for (const [k, v] of Object.entries(view)) {
      // The tab is always written: the link carries a measure, which
      // without a tab would open Explore.
      if (k === "tab" || v !== VIEW_PARAMS[k].def) params.set(k, v);
      else params.delete(k);
    }
    const rest = params.toString();
    const next = `${window.location.pathname}?country=uk${rest ? `&${rest}` : ""}`;
    const current = `${window.location.pathname}${window.location.search}`;
    if (next !== current) window.history.replaceState(null, "", next);
  }, [
    spec, activePreset, basePreset, year, refData, tab, breakdown, decompMode,
    decompGroup, infAnchor, infBasis,
  ]);

  const code = useMemo(() => {
    if (!showCode || !normalized) return { python: null, stata: null };
    const run = (fn) => {
      if (typeof fn !== "function") return null;
      try {
        const out = fn(normalized.spec, year, refData, activePreset || basePreset);
        if (out && typeof out === "object") return out;
        return out ? { text: String(out) } : null;
      } catch (err) {
        return { refusal: errorText(err) };
      }
    };
    return { python: run(engine.pythonSnippet), stata: run(engine.stataSnippet) };
  }, [showCode, normalized, year, refData, activePreset, basePreset]);

  const selectPreset = (key) => {
    setActivePreset(key);
    setBasePreset(key);
    setSpec(engine.defaultSpec(key, refData));
  };
  const updateField = (field, value) => {
    setActivePreset(null);
    setSpec((prev) => ({ ...prev, [field]: value }));
  };
  const setBasis = (toAhc) => {
    const comp = activePreset
      ? housingCompanion(activePreset, presets, toAhc)
      : null;
    if (comp) selectPreset(comp);
    else updateField("housing_costs", toAhc ? "hbai" : "none");
  };
  const resetWizard = () => {
    selectPreset(defaultPreset);
    setWizardStep(0);
    setWizardComplete(false);
  };
  const toggleGroup = (k) =>
    setOpenGroups((prev) => {
      const next = new Set(prev);
      if (next.has(k)) next.delete(k);
      else next.add(k);
      return next;
    });
  const copyShareLink = () => {
    globalThis.navigator?.clipboard?.writeText(window.location.href);
    setCopyLinkStatus("copied");
    setTimeout(() => setCopyLinkStatus("idle"), 1600);
  };
  const copyCode = (text) => {
    globalThis.navigator?.clipboard?.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };
  const retryBundles = () => setBundleRetry((n) => n + 1);

  if (error) {
    return (
      <PolicyEngineShell country="uk">
        <div className="pov-shell">
          <p role="alert">Failed to load the UK data: {error}</p>
        </div>
      </PolicyEngineShell>
    );
  }
  if (!summary || !refData || !spec || year === null) {
    return (
      <PolicyEngineShell country="uk">
        <div className="pov-shell">
          <div className="pov-loading-screen" role="status" aria-live="polite">
            <div className="pov-spinner lg" />
            <div>Loading the UK poverty workbench…</div>
          </div>
        </div>
      </PolicyEngineShell>
    );
  }

  const notices = [...new Set(normalized?.notices || [])];
  const approximation = headline?.approximation ?? isApproximationSpec(spec);
  const codes = bundles[year]?.codes || summary.codes || null;
  const measureLabel = activePreset
    ? presetLabel(presets, activePreset)
    : `Custom measure${basePreset ? ` (from ${presetLabel(presets, basePreset)})` : ""}`;
  const topPresets = (engine.topPresets || []).map((p) =>
    Array.isArray(p) ? p : [p, presetLabel(presets, p)],
  );
  const topKeys = new Set(topPresets.map(([k]) => k));

  return (
    <PolicyEngineShell country="uk">
      <div className="pov-tool-bar">
        <div className="pov-tool-bar-inner">
          <div className="pov-tool-title">Poverty Explorer</div>
          <CountrySwitch country="uk" />
          <nav className="pov-nav" aria-label="UK Poverty Explorer">
            {UK_TABS.map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`pov-nav-link ${tab === id ? "active" : ""}`}
                aria-current={tab === id ? "page" : undefined}
                onClick={() => setTab(id)}
              >
                {label}
              </button>
            ))}
            <a
              className="pov-code-pill"
              href="https://github.com/PolicyEngine/povcalc"
              target="_blank"
              rel="noopener noreferrer"
            >
              Code
            </a>
          </nav>
        </div>
      </div>

      <div className="pov-shell uk-shell">
        <UkDataBanner mode={mode} />

        {linkNotices.length > 0 && (
          <div
            className="pov-progress-banner uk-link-notice"
            role="status"
            style={{ justifyContent: "space-between" }}
          >
            <span>{linkNotices.join(" ")}</span>
            <button
              type="button"
              className="text-btn"
              onClick={() => setLinkNotices([])}
            >
              Dismiss
            </button>
          </div>
        )}

        {tab === "overview" && (
          <>
            <div className="action-bar">
              <div className="inline-controls" />
              <div className="inline-controls">
                <span className="section-title" style={{ margin: 0 }}>
                  Year
                </span>
                <PeSelect
                  ariaLabel="Overview financial year"
                  size="sm"
                  className="w-[190px]"
                  value={String(year)}
                  onValueChange={(v) => setYear(Number(v))}
                  options={years.map((y) => ({
                    value: String(y),
                    label: fiscalYearLabel(y, summary, bundles[y]),
                  }))}
                />
              </div>
            </div>
            {summary ? (
              <UkOverview
                summary={summary}
                refData={refData}
                presets={presets}
                year={year}
                fyLabel={fyLabel}
                synthetic={mode === "synthetic"}
                dataModeLabel={dataLabel}
                resultForPreset={(p) => evaluatePreset(p, year)}
                onOpenPreset={(k) => {
                  selectPreset(k);
                  setTab("explore");
                }}
                geo={overviewGeo}
                onGeo={setOverviewGeo}
              />
            ) : (
              <div className="hero-row" role="status">
                Loading the published summary…
              </div>
            )}
          </>
        )}

        {tab === "explore" && (
          <>
            <div className="action-bar">
              <div className="inline-controls">
                <div className="segment" role="tablist" aria-label="Configuration mode">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={configMode === "guided"}
                    className={configMode === "guided" ? "active" : ""}
                    onClick={() => setConfigMode("guided")}
                  >
                    Guided
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={configMode === "all"}
                    className={configMode === "all" ? "active" : ""}
                    onClick={() => setConfigMode("all")}
                  >
                    All controls
                  </button>
                </div>
                {configMode === "all" && (
                  <>
                    {topPresets.length > 0 && (
                      <div className="segment" role="group" aria-label="Headline presets">
                        {topPresets.map(([id, lbl]) => (
                          <button
                            key={id}
                            type="button"
                            aria-pressed={activePreset === id}
                            className={activePreset === id ? "active" : ""}
                            onClick={() => selectPreset(id)}
                          >
                            {lbl}
                          </button>
                        ))}
                      </div>
                    )}
                    <PeSelect
                      ariaLabel="More presets"
                      size="sm"
                      className="w-[260px] max-w-full"
                      value={activePreset && !topKeys.has(activePreset) ? activePreset : ""}
                      placeholder="More measures…"
                      onValueChange={(k) => k && selectPreset(k)}
                      options={Object.keys(presets)
                        .filter((k) => !topKeys.has(k))
                        .map((k) => ({ value: k, label: presetLabel(presets, k) }))}
                    />
                  </>
                )}
              </div>
              <div className="inline-controls">
                <button type="button" className="btn-outline" onClick={copyShareLink}>
                  {copyLinkStatus === "copied" ? "Copied link" : "Copy link"}
                </button>
                <button
                  type="button"
                  className="btn-outline"
                  aria-expanded={showCode}
                  onClick={() => setShowCode((v) => !v)}
                >
                  {showCode ? "Hide code" : "Code"}
                </button>
                <span className="section-title" style={{ margin: 0 }}>
                  Year
                </span>
                <PeSelect
                  ariaLabel="Financial year"
                  size="sm"
                  className="w-[190px]"
                  value={String(year)}
                  onValueChange={(v) => setYear(Number(v))}
                  options={years.map((y) => ({
                    value: String(y),
                    label: fiscalYearLabel(y, summary, bundles[y]),
                  }))}
                />
              </div>
            </div>

            <UkCodeExport
              open={showCode}
              onClose={() => setShowCode(false)}
              codeTab={codeTab}
              onCodeTab={setCodeTab}
              python={code.python}
              stata={code.stata}
              copied={copied}
              onCopy={copyCode}
            />

            <div className={`explorer-layout${configMode === "guided" ? " guided" : ""}`}>
              <aside
                className={`rail${configMode === "guided" ? " guided-rail" : ""}`}
                aria-label="Measure settings"
              >
                {configMode === "guided" ? (
                  wizardComplete ? (
                    <UkWizardSummary
                      spec={spec}
                      activePreset={activePreset}
                      basePreset={basePreset}
                      presets={presets}
                      onEditStep={(s) => {
                        setWizardStep(Math.min(s, UK_WIZARD_STEPS.length - 1));
                        setWizardComplete(false);
                      }}
                      onReset={resetWizard}
                      onSwitchAllControls={() => setConfigMode("all")}
                      copyLinkStatus={copyLinkStatus}
                      onCopyLink={copyShareLink}
                    />
                  ) : (
                    <UkWizard
                      step={wizardStep}
                      setStep={setWizardStep}
                      spec={spec}
                      activePreset={activePreset}
                      presets={presets}
                      onPreset={selectPreset}
                      onField={updateField}
                      onDone={() => setWizardComplete(true)}
                      onReset={resetWizard}
                      shareOptions={shareOptions.median}
                      regionCodes={codes?.region}
                      presetDescription={(k) => presets[k]?.description}
                    />
                  )
                ) : (
                  <UkControls
                    spec={spec}
                    refData={refData}
                    onField={updateField}
                    openGroups={openGroups}
                    onToggleGroup={toggleGroup}
                    shareOptions={shareOptions.median}
                    budgetShareOptions={shareOptions.budget}
                    regionCodes={codes?.region}
                    bundleYears={bundleYears}
                    baseYear={summary.base_year ?? bundles[year]?.base_year}
                    year={year}
                    smoothingYears={refData.methods?.smc_smoothing_years?.value}
                  />
                )}
              </aside>

              <main className="results-canvas">
                {notices.length > 0 && (
                  <div className="pov-progress-banner uk-notice" role="status">
                    <ul>
                      {notices.map((n) => (
                        <li key={n}>{n}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {bundleStatus === "failed" && headline && (
                  <div className="pov-progress-banner" role="alert">
                    <span>
                      The microdata bundle for {fyLabel} did not download, so
                      custom settings are unavailable for this year.
                    </span>
                    <button
                      type="button"
                      className="text-btn"
                      style={{ padding: 0, textDecoration: "underline" }}
                      onClick={retryBundles}
                    >
                      Retry
                    </button>
                  </div>
                )}
                {loadProgress && !bundles[year] && (
                  <div className="pov-progress-banner" role="status" aria-live="polite">
                    <div className="pov-spinner" />
                    <span>
                      Loading microdata for{" "}
                      {fiscalYearLabel(loadProgress.activeYear, summary)}
                      {isFiniteNumber(loadProgress.pct) ? ` (${loadProgress.pct}%)` : "…"}
                    </span>
                  </div>
                )}

                <div className="uk-measure-head">
                  <h2 className="uk-h2">{measureLabel}</h2>
                </div>

                {twin && <UkTwinBasis twin={twin} onSelect={setBasis} />}

                {headline ? (
                  <div className="hero-row">
                    <UkHeadline
                      result={headline}
                      spec={spec}
                      label={`${groupLabel} · ${spec.housing_costs === "none" ? "before" : "after"} housing costs`}
                      fyLabel={fyLabel}
                      origin={headlineOrigin}
                      universe={spec.universe}
                      comparator={comparator}
                      context={comparatorContext}
                      approximation={approximation}
                      approximationReason={presets[activePreset || basePreset]?.description}
                    />
                  </div>
                ) : live?.error ? (
                  <div className="hero-row" role="alert">
                    The measure could not be computed: {live.error}
                  </div>
                ) : bundleStatus === "failed" ? (
                  <div className="hero-row" role="alert">
                    <div style={{ padding: "12px 0" }}>
                      <div style={{ fontWeight: 600 }}>
                        The microdata bundle for {fyLabel} did not download.
                      </div>
                      <div className="hero-caption" style={{ marginTop: 4 }}>
                        <button
                          type="button"
                          className="text-btn"
                          style={{ padding: 0, textDecoration: "underline" }}
                          onClick={retryBundles}
                        >
                          Retry
                        </button>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="hero-row" role="status">
                    <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px 0" }}>
                      <div className="pov-spinner lg" />
                      <div>
                        <div style={{ fontWeight: 600 }}>
                          Calculating the {fyLabel} measure…
                        </div>
                        <div className="hero-caption" style={{ marginTop: 2 }}>
                          Waiting for the microdata bundle to finish downloading.
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                <UkTrend
                  years={years}
                  modelValues={trendValues}
                  published={pubSeries}
                  publishedLabel="Published"
                  selectedYear={year}
                  onSelectYear={(y) => setYear(Number(y))}
                  groupLabel={groupLabel.toLowerCase()}
                  failedYears={failedYears}
                />

                <UkBreakdowns
                  result={headline}
                  breakdown={breakdown}
                  onBreakdown={setBreakdown}
                  codes={codes}
                  headGroup={group}
                />
              </main>
            </div>
          </>
        )}

        {tab === "decompose" && (
          <UkDecompose
            mode={decompMode}
            onMode={setDecompMode}
            group={decompGroup}
            onGroup={setDecompGroup}
            year={year}
            years={years}
            onYear={setYear}
            fyLabel={fyLabel}
            data={decomposition.data}
            origins={decomposition.origins}
          />
        )}

        {tab === "inflation" && (
          <UkInflation
            rows={inflation.rows}
            anchor={infAnchor}
            onAnchor={setInfAnchor}
            basis={infBasis}
            onBasis={setInfBasis}
            fyLabel={fyLabel}
            origin={inflation.origin}
            relative={inflation.relative}
            defaultIndex="hbai_deflator"
            indexSources={inflation.indexSources}
          />
        )}

        {tab === "verification" && (
          <UkVerification
            summary={summary}
            refData={refData}
            bundle={bundles[year]}
            year={year}
            fyLabel={fyLabel}
            synthetic={mode === "synthetic"}
            benchmarkRows={benchmarkRows(summary, refData, presets)}
            dataModeLabel={dataLabel}
            flaggedOnly={flaggedOnly}
            onFlaggedOnly={setFlaggedOnly}
          />
        )}

        {tab === "reference" && (
          <UkReference
            refData={refData}
            year={year}
            fyLabel={fyLabel}
            presets={presets}
            synthetic={mode === "synthetic"}
            resultForPreset={(p) => evaluatePreset(p, year)}
          />
        )}

        {tab === "methods" && <UkMethods refData={refData} presets={presets} />}
      </div>
    </PolicyEngineShell>
  );
}
