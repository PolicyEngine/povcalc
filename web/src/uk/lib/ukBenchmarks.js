// Tier-2 benchmark rows for the Verification tab: model versus published
// value, the gap, the review threshold it is judged against and whether it
// is flagged. The build writes the table (povcalc.uk.export.
// build_uk_benchmark_comparison); without one, the same rows are paired
// here from reference.json and the summary. Review thresholds come from
// methods.json (benchmark_review_*), never from this file.

import {
  UK_GROUPS,
  codeLabel,
  collectRecords,
  fiscalYearLabel,
  isFiniteNumber,
  pickNumber,
  presetLabel,
  recordSource,
} from "./ukData.js";

export const BENCHMARK_GROUP_KEYS = Object.freeze({
  all: "all_pct",
  all_people: "all_pct",
  people: "all_pct",
  individuals: "all_pct",
  child: "child_pct",
  children: "child_pct",
  working_age: "working_age_pct",
  working_age_adults: "working_age_pct",
  pensioner: "pensioner_pct",
  pensioners: "pensioner_pct",
});

/** methods.json keys of the review thresholds, by the role they play. */
export const REVIEW_THRESHOLD_KEYS = Object.freeze({
  overall_pp: "benchmark_review_overall_pp",
  group_pp: "benchmark_review_group_pp",
  breakdown_pp: "benchmark_review_breakdown_pp",
  median_share: "benchmark_review_median_share",
});

/** Review thresholds from the reference methods: {overall_pp, ...}. */
export function reviewThresholds(methods) {
  const out = {};
  for (const [short, key] of Object.entries(REVIEW_THRESHOLD_KEYS)) {
    const entry = methods?.[key];
    const v = isFiniteNumber(entry) ? entry : entry?.value;
    if (isFiniteNumber(v)) out[short] = v;
  }
  return out;
}

/** Published breakdown categories that pool several bundle codes. */
const COMBINED_CODES = { SOCIAL_RENTED: ["RENT_FROM_COUNCIL", "RENT_FROM_HA"] };
/** Result tables searched for a breakdown category (HBAI's regional table
 * also lists the nations). */
const BREAKDOWN_TABLES = {
  region: ["by_region", "by_country"],
  country: ["by_country"],
  tenure: ["by_tenure"],
  family_type: ["by_family_type"],
  work_status: ["by_work_status"],
};

/** The model rate for a published breakdown category, or null. */
export function breakdownModel(result, breakdown, code) {
  if (!result || !code) return null;
  const codes = COMBINED_CODES[code] || [code];
  for (const tableKey of BREAKDOWN_TABLES[breakdown] || []) {
    const table = result[tableKey];
    if (!table || typeof table !== "object") continue;
    const entries = codes.map((c) => table[c]);
    if (!entries.every((e) => e && typeof e === "object")) continue;
    if (entries.length === 1) {
      return isFiniteNumber(entries[0].pct) ? entries[0].pct : null;
    }
    const poor = entries.map((e) => e.poor_thousands);
    const uni = entries.map((e) => e.universe_thousands);
    if (![...poor, ...uni].every(isFiniteNumber)) return null;
    const total = uni.reduce((a, b) => a + b, 0);
    return total ? (poor.reduce((a, b) => a + b, 0) / total) * 100 : null;
  }
  return null;
}

function isMedianRow(r) {
  return r.group === "median" || /gbp|pound/.test(String(r.unit || ""));
}

function groupLabel(g) {
  const key = BENCHMARK_GROUP_KEYS[g];
  return UK_GROUPS.find((x) => x.key === key)?.label || codeLabel(g);
}

function rowGroupLabel(r) {
  if (isMedianRow(r)) return "Median income";
  const base = groupLabel(String(r.group ?? "all"));
  if (!r.breakdown) return base;
  const category = r.category || codeLabel(r.code);
  const average = r.three_year_average ? " (three-year average)" : "";
  return `${codeLabel(r.breakdown)}: ${category}${average}`;
}

