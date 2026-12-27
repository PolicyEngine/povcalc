// Carrying disclosure control from summary.json to every other path. The
// build withholds a cell that rests on too few survey households; a figure
// withheld there must not come back because the browser can recompute it.
// The browser holds no source-household counts, so it reuses the build's
// decisions rather than making its own.
import { isUsableResult } from "./ukData.js";

/** The summary's entry for a preset and year, usable or not, or null. */
export function summaryEntry(summary, year, preset) {
  if (!summary || !preset) return null;
  const y = String(year);
  return (
    summary.presets?.[y]?.[preset] ?? summary.presets?.[preset]?.[y] ?? null
  );
}

/** Whether the build withheld a preset's headline for a year. */
export function isWithheld(summary, year, preset) {
  const entry = summaryEntry(summary, year, preset);
  return Boolean(
    entry &&
      !isUsableResult(entry) &&
      (entry.suppressed || entry.disclosure?.headline?.tier === "withheld"),
  );
}

const TABLES = [
  "by_country",
  "by_region",
  "by_tenure",
  "by_family_type",
  "by_work_status",
];

/** {table: Set(labels)}: cells the build withheld for any named measure. */
export function withheldCells(summary, year) {
  const out = Object.fromEntries(TABLES.map((t) => [t, new Set()]));
  for (const entry of Object.values(summary?.presets?.[String(year)] ?? {})) {
    for (const table of TABLES) {
      for (const [label, cell] of Object.entries(entry?.[table] ?? {})) {
        if (cell?.tier === "withheld") out[table].add(label);
      }
    }
  }
  return out;
}

const HEADLINE_KEYS = /(_pct|_thousands|^covered_share)$/;

/**
 * A live result on real data with the build's withholding applied: a
 * breakdown cell withheld for any named measure that year is withheld, and
 * so is every figure of a measure restricted to a withheld area. On
 * synthetic data there is nothing to protect, so the result is unchanged.
 */
export function withholdLive(result, summary, year, spec) {
  if (!result || !summary || result.synthetic) return result;
  const cells = withheldCells(summary, year);
  const area = String(spec?.geography ?? "uk").toUpperCase();
  const out = { ...result };
  if (cells.by_region.has(area) || cells.by_country.has(area)) {
    for (const key of Object.keys(out)) {
      if (HEADLINE_KEYS.test(key)) out[key] = null;
    }
    out.suppressed = true;
  }
  for (const table of TABLES) {
    if (!out[table]) continue;
    out[table] = Object.fromEntries(
      Object.entries(out[table]).map(([label, cell]) => [
        label,
        out.suppressed || cells[table].has(label)
          ? { pct: null, tier: "withheld", reason: "disclosure_control" }
          : cell,
      ]),
    );
  }
  return out;
}
