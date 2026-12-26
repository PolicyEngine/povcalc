// Census's own published figures that the page sets beside povcalc's rates.
// Each constant names the table it comes from. No rate povcalc computes is
// here.
import { usesHarmonizedCe } from "../engine/povEngine.js";

/**
 * SPM rates for all people on the thresholds BLS corrected in July 2026.
 * SEHSD-WP2026-17 (August 2026), Table 4, corrected series. Table 8 of P60-290
 * (September 2026) prints the same five rates.
 */
export const CORRECTED_SPM = Object.freeze({
  2020: 9.1, 2021: 7.7, 2022: 12.1, 2023: 12.7, 2024: 13.0,
});

/**
 * Census's 90 percent margin of error, in percentage points, on the 2025 rate
 * for all people. It is the same for the official rate (P60-290, note 5) and
 * the SPM rate (note 8).
 */
export const MARGIN_2025 = 0.3;

/**
 * Census's HIPM and SPM rates for older adults (SEHSD-WP2025-14, Table 4).
 * 2024 is the latest year with a Census HIPM rate.
 */
export const HIPM_OLDER_ADULTS_2024 = Object.freeze({ hipm: 14.8, spm: 15.0 });

const correctedYears = Object.keys(CORRECTED_SPM).map(Number);
const joined = (items) => `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;

/**
 * What a label calls Census's SPM in ``year``. The rates for the years BLS
 * corrected are the first ones Census published. Census keeps "official" for
 * the OPM.
 */
export const spmName = (year) =>
  year in CORRECTED_SPM ? "SPM as first published" : "SPM";

/** Why the chart's SPM line and Census's current rates differ. */
export const CORRECTED_SPM_NOTE =
  `The SPM rates for ${correctedYears[0]} to ${correctedYears.at(-1)} use the poverty thresholds as ` +
  "first published. The Bureau of Labor Statistics (BLS) has since corrected those thresholds, and " +
  "Census's rates for all people are now " +
  `${joined(correctedYears.map((y) => `${CORRECTED_SPM[y].toFixed(1)}% (${y})`))}. The 2025 rate uses ` +
  "the corrected method and newer population estimates, so the change from 2024 includes both.";

/** The same, for the Verification table's column of corrected rates. */
export const CORRECTED_SPM_COLUMN_NOTE =
  "The “Census, corrected” column gives Census's SPM rates on the thresholds the Bureau of " +
  "Labor Statistics corrected in July 2026 (SEHSD-WP2026-17, Table 4). Our SPM rates for " +
  `${correctedYears[0]} to ${correctedYears.at(-1)} use the thresholds as first published, so the last ` +
  "column compares them with the published rates.";

/** How far sampling alone can move the rates. */
export const SAMPLING_NOTE =
  "These rates come from a sample survey, so small differences may be sampling error: Census's 90 " +
  `percent margin of error on the 2025 rate for all people is ±${MARGIN_2025.toFixed(1)} percentage ` +
  "points for both the official measure and the SPM (P60-290), and smaller groups have wider margins.";

/** Our HIPM and SPM rates for older adults beside Census's. */
export function olderAdultHipmNote(summary) {
  const { hipm, spm } = summary.presets[2024];
  const [ours, beside] = [hipm, spm].map((rates) => rates.older_adult_pct.toFixed(2));
  const relation = ours === beside ? "the same as" : Number(ours) > Number(beside) ? "above" : "below";
  const census = HIPM_OLDER_ADULTS_2024;
  return `For people 65 and over in 2024, our HIPM rate (${ours}%) is ${relation} our SPM rate (${beside}%). ` +
    `Census's HIPM rate (${census.hipm.toFixed(1)}%) is below its SPM rate (${census.spm.toFixed(1)}%; ` +
    "SEHSD-WP2025-14, Table 4).";
}

/** Whether BLS corrected ``year``'s thresholds after Census first used them. */
export const thresholdsCorrected = (year) => year >= 2019 && year <= 2024;

/**
 * The SPM rate a measure's headline is compared with, and its name. The
 * measure without home internet starts from BLS's corrected thresholds, so in
 * the years BLS corrected its comparison is the SPM on those thresholds. The
 * difference is then the internet alone.
 */
export function spmComparison(presets, spec, year, methods) {
  if (
    thresholdsCorrected(year) && !spec.anchor_year &&
    usesHarmonizedCe(spec, methods) && !spec.ce_include_internet
  ) {
    return { all_pct: presets.spm_consistent_2026.all_pct, name: "SPM on corrected thresholds" };
  }
  return { all_pct: presets.spm.all_pct, name: spmName(year) };
}