/** The kind of review threshold a row is judged against. */
export function thresholdRole(r) {
  if (isMedianRow(r)) return "median_share";
  if (r.breakdown) return "breakdown_pp";
  return BENCHMARK_GROUP_KEYS[String(r.group ?? "all")] === "all_pct"
    ? "overall_pp"
    : "group_pp";
}

/** One display row from a stored or paired benchmark cell. */
export function normaliseBenchmarkRow(r, presets, limits = {}) {
  const median = isMedianRow(r);
  const comparable = r.comparable !== false;
  const model = comparable
    ? pickNumber(r, ["model", "model_pct", "model_value"])
    : null;
  const published = pickNumber(r, [
    "published",
    "published_pct",
    "published_value",
    "benchmark",
  ]);
  let gap = null;
  if (comparable) {
    gap = median
      ? (pickNumber(r, ["gap_share"]) ??
        (model !== null && published ? model / published - 1 : null))
      : (pickNumber(r, ["gap_pp", "gap"]) ??
        (model !== null && published !== null ? model - published : null));
  }
  const role = thresholdRole(r);
  const limit = comparable
    ? (pickNumber(r, ["review_threshold"]) ??
      limits[role] ??
      (role === "breakdown_pp" ? limits.group_pp : undefined) ??
      null)
    : null;
  let flagged = r.flagged ?? r.flag ?? null;
  if (flagged === null && comparable && gap !== null && limit !== null) {
    flagged = Math.abs(gap) > limit;
  }
  const preset = r.preset ?? r.measure ?? null;
  const comparator = r.comparator_preset ?? null;
  return {
    key:
      r.id ||
      [preset, r.group, r.year ?? r.period, r.cell].filter(Boolean).join("|"),
    median,
    preset,
    measure: r.label || (preset ? presetLabel(presets, preset) : "Measure"),
    comparable,
    contextLabel: comparable ? null : r.context_label || "Not comparable",
    comparatorLabel: comparator
      ? `Official series: ${presetLabel(presets, comparator)}`
      : null,
    differentlyDefined: Boolean(r.differently_defined),
    group: rowGroupLabel(r),
    breakdown: r.breakdown || null,
    // ``year`` is a policyengine-uk period: 2024 is FYE 2025.
    period: r.period ?? (r.year != null ? fiscalYearLabel(r.year) : ""),
    model,
    published,
    gap,
    reviewThreshold: limit,
    thresholdRole: role,
    flagged: comparable ? Boolean(flagged) : false,
    explanation: r.explanation ?? null,
    // Thin support behind the model's figure, as the build recorded it.
    approximate: r.model_support === "approximate",
    relativeGap: pickNumber(r, ["relative_gap_pp"]),
    medianEffect: pickNumber(r, ["median_level_effect_pp"]),
    note: r.note ?? null,
    source: recordSource(r) || recordSource(r.published_source),
  };
}

function summaryPreset(summary, year, preset) {
  const r = summary?.presets?.[String(year)]?.[preset];
  return r && typeof r === "object" && !r.error ? r : null;
}

