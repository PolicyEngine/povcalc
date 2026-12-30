import React, { useEffect, useMemo, useRef, useState } from "react";
import { PolicyEngineShell } from "@policyengine/ui-kit/layout";
import {
  HEALTH_BASE_YEAR_REASON,
  PE_TAX_OVERLAY_YEARS,
  PE_TRANSFER_OVERLAY_YEARS,
  SPM_POOLING,
  appliedEquivalenceScale,
  defaultSpecForPreset,
  evaluateBundle,
  exportRefusalNotice,
  fetchGzipJson,
  fixedScaleReason,
  fplIncomeLimitOptions,
  generatePythonSnippetFromSpec,
  generateStataSnippetFromSpec,
  healthBaseYearNotice,
  isHealthInclusive,
  normalizeCeChoices,
  normalizeEquivalenceScale,
  overlayCoverageNotice,
  rentIndexMethod,
  usesAnyTax,
  requiresCohabitingUnit,
  snapGrossIncomeLimit,
  withoutHealthBaseYear,
} from "./engine/povEngine.js";
import {
  DivergingBarChart,
  HorizontalBarChart,
  TrendChart,
} from "./components/Charts.jsx";
import {
  DECOMP_AGES,
  MICROCOSM_LINK_NOTICE,
  TAX_ITEMS,
  Wizard,
  WizardSummary,
  buildScenarioQuery,
  halfHealthNote,
  measureLabel,
  parseScenarioQuery,
  scaleOptions,
  sharingUnitClickNotice,
} from "./components/Wizard.jsx";
import { CeChoiceControls } from "./components/CeChoices.jsx";
import { isCeRatioDocument } from "./lib/ceChoices.js";
import { InfoTip } from "./components/InfoTip.jsx";
import { TrendNotes } from "./components/TrendNotes.jsx";
import { PeSelect } from "./components/PeSelect.jsx";
import { AdminBenchmarkTable, loadBenchmarks } from "./components/AdminBenchmarkTable.jsx";
import { auditTotals, groupRateNote, perlisSentence } from "./lib/microdataAudit.js";
import {
  CORRECTED_SPM,
  CORRECTED_SPM_COLUMN_NOTE,
  CORRECTED_SPM_NOTE,
  SAMPLING_NOTE,
  olderAdultHipmNote,
  spmComparison,
  spmName,
  thresholdsCorrected,
} from "./lib/censusRates.js";
import { decompositionLabel } from "./lib/decompositionLabels.js";
import { depthLabels, headlineResult, sameSpec, unavailableModelNotice } from "./lib/headline.js";
import {
  dateLabel,
  figuresAsOf,
  modelOptions,
  summaryVersions,
  takeUp,
  taxsimCoverage,
  taxsimMethod,
  transferHelp,
} from "./lib/modelVersions.js";
import { bundleState, loadBundleYears } from "./lib/bundleLoader.js";
import { bundleUrl, MICROCOSM_YEARS } from "./lib/bundleYears.js";
import {
  METRO_BREAK,
  METRO_SOURCES,
  POPULATION_SOURCES,
  anchorThresholdNote,
  customBreaks,
  historicalMeasure,
  joinNames,
  layOutTrend,
  measureBreaks,
  spmComparisonNote,
  trendBreaks,
  trendCautions,
  trendCsv,
  usesPublishedSpmThresholds,
  yearList,
  yearSpan,
} from "./lib/trendHistory.js";
import {
  ANCHOR_INFO,
  ANCHORED_SUBSIDIES,
  CE_SHARE_INFO,
  CPS_ONLY_VARIANTS,
  HIPM_PREMIUMS,
  HOUSING_SUBSIDY_INFO,
  VARIANT_PRESETS,
  YEARS,
  ceShareOptions,
  ceShareValue,
  ceShareLabel,
  withCeShare,
} from "./lib/variantPresets.js";

const BASE_YEAR_OFF_NOTICE = healthBaseYearNotice("povcalc turned off the base year");

// `figures` changes whenever a data file does, which expires cached copies.
// `asOf` is the latest day any of the figures were computed, so a release that
// only corrects text in the data files leaves it alone. A paper-only revision
// changes the paper links and neither of the others.
const DATA_VERSION = { figures: "2026-12-26-v1", asOf: "2026-12-26", paperRevision: 4 };
// Shows the whole-household sharing unit. Setting this to false hides the
// card, and a shared link asking for household pooling then opens the full
// SPM sharing unit instead.
const HOUSEHOLD_OPTION_LIVE = true;
// Shows the five CE threshold choices (years, lag, price index, sample,
// percentile band and tenure groups) and loads spm-calculator's ratio file
// for them. While false the app never fetches the ratios, and a shared link
// carrying CE choices opens with BLS's choices instead.
const CE_CHOICES_LIVE = false;

// What two breakdowns' groups hold.
const HOUSING_GROUPS_NOTE = "“Owners (no mortgage)” includes people who live rent-free.";
const RACE_GROUPS_NOTE =
  "Hispanic people of any race are one group, and the others leave them out (NH: not Hispanic). " +
  "“AIAN/NHPI/Multi” combines American Indian and Alaska Native people, Native Hawaiian and other " +
  "Pacific Islander people, and people of two or more races. Census's reports also count Hispanic " +
  "people in most race groups, so those rates differ from ours.";

const TOP_PRESETS = [
  ["opm", "OPM"],
  ["spm", "SPM"],
  ["fpl", "HHS FPL"],
  ["hipm", "HIPM"],
];

