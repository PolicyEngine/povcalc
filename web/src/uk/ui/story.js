// Pure helpers for story-style copy: short measure labels, short source
// labels, list phrases and "which row moves most". No JSX and no policy
// numbers: shares, anchors and dates are read from the data passed in.
import { codeLabel, fmtPct, isFiniteNumber, presetFamily } from "../lib/ukData.js";

// Short names for presets outside the relative / absolute families. The
// full preset label always goes in the element's title.
const SHORT_NAMES = Object.freeze({
  cpa2010_relative: "CPA 2010 relative",
  cpa2010_absolute: "CPA 2010 absolute",
  cpa2010_combined_low_income: "CPA 2010 combined",
  scotland2017_relative: "Scotland 2017 relative",
  scotland2017_absolute: "Scotland 2017 absolute",
  scotland2017_combined_low_income: "Scotland 2017 combined",
  smc_style: "SMC-style",
  mis_below: "Below MIS",
  mis_below_75: "Well below MIS",
  destitution_income: "Destitution income",
  energy_burden_10pct: "Energy cost burden",
  lilee_low_income_leg: "LILEE low-income leg",
  pre_tax_benefit: "Before taxes and support",
});

function basisOf(spec, key) {
  if (spec && spec.housing_costs != null) {
    return spec.housing_costs === "none" ? "bhc" : "ahc";
  }
  if (typeof key === "string") {
    if (key.includes("_bhc")) return "bhc";
    if (key.includes("_ahc")) return "ahc";
  }
  return null;
}

function anchorWords(anchor) {
  if (!anchor || anchor === "contemporary") return null;
  const m = /^fye(\d+)$/i.exec(String(anchor));
  if (m) return `FYE ${m[1]} anchor`;
  return `${codeLabel(anchor)} anchor`;
}

/**
 * Display facts about a preset from the reference data:
 * { key, family, basis, share, shareText, anchor, anchorText, universe,
 *   geography, short }.
 */
export function presetMeta(refData, key) {
  const spec = refData?.presets?.[key] ?? null;
  const family = typeof key === "string" && key ? presetFamily(key) : "other";
  const basis = basisOf(spec, key);
  const share =
    spec?.threshold_structure === "median_share" && isFiniteNumber(spec?.median_share)
      ? spec.median_share
      : null;
  const shareText = share != null ? fmtPct(share * 100, 0) : null;
  const anchor = spec?.anchor ?? null;
  const anchorText = anchorWords(anchor);
  const BASIS = basis ? basis.toUpperCase() : "";
  let short;
  if (family === "relative") {
    short = ["Relative", BASIS, shareText].filter(Boolean).join(" ");
  } else if (family === "absolute") {
    short = `${["Absolute", BASIS].filter(Boolean).join(" ")}${anchorText ? `, ${anchorText}` : ""}`;
  } else {
    short = SHORT_NAMES[key] || (key ? codeLabel(key) : "Custom measure");
  }
  return {
    key,
    family,
    basis,
    share,
    shareText,
    anchor,
    anchorText,
    universe: spec?.universe ?? null,
    geography: spec?.geography ?? null,
    short,
  };
}

/** The short display label of a preset ("Relative BHC 60%"). */
export function shortMeasureLabel(refData, key) {
  return presetMeta(refData, key).short;
}

/**
 * A short label for a {title, url} source: "DWP HBAI, March 2026".
 * Never empty when the source has a title.
 */
export function shortSource(source) {
  if (!source) return "";
  if (typeof source === "string") source = { title: source };
  if (source.short) return String(source.short);
  const title = String(source.title || source.url || "").trim();
  if (!title) return "";
  // Acts: the title up to the first bracket ("Child Poverty Act 2010").
  if (/\bAct\b/.test(title.split(/[,(]/)[0])) {
    return title.split("(")[0].trim().replace(/[,;:]$/, "");
  }
  const comma = title.indexOf(",");
  const publisher = comma > 0 ? title.slice(0, comma).trim() : null;
  const series = /Households Below Average Income/i.test(title) ? "HBAI" : null;
  const dates = [...title.matchAll(/\(([A-Z][a-z]+ \d{4})\)/g)];
  const date = dates.length ? dates[dates.length - 1][1] : null;
  if (publisher && (series || date)) {
    const head = [publisher, series].filter(Boolean).join(" ");
    return date ? `${head}, ${date}` : head;
  }
  let cut = title.split(/[,:]/)[0].trim();
  // Never leave a bracket open: "choice (UK design section 2.3" -> "choice".
  if ((cut.match(/\(/g) || []).length > (cut.match(/\)/g) || []).length) {
    cut = cut.slice(0, cut.lastIndexOf("(")).trim();
  }
  return cut || title;
}

/** ["a", "b", "c"] -> "a, b and c". Skips empty items. */
export function listPhrase(items) {
  const list = (items || []).filter((x) => x != null && x !== "").map(String);
  if (list.length <= 1) return list[0] || "";
  return `${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}`;
}

/** The row with the largest |fn(row)| among finite values, or null. */
export function largestBy(rows, fn) {
  let best = null;
  let bestAbs = -1;
  for (const row of rows || []) {
    const v = fn(row);
    if (!isFiniteNumber(v)) continue;
    if (Math.abs(v) > bestAbs) {
      best = row;
      bestAbs = Math.abs(v);
    }
  }
  return best;
}

/** "up" | "down" | "flat" for a signed value (null or NaN -> "flat"). */
export function directionOf(value) {
  if (!isFiniteNumber(value) || value === 0) return "flat";
  return value > 0 ? "up" : "down";
}