/** Benchmark cells paired here when the summary carries no table. */
function pairedCells(summary, refData) {
  const years = new Set(Object.keys(summary?.presets || {}));
  const comparison = refData?.preset_published_comparison || {};
  const legs = {};
  for (const [key, entry] of Object.entries(comparison)) {
    if (entry?.low_income_series) {
      (legs[entry.low_income_series] ||= []).push(key);
    }
  }
  const universeGroup = { children: "children", working_age: "working_age", pensioners: "pensioners" };
  const cells = [];
  for (const { record } of collectRecords(refData?.benchmarks)) {
    const measure = record.preset ?? record.measure;
    if (!measure || !isFiniteNumber(record.value)) continue;
    if (record.unit && !/percent|pct/.test(String(record.unit))) continue;
    if (record.geography && !["UK", "uk"].includes(record.geography)) continue;
    const year = record.year ?? record.reference_year;
    if (year == null || !years.has(String(year))) continue;
    const group = String(record.group ?? "all");
    const base = {
      ...record,
      measure,
      year,
      group,
      published: record.value,
    };
    if (comparison[measure]) {
      if (record.breakdown || !summaryPreset(summary, year, measure)) continue;
      cells.push({
        ...base,
        id: `${measure}|${group}|${year}|published_measure`,
        comparable: false,
        context_label: comparison[measure].context_label,
      });
      continue;
    }
    if (!record.breakdown) {
      for (const leg of legs[measure] || []) {
        const res = summaryPreset(summary, year, leg);
        const spec = refData?.presets?.[leg];
        if (!res || universeGroup[spec?.universe] !== group) continue;
        cells.push({
          ...base,
          id: `${leg}|${group}|${year}|low_income_leg`,
          measure: leg,
          preset: leg,
          comparator_preset: measure,
          note: comparison[leg].comparable_note,
          model: res[BENCHMARK_GROUP_KEYS[group]] ?? null,
        });
      }
    }
    const result = summaryPreset(summary, year, measure);
    if (!result) continue;
    if (record.breakdown) {
      if (BENCHMARK_GROUP_KEYS[group] !== "all_pct") continue;
      const model = breakdownModel(result, record.breakdown, record.code);
      if (model === null) continue;
      cells.push({
        ...base,
        id: `${measure}|${group}|${year}|${record.breakdown}:${record.code}`,
        model,
      });
      continue;
    }
    const key = BENCHMARK_GROUP_KEYS[group];
    if (!key) continue;
    cells.push({ ...base, id: `${measure}|${group}|${year}`, model: result[key] ?? null });
  }
  // Published medians against the relative presets' model medians.
  const ml = refData?.medians_and_lines || {};
  for (const [hc, byYear] of Object.entries(ml.published_median_week || {})) {
    for (const [year, v] of Object.entries(byYear || {})) {
      const value = isFiniteNumber(v) ? v : v?.value;
      const result = summaryPreset(summary, year, `hbai_relative_${hc}`);
      if (!isFiniteNumber(value) || !result) continue;
      const src = ml.published_median_week_sources?.[hc]?.[year] || {};
      cells.push({
        id: `hbai_relative_${hc}|median|${year}`,
        measure: `hbai_relative_${hc}`,
        group: "median",
        year: Number(year),
        unit: "gbp_per_week",
        published: value,
        model: result.median_week ?? null,
        source_title: src.source_title,
        source_url: src.source_url,
      });
    }
  }
  return cells;
}

/**
 * Tier-2 rows: the summary's own comparison table when it has one, else
 * the published records in reference.json paired with the summary's
 * preset results. Rows are flagged against the review thresholds.
 */
export function benchmarkRows(summary, refData, presets) {
  const stored =
    summary?.benchmark_comparison ??
    summary?.benchmarks?.rows ??
    summary?.tier2 ??
    (Array.isArray(summary?.benchmarks) ? summary.benchmarks : null);
  const table = Array.isArray(stored) ? stored : stored?.cells;
  const limits = {
    ...reviewThresholds(refData?.methods),
    ...(stored && !Array.isArray(stored) ? stored.review_thresholds : {}),
  };
  const cells = Array.isArray(table) && table.length ? table : pairedCells(summary, refData);
  return cells.map((r) => normaliseBenchmarkRow(r, presets, limits));
}

/** Counts for the table's summary line. */
export function benchmarkCounts(rows) {
  const comparable = rows.filter((r) => r.comparable);
  const flagged = comparable.filter((r) => r.flagged);
  return {
    compared: comparable.filter((r) => r.gap !== null).length,
    flagged: flagged.length,
    unexplained: flagged.filter((r) => !r.explanation).length,
    context: rows.length - comparable.length,
    judged: comparable.filter((r) => r.reviewThreshold !== null).length,
  };
}

/** "2.0 pp" or "5%" for a threshold of a given role. */
export function thresholdText(role, value) {
  if (!isFiniteNumber(value)) return "–";
  return role === "median_share"
    ? `${(value * 100).toLocaleString("en-GB", { maximumFractionDigits: 1 })}%`
    : `${value.toFixed(1)} pp`;
}

export const THRESHOLD_ROLE_LABELS = Object.freeze({
  overall_pp: "all-people rates",
  group_pp: "children, working-age and pensioner rates",
  breakdown_pp: "nation, region, tenure and family-type categories",
  median_share: "medians (relative gap)",
});
