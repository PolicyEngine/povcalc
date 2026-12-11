// The microdata bundles the page downloads: one file per dataset and year.
// Every bundle URL comes from bundleUrl, which refuses a year outside its
// dataset's list, so the page can't request a bundle the publication record
// doesn't list. loadBundleYears reports a refusal as a failed download.
import { YEARS } from "./variantPresets.js";

// The Microcosm years the app evaluates.
export const MICROCOSM_YEARS = Object.freeze([2024, 2025]);

export const BUNDLE_YEARS = Object.freeze({
  cps: YEARS,
  microcosm: MICROCOSM_YEARS,
});

/** One dataset's bundle URL for one listed year; throws for any other. */
export function bundleUrl(base, dataset, year, version) {
  // A string only, so the list checked and the file named are the same
  // dataset's: ["cps"] would pass the "cps" lookup but not === "cps".
  if (
    typeof dataset !== "string" ||
    !Object.prototype.hasOwnProperty.call(BUNDLE_YEARS, dataset)
  ) {
    throw new RangeError(`No microdata bundles for dataset ${dataset}`);
  }
  if (!BUNDLE_YEARS[dataset].includes(year)) {
    throw new RangeError(`No ${dataset} bundle for ${year}`);
  }
  const file =
    dataset === "cps"
      ? `units_${year}.json.gz`
      : `units_microcosm_${year}.json.gz`;
  return `${base}data/${file}?v=${version}`;
}
