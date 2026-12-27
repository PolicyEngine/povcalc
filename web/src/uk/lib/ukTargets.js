// Statutory child poverty targets beside the model and the latest published
// figure. Targets and shares come from statutory_targets.json; which
// presets are only the low-income leg of a combined measure comes from
// reference.json's preset_published_comparison. Nothing here holds a
// policy value.

import {
  codeLabel,
  collectRecords,
  isFiniteNumber,
  recordSource,
} from "./ukData.js";

export const TARGET_MEASURES = Object.freeze([
  "relative",
  "absolute",
  "combined_low_income_and_material_deprivation",
  "persistent",
]);

export const TARGET_MEASURE_LABELS = Object.freeze({
  relative: "Relative low income",
  absolute: "Absolute low income",
  combined_low_income_and_material_deprivation:
    "Combined low income and material deprivation",
  persistent: "Persistent low income",
});

export const ACT_LABELS = Object.freeze({
  cpa2010: "Child Poverty Act 2010",
  scotland2017: "Child Poverty (Scotland) Act 2017",
});

function presetFor(act, measure, presets) {
  const candidates = [
    `${act}_${measure}`,
    measure.startsWith("combined") ? `${act}_combined_low_income` : null,
  ].filter(Boolean);
  return candidates.find((k) => presets && presets[k]) || null;
}

/**
 * Statutory target rows from the reference data: one per act, measure and
 * target date, with the share of children the target allows.
 */
export function statutoryTargetRows(statutory, presets) {
  const rows = [];
  for (const [act, def] of Object.entries(statutory || {})) {
    if (!def || typeof def !== "object" || Array.isArray(def)) continue;
    const repealed = def.repealed_targets?.value === true;
    const targetYear = def.target_year?.value ?? null;
    for (const measure of TARGET_MEASURES) {
      const m = def[measure];
      if (m && typeof m === "object" && "target_share" in m) {
        rows.push({
          act,
          measure,
          stage: "target",
          year: targetYear,
          share: m.target_share,
          note: m.note || null,
          repealed,
          source: recordSource(m.target_source || m),
          preset: presetFor(act, measure, presets),
        });
      }
    }
    for (const [stage, t] of Object.entries(def.targets || {})) {
      if (!t || typeof t !== "object") continue;
      for (const measure of TARGET_MEASURES) {
        if (!(measure in t)) continue;
        rows.push({
          act,
          measure,
          stage,
          year: t.year ?? null,
          share: t[measure],
          note: null,
          repealed,
          source: recordSource(t),
          preset: presetFor(act, measure, presets),
        });
      }
    }
  }
  return rows;
}

/** "Child Poverty Act 2010: relative low income". */
export function targetRowLabel(row) {
  const act = ACT_LABELS[row.act] || codeLabel(row.act);
  const measure = TARGET_MEASURE_LABELS[row.measure] || codeLabel(row.measure);
  return `${act}: ${measure.charAt(0).toLowerCase()}${measure.slice(1)}`;
}

const CHILD_GROUPS = new Set(["children", "child"]);

/** The latest published children's rate filed under ``preset``, or null. */
export function latestPublishedChildRate(refData, preset) {
  if (!preset) return null;
  let best = null;
  for (const { record } of collectRecords(refData?.benchmarks)) {
    if ((record.preset ?? record.measure) !== preset) continue;
    if (!CHILD_GROUPS.has(String(record.group))) continue;
    if (record.breakdown || !isFiniteNumber(record.value)) continue;
    if (record.unit && !/percent|pct/.test(String(record.unit))) continue;
    const y = Number(record.year);
    if (!Number.isFinite(y)) continue;
    if (!best || y > Number(best.year)) best = record;
  }
  return best;
}

/**
 * What a target row shows: the model's rate, the latest published rate and
 * the gap to the target. For a preset that computes only the low-income
 * leg of a combined measure, the model is labelled as that leg, the
 * published combined rate is context, and there is no gap: the label says
 * why.
 */
export function targetView(row, result, refData) {
  const target = isFiniteNumber(row.share) ? row.share * 100 : null;
  const model = result
    ? isFiniteNumber(result.headline_pct)
      ? result.headline_pct
      : isFiniteNumber(result.child_pct)
        ? result.child_pct
        : null
    : null;
  const cmp = row.preset
    ? refData?.preset_published_comparison?.[row.preset]
    : null;
  const published = latestPublishedChildRate(refData, row.preset);
  if (cmp) {
    const leg = cmp.low_income_series
      ? latestPublishedChildRate(refData, cmp.low_income_series)
      : null;
    return {
      target,
      model,
      modelNote: "Low-income leg only",
      published,
      publishedNote: published ? "Combined measure (context only)" : null,
      legPublished: leg,
      gap: null,
      gapText: cmp.context_label,
      comparable: false,
    };
  }
  return {
    target,
    model,
    modelNote: null,
    published,
    publishedNote: null,
    legPublished: null,
    gap: isFiniteNumber(model) && target !== null ? model - target : null,
    gapText: null,
    comparable: true,
  };
}