function fmtDelta(v) {
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)} pp`;
}

const VARIANT_TO_SUMMARY_KEY = {
  opm_plus: ["presets", "opm_plus"],
  spm_consistent_2026: ["presets", "spm_consistent_2026"],
  spm_deep_50pct: ["presets", "spm_deep_50pct"],
  spm_200pct: ["presets", "spm_200pct"],
  opm_deep_50pct: ["presets", "opm_deep_50pct"],
  opm_200pct: ["presets", "opm_200pct"],
  spm_anchored_2019_cpi_u: ["presets", "spm_anchored_2019_cpi_u"],
  spm_anchored_2019_pce: ["presets", "spm_anchored_2019_pce"],
  spm_anchored_cpi_u: ["presets", "spm_anchored_2021_cpi_u"],
  spm_anchored_pce: ["presets", "spm_anchored_2021_pce"],
  spm_no_geoadj: ["presets", "spm_no_geoadj"],
  spm_no_moop: ["presets", "spm_no_moop"],
  fpl_130: ["presets", "fpl_130pct_snap"],
  fpl_200: ["presets", "fpl_200pct"],
  spm_nas: ["presets", "spm_nas_scale"],
  spm_ce_cash_only: ["presets", "spm_ce_cash_only"],
  spm_ce_no_internet: ["presets", "spm_ce_no_internet"],
  spm_reported_transfers: ["presets", "spm_reported_transfers"],
  spm_taxsim: ["model_comparisons", "spm_taxsim"],
  spm_pe_tax: ["model_comparisons", "spm_policyengine_tax"],
  spm_pe_all: ["model_comparisons", "spm_policyengine_all"],
};

const TOP_TO_SUMMARY_KEY = {
  opm: "opm",
  spm: "spm",
  fpl: "fpl_100pct",
  hipm: "hipm",
};

// Where the summary holds each preset, with the preset's spec.
function summaryPresetSpecs(refData) {
  return [
    ...Object.entries(TOP_TO_SUMMARY_KEY).map(([preset, key]) => [
      ["presets", key], defaultSpecForPreset(preset, refData),
    ]),
    ...Object.entries(VARIANT_TO_SUMMARY_KEY).map(([variant, location]) => [
      location, VARIANT_PRESETS[variant].apply(refData),
    ]),
  ];
}

function lookupSummaryResult(
  summary,
  yr,
  activePreset,
  variantSelect,
  dataset = "cps",
) {
  if (!summary) return null;
  const y = String(yr);
  if (dataset === "microcosm") {
    const mc = summary.microcosm;
    if (!mc) return null;
    if (variantSelect && VARIANT_TO_SUMMARY_KEY[variantSelect]) {
      const [, key] = VARIANT_TO_SUMMARY_KEY[variantSelect];
      return mc.presets?.[y]?.[key] || null;
    }
    if (activePreset && TOP_TO_SUMMARY_KEY[activePreset]) {
      return mc.presets?.[y]?.[TOP_TO_SUMMARY_KEY[activePreset]] || null;
    }
    return null;
  }
  if (variantSelect && VARIANT_TO_SUMMARY_KEY[variantSelect]) {
    const [section, key] = VARIANT_TO_SUMMARY_KEY[variantSelect];
    return summary[section]?.[y]?.[key] || null;
  }
  if (activePreset && TOP_TO_SUMMARY_KEY[activePreset]) {
    return summary.presets?.[y]?.[TOP_TO_SUMMARY_KEY[activePreset]] || null;
  }
  return null;
}

function Accordion({ title, meta, open, onToggle, children }) {
  return (
    <div className="accordion">
      <button className="accordion-trigger" aria-expanded={open} onClick={onToggle}>
        <span>{title}</span>
        <span className="accordion-meta">
          {meta} {open ? "−" : "+"}
        </span>
      </button>
      {open && <div className="accordion-body">{children}</div>}
    </div>
  );
}

export default function App() {
  const [tab, setTab] = useState("explore");
  const [dataset, setDataset] = useState("cps");
  const [year, setYear] = useState(2025);
  const [summary, setSummary] = useState(null);
  const [adminBench, setAdminBench] = useState({ status: "loading" });
  const [refData, setRefData] = useState(null);
  const [bundles, setBundles] = useState({});
  const [mcBundles, setMcBundles] = useState({});
  const [loadProgress, setLoadProgress] = useState(null);
  const [mcLoadProgress, setMcLoadProgress] = useState(null);
  const [cpsBundleStartYear, setCpsBundleStartYear] = useState(null);
  // A failed download marks its year unavailable until a retry loads it.
  const [bundleErrors, setBundleErrors] = useState({});
  const [mcBundleErrors, setMcBundleErrors] = useState({});
  const [cpsBundleRetry, setCpsBundleRetry] = useState(0);
  const [mcBundleRetry, setMcBundleRetry] = useState(0);
  const loadedCpsYearsRef = useRef(new Set());
  const loadedMcYearsRef = useRef(new Set());
  const [error, setError] = useState(null);
  const [datasetNotice, setDatasetNotice] = useState(null);
  // What the page says of the current measure: what a link asked for and didn't
  // get, or what else the last change moved. The next change of measure clears it.
  const [changeNotice, setChangeNotice] = useState(null);

  const [activePreset, setActivePreset] = useState("spm");
  const [spec, setSpec] = useState(null);
  const [variantSelect, setVariantSelect] = useState("");
  const [configMode, setConfigMode] = useState("guided");
  const [wizardStep, setWizardStep] = useState(0);
  const [wizardComplete, setWizardComplete] = useState(false);
  const [copyLinkStatus, setCopyLinkStatus] = useState("idle");
  const [breakdown, setBreakdown] = useState("overall");
  const [showDataTable, setShowDataTable] = useState(false);
  const [showTrendNotes, setShowTrendNotes] = useState(false);
  const [openGroups, setOpenGroups] = useState(() => new Set());
  const toggleGroup = (k) =>
    setOpenGroups((prev) => {
      const next = new Set(prev);
      if (next.has(k)) next.delete(k);
      else next.add(k);
      return next;
    });
  const [showCode, setShowCode] = useState(false);
  const [codeTab, setCodeTab] = useState("python");
  const [stataMode, setStataMode] = useState("native");
  const [copied, setCopied] = useState(false);
  const [heroVisible, setHeroVisible] = useState(true);
  const heroRef = useRef(null);
  const savedCohabRef = useRef(null);

  const [decompMode, setDecompMode] = useState("shapley");
  const [decompAge, setDecompAge] = useState("all");
  const [infBase, setInfBase] = useState("opm");
  const [infAnchor, setInfAnchor] = useState(2019);
  const [infFilter, setInfFilter] = useState("aggregate");

  useEffect(() => {
    let cancelled = false;
    const base = import.meta.env.BASE_URL || "/";
    // Load summary and reference tables before the detailed data bundles.
    Promise.all([
      fetch(`${base}data/summary.json?v=${DATA_VERSION.figures}`).then((r) => r.json()),
      fetch(`${base}data/reference.json?v=${DATA_VERSION.figures}`).then(
        (r) => r.json(),
      ),
      // A failed or malformed ratio fetch leaves the page up: CE choices
      // then say the ratios have not loaded, and links open with BLS's.
      CE_CHOICES_LIVE
        ? fetch(`${base}data/ce_choice_ratios.json?v=${DATA_VERSION.figures}`)
            .then((r) => (r.ok ? r.json() : null))
            .then((doc) => (isCeRatioDocument(doc) ? doc : null))
            .catch(() => null)
        : null,
    ])
      .then(([sum, ref, ceRatios]) => {
        if (cancelled) return;
        if (ceRatios) ref.ce_choice_ratios = ceRatios;
        const parsed = parseScenarioQuery(
          window.location.search,
          ref,
          VARIANT_PRESETS,
          CPS_ONLY_VARIANTS,
          { ceLive: CE_CHOICES_LIVE },
        );
        if (parsed?.spec?.pool_household && !HOUSEHOLD_OPTION_LIVE) {
          parsed.spec = { ...parsed.spec, pool_household: false };
          parsed.activePreset = null;
        }
        if (parsed) {
          if (parsed.tab) setTab(parsed.tab);
          if (parsed.breakdown) setBreakdown(parsed.breakdown);
          if (parsed.decompMode) setDecompMode(parsed.decompMode);
          setDecompAge(parsed.decompAge);
          setInfBase(parsed.infBase);
          setInfAnchor(parsed.infAnchor);
          setInfFilter(parsed.infFilter);
          setDataset(parsed.dataset || "cps");
          setYear(parsed.year);
          setActivePreset(parsed.activePreset);
          setVariantSelect(parsed.variantSelect);
          setWizardComplete(true);
          // What a link says of its measure lasts until the measure changes.
          const { notice } = parsed;
          const onDataset = notice?.startsWith(MICROCOSM_LINK_NOTICE);
          setDatasetNotice(onDataset ? MICROCOSM_LINK_NOTICE : null);
          setChangeNotice(
            (onDataset ? notice.slice(MICROCOSM_LINK_NOTICE.length).trim() : notice) || null,
          );
        }
        setSpec(parsed?.spec ?? defaultSpecForPreset("spm", ref));
        setSummary(sum);
        setRefData(ref);
      })
      .catch((err) => {
        if (!cancelled) setError(String(err));
      });
    // Table 7 benchmarks: built from pinned sources by scripts/build_admin_benchmarks.py.
    loadBenchmarks(`${base}data/admin_benchmarks_2024.json?v=${DATA_VERSION.figures}`).then((b) => {
      if (!cancelled) setAdminBench(b);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  // The summary holds every preset's rates, so only a custom measure needs
  // the survey records, about 11 MB a year.
  const needsCpsBundles =
    dataset === "cps" && !activePreset && !variantSelect;

  useEffect(() => {
    if (needsCpsBundles && cpsBundleStartYear === null) {
      setCpsBundleStartYear(year);
    }
  }, [cpsBundleStartYear, needsCpsBundles, year]);

  useEffect(() => {
    if (!summary || cpsBundleStartYear === null) return;
    const controller = new AbortController();
    const base = import.meta.env.BASE_URL || "/";
    // A retry fetches only the years that have not loaded.
    const order = [
      cpsBundleStartYear,
      ...[...YEARS].reverse().filter((yr) => yr !== cpsBundleStartYear),
    ].filter((yr) => !loadedCpsYearsRef.current.has(yr));
    (async () => {
      await loadBundleYears(
        order,
        (yr, signal) =>
          fetchGzipJson(
            bundleUrl(base, "cps", yr, DATA_VERSION.figures),
            (p) => {
              if (!signal.aborted) {
                setLoadProgress({ activeYear: yr, ...p });
              }
            },
            signal,
          ),
        {
          signal: controller.signal,
          onStart: (yr) => {
            setLoadProgress({
              activeYear: yr,
              stage: "downloading",
              loaded: 0,
              total: 0,
              pct: 0,
            });
            setBundleErrors((prev) =>
              prev[yr] ? { ...prev, [yr]: null } : prev,
            );
          },
          onLoaded: (yr, b) => {
            loadedCpsYearsRef.current.add(yr);
            setBundles((prev) => ({ ...prev, [yr]: b }));
          },
          onFailed: (yr, err) => {
            setBundleErrors((prev) => ({
              ...prev,
              [yr]: String(err?.message || err),
            }));
          },
        },
      );
      if (!controller.signal.aborted) {
        setLoadProgress(null);
      }
    })();
    return () => controller.abort();
  }, [summary, cpsBundleStartYear, cpsBundleRetry]);

  const needsMcBundles =
    dataset === "microcosm" && !activePreset && !variantSelect;

  useEffect(() => {
    if (!summary || !needsMcBundles) return;
    const order = [...MICROCOSM_YEARS]
      .reverse()
      .filter((yr) => !loadedMcYearsRef.current.has(yr));
    if (order.length === 0) return;
    const controller = new AbortController();
    const base = import.meta.env.BASE_URL || "/";
    (async () => {
      await loadBundleYears(
        order,
        (yr, signal) =>
          fetchGzipJson(
            bundleUrl(base, "microcosm", yr, DATA_VERSION.figures),
            (p) => {
              if (!signal.aborted) {
                setMcLoadProgress({ activeYear: yr, ...p });
              }
            },
            signal,
          ),
        {
          signal: controller.signal,
          onStart: (yr) => {
            setMcLoadProgress({
              activeYear: yr,
              stage: "downloading",
              loaded: 0,
              total: 0,
              pct: 0,
            });
            setMcBundleErrors((prev) =>
              prev[yr] ? { ...prev, [yr]: null } : prev,
            );
          },
          onLoaded: (yr, b) => {
            loadedMcYearsRef.current.add(yr);
            setMcBundles((prev) => ({ ...prev, [yr]: b }));
          },
          onFailed: (yr, err) => {
            setMcBundleErrors((prev) => ({
              ...prev,
              [yr]: String(err?.message || err),
            }));
          },
        },
      );
      if (!controller.signal.aborted) {
        setMcLoadProgress(null);
      }
    })();
    return () => controller.abort();
  }, [summary, needsMcBundles, mcBundleRetry]);

  const activeBundles = dataset === "microcosm" ? mcBundles : bundles;
  const activeBundleErrors =
    dataset === "microcosm" ? mcBundleErrors : bundleErrors;
  const activeLoadProgress = dataset === "microcosm" ? mcLoadProgress : loadProgress;
  const activeYears = dataset === "microcosm" ? MICROCOSM_YEARS : YEARS;
  const retryCpsBundles = () => {
    setCpsBundleStartYear(year);
    setCpsBundleRetry((n) => n + 1);
  };
  const retryBundles = () => {
    if (dataset === "microcosm") {
      setMcBundleRetry((n) => n + 1);
    } else {
      retryCpsBundles();
    }
  };
  const yearBundleFailed =
    bundleState(year, activeBundles, activeBundleErrors) === "failed";
  const householdAvailable = Array.isArray(bundles[year]?.cohabiting?.hh);
  // Every published bundle supports household pooling, so the page offers it
  // before a bundle loads, and choosing it starts the download.
  const householdNote =
    bundles[year] && !householdAvailable
      ? "Household pooling is unavailable in this year's bundle."
      : bundleState(year, bundles, bundleErrors) === "failed"
        ? `The CPS ASEC bundle for ${year} did not download, so household pooling is unavailable.`
        : undefined;
  const availableVariantPresets = useMemo(() => {
    if (!refData) return {};
    const snapPercent = Math.round(
      snapGrossIncomeLimit(refData, YEARS.at(-1)) * 100,
    );
    const presets = {
      ...VARIANT_PRESETS,
      fpl_130: {
        ...VARIANT_PRESETS.fpl_130,
        label: `${snapPercent}% ${VARIANT_PRESETS.fpl_130.label}`,
      },
    };
    if (dataset !== "microcosm") return presets;
    return Object.fromEntries(
      Object.entries(presets).filter(([k]) => !CPS_ONLY_VARIANTS.has(k)),
    );
  }, [dataset, refData]);

  const switchDataset = (nextDs) => {
    setDataset(nextDs);
    setDatasetNotice(null);
    setChangeNotice(null);
    if (nextDs === "microcosm") {
      if (!MICROCOSM_YEARS.includes(year)) setYear(2025);
      if (breakdown === "metro") setBreakdown("overall");
      if (variantSelect && CPS_ONLY_VARIANTS.has(variantSelect)) {
        const oldLbl = VARIANT_PRESETS[variantSelect]?.label || variantSelect;
        setVariantSelect("");
        setActivePreset("spm");
        setSpec(defaultSpecForPreset("spm", refData));
        setDatasetNotice(
          `"${oldLbl}" applies only to CPS ASEC — reset to the SPM on Microcosm US.`,
        );
      } else if (spec.pool_household || !spec.pool_related_subfamilies) {
        setSpec((prev) => ({
          ...prev,
          pool_related_subfamilies: true,
          pool_household: false,
        }));
        if (spec.pool_household) {
          setDatasetNotice("Microcosm US uses the extended SPM sharing unit.");
        }
      }
    }
  };

  // Share one evaluation per year between the headline and history.
  const yearEvaluations = useMemo(() => {
    if (!summary || !refData) return YEARS.map(() => null);
    return YEARS.map((yr) => {
      if (dataset === "microcosm" && !MICROCOSM_YEARS.includes(yr)) return null;
      // A preset always shows its published rates, whether or not the year's
      // records have loaded. The two can round differently in the last digit.
      const published = spec.pool_household
        ? null
        : lookupSummaryResult(summary, yr, activePreset, variantSelect, dataset);
      if (published) {
        return {
          ...published,
          tax_model_available: true,
          transfer_source_available: true,
          from_summary: true,
        };
      }
      return activeBundles[yr]
        ? evaluateBundle(activeBundles[yr], refData, spec)
        : null;
    });
  }, [activeBundles, refData, spec, summary, activePreset, variantSelect, dataset]);
  const headlineEvaluation = yearEvaluations[YEARS.indexOf(year)];
  const modelNotice = unavailableModelNotice(headlineEvaluation, spec, year);
  const liveYearResults = useMemo(() => yearEvaluations.map(headlineResult), [yearEvaluations]);
  const liveResult = liveYearResults[YEARS.indexOf(year)];
  const displayYrs = dataset === "microcosm" && breakdown !== "overall" ? MICROCOSM_YEARS : YEARS;
  const selectedVariant = availableVariantPresets[variantSelect];

  const liveSeries = useMemo(
    () => liveYearResults.map((r) => (r ? r.all_pct : null)),
    [liveYearResults],
  );

  // ``choseUnit`` marks a change that asks for the sharing unit it sets, which
  // needs no notice.
  const setSpecBulk = (updater, { choseUnit = false } = {}) => {
    const update = (prev) => {
      // Adding health insurance turns off a base year.
      const next = withoutHealthBaseYear(updater(prev));
      // The engine computes full SPM units for such a spec, so store the
      // whole SPM sharing unit, related subfamilies included, or the
      // exports would refuse it (#37).
      return requiresCohabitingUnit(next) ? { ...next, ...SPM_POOLING } : next;
    };
    // Choosing the option already in use leaves a preset as it is, so it
    // keeps its published rates and downloads no records.
    const next = update(spec);
    if (sameSpec(next, spec)) return;
    // Say what else this change moved; the next one clears that.
    const widened =
      !choseUnit && next.pool_cohabiting_partners && !spec.pool_cohabiting_partners;
    setChangeNotice([
      spec.anchor_year !== null && isHealthInclusive(next) && BASE_YEAR_OFF_NOTICE,
      widened && sharingUnitClickNotice(spec, next),
    ].filter(Boolean).join(" ") || null);
    setVariantSelect("");
    setActivePreset(null);
    setSpec(update);
  };

  const updateToggle = (key, value) => {
    if (key === "tax_model" && value === "policyengine" && year < 2021) {
      setYear(2025);
    }
    if (key === "transfer_source" && value === "policyengine" && year < 2024) {
      setYear(2025);
    }
    setSpecBulk((prev) =>
      // Leaving the HHS structure replaces the HHS guideline scale with the
      // linear per-person scale for the component basket; the Orshansky
      // structure uses its family matrix whatever the scale.
      // Leaving the component basket restores BLS's CE choices.
      normalizeCeChoices(
        normalizeEquivalenceScale({ ...prev, [key]: value }),
        refData.ce_choice_ratios,
        CE_CHOICES_LIVE,
      ),
    );
  };

  // A preset or a reset starts from its own defaults, so the All controls
  // rail must not restore cohabiting-unit flags saved under the last one.
  const selectTopPreset = (preset) => {
    savedCohabRef.current = null;
    setVariantSelect("");
    setActivePreset(preset);
    setChangeNotice(null);
    setSpec(defaultSpecForPreset(preset, refData));
  };

  const resetWizard = () => {
    savedCohabRef.current = null;
    setDataset("cps");
    setYear(2025);
    setDatasetNotice(null);
    setChangeNotice(null);
    setVariantSelect("");
    setActivePreset("spm");
    setSpec(defaultSpecForPreset("spm", refData));
    setWizardStep(0);
    setWizardComplete(false);
  };

  const selectVariantPreset = (key) => {
    if (!key || !VARIANT_PRESETS[key]) return;
    savedCohabRef.current = null;
    setVariantSelect(key);
    setActivePreset(null);
    setChangeNotice(null);
    const nextSpec = VARIANT_PRESETS[key].apply(refData);
    if (nextSpec.transfer_source === "policyengine" && year < 2024) {
      setYear(2025);
    } else if (nextSpec.tax_model === "policyengine" && year < 2021) {
      setYear(2025);
    }
    setSpec(nextSpec);
  };

  useEffect(() => {
    if (!spec || !refData) return;
    const qs = buildScenarioQuery(
      spec,
      activePreset,
      variantSelect,
      year,
      refData,
      dataset,
      { tab, breakdown, decompMode, decompAge, infBase, infAnchor, infFilter },
    );
    const nextUrl = qs
      ? `${window.location.pathname}?${qs}`
      : window.location.pathname;
    const currentUrl = `${window.location.pathname}${window.location.search}`;
    if (nextUrl !== currentUrl) {
      window.history.replaceState(null, "", nextUrl);
    }
  }, [
    spec, activePreset, variantSelect, year, refData, dataset, tab, breakdown,
    decompMode, decompAge, infBase, infAnchor, infFilter,
  ]);

  const copyShareLink = () => {
    navigator.clipboard?.writeText(window.location.href);
    setCopyLinkStatus("copied");
    setTimeout(() => setCopyLinkStatus("idle"), 1600);
  };

  useEffect(() => {
    const el = heroRef.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const obs = new IntersectionObserver(
      ([entry]) => setHeroVisible(entry.isIntersecting),
      { threshold: 0.1 },
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [tab, Boolean(liveResult)]);

  // Neither export can run for a year the overlay cache cannot supply, or
  // under CE choices the engines refuse for the thresholds' base year.
  const exportNotice =
    spec && refData ? exportRefusalNotice(spec, year, refData, dataset) : null;
  const codeText = useMemo(() => {
    if (!spec || !refData) return "";
    if (exportNotice) return null;
    if (codeTab === "python") {
      return generatePythonSnippetFromSpec(spec, activePreset, year, refData, dataset);
    }
    if (spec.pool_household) return null;
    return generateStataSnippetFromSpec(spec, activePreset, year, refData, dataset, stataMode);
  }, [codeTab, stataMode, spec, activePreset, year, refData, dataset, exportNotice]);

  if (error) {
    return (
      <PolicyEngineShell country="us">
        <div className="pov-shell">
          <p>Failed to load data: {error}</p>
        </div>
      </PolicyEngineShell>
    );
  }

  if (!summary || !refData || !spec) {
    return (
      <PolicyEngineShell country="us">
        <div className="pov-shell">
          <div className="pov-loading-screen" role="status" aria-live="polite">
            <div className="pov-spinner lg" />
            <div>Loading Poverty Explorer…</div>
          </div>
        </div>
      </PolicyEngineShell>
    );
  }

  const yrStr = String(year);
  const peCoverageNotice = overlayCoverageNotice(spec, year, dataset);
  // The hero's failed-download state, with its Retry, shows only when no
  // earlier hero state applies (a failed year has no bundle to pool).
  const heroShowsBundleFailure =
    yearBundleFailed && !liveResult && !peCoverageNotice && !modelNotice;
  const officialOpm = summary.presets[yrStr].opm;
  const spmBeside = spmComparison(summary.presets[yrStr], spec, year, refData.methods);
  const spmDelta = (rate) => `${fmtDelta(rate - spmBeside.all_pct)} vs ${spmBeside.name}`;
  const allIndices = Object.entries(refData.inflation_indices);
  const ceOtherNeedsMultiplier = refData.methods.ce_other_needs_multiplier.value;
  const fplOptions = fplIncomeLimitOptions(refData, year);
  const versions = summaryVersions(summary);
  const { taxModels, transferSources } = modelOptions(versions);
  // The tax model counts only when the measure uses a tax.
  const peOverlays =
    dataset === "cps"
      ? [
          spec.tax_model === "policyengine" && usesAnyTax(spec) && "tax",
          spec.transfer_source === "policyengine" && "transfer",
        ].filter(Boolean)
      : [];

  const countOn = (keys) => keys.filter((k) => spec[k]).length;
  const unitKeys = [
    "pool_related_subfamilies",
    "pool_cohabiting_partners",
    "pool_foster_children",
    "pool_unrelated_children_under_15",
    "pool_household",
  ];
  const inkindKeys = [
    "include_snap",
    "include_housing_subsidies",
    "include_school_lunch",
    "include_liheap",
    "include_wic",
    "include_broadband_subsidies",
  ];
  const taxKeys = [
    "include_eitc",
    "include_refundable_ctc",
    "include_other_refundable_credits",
    "include_federal_income_tax",
    "include_state_income_tax",
    "include_payroll_tax",
  ];
  const expenseKeys = [
    "deduct_medical_oop",
    "deduct_work_and_childcare",
    "deduct_child_support_paid",
  ];
  const flowKeys = [
    "include_health_insurance_benefit",
    "include_health_insurance_need",
  ];
  const cashKeys = [
    "include_social_security",
    "include_ssi",
    "include_tanf",
    "include_unemployment_insurance",
    "include_workers_comp",
    "include_child_support_received",
  ];

  // The earlier rates cover four measures, for everyone and by age. Any
  // other line starts with the survey records the page can compute from.
  const history = summary.historical_series ?? null;
  const selectedMeasure = dataset === "cps"
    ? historicalMeasure(history, spec, summaryPresetSpecs(refData))
    : null;
  const selectedBreaks = dataset !== "cps"
    ? []
    : selectedMeasure
      ? measureBreaks(history, selectedMeasure)
      : customBreaks(history, spec, refData.methods);
  const metroBreaks = dataset === "cps" ? [...selectedBreaks, METRO_BREAK] : [];
  // ``field`` names the historical rate that continues a selected line.
  const selectedLine = (field = null) => ({
    measure: selectedMeasure,
    field,
    breaks: selectedBreaks,
    publishedThresholds:
      dataset === "cps" && usesPublishedSpmThresholds(spec, refData.methods),
  });

  const depth = depthLabels(spec, refData);
  const pageNotice = [datasetNotice, changeNotice].filter(Boolean).join(" ");

  const chartSeries =
    breakdown === "overall"
      ? [
          {
            name: "Official OPM",
            color: "#8796ab",
            dashed: true,
            values: YEARS.map((yr) => summary.presets[String(yr)].opm.all_pct),
            measure: "opm",
            field: "all_pct",
            breaks: measureBreaks(history, "opm"),
          },
          {
            name: "SPM as published",
            color: "#0d9ede",
            dashed: true,
            values: YEARS.map((yr) => summary.presets[String(yr)].spm.all_pct),
            measure: "spm",
            field: "all_pct",
            breaks: measureBreaks(history, "spm"),
          },
          {
            name:
              dataset === "microcosm"
                ? "Selected (Microcosm)"
                : "Selected measure",
            color: "#2c7a7b",
            values: liveSeries,
            ...selectedLine("all_pct"),
          },
        ]
      : breakdown === "age"
        ? [
            {
              name: "Children (<18)",
              color: "#2c7a7b",
              values: liveYearResults.map((r) => (r ? r.child_pct : null)),
              ...selectedLine("child_pct"),
            },
            {
              name: "Working-age (18–64)",
              color: "#0d9ede",
              values: liveYearResults.map((r) => (r ? r.working_age_pct : null)),
              ...selectedLine("working_age_pct"),
            },
            {
              name: "Older adults (65+)",
              color: "#d97706",
              values: liveYearResults.map((r) => (r ? r.older_adult_pct : null)),
              ...selectedLine("older_adult_pct"),
            },
          ]
        : breakdown === "race"
          ? [
              {
                name: "Black (NH)",
                color: "#b91c1c",
                values: liveYearResults.map((r) => (r ? r.black_pct : null)),
                ...selectedLine(),
              },
              {
                name: "Hispanic",
                color: "#d97706",
                values: liveYearResults.map((r) => (r ? r.hispanic_pct : null)),
                ...selectedLine(),
              },
              {
                name: "AIAN/NHPI/Multi (NH)",
                color: "#7c3aed",
                values: liveYearResults.map((r) => (r ? r.other_race_pct : null)),
                ...selectedLine(),
              },
              {
                name: "Asian (NH)",
                color: "#0d9ede",
                values: liveYearResults.map((r) => (r ? r.asian_pct : null)),
                ...selectedLine(),
              },
              {
                name: "White (NH)",
                color: "#2c7a7b",
                values: liveYearResults.map((r) => (r ? r.white_pct : null)),
                ...selectedLine(),
              },
            ]
          : breakdown === "metro"
            ? [
                {
                  name: "Non-metro",
                  color: "#d97706",
                  values: liveYearResults.map((r) => (r ? r.nonmetro_pct : null)),
                  ...selectedLine(),
                  breaks: metroBreaks,
                },
                {
                  name: "Metro",
                  color: "#2c7a7b",
                  values: liveYearResults.map((r) => (r ? r.metro_pct : null)),
                  ...selectedLine(),
                  breaks: metroBreaks,
                },
              ]
            : breakdown === "housing"
          ? [
              {
                name: "Renters",
                color: "#b91c1c",
                values: liveYearResults.map((r) => (r ? r.renter_pct : null)),
                ...selectedLine(),
              },
              {
                name: "Owners (mortgage)",
                color: "#0d9ede",
                values: liveYearResults.map((r) =>
                  r ? r.owner_with_mortgage_pct : null,
                ),
                ...selectedLine(),
              },
              {
                name: "Owners (no mortgage)",
                color: "#2c7a7b",
                values: liveYearResults.map((r) =>
                  r ? r.owner_without_mortgage_pct : null,
                ),
                ...selectedLine(),
              },
            ]
          : [
              {
                name: "Uninsured",
                color: "#b91c1c",
                values: liveYearResults.map((r) => (r ? r.uninsured_pct : null)),
                ...selectedLine(),
              },
              {
                name: "Insured",
                color: "#2c7a7b",
                values: liveYearResults.map((r) => (r ? r.insured_pct : null)),
                ...selectedLine(),
              },
            ];

  // Microcosm covers recent years only, so its chart keeps the page's years.
  const trend = layOutTrend(
    dataset === "cps" ? history : null, chartSeries, YEARS, displayYrs,
  );
  const gaps = trendBreaks(trend);
  const anchorNote = dataset === "cps"
    ? anchorThresholdNote(history, spec, refData.methods)
    : null;
  // Microcosm's breakdowns hold no survey rates, so no survey change applies.
  const cautions = displayYrs === YEARS
    ? [...trendCautions(history, trend), ...(anchorNote ? [anchorNote] : [])]
    : [];
  const trendSpan = yearSpan(trend.years);
  const reachesBack = trend.years[0] < YEARS[0];
  const peStart = Math.max(...peOverlays.map((kind) =>
    (kind === "tax" ? PE_TAX_OVERLAY_YEARS : PE_TRANSFER_OVERLAY_YEARS)[0]));
  const startNote = (() => {
    if (!history || dataset !== "cps") return null;
    const { first_year: firstYear } = history.comparability.custom_measures;
    if (selectedMeasure) {
      return ["overall", "age"].includes(breakdown)
        ? null
        : `This breakdown starts in ${firstYear}: for earlier years we have rates only for everyone and by age.`;
    }
    if (peOverlays.length) {
      const source = PE_TRANSFER_OVERLAY_YEARS[0] === peStart && peOverlays.includes("transfer")
        ? "transfers"
        : "taxes";
      return `Your line starts in ${peStart}, the first year with PolicyEngine ${source}.`;
    }
    return `Your line starts in ${firstYear}, because the Explorer has survey records only from ${firstYear} on.`;
  })();
  // A year whose records failed to download leaves no rate, and the line runs
  // on past it. Years before PolicyEngine's first aren't missing.
  const missingYears = activeYears.filter((yr) =>
    yr >= peStart && !liveYearResults[YEARS.indexOf(yr)] &&
    bundleState(yr, activeBundles, activeBundleErrors) === "failed");
  const missingNote = missingYears.length
    ? `The ${joinNames(missingYears)} data didn't download, so your measure has no ` +
      (missingYears.length === 1
        ? "rate for that year. Select it to try again."
        : "rates for those years. Select one to try again.")
    : null;
  const measureNote = reachesBack && history.measures[selectedMeasure]?.note
    ? history.measures[selectedMeasure]
    : null;
  const pastSpan = reachesBack ? yearSpan(history.reference_years) : null;
  const provenance = reachesBack
    ? `The ${pastSpan} rates come from CPS ASEC public-use files and Census's SPM research files. ` +
      `We computed them on ${dateLabel(history.generated_on)} with povcalc commit ${history.versions.povcalc_commit.slice(0, 7)}` +
      `${selectedMeasure === "spm_taxsim"
        ? ` and ${history.versions.taxsim_repo} commit ${history.versions.taxsim_commit}`
        : ""}.`
    : null;

  const downloadTrendCsv = () => {
    const [selected] = chartSeries.slice(-1);
    // The basket describes the selected line, so it covers that line's years.
    const basket = spec.threshold_structure === "component_basket"
      ? [["CE basket", trend.years.map((yr) =>
          yr >= YEARS[0] || (selected.measure && selected.field)
            ? ceShareLabel(spec, refData, yr)
            : "")]]
      : [];
    const csv = trendCsv(trend, {
      extraRows: basket,
      notes: [
        ["Measure", "",
          `${measureLabel(activePreset, variantSelect, availableVariantPresets)}. ` +
          `This link opens it: ${window.location.href}`],
        ...(missingNote ? [["Missing", yearList(missingYears), missingNote]] : []),
        ...cautions.map((c) => [
          "Caution", c.when, [c.label, c.note].filter(Boolean).join(": "),
        ]),
        ...(measureNote ? [[measureNote.label, "", measureNote.note]] : []),
        ...(provenance ? [["Source", pastSpan, provenance]] : []),
        ...(dataset === "cps" ? [["Source", yearSpan(YEARS), figuresAsOf(versions, DATA_VERSION)]] : []),
      ],
    });
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `povcalc_${dataset}_${breakdown}_${year}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const breakdownStats = !liveResult
    ? []
    : breakdown === "age"
      ? [
          ["Children (<18)", liveResult.child_pct, "#2c7a7b"],
          ["Working-age (18–64)", liveResult.working_age_pct, "#0ea5e9"],
          ["Older adults (65+)", liveResult.older_adult_pct, "#d97706"],
        ]
      : breakdown === "race"
        ? [
            ["White (NH)", liveResult.white_pct, "#2c7a7b"],
            ["Black (NH)", liveResult.black_pct, "#b91c1c"],
            ["Hispanic", liveResult.hispanic_pct, "#d97706"],
            ["Asian (NH)", liveResult.asian_pct, "#0ea5e9"],
            ["AIAN/NHPI/Multi (NH)", liveResult.other_race_pct || 0, "#7c3aed"],
          ]
        : breakdown === "metro"
          ? [
              ["Metro", liveResult.metro_pct || 0, "#2c7a7b"],
              ["Non-metro", liveResult.nonmetro_pct || 0, "#d97706"],
            ]
          : breakdown === "housing"
        ? [
            ["Renters", liveResult.renter_pct, "#b91c1c"],
            ["Owners (mortgage)", liveResult.owner_with_mortgage_pct, "#0ea5e9"],
            ["Owners (no mortgage)", liveResult.owner_without_mortgage_pct, "#2c7a7b"],
          ]
        : breakdown === "health"
          ? [
              ["Uninsured", liveResult.uninsured_pct, "#b91c1c"],
              ["Insured", liveResult.insured_pct, "#2c7a7b"],
            ]
          : [
              ["Children (<18)", liveResult.child_pct, null],
              ["Working-age (18–64)", liveResult.working_age_pct, null],
              ["Older adults (65+)", liveResult.older_adult_pct, null],
            ];

  return (
    <PolicyEngineShell country="us">
      <div className="pov-tool-bar">
        <div className="pov-tool-bar-inner">
          <div className="pov-tool-title">Poverty Explorer</div>
          <nav className="pov-nav" aria-label="Poverty Explorer">
            {[
              ["explore", "Explore"],
              ["decompose", "OPM → SPM"],
              ["inflation", "Inflation"],
              ["audit", "Verification"],
              ["paper", "Paper"],
            ].map(([id, label]) => (
              <button
                key={id}
                aria-pressed={tab === id}
                className={`pov-nav-link ${tab === id ? "active" : ""}`}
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

      <div className="pov-shell">

      {/* A link can open any tab, so its notice sits above them all. */}
      {pageNotice && (
        <div className="pov-progress-banner" role="status" style={{ justifyContent: "space-between" }}>
          <span>{pageNotice}</span>
          <button
            type="button"
            className="text-btn"
            onClick={() => {
              setDatasetNotice(null);
              setChangeNotice(null);
            }}
          >
            Dismiss
          </button>
        </div>
      )}

      {/* ==================== TAB 1: EXPLORE ==================== */}
      {tab === "explore" && (
        <>
          <div className="action-bar">
            <div className="inline-controls">
              <div className="segment" role="group" aria-label="Configuration mode">
                <button
                  type="button"
                  aria-pressed={configMode === "guided"}
                  className={configMode === "guided" ? "active" : ""}
                  onClick={() => setConfigMode("guided")}
                >
                  Guided
                </button>
                <button
                  type="button"
                  aria-pressed={configMode === "all"}
                  className={configMode === "all" ? "active" : ""}
                  onClick={() => setConfigMode("all")}
                >
                  All controls
                </button>
              </div>
              {configMode === "all" && (
                <>
                  <div className="segment">
                    {TOP_PRESETS.map(([id, lbl]) => (
                      <button
                        key={id}
                        aria-pressed={activePreset === id && !variantSelect}
                        className={activePreset === id && !variantSelect ? "active" : ""}
                        onClick={() => selectTopPreset(id)}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                  <PeSelect
                    ariaLabel="More presets"
                    size="sm"
                    className="w-[220px] max-w-full"
                    value={variantSelect}
                    placeholder="More presets…"
                    onValueChange={selectVariantPreset}
                    options={Object.entries(availableVariantPresets).map(([k, v]) => ({
                      value: k,
                      label: v.label,
                    }))}
                  />
                </>
              )}
            </div>
            <div className="inline-controls">
              <button
                type="button"
                className="btn-outline"
                onClick={copyShareLink}
              >
                {copyLinkStatus === "copied" ? "Copied link" : "Copy link"}
              </button>
              <span className="section-title" style={{ margin: 0 }}>
                Year
              </span>
              <PeSelect
                ariaLabel="Reference year"
                size="sm"
                className="w-[88px]"
                value={String(year)}
                onValueChange={(v) => setYear(Number(v))}
                options={[...activeYears].reverse().map((yr) => ({
                  value: String(yr),
                  label: String(yr),
                }))}
              />
            </div>
          </div>

          <div
            className={`explorer-layout${configMode === "guided" ? " guided" : ""}`}
          >
            <aside className={`rail${configMode === "guided" ? " guided-rail" : ""}`}>
              {configMode === "guided" ? (
                wizardComplete ? (
                  <WizardSummary
                    dataset={dataset}
                    spec={spec}
                    year={year}
                    baseYear={spec.anchor_year ?? year}
                    activePreset={activePreset}
                    variantSelect={variantSelect}
                    variantPresets={availableVariantPresets}
                    refData={refData}
                    versions={versions}
                    copyLinkStatus={copyLinkStatus}
                    onCopyLink={copyShareLink}
                    onReset={resetWizard}
                    onEditStep={(s) => {
                      setWizardStep(s);
                      setWizardComplete(false);
                    }}
                    onSwitchAllControls={() => setConfigMode("all")}
                  />
                ) : (
                  <Wizard
                    step={wizardStep}
                    setStep={setWizardStep}
                    dataset={dataset}
                    householdNote={householdNote}
                    householdOptionLive={HOUSEHOLD_OPTION_LIVE}
                    onRetryHousehold={
                      bundleState(year, bundles, bundleErrors) === "failed"
                        ? retryCpsBundles
                        : undefined
                    }
                    onSwitchDataset={switchDataset}
                    spec={spec}
                    activePreset={activePreset}
                    variantSelect={variantSelect}
                    variantPresets={availableVariantPresets}
                    years={YEARS}
                    year={year}
                    refData={refData}
                    versions={versions}
                    selectTopPreset={selectTopPreset}
                    selectVariantPreset={selectVariantPreset}
                    updateToggle={updateToggle}
                    setSpecBulk={setSpecBulk}
                    onReset={resetWizard}
                    canReset={
                      dataset !== "cps" ||
                      activePreset !== "spm" ||
                      Boolean(variantSelect) ||
                      wizardStep > 0
                    }
                    onDone={() => setWizardComplete(true)}
                  />
                )
              ) : (
                <>
              <div className="section-title">
                Threshold
              </div>
              <div className="field">
                <label>Structure</label>
                <PeSelect
                  ariaLabel="Threshold structure"
                  size="sm"
                  className="w-full"
                  value={spec.threshold_structure}
                  onValueChange={(v) => updateToggle("threshold_structure", v)}
                  options={[
                    { value: "orshansky_food_multiplier", label: "Orshansky 1963 food (×3)" },
                    { value: "component_basket", label: "BLS CE component basket" },
                    { value: "administrative_guideline", label: "HHS linear guideline" },
                  ]}
                />
              </div>

              <Accordion
                title="Basket & scale options"
                meta={
                  spec.threshold_structure === "component_basket"
                    ? `${ceShareLabel(spec, refData, year)} · ${spec.other_needs_multiplier.toFixed(2)}×`
                    : `${Math.round(spec.threshold_multiplier * 100)}%`
                }
                open={openGroups.has("threshold_details")}
                onToggle={() => toggleGroup("threshold_details")}
              >
                {spec.threshold_structure === "component_basket" && (
                  <>
                    <div className="field">
                      <label className="pov-label-tip">
                        Share of median spending
                        <InfoTip {...CE_SHARE_INFO} />
                      </label>
                      <PeSelect
                        ariaLabel="Share of median spending"
                        size="sm"
                        className="w-full"
                        value={ceShareValue(spec, refData)}
                        onValueChange={(v) =>
                          setSpecBulk((prev) => withCeShare(prev, v, refData))
                        }
                        options={ceShareOptions(refData, spec, year)}
                      />
                    </div>
                    <div className="field">
                      <label className="pov-label-tip">
                        Other-needs multiplier
                        <InfoTip
                          title="Other-needs multiplier"
                          concept="Adds a 20% allowance (1.20×) for non-basket necessities like personal care and household supplies."
                          method="Applies (multiplier − 1) × FCSUti_pooled to the CE component means backed out of BLS's published shares and thresholds."
                        />
                      </label>
                      <PeSelect
                        ariaLabel="Other-needs multiplier"
                        size="sm"
                        className="w-full"
                        value={String(spec.other_needs_multiplier)}
                        onValueChange={(v) =>
                          updateToggle("other_needs_multiplier", Number(v))
                        }
                        options={[
                          { value: "1", label: "1.00× (None)" },
                          { value: "1.15", label: "1.15× (NAS low)" },
                          {
                            value: String(ceOtherNeedsMultiplier),
                            label: `${ceOtherNeedsMultiplier.toFixed(2)}× (BLS standard)`,
                          },
                          { value: "1.25", label: "1.25× (NAS high)" },
                        ]}
                      />
                    </div>
                    <label className="check-row">
                      <input
                        type="checkbox"
                        checked={spec.housing_tenure_split}
                        onChange={(e) =>
                          updateToggle("housing_tenure_split", e.target.checked)
                        }
                      />
                      Housing tenure split
                    </label>
                    {CE_CHOICES_LIVE && refData.ce_choice_ratios && (
                      <CeChoiceControls
                        spec={spec}
                        refData={refData}
                        year={spec.anchor_year ?? year}
                        onChange={updateToggle}
                      />
                    )}
                  </>
                )}
                <div className="field">
                  <label className="pov-label-tip">
                    Geography
                    <InfoTip
                      title="Geographic cost-of-living adjustment"
                      concept="Adjusts the housing portion of thresholds for local rent differences."
                      method={`${rentIndexMethod()} The Alaska and Hawaii option uses HHS guideline schedules.`}
                    />
                  </label>
                  <PeSelect
                    ariaLabel="Geography"
                    size="sm"
                    className="w-full"
                    value={spec.geographic_adjustment}
                    onValueChange={(v) => updateToggle("geographic_adjustment", v)}
                    options={[
                      { value: "none", label: "None (uniform national)" },
                      { value: "acs_rent_index", label: "ACS metro/non-metro rent index" },
                      { value: "alaska_hawaii", label: "Alaska & Hawaii schedule" },
                    ]}
                  />
                </div>
                <div className="field">
                  <label>Equivalence scale</label>
                  <PeSelect
                    ariaLabel="Equivalence scale"
                    size="sm"
                    className="w-full"
                    value={appliedEquivalenceScale(spec)}
                    disabled={Boolean(fixedScaleReason(spec))}
                    onValueChange={(v) => updateToggle("equivalence_scale", v)}
                    options={scaleOptions(spec)}
                  />
                  {fixedScaleReason(spec) && (
                    <p className="wiz-note">{fixedScaleReason(spec)}</p>
                  )}
                </div>
                <div className="field">
                  <label>Threshold multiplier</label>
                  <PeSelect
                    ariaLabel="Threshold multiplier"
                    size="sm"
                    className="w-full"
                    value={String(spec.threshold_multiplier)}
                    onValueChange={(v) =>
                      updateToggle("threshold_multiplier", Number(v))
                    }
                    options={[
                      { value: "0.5", label: "50% (Deep poverty)" },
                      { value: "1", label: "100% (Standard)" },
                      fplOptions.snap,
                      { value: "1.38", label: "138% (Medicaid)" },
                      fplOptions.wic,
                      { value: "2", label: "200%" },
                    ]}
                  />
                </div>
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={spec.include_health_insurance_need}
                    onChange={(e) =>
                      updateToggle("include_health_insurance_need", e.target.checked)
                    }
                  />
                  Include health insurance need
                </label>
              </Accordion>

              <div className="field" style={{ marginTop: 12 }}>
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={spec.anchor_year !== null}
                    disabled={isHealthInclusive(spec)}
                    onChange={(e) =>
                      updateToggle("anchor_year", e.target.checked ? 2019 : null)
                    }
                  />
                  Anchor to fixed base year
                  <InfoTip {...ANCHOR_INFO} />
                </label>
                {isHealthInclusive(spec) && (
                  <p className="wiz-note">{HEALTH_BASE_YEAR_REASON}</p>
                )}
              </div>
              {spec.anchor_year !== null && (
                <>
                  <div className="field">
                    <label>Base year</label>
                    <PeSelect
                      ariaLabel="Base year"
                      size="sm"
                      className="w-full"
                      value={String(spec.anchor_year)}
                      onValueChange={(v) => updateToggle("anchor_year", Number(v))}
                      options={YEARS.map((yr) => ({
                        value: String(yr),
                        label: String(yr),
                      }))}
                    />
                  </div>
                  <div className="field">
                    <label className="pov-label-tip">
                      Inflation index
                      <InfoTip
                        title="FCSUti approximation"
                        method={refData.inflation_indices.fcsuti_cpi.note}
                      />
                    </label>
                    <PeSelect
                      ariaLabel="Inflation index"
                      size="sm"
                      className="w-full"
                      value={spec.inflation_index}
                      onValueChange={(v) => updateToggle("inflation_index", v)}
                      options={allIndices.map(([k, info]) => ({
                        value: k,
                        label: info.display_label ?? info.label,
                      }))}
                    />
                  </div>
                </>
              )}

              <div className="section-title" style={{ marginTop: 22 }}>
                Unit &amp; Resources
              </div>

              <Accordion
                title="Data sources & models"
                meta={
                  dataset === "microcosm"
                    ? "Microcosm · PE calc"
                    : spec.tax_model === "policyengine" ||
                        spec.transfer_source === "policyengine"
                      ? "PolicyEngine"
                      : spec.tax_model === "taxsim"
                        ? "TAXSIM 35"
                        : spec.transfer_source === "reported_dollars_only"
                          ? "Dollars only"
                          : "CPS ASEC"
                }
                open={openGroups.has("sources")}
                onToggle={() => toggleGroup("sources")}
              >
                {dataset === "microcosm" ? (
                  <p style={{ fontSize: 12, color: "var(--muted-foreground)", margin: 0, lineHeight: 1.5 }}>
                    <strong>Microcosm US (2024–2025)</strong> (
                    <code>{versions.microcosm_release}</code> ·{" "}
                    <code>{versions.microcosm_build}</code>) fuses CPS ASEC, IRS PUF,
                    ACS, SIPP &amp; SCF. Taxes and transfers are calculated via PolicyEngine US using
                    Microcosm&apos;s calibrated administrative take-up draws.
                  </p>
                ) : (
                  <>
                <div className="field">
                  <label className="pov-label-tip">
                    Tax model
                    <InfoTip
                      title="Tax microsimulation model"
                      concept="Simulates federal, state, and payroll taxes plus EITC and ACTC on CPS ASEC tax units."
                      method={`Census Tax Model uses exact CPS ASEC columns (0 diffs). ${taxsimMethod(versions)} ${taxsimCoverage(versions)}. PolicyEngine US ${versions.policyengine_us} covers 2021–2025 on identical TAX_ID units (it covers income tax in DC and every state that has one; PE US splits interest, dividends & capital gains using annual IRS SOI totals and disaggregates pensions, withdrawals, survivor & disability pay by CPS source codes).`}
                    />
                  </label>
                  <PeSelect
                    ariaLabel="Tax model"
                    size="sm"
                    wrap
                    value={spec.tax_model}
                    onValueChange={(v) => updateToggle("tax_model", v)}
                    options={taxModels}
                  />
                </div>
                <div className="field">
                  <label className="pov-label-tip">
                    Transfer source
                    <InfoTip {...transferHelp(versions)} />
                  </label>
                  <PeSelect
                    ariaLabel="Transfer source"
                    size="sm"
                    wrap
                    value={spec.transfer_source}
                    onValueChange={(v) => updateToggle("transfer_source", v)}
                    options={transferSources}
                  />
                </div>
                {spec.transfer_source === "reported_dollars_only" && (
                  <p style={{ fontSize: 11.5, color: "var(--muted-foreground)", margin: "2px 0 0" }}>
                    Counts the dollars people report for cash benefits, SNAP and energy help.
                    Housing help, school lunch, WIC and broadband count as $0.
                  </p>
                )}
                {spec.tax_model === "policyengine" && (
                  <p style={{ fontSize: 11.5, color: "var(--muted-foreground)", margin: "2px 0 0" }}>
                    Federal, state &amp; FICA taxes calculated via{" "}
                    <code>policyengine-us {versions.policyengine_us}</code> (2021–2025).
                  </p>
                )}
                {spec.transfer_source === "policyengine" && (
                  <p style={{ fontSize: 11.5, color: "var(--muted-foreground)", margin: "2px 0 0" }}>
                    SNAP, SSI, TANF, WIC &amp; school lunch calculated with{" "}
                    <code>policyengine-us {versions.policyengine_us}</code>{" "}
                    (2024–2025), which {takeUp(versions).rule}. {takeUp(versions).kept} start
                    from their CPS ASEC values.
                  </p>
                )}
                  </>
                )}
              </Accordion>

              <Accordion
                title="Sharing unit rules"
                meta={spec.pool_household
                  ? "Whole household"
                  : `${countOn(unitKeys)}/${unitKeys.length}`}
                open={openGroups.has("unit")}
                onToggle={() => toggleGroup("unit")}
              >
                <label
                  className="check-row"
                  title={
                    dataset === "microcosm"
                      ? "Microcosm US does not separately track related subfamilies."
                      : undefined
                  }
                >
                  <input
                    type="checkbox"
                    checked={spec.pool_related_subfamilies}
                    // Microcosm has no related subfamilies to split, and
                    // Python refuses the split there (#25 review).
                    disabled={dataset === "microcosm"}
                    onChange={(e) => {
                      const on = e.target.checked;
                      setVariantSelect("");
                      setActivePreset(null);
                      setChangeNotice(null);
                      setSpec((prev) => {
                        if (!on && prev.pool_cohabiting_partners) {
                          savedCohabRef.current = {
                            transfer_source: prev.transfer_source,
                            include_housing_subsidies: prev.include_housing_subsidies,
                            include_school_lunch: prev.include_school_lunch,
                            include_wic: prev.include_wic,
                            include_broadband_subsidies: prev.include_broadband_subsidies,
                            deduct_work_and_childcare: prev.deduct_work_and_childcare,
                            deduct_child_support_paid: prev.deduct_child_support_paid,
                          };
                        }
                        return {
                          ...prev,
                          pool_related_subfamilies: on,
                          ...(on
                            ? {}
                            : {
                                pool_cohabiting_partners: false,
                                pool_foster_children: false,
                                pool_unrelated_children_under_15: false,
                                pool_household: false,
                                exclude_unrelated_children_under_15: true,
                                transfer_source:
                                  prev.transfer_source === "reported_receipt"
                                    ? "reported_dollars_only"
                                    : prev.transfer_source,
                                include_housing_subsidies: false,
                                include_school_lunch: false,
                                include_wic: false,
                                include_broadband_subsidies: false,
                                deduct_work_and_childcare: false,
                                deduct_child_support_paid: false,
                              }),
                        };
                      });
                    }}
                  />
                  Pool related subfamilies
                </label>
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={spec.pool_cohabiting_partners}
                    onChange={(e) => {
                      const on = e.target.checked;
                      setVariantSelect("");
                      setActivePreset(null);
                      setChangeNotice(null);
                      setSpec((prev) => {
                        if (!on && prev.pool_cohabiting_partners) {
                          savedCohabRef.current = {
                            transfer_source: prev.transfer_source,
                            include_housing_subsidies: prev.include_housing_subsidies,
                            include_school_lunch: prev.include_school_lunch,
                            include_wic: prev.include_wic,
                            include_broadband_subsidies: prev.include_broadband_subsidies,
                            deduct_work_and_childcare: prev.deduct_work_and_childcare,
                            deduct_child_support_paid: prev.deduct_child_support_paid,
                          };
                          return {
                            ...prev,
                            pool_cohabiting_partners: false,
                            pool_foster_children: false,
                            pool_unrelated_children_under_15: false,
                            pool_household: false,
                            exclude_unrelated_children_under_15: true,
                            transfer_source:
                              prev.transfer_source === "reported_receipt"
                                ? "reported_dollars_only"
                                : prev.transfer_source,
                            include_housing_subsidies: false,
                            include_school_lunch: false,
                            include_wic: false,
                            include_broadband_subsidies: false,
                            deduct_work_and_childcare: false,
                            deduct_child_support_paid: false,
                          };
                        }
                        const restored = on ? savedCohabRef.current || {} : {};
                        if (on) savedCohabRef.current = null;
                        return {
                          ...prev,
                          ...restored,
                          ...(on ? { pool_related_subfamilies: true } : {}),
                          pool_cohabiting_partners: on,
                          pool_foster_children: on,
                          pool_unrelated_children_under_15: on,
                          pool_household: on && prev.pool_household,
                          exclude_unrelated_children_under_15: !on,
                        };
                      });
                    }}
                  />
                  Pool cohabitors, foster & unrelated kids &lt;15
                </label>
                {!spec.pool_cohabiting_partners && (
                  <p style={{ fontSize: 11.5, color: "var(--muted-foreground)", margin: "4px 0 0", lineHeight: 1.45 }}>
                    CPS ASEC publishes imputed housing, lunch, WIC, broadband, work/childcare,
                    and child support paid only at the cohabiting-unit (<code>SPM_ID</code>) level.
                    {spec.transfer_source === "reported_dollars_only" && (
                      <>{" "}SNAP &amp; LIHEAP use reported dollars (<code>HFDVAL</code>/<code>HENGVAL</code>).</>
                    )}
                    {" "}Re-checking restores prior SPM-unit toggles.
                  </p>
                )}
              </Accordion>

              <Accordion
                title="In-kind transfers"
                meta={`${countOn(inkindKeys)}/${inkindKeys.length}`}
                open={openGroups.has("inkind")}
                onToggle={() => toggleGroup("inkind")}
              >
                {[
                  ["include_snap", "SNAP"],
                  ["include_housing_subsidies", "Housing subsidies"],
                  ["include_school_lunch", "School lunch"],
                  ["include_liheap", "LIHEAP energy"],
                  ["include_wic", "WIC"],
                  ["include_broadband_subsidies", "Broadband (2021–24)"],
                ].map(([k, lbl]) => (
                  <div className="pov-label-tip" key={k}>
                    <label className="check-row">
                      <input
                        type="checkbox"
                        checked={spec[k]}
                        onChange={(e) => updateToggle(k, e.target.checked)}
                      />
                      {lbl}
                    </label>
                    {k === "include_housing_subsidies" && <InfoTip {...HOUSING_SUBSIDY_INFO} />}
                  </div>
                ))}
              </Accordion>

              <Accordion
                title="Taxes & credits"
                meta={`${countOn(taxKeys)}/${taxKeys.length}`}
                open={openGroups.has("taxes")}
                onToggle={() => toggleGroup("taxes")}
              >
                {TAX_ITEMS.map(([k, lbl]) => (
                  <label className="check-row" key={k}>
                    <input
                      type="checkbox"
                      checked={spec[k]}
                      onChange={(e) => updateToggle(k, e.target.checked)}
                    />
                    {lbl}
                  </label>
                ))}
              </Accordion>

              <Accordion
                title="Expenses"
                meta={`${countOn(expenseKeys)}/${expenseKeys.length}`}
                open={openGroups.has("expenses")}
                onToggle={() => toggleGroup("expenses")}
              >
                {[
                  ["deduct_medical_oop", "− Medical out-of-pocket"],
                  ["deduct_work_and_childcare", "− Work & childcare"],
                  ["deduct_child_support_paid", "− Child support paid"],
                ].map(([k, lbl]) => (
                  <label className="check-row" key={k}>
                    <input
                      type="checkbox"
                      checked={spec[k]}
                      onChange={(e) => updateToggle(k, e.target.checked)}
                    />
                    {lbl}
                  </label>
                ))}
              </Accordion>

              <Accordion
                title="Health-inclusive accounting (HIPM)"
                meta={`${countOn(flowKeys)}/${flowKeys.length}`}
                open={openGroups.has("flows")}
                onToggle={() => toggleGroup("flows")}
              >
                {spec.deduct_medical_oop && spec.include_health_insurance_benefit && (
                  <p style={{ fontSize: 11.5, color: "#b45309", margin: "0 0 6px", lineHeight: 1.4 }}>
                    Medical costs count twice here: the medical out-of-pocket deduction and the
                    health insurance benefit both subtract them. The HIPM leaves out the deduction.
                  </p>
                )}
                {halfHealthNote(spec) && (
                  <p className="wiz-note" style={{ marginBottom: 6 }}>{halfHealthNote(spec)}</p>
                )}
                <label className="check-row pov-label-tip">
                  <input
                    type="checkbox"
                    checked={spec.include_health_insurance_benefit}
                    onChange={(e) =>
                      updateToggle("include_health_insurance_benefit", e.target.checked)
                    }
                  />
                  Health insurance benefit (resources)
                  <InfoTip
                    title="HIPM health insurance benefit"
                    concept="Adds the value of coverage for insured individuals minus premiums and non-premium MOOP (capped for insured people)."
                    method="povcalc's public-use HIPM approximation: HIB = full-year HIN for anyone insured at any time in the year (COV==1), $0 otherwise; subtracts reported premiums (PHIP_VAL) plus the Medicare Part B premiums simulated in the CPS ASEC (PEMCPREM) and PMED_VAL+POTC_VAL non-premium MOOP, in full for the uninsured and, for insured people, capped at $0 with Medicaid, CHIP, or other means-tested coverage (MCAID==1), else the CMS MA MOOP cap for 65+/Medicare or the statutory ACA OOP max. Census instead assigns zero value to unsubsidized coverage, gives part-year Medicaid enrollees part-year benefits, and caps premium spending."
                  />
                </label>
                <label className="check-row pov-label-tip">
                  <input
                    type="checkbox"
                    checked={spec.include_health_insurance_need}
                    onChange={(e) =>
                      updateToggle("include_health_insurance_need", e.target.checked)
                    }
                  />
                  Health insurance need (threshold)
                  <InfoTip
                    title="HIPM health insurance need"
                    concept="Adds a basic health insurance benchmark to the poverty threshold."
                    method={"povcalc's public-use HIPM approximation: 51-state ACA SLCSP (age-40 benchmarks adjusted to other ages by CMS's default curve or the MA or DC curve; per-person NY and VT rates in place of family tiers; federal 3-child <21 cap, applied to the NY and VT approximation too) for people under 65 without Medicare; CMS Medicare Part B + Part D base premiums for 65+/Medicare. Census uses rating-area benchmark plans and the average government contribution to Medicare plus a drug plan. The all-person poverty rate is within 0.20 pp of the rates in Census's HIPM working papers (2022–2024). The deep-poverty and below-200% lines and the threshold multiplier scale only the non-health part of the threshold and add the full need, as Census does for its poverty ratios. Census publishes no HIPM poverty gap; povcalc measures it as a share of the non-health part. " + HIPM_PREMIUMS}
                  />
                </label>
              </Accordion>

              <Accordion
                title="Cash programs"
                meta={`${countOn(cashKeys)}/${cashKeys.length}`}
                open={openGroups.has("cash")}
                onToggle={() => toggleGroup("cash")}
              >
                {[
                  ["include_social_security", "Social Security"],
                  ["include_ssi", "SSI"],
                  ["include_tanf", "TANF / Public Assistance"],
                  ["include_unemployment_insurance", "Unemployment Insurance"],
                  ["include_workers_comp", "Workers' Compensation"],
                  ["include_child_support_received", "Child support received"],
                ].map(([k, lbl]) => (
                  <label className="check-row" key={k}>
                    <input
                      type="checkbox"
                      checked={spec[k]}
                      onChange={(e) => updateToggle(k, e.target.checked)}
                    />
                    {lbl}
                  </label>
                ))}
              </Accordion>
                </>
              )}
            </aside>

            <main className="results-canvas">
              {/* A preset's rate can come from the summary while its year's
                  bundle failed; the hero below offers Retry only when it
                  has no rate to show. */}
              {yearBundleFailed && !heroShowsBundleFailure && (
                <div className="pov-progress-banner" role="alert">
                  <span>
                    The {dataset === "microcosm" ? "Microcosm" : "CPS ASEC"}{" "}
                    microdata bundle for {year} did not download, so{" "}
                    {dataset === "microcosm"
                      ? "custom settings are"
                      : "custom settings and household pooling are"}{" "}
                    unavailable.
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
              {activeLoadProgress && !activeBundles[year] && (
                <div className="pov-progress-banner" role="status" aria-live="polite">
                  <div className="pov-spinner" />
                  <span>
                    {activeLoadProgress.stage === "parsing"
                      ? `Preparing ${dataset === "microcosm" ? "Microcosm" : "CPS ASEC"} microdata for ${activeLoadProgress.activeYear}…`
                      : `Loading ${dataset === "microcosm" ? "Microcosm" : "CPS ASEC"} microdata for ${activeLoadProgress.activeYear}${
                          activeLoadProgress.pct != null ? ` (${activeLoadProgress.pct}%)` : "…"
                        }`}
                  </span>
                  <div className="pov-progress-track">
                    <div
                      className={`pov-progress-fill${
                        activeLoadProgress.pct == null ? " indeterminate" : ""
                      }`}
                      style={
                        activeLoadProgress.pct != null
                          ? { width: `${activeLoadProgress.pct}%` }
                          : undefined
                      }
                    />
                  </div>
                </div>
              )}

              {spec.threshold_structure === "component_basket" &&
                (!spec.ce_include_inkind || !spec.ce_include_internet) && (
                  <p className="wiz-note">
                    {(spec.anchor_year ?? year) === 2018 ? (
                      <>The 2018 basket includes neither home internet nor imputed in-kind benefits,
                        so this choice takes nothing out of it.</>
                    ) : (
                      <>This preset subtracts {!spec.ce_include_inkind ? "imputed in-kind benefits" : "home internet"} from
                        the original band means. Households trade off spending across items,
                        so removing one can change which households fall in the band.
                        This calculation keeps the original ranking.</>
                    )}
                    {!spec.ce_include_inkind && " Food spending still includes purchases made with SNAP."}
                    {thresholdsCorrected(spec.anchor_year ?? year) &&
                      ` It starts from the thresholds BLS corrected in July 2026, ${
                        spec.ce_include_internet || (spec.anchor_year ?? year) !== year
                          ? "not the ones first published."
                          : "so we compare it with the SPM on corrected thresholds."}`}
                  </p>
                )}
              <div className="sr-only" aria-live="polite" aria-atomic="true">
                {liveResult && `${measureLabel(activePreset, variantSelect, availableVariantPresets)}, ${year}, ${liveResult.all_pct.toFixed(2)}%`}
              </div>
              {liveResult ? (
                <div className="hero-row" ref={heroRef}>
                  <div>
                    <div className="hero-number">{liveResult.all_pct.toFixed(2)}%</div>
                    <div className="hero-caption">
                      {year} US poverty rate ·{" "}
                      {(liveResult.poor_thousands / 1000).toFixed(1)}M of{" "}
                      {(liveResult.universe_thousands / 1000).toFixed(1)}M people
                      {Math.abs(liveResult.all_pct - officialOpm.all_pct) >= 0.005 && (
                        <> · {fmtDelta(liveResult.all_pct - officialOpm.all_pct)} vs CPS OPM</>
                      )}
                      {Math.abs(liveResult.all_pct - spmBeside.all_pct) >= 0.005 && (
                        <> · {spmDelta(liveResult.all_pct)}</>
                      )}
                      {dataset === "cps" && selectedVariant?.description && (
                        <InfoTip title={selectedVariant.label} method={selectedVariant.description} />
                      )}
                    </div>
                    {liveResult.deep_50_pct != null && (
                      <div className="hero-caption" style={{ marginTop: 4 }}>
                        {depth.deep}: <strong>{liveResult.deep_50_pct.toFixed(2)}%</strong> ·{" "}
                        {depth.near}: <strong>{liveResult.near_200_pct.toFixed(2)}%</strong> ·{" "}
                        Poverty gap (FGT1): <strong>{liveResult.fgt1_pct.toFixed(2)}%</strong>
                        {spec.include_health_insurance_need && " of the non-health part of the threshold, at most 100% for each unit"}
                      </div>
                    )}
                  </div>
                  <div className="stat-line">
                    {breakdownStats.map(([lbl, val, dotColor]) => (
                      <div className="stat-item" key={lbl}>
                        <div className="k">
                          {dotColor && (
                            <span
                              style={{
                                display: "inline-block",
                                width: 7,
                                height: 7,
                                borderRadius: "50%",
                                background: dotColor,
                                marginRight: 5,
                                verticalAlign: "middle",
                              }}
                            />
                          )}
                          {lbl}
                        </div>
                        <div className="v">{val.toFixed(2)}%</div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : spec.pool_household && activeBundles[year] &&
                !householdAvailable ? (
                <div className="hero-row" role="status">
                  {householdNote}
                </div>
              ) : peCoverageNotice ? (
                <div className="hero-row">
                  <div style={{ padding: "12px 0" }}>
                    <div style={{ fontWeight: 600 }}>{peCoverageNotice}</div>
                    <div className="hero-caption" style={{ marginTop: 4 }}>
                      <button
                        type="button"
                        className="text-btn"
                        style={{ padding: 0, textDecoration: "underline" }}
                        onClick={() => setYear(2025)}
                      >
                        Jump to 2025
                      </button>{" "}
                      or click a highlighted year on the chart.
                    </div>
                  </div>
                </div>
              ) : modelNotice ? (
                <div className="hero-row" role="status">
                  {modelNotice}
                </div>
              ) : heroShowsBundleFailure ? (
                <div className="hero-row" role="alert">
                  <div style={{ padding: "12px 0" }}>
                    <div style={{ fontWeight: 600 }}>
                      The {dataset === "microcosm" ? "Microcosm" : "CPS ASEC"}{" "}
                      microdata bundle for {year} did not download.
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
                <div className="hero-row">
                  <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px 0" }}>
                    <div className="pov-spinner lg" />
                    <div>
                      <div style={{ fontWeight: 600 }}>
                        Calculating custom {year} measure…
                      </div>
                      <div className="hero-caption" style={{ marginTop: 2 }}>
                        Waiting for the {dataset === "microcosm" ? "Microcosm" : "CPS ASEC"} microdata bundle for {year} to finish downloading.
                      </div>
                    </div>
                  </div>
                </div>
              )}

              <div className="chart-block">
                <div
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 12,
                    marginBottom: 4,
                  }}
                >
                  <h2 style={{ margin: 0 }}>
                    {trendSpan} poverty rate
                  </h2>
                  <div className="segment sm" role="group" aria-label="Chart breakdown">
                    {[
                      ["overall", "Overall"],
                      ["age", "By age"],
                      ["race", "By race"],
                      ["housing", "By housing"],
                      ["health", "By insurance"],
                      ...(dataset === "cps" ? [["metro", "By metro"]] : []),
                    ].map(([k, lbl]) => (
                      <button
                        key={k}
                        aria-pressed={breakdown === k}
                        className={breakdown === k ? "active" : ""}
                        onClick={() => setBreakdown(k)}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                </div>
                <p className="chart-sub">
                  {breakdown === "overall"
                    ? `Your selection (teal) compared with the official measure (OPM) and the SPM as published, from CPS ASEC (${trendSpan}). ${
                        trend.years[0] < activeYears[0]
                          ? `Click any year from ${activeYears[0]} on to inspect it.`
                          : "Click any year to inspect."}`
                    : `Selected measure broken down by ${{
                        age: "age group",
                        race: "race and Hispanic origin, in five groups that don't overlap",
                        metro: "metropolitan vs. non-metropolitan residence",
                        housing: "housing tenure",
                        health: "health insurance coverage",
                      }[breakdown]} across ${
                        dataset === "microcosm" ? "Microcosm US" : "CPS ASEC"} (${{
                        metro: "GTMETSTA, ",
                      }[breakdown] ?? ""}${trendSpan}).${
                        breakdown === "health" && dataset === "cps" && spec.include_health_insurance_need
                          ? " The uninsured group leaves out infants born after the reference year, as Census's HIPM working papers do."
                          : ""}${breakdown === "race" ? ` ${RACE_GROUPS_NOTE}` : ""}${
                        breakdown === "housing" ? ` ${HOUSING_GROUPS_NOTE}` : ""}`}
                </p>
                <TrendChart
                  years={trend.years}
                  series={trend.series}
                  breakMarks={gaps}
                  selectableYears={activeYears}
                  selectedYear={year}
                  onSelectYear={(yr) => {
                    if (activeYears.includes(yr)) setYear(yr);
                  }}
                />
                <TrendNotes
                  leads={dataset === "cps"
                    ? [
                        ...(breakdown === "age" && sameSpec(spec, defaultSpecForPreset("hipm", refData))
                          ? [olderAdultHipmNote(summary)]
                          : []),
                        ...(trend.series.some((s) => s.measure === "spm") ? [CORRECTED_SPM_NOTE] : []),
                        SAMPLING_NOTE,
                      ]
                    : []}
                  startNote={startNote}
                  missingNote={missingNote}
                  breaks={gaps}
                  cautions={cautions}
                  measureNote={measureNote}
                  provenance={provenance}
                  sources={{ ...history?.comparability.sources, ...METRO_SOURCES, ...POPULATION_SOURCES }}
                  open={showTrendNotes}
                  onToggle={() => setShowTrendNotes((v) => !v)}
                />
                <div style={{ display: "flex", gap: 12, marginTop: 8, alignItems: "center" }}>
                  <button
                    type="button"
                    className="text-btn"
                    style={{ paddingLeft: 0 }}
                    aria-expanded={showDataTable}
                    onClick={() => setShowDataTable((v) => !v)}
                  >
                    {showDataTable ? "Hide data table −" : "View data table +"}
                  </button>
                  <button
                    type="button"
                    className="text-btn"
                    onClick={downloadTrendCsv}
                  >
                    Download CSV ↓
                  </button>
                </div>
                {showDataTable && (
                  <div className="table-scroll" style={{ marginTop: 8 }}>
                    <table className="clean-table wide-table">
                      <thead>
                        <tr>
                          <th>Series</th>
                          {trend.years.map((yr) => {
                            const gap = gaps.find((g) => g.to === yr);
                            return (
                              <React.Fragment key={yr}>
                                {gap && (
                                  <th
                                    className="trend-gap"
                                    title={`${gap.from}–${gap.to}: ${gap.label}`}
                                  >
                                    {gap.letter}
                                  </th>
                                )}
                                <th className="num">{yr}</th>
                              </React.Fragment>
                            );
                          })}
                        </tr>
                      </thead>
                      <tbody>
                        {trend.series.map((s) => (
                          <tr key={s.name}>
                            <td role="rowheader"><strong>{s.name}</strong></td>
                            {trend.years.map((yr, i) => {
                              const gap = gaps.find((g) => g.to === yr);
                              const v = s.values[i];
                              return (
                                <React.Fragment key={yr}>
                                  {gap && (
                                    <td className="trend-gap" data-label={gap.letter}>
                                      {gap.lines.includes(s.name) ? "break" : ""}
                                    </td>
                                  )}
                                  <td className="num" data-label={yr}>
                                    {v == null ? "—" : `${v.toFixed(2)}%`}
                                  </td>
                                </React.Fragment>
                              );
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="drawer">
                <div className="drawer-header">
                  <button className="text-btn" aria-expanded={showCode} onClick={() => setShowCode(!showCode)}>
                    {showCode ? "Hide Python / Stata code −" : "Export Python / Stata code +"}
                  </button>
                  {showCode && (
                    <div className="inline-controls">
                      <div className="segment sm">
                        <button
                          aria-pressed={codeTab === "python"}
                          className={codeTab === "python" ? "active" : ""}
                          onClick={() => setCodeTab("python")}
                        >
                          Python
                        </button>
                        <button
                          aria-pressed={codeTab === "stata"}
                          className={codeTab === "stata" ? "active" : ""}
                          onClick={() => setCodeTab("stata")}
                        >
                          Stata
                        </button>
                      </div>
                      {codeTab === "stata" && dataset !== "microcosm" &&
                        !spec.pool_household && (
                        <div className="segment sm">
                          <button
                            aria-pressed={stataMode === "native"}
                            className={stataMode === "native" ? "active" : ""}
                            onClick={() => setStataMode("native")}
                          >
                            Native .do
                          </button>
                          <button
                            aria-pressed={stataMode === "bridge"}
                            className={stataMode === "bridge" ? "active" : ""}
                            onClick={() => setStataMode("bridge")}
                          >
                            Python bridge
                          </button>
                        </div>
                      )}
                      <button
                        className="btn-outline"
                        disabled={!codeText}
                        onClick={() => {
                          navigator.clipboard?.writeText(codeText);
                          setCopied(true);
                          setTimeout(() => setCopied(false), 1200);
                        }}
                      >
                        {copied ? "Copied" : "Copy"}
                      </button>
                    </div>
                  )}
                </div>
                {showCode && (codeText ? (
                  <pre className="code-box">{codeText}</pre>
                ) : (
                  <p className="wiz-note">
                    {exportNotice ??
                      "Stata export does not support whole-household pooling."}
                  </p>
                ))}
              </div>
              <p className="pov-pumf-note">
                {dataset === "microcosm" ? (
                  <>
                    Computed with <code>povcalc {versions.povcalc}</code> on{" "}
                    <strong>Microcosm US</strong> (<code>{versions.microcosm_release}</code> ·{" "}
                    <code>{versions.microcosm_build}</code>) via PolicyEngine US (calculated taxes
                    and transfers with calibrated administrative take-up). Survey-reported values
                    are not tracked on PUF replicates.
                  </>
                ) : (
                  <>
                    Computed with <code>povcalc {versions.povcalc}</code> from CPS ASEC
                    public-use microdata ({trendSpan}; 0 row-level arithmetic mismatches).
                    {peOverlays.length > 0 && (
                      <>
                        {" "}
                        Active PolicyEngine US {peOverlays.join(" and ")} overlay
                        built with{" "}
                        <code>policyengine-us {versions.policyengine_us}</code>.
                      </>
                    )}{" "}
                    {yearSpan(YEARS)} OPM and SPM rates for all people may differ slightly
                    (~0.0–0.1 pp) from the rates published in each Census P60 report (2018 SPM:
                    revised P60-268) due to public-use disclosure protections (top-coding,
                    geographic masking, and rounding). {groupRateNote(summary)}
                    {pastSpan && ` Our ${pastSpan} official (OPM) and supplemental (SPM) poverty rates for all people are within 0.1 percentage points of the ones in the historical tables of Census's 2023 poverty report (P60-283, Tables A-3 and B-2). That report's SPM rates for 2009, 2014 and 2015 differ by 0.2–0.3 points from the ones in the annual SPM reports Census published in 2011, 2015 and 2016.`}
                    {" "}<a href="https://github.com/PolicyEngine/povcalc/blob/main/CHANGELOG.md" target="_blank" rel="noopener noreferrer">Changelog</a>
                  </>
                )}
              </p>
            </main>
          </div>
        </>
      )}

      {/* ==================== TAB 2: OPM -> SPM ==================== */}
      {tab === "decompose" && (
        <div>
          <div className="action-bar">
            <div className="segment">
              {[
                ["shapley", "Shapley"],
                ["waterfall", "9-Step Bridge"],
                ["trend_19", "2019→2025 Trend"],
                ["trend_21", "2021→2025 Trend"],
                ["trend_22", "2022→2025 Trend"],
                ["marginal", "Marginal Elements"],
              ].map(([id, lbl]) => (
                <button
                  key={id}
                  aria-pressed={decompMode === id}
                  className={decompMode === id ? "active" : ""}
                  onClick={() => setDecompMode(id)}
                >
                  {lbl}
                </button>
              ))}
            </div>
            <div className="inline-controls">
              <PeSelect
                ariaLabel="Age group"
                size="sm"
                className="w-[175px]"
                value={decompAge}
                onValueChange={setDecompAge}
                options={DECOMP_AGES}
              />
              {!decompMode.startsWith("trend_") && (
                <PeSelect
                  ariaLabel="Decomposition year"
                  size="sm"
                  className="w-[88px]"
                  value={String(year)}
                  onValueChange={(v) => setYear(Number(v))}
                  options={[...YEARS].reverse().map((yr) => ({
                    value: String(yr),
                    label: String(yr),
                  }))}
                />
              )}
            </div>
          </div>

          {decompMode === "shapley" && (() => {
            const sh = summary.shapley_opm_to_spm[yrStr];
            const field = `${decompAge}_pp`;
            return (
              <div>
                <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
                  {year} OPM ({sh.opm_pct[decompAge].toFixed(2)}%) → SPM (
                  {sh.spm_pct[decompAge].toFixed(2)}%) · Gap:{" "}
                  {fmtDelta(sh.total_gap_pp[decompAge])}
                </h2>
                <p className="chart-sub">
                  Domain-first unit pooling plus order-independent 64-coalition Shapley attribution
                  across the six resource and threshold dimensions.
                </p>
                <DivergingBarChart
                  items={sh.components.map((c) => ({ label: decompositionLabel(c.label), value: c[field] }))}
                />
              </div>
            );
          })()}

          {decompMode === "waterfall" && (() => {
            const br = summary.opm_to_spm_bridges[yrStr];
            const deltaKey = `delta_${decompAge}_pp`;
            return (
              <div>
                <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
                  {year} 9-Step Sequential Bridge (OPM → SPM)
                </h2>
                <p className="chart-sub">
                  Exact microdata progression from Census OPM (0 diffs) to Census SPM (0 diffs).
                  {" "}The chart counts the OPM as step 1, so its nine steps are numbered 2 to 10. From step 3, where they enter, housing subsidies keep the values Census capped at its own thresholds, so step 9 differs from the SPM without geographic adjustment on the Explore tab.
                </p>
                <DivergingBarChart
                  items={br.steps.slice(1).map((s) => ({ label: decompositionLabel(s.label), value: s[deltaKey] }))}
                />
              </div>
            );
          })()}

          {(decompMode === "trend_19" || decompMode === "trend_21" || decompMode === "trend_22") && (() => {
            const key =
              decompMode === "trend_19"
                ? "2019_to_2025"
                : decompMode === "trend_21"
                  ? "2021_to_2025"
                  : "2022_to_2025";
            const td = summary.trend_divergence[key];
            const field = `${decompAge}_pp`;
            const comparison = spmComparisonNote(history, td.from_year, td.to_year);
            return (
              <div>
                <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
                  {td.from_year} → {td.to_year} Divergence: ΔOPM{" "}
                  {fmtDelta(td.opm_change_pp[decompAge])} vs. ΔSPM{" "}
                  {fmtDelta(td.spm_change_pp[decompAge])} · Net{" "}
                  {fmtDelta(td.divergence_pp[decompAge])}
                </h2>
                <p className="chart-sub">
                  Shapley difference-in-differences explaining why SPM and OPM diverged.
                </p>
                {comparison && <p className="chart-sub">{comparison}</p>}
                <DivergingBarChart
                  items={td.drivers.map((d) => ({ label: decompositionLabel(d.label), value: d[field] }))}
                />
              </div>
            );
          })()}

          {decompMode === "marginal" && (() => {
            const rows = summary.marginal_element_effects[yrStr];
            const field = `effect_${decompAge}_pp`;
            const sorted = [...rows].sort((a, b) => a[field] - b[field]);
            return (
              <div>
                <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
                  {year} Marginal Element Effects on the {spmName(year)}
                </h2>
                <p className="chart-sub">
                  Census P60 style (rates: P60-290 Table 5; Table B-6 in P60-283 and P60-287):
                  the SPM rate with each element minus the rate after removing that element
                  alone; negative values mean the element lowers poverty.
                </p>
                <DivergingBarChart
                  items={sorted.map((r) => ({ label: decompositionLabel(r.label), value: r[field] }))}
                />
              </div>
            );
          })()}
          <p className="pov-pumf-note">
            Federal tax in these charts is before refundable credits but after nonrefundable ones.
          </p>
        </div>
      )}

      {/* ==================== TAB 3: INFLATION ==================== */}
      {tab === "inflation" && (() => {
        const sweepRoot =
          infAnchor === 2019 && summary.inflation_sweeps_from_2019
            ? summary.inflation_sweeps_from_2019
            : summary.inflation_sweeps_from_2021;
        const infYears = infAnchor === 2019 ? [2025, 2024, 2023, 2022, 2021, 2020] : [2025, 2024, 2023, 2022];
        const effYear = infYears.includes(year) ? year : 2025;
        const effYrStr = String(effYear);
        const raw =
          infBase === "opm"
            ? sweepRoot.opm[effYrStr]
            : sweepRoot.spm_anchored[effYrStr];
        const aggregate = raw.filter((r) => r.category === "aggregate");
        const nAggregate = aggregate.length;
        const filtered = infFilter === "aggregate" ? aggregate : raw;
        const sorted = [...filtered].sort((a, b) => a.all_pct - b.all_pct);
        // Name BLS's series only once the sweep rows include it.
        const hasBlsFcsuti = raw.some((r) => r.inflation_index === "bls_fcsuti");
        return (
          <div>
            <div className="action-bar">
              <div className="inline-controls">
                <div className="segment">
                  <button
                    aria-pressed={infBase === "opm"}
                    className={infBase === "opm" ? "active" : ""}
                    onClick={() => setInfBase("opm")}
                  >
                    OPM
                  </button>
                  <button
                    aria-pressed={infBase === "spm"}
                    className={infBase === "spm" ? "active" : ""}
                    onClick={() => setInfBase("spm")}
                  >
                    Anchored SPM
                  </button>
                </div>
                <div className="segment sm">
                  <button
                    aria-pressed={infAnchor === 2019}
                    className={infAnchor === 2019 ? "active" : ""}
                    onClick={() => setInfAnchor(2019)}
                  >
                    2019 base
                  </button>
                  <button
                    aria-pressed={infAnchor === 2021}
                    className={infAnchor === 2021 ? "active" : ""}
                    onClick={() => setInfAnchor(2021)}
                  >
                    2021 base
                  </button>
                </div>
              </div>
              <div className="inline-controls">
                <div className="segment sm">
                  <button
                    aria-pressed={infFilter === "aggregate"}
                    className={infFilter === "aggregate" ? "active" : ""}
                    onClick={() => setInfFilter("aggregate")}
                  >
                    Aggregate ({nAggregate})
                  </button>
                  <button
                    aria-pressed={infFilter === "all"}
                    className={infFilter === "all" ? "active" : ""}
                    onClick={() => setInfFilter("all")}
                  >
                    All {raw.length}
                  </button>
                </div>
                <PeSelect
                  ariaLabel="Inflation comparison year"
                  size="sm"
                  className="w-[88px]"
                  value={String(effYear)}
                  onValueChange={(v) => setYear(Number(v))}
                  options={infYears.map((yr) => ({
                    value: String(yr),
                    label: String(yr),
                  }))}
                />
              </div>
            </div>
            <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
              {effYear} {infBase === "opm" ? "OPM" : "Anchored SPM"} Uprated from {infAnchor}
            </h2>
            <p className="chart-sub">
              Teal marks the official CPI-U benchmark, blue marks aggregate indices
              and gray marks CPI-U sub-indices.{" "}
              {hasBlsFcsuti && "BLS’s posted index is the primary FCSUti series. "}
              The approximation uses fixed, hand-set weights and omits internet.
              <InfoTip
                title="FCSUti approximation"
                method={refData.inflation_indices.fcsuti_cpi.note}
              />
            </p>
            {infBase === "spm" && <p className="wiz-note">{ANCHORED_SUBSIDIES}</p>}
            <HorizontalBarChart
              highlightKey="cpi_u"
              items={sorted.map((r) => ({
                key: r.inflation_index,
                label: refData.inflation_indices[r.inflation_index].display_label ??
                  refData.inflation_indices[r.inflation_index].label,
                value: r.all_pct,
                category: r.category,
              }))}
            />
          </div>
        );
      })()}

      {/* ==================== TAB 4: VERIFICATION ==================== */}
      {tab === "audit" && (
        <div>
          <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
            Row-by-Row CPS ASEC Audit ({summary.total_person_rows_verified.toLocaleString()} rows ·{" "}
            {auditTotals(summary.microdata_audits, YEARS).arithmetic.toLocaleString()} arithmetic mismatches)
          </h2>
          <p className="chart-sub">
            {figuresAsOf(versions, DATA_VERSION)}
          </p>
          <p className="chart-sub">
            We reconstructed the results from
            public-use CPS ASEC microdata (person-level income columns, FTYPE 3→1 pooling,
            official 48-cell OPM tables, and SPM resource identities across 2018–2025).
            {perlisSentence(auditTotals(summary.microdata_audits, YEARS).perlis)} OPM and
            SPM rates for all people may differ slightly (~0.0–0.1 pp) from the rates published in
            each Census P60 report (2018 SPM: revised P60-268) due to public-use top-coding,
            geographic masking, and rounding. {groupRateNote(summary)}
          </p>
          <div className="table-scroll">
            <table className="clean-table wide-table">
              <thead>
                <tr>
                  <th>Year</th>
                  <th className="num">Persons</th>
                  <th className="num">Related Units</th>
                  <th className="num">Cohabiting Units</th>
                  <th className="num">FTOTVAL Diffs</th>
                  <th className="num">OPM Diffs</th>
                  <th className="num">SPM Res Diffs</th>
                  <th className="num">SPM Diffs</th>
                </tr>
              </thead>
              <tbody>
                {YEARS.map((yr) => {
                  const a = summary.microdata_audits[String(yr)];
                  return (
                    <tr key={yr}>
                      <td role="rowheader"><strong>{yr}</strong></td>
                      <td data-label="Persons" className="num">{a.n_persons.toLocaleString()}</td>
                      <td data-label="Related Units" className="num">{a.n_opm_units.toLocaleString()}</td>
                      <td data-label="Cohabiting Units" className="num">{a.n_spm_units.toLocaleString()}</td>
                      <td data-label="FTOTVAL Diffs" className="num neg">{a.opm_ftotval_vs_raw21_mismatches}</td>
                      <td data-label="OPM Diffs" className="num neg">{a.opm_poor_mismatches}</td>
                      <td data-label="SPM Res Diffs" className="num neg">{a.spm_resources_mismatches}</td>
                      <td data-label="SPM Diffs" className="num neg">{a.spm_poor_mismatches}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="section-gap">
            <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
              {year} Official OPM vs. {spmName(year)} vs. HIPM
            </h2>
            <p className="chart-sub">
              All three measures constructed from the same atomic PovertyMeasure specification.
              The uninsured rows count infants born after the reference year under the OPM and SPM,
              as Census&apos;s P60 reports do, and leave them out under the HIPM, as Census&apos;s
              HIPM working papers do. The HIPM&apos;s 50% and 200% lines scale only the non-health part
              of the threshold and add the full health need, as Census does for its poverty ratios.
            </p>
            <div className="table-scroll">
              <table className="clean-table">
                <thead>
                  <tr>
                    <th>Subgroup</th>
                    <th className="num">OPM</th>
                    <th className="num">SPM</th>
                    <th className="num">HIPM</th>
                  </tr>
                </thead>
                <tbody>
                  {[
                    ["All persons", "all_pct"],
                    ["Children (<18)", "child_pct"],
                    ["Older adults (65+)", "older_adult_pct"],
                    ["White (non-Hispanic)", "white_pct"],
                    ["Black (non-Hispanic)", "black_pct"],
                    ["Hispanic", "hispanic_pct"],
                    ["Asian (non-Hispanic)", "asian_pct"],
                    ["AIAN / NHPI / Multiracial (NH)", "other_race_pct"],
                    ["Metropolitan", "metro_pct"],
                    ["Non-metropolitan", "nonmetro_pct"],
                    ["Owners (no mortgage) and rent-free", "owner_without_mortgage_pct"],
                    ["Renters", "renter_pct"],
                    ["Insured", "insured_pct"],
                    ["Uninsured", "uninsured_pct"],
                    ["Deep poverty (<50%)", "deep_50_pct"],
                    ["Below 200% of the threshold", "near_200_pct"],
                  ].map(([lbl, k]) => {
                    const p = summary.presets[yrStr];
                    return (
                      <tr key={k}>
                        <td>{lbl}</td>
                        <td className="num">{p.opm[k].toFixed(2)}%</td>
                        <td className="num">{p.spm[k].toFixed(2)}%</td>
                        <td className="num"><strong>{p.hipm[k].toFixed(2)}%</strong></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          <div className="section-gap">
            <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
              Published Census Bureau Benchmarks vs. povcalc (2018–2025)
            </h2>
            <p className="chart-sub">
              Cross-check of <code>povcalc</code> CPS ASEC public-use outputs against published
              Census Bureau reports (P60-266 through P60-290) and Census HIPM working papers.
              Headline OPM and SPM rates fall within 0.07 pp of the rates published in each P60
              report (2018 SPM: revised P60-268); all but the 2018 SPM round to the published
              figure. The six marginal program-effect counts shown here (P60-290 Table 6; Table B-7 in P60-283
              and P60-287) fall within 0.08M, and five of the six match when both are rounded to 0.1M.
              Some others miss by more, such as 0.16M for the 2024 refundable Child Tax Credit and
              0.11M for 2024 medical expenses. The paper gives Census&apos;s 2023 counts for Social Security,
              housing subsidies, and medical expenses in thousands, so its gaps for those rows differ slightly
              from this table&apos;s.
              The 2023 refundable-credit row sums separate EITC and ACTC effects, while Census
              removes both credits together, so the count leaves it out.{" "}
              <code>povcalc</code>&apos;s public-use HIPM approximation uses 51-state ACA SLCSP
              benchmarks, CMS Medicare Part B/D/MA schedules, reported premiums (<code>PHIP_VAL</code>),
              and the Medicare Part B premiums simulated in the CPS ASEC (<code>PEMCPREM</code>). It comes within
              0.20 pp of the all-person rates in Census&apos;s
              HIPM working papers across 2022–2024 (0.08–0.14 pp against the revised 2022–2024
              series). Census links each of the 502 rating areas&apos; benchmark plans at the
              lowest public-use geography (county where identified, else metro, else state).{" "}
              {HIPM_PREMIUMS}
            </p>
            <p className="chart-sub">{olderAdultHipmNote(summary)}</p>
            <p className="chart-sub">{CORRECTED_SPM_COLUMN_NOTE}</p>
            <div className="table-scroll">
              <table className="clean-table wide-table">
                <thead>
                  <tr>
                    <th>Benchmark</th>
                    <th>Source</th>
                    <th className="num">Published</th>
                    <th className="num">Census, corrected</th>
                    <th className="num">povcalc</th>
                    <th className="num">Diff</th>
                  </tr>
                </thead>
                <tbody>
                  {(() => {
                    const getMargM = (yrKey, needle) => {
                      const rows = summary.marginal_element_effects?.[yrKey] || [];
                      const row = rows.find((r) => r.label.includes(needle));
                      const popM = (summary.presets?.[yrKey]?.spm?.universe_thousands || 0) / 1000;
                      return row ? (row.effect_all_pp / 100) * popM : null;
                    };
                    const benchRows = [
                      ["2025 OPM (All persons)", "Census P60-290", 10.2, summary.presets["2025"].opm.all_pct, "pct"],
                      ["2025 OPM (Children <18)", "Census P60-290", 13.4, summary.presets["2025"].opm.child_pct, "pct"],
                      ["2025 OPM (Older adults 65+)", "Census P60-290", 9.8, summary.presets["2025"].opm.older_adult_pct, "pct"],
                      ["2025 SPM (All persons)", "Census P60-290", 13.1, summary.presets["2025"].spm.all_pct, "pct"],
                      ["2025 SPM (Children <18)", "Census P60-290", 13.4, summary.presets["2025"].spm.child_pct, "pct"],
                      ["2025 SPM (Older adults 65+)", "Census P60-290", 15.4, summary.presets["2025"].spm.older_adult_pct, "pct"],
                      ["2024 OPM (All persons)", "Census P60-287", 10.6, summary.presets["2024"].opm.all_pct, "pct"],
                      ["2024 OPM (Children <18)", "Census P60-287", 14.3, summary.presets["2024"].opm.child_pct, "pct"],
                      ["2024 SPM (All persons)", "Census P60-287", 12.9, summary.presets["2024"].spm.all_pct, "pct"],
                      ["2023 OPM (All persons)", "Census P60-283", 11.1, summary.presets["2023"].opm.all_pct, "pct"],
                      ["2023 SPM (All persons)", "Census P60-283", 12.9, summary.presets["2023"].spm.all_pct, "pct"],
                      ["2022 OPM (All persons)", "Census P60-280", 11.5, summary.presets["2022"].opm.all_pct, "pct"],
                      ["2022 SPM (All persons)", "Census P60-280", 12.4, summary.presets["2022"].spm.all_pct, "pct"],
                      ["2021 OPM (All persons)", "Census P60-277", 11.6, summary.presets["2021"].opm.all_pct, "pct"],
                      ["2021 SPM (All persons)", "Census P60-277", 7.8, summary.presets["2021"].spm.all_pct, "pct"],
                      ["2020 OPM (All persons)", "Census P60-273", 11.4, summary.presets["2020"].opm.all_pct, "pct"],
                      ["2020 SPM (All persons)", "Census P60-275", 9.1, summary.presets["2020"].spm.all_pct, "pct"],
                      ["2019 OPM (All persons)", "Census P60-270", 10.5, summary.presets["2019"].opm.all_pct, "pct"],
                      ["2019 SPM (All persons)", "Census P60-272", 11.7, summary.presets["2019"].spm.all_pct, "pct"],
                      ["2018 OPM (All persons)", "Census P60-266", 11.8, summary.presets["2018"].opm.all_pct, "pct"],
                      ["2018 SPM (All persons)", "Census P60-268 (RV)", 12.8, summary.presets["2018"].spm.all_pct, "pct"],
                      ["2025 Table 6: Social Security", "Census P60-290", -28.8, getMargM("2025", "Social Security"), "m"],
                      ["2024 Table B-7: Social Security", "Census P60-287", -28.7, getMargM("2024", "Social Security"), "m"],
                      ["2023 Table B-7: Social Security", "Census P60-283", -27.6, getMargM("2023", "Social Security"), "m"],
                      ["2023 Table B-7: Refundable Tax Credits (sum of separate EITC and ACTC effects; not counted)", "Census P60-283", -6.4, (getMargM("2023", "EITC") || 0) + (getMargM("2023", "Refundable CTC") || 0), "m"],
                      ["2023 Table B-7: Housing Subsidies", "Census P60-283", -2.8, getMargM("2023", "Housing subsidies"), "m"],
                      ["2023 Table B-7: Medical OOP (MOOP)", "Census P60-283", 7.4, getMargM("2023", "Medical out-of-pocket"), "m"],
                      ["2025 Table 6: SNAP", "Census P60-290", -3.1, getMargM("2025", "SNAP"), "m"],
                      ["2024 HIPM (All persons)*", "Census SEHSD-WP2025-14", 14.8, summary.presets["2024"].hipm.all_pct, "pct"],
                      ["2023 HIPM (All persons)*", "Census SEHSD-WP-2024-24", 14.8, summary.presets["2023"].hipm.all_pct, "pct"],
                      ["2022 HIPM (All persons)*", "Census SEHSD-WP2024-05", 14.0, summary.presets["2022"].hipm.all_pct, "pct"],
                    ];
                    return benchRows.map(([label, src, pub, calc, kind]) => {
                      if (calc == null) return null;
                      const diff = calc - pub;
                      const [, spmYear] = label.match(/^(\d{4}) SPM \(All persons\)$/) ?? [];
                      const corrected = CORRECTED_SPM[spmYear];
                      const pubFmt =
                        kind === "pct"
                          ? `${pub.toFixed(1)}%`
                          : `${pub >= 0 ? "+" : ""}${pub.toFixed(1)}M`;
                      const calcFmt =
                        kind === "pct"
                          ? `${calc.toFixed(2)}%`
                          : `${calc >= 0 ? "+" : ""}${calc.toFixed(2)}M`;
                      const diffFmt =
                        kind === "pct"
                          ? `${diff >= 0 ? "+" : ""}${diff.toFixed(2)} pp`
                          : `${diff >= 0 ? "+" : ""}${diff.toFixed(2)}M`;
                      const isClose =
                        kind === "pct" ? Math.abs(diff) < 0.06 : Math.abs(diff) < 0.1;
                      return (
                        <tr key={`${label}-${src}`}>
                          <td role="rowheader">{label}</td>
                          <td data-label="Source" style={{ color: "var(--muted-foreground)" }}>{src}</td>
                          <td data-label="Published" className="num">{pubFmt}</td>
                          <td data-label="Census, corrected" className="num">{corrected ? `${corrected.toFixed(1)}%` : ""}</td>
                          <td data-label="povcalc" className="num"><strong>{calcFmt}</strong></td>
                          <td data-label="Diff" className={`num ${isClose ? "neg" : ""}`}>{diffFmt}</td>
                        </tr>
                      );
                    });
                  })()}
                </tbody>
              </table>
            </div>
            <p className="pov-pumf-note">
              *<code>povcalc</code>&apos;s public-use HIPM approximation uses 51-jurisdiction
              state-level ACA age-40 SLCSP benchmarks, adjusted to other ages by CMS&apos;s default curve or
              the MA or DC curve, per-person NY and VT rates in place of their family tiers, the federal
              3-child (&lt;21) rating cap (applied to the NY and VT approximation too), CMS Medicare Part B + Part D base premiums, reported
              premiums (<code>PHIP_VAL</code>) plus the Medicare Part B premiums simulated in the CPS ASEC (<code>PEMCPREM</code>), the statutory ACA OOP maximum and the CMS
              Medicare Advantage in-network OOP cap, and a $0 OOP cap for Medicaid, CHIP, and other
              means-tested coverage. Key differences from Census&apos;s HIPM include state rather
              than rating-area SLCSP geography; a Medicare need equal to the Part B standard
              premium plus the Part D base premium, where Census uses the average government
              contribution to Medicare plus a drug plan; a full-year benefit equal to need for
              everyone insured at any time in the year, where Census assigns zero value to
              unsubsidized coverage and part-year benefits for part-year Medicaid; and premiums
              subtracted in full, where Census caps out-of-pocket premium spending. Agreement within 0.20 pp therefore compares
              different methods. The 2018 SPM benchmark is the 12.8% in Census&apos;s corrected
              P60-268; Census&apos;s 2023 HIPM paper revised 2022 HIPM to 14.3%. Applying
              BLS&apos;s 0.82-share formula to CE component means backed out of BLS&apos;s published
              tables reproduces its reference thresholds (2019 Revised–2025) to &lt;$0.0002; this
              checks the formula and does not replicate BLS from CE microdata. BLS’s corrected thresholds start
              with 2019 Revised. For 2018, povcalc reconstructs components to approximate
              BLS’s earlier 30th–36th percentile thresholds and excludes that year from this check.
            </p>
          </div>

          {summary.transfer_aggregates_billions?.["2024"] && (
            <AdminBenchmarkTable summary={summary} bench={adminBench} />
          )}

          {summary.state_3yr_2023_2025 && (
            <div className="section-gap">
              <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
                3-Year Pooled State Poverty Rates (CPS ASEC Reference Years 2023–2025)
              </h2>
              <p className="chart-sub">
                Following Census Bureau practice for sub-national CPS ASEC reliability, state rates
                pool three consecutive reference years (2023–2025) across all 50 states and DC.
              </p>
              <div className="table-scroll" style={{ maxHeight: 360, overflowY: "auto" }}>
                <table className="clean-table">
                  <thead>
                    <tr>
                      <th>State</th>
                      <th className="num">OPM</th>
                      <th className="num">SPM</th>
                      <th className="num">HIPM</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.state_3yr_2023_2025.map((st) => (
                      <tr key={st.fips}>
                        <td><strong>{st.name}</strong> ({st.abbr})</td>
                        <td className="num">{st.opm_pct.toFixed(2)}%</td>
                        <td className="num">{st.spm_pct.toFixed(2)}%</td>
                        <td className="num"><strong>{st.hipm_pct.toFixed(2)}%</strong></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ==================== TAB 5: WORKING PAPER ==================== */}
      {tab === "paper" && (() => {
        const base = import.meta.env.BASE_URL || "/";
        const paperVersion = `${DATA_VERSION.figures}-paper${DATA_VERSION.paperRevision}`;
        const paperWebHref = `${base}papers/web/index.html?v=${paperVersion}`;
        const paperPdfHref = `${base}papers/us-poverty-measurement.pdf?v=${paperVersion}`;
        return (
          <div>
            <div className="action-bar" style={{ marginBottom: 16 }}>
              <div>
                <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
                  Working Paper: Unbundling Poverty Measurement
                </h2>
                <p className="chart-sub" style={{ margin: 0 }}>
                  Formal specification, row-level CPS ASEC checks,
                  published Census P60 &amp; HIPM benchmarks, and OPM–SPM Shapley decompositions.
                </p>
              </div>
              <div className="inline-controls">
                <a
                  href={paperWebHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn-outline"
                  style={{ textDecoration: "none" }}
                >
                  Open full page ↗
                </a>
                <a
                  href={paperPdfHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn-outline"
                  style={{ textDecoration: "none" }}
                >
                  Download PDF ↗
                </a>
              </div>
            </div>
            <div
              className="paper-frame-wrap"
              style={{
                width: "100%",
                border: "1px solid var(--border)",
                borderRadius: 12,
                overflow: "hidden",
                background: "var(--background, #ffffff)",
              }}
            >
              <iframe
                title="Composable US Poverty Measurement working paper"
                src={paperWebHref}
                className="paper-frame"
                style={{
                  width: "100%",
                  height: "78vh",
                  minHeight: 680,
                  border: "none",
                  display: "block",
                }}
              />
            </div>
          </div>
        );
      })()}
      </div>
      {tab === "explore" && liveResult && !heroVisible && (
        <div className="pov-mobile-sticky">
          <div className="pov-mobile-sticky-main">
            <span className="pov-mobile-sticky-rate">
              {liveResult.all_pct.toFixed(2)}%
            </span>
            <span className="pov-mobile-sticky-meta">
              {year} · {(liveResult.poor_thousands / 1000).toFixed(1)}M ·{" "}
              {spmDelta(liveResult.all_pct)}
            </span>
          </div>
          <button
            type="button"
            className="pov-mobile-sticky-btn"
            onClick={() =>
              heroRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
            }
          >
            Chart ↑
          </button>
        </div>
      )}
    </PolicyEngineShell>
  );
}
